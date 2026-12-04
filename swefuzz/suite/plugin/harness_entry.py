"""pytest plugin providing `run_cli`, the only sanctioned way into the program.

Loaded with `-p harness_entry` (PYTEST_ADDOPTS) from swefuzz/suite/plugin on
PYTHONPATH, so it lives outside the clone: the agent cannot edit it and there
is no conftest.py to protect. Configured by environment variables the harness
exports (from targets/<module>.conf):

    SWEFUZZ_LANG      c | python
    SWEFUZZ_BINARY    lang=c: the executable (the measurement copy when measuring)
    SWEFUZZ_CLI_ENV   lang=c: "K=V K=V" the program needs; {bindir} = binary's directory
    SWEFUZZ_ENTRY     lang=python: "package.module:function", called in-process

lang=c: `run_cli` spawns the binary (a fresh process, argv/stdin/cwd/env of the
test's choosing); lang=python: it sets sys.argv and calls the entry point in
this process, capturing stdout/stderr and the exit status.
"""

from __future__ import annotations

import hashlib
import io
import os
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass, field
from importlib import import_module

import pytest

LANG = os.environ.get("SWEFUZZ_LANG", "python")
BINARY = os.environ.get("SWEFUZZ_BINARY", "")
CLI_ENV = os.environ.get("SWEFUZZ_CLI_ENV", "")
ENTRY = os.environ.get("SWEFUZZ_ENTRY", "")
DEFAULT_TIMEOUT = 30.0


@dataclass
class CliResult:
    """What a user would observe from one run of the program."""

    exit_code: int
    stdout: str
    stderr: str
    argv: list[str] = field(default_factory=list)
    exception: BaseException | None = None

    def __repr__(self) -> str:  # readable pytest failure output
        return (f"CliResult(exit_code={self.exit_code!r}, "
                f"stdout={self.stdout!r}, stderr={self.stderr!r}, argv={self.argv!r})")


# ---- lang=c: a fresh process ------------------------------------------------

def _c_base_env() -> dict:
    env = dict(os.environ)
    bindir = os.path.dirname(os.path.abspath(BINARY))
    for kv in CLI_ENV.split():
        if "=" in kv:
            k, v = kv.split("=", 1)
            env[k] = v.replace("{bindir}", bindir)
    return env


if LANG == "c" and BINARY:
    # Tests may spawn the program by name (`subprocess.run(["ffmpeg", ...])`).
    # Put the binary's directory first on PATH and apply cli_env to this
    # process, so a subprocess resolves to the binary under test (clone, or
    # the measurement copy) and never to a system-installed one.
    os.environ.update(_c_base_env())
    os.environ["PATH"] = os.path.dirname(os.path.abspath(BINARY)) + os.pathsep + os.environ.get("PATH", "")


def _invoke_c(args, stdin: str = "", cwd=None, env=None, timeout: float = DEFAULT_TIMEOUT) -> CliResult:
    _note_entry()
    argv = [BINARY, *[str(a) for a in args]]
    run_env = _c_base_env()
    if env:
        run_env.update({k: str(v) for k, v in env.items()})
    try:
        proc = subprocess.run(
            argv, input=stdin, capture_output=True, text=True, errors="replace",
            cwd=str(cwd) if cwd is not None else None, env=run_env, timeout=timeout,
        )
    except subprocess.TimeoutExpired as e:               # a hang is a result too
        out = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        err = e.stderr.decode("utf-8", "replace") if isinstance(e.stderr, bytes) else (e.stderr or "")
        return CliResult(exit_code=-1, stdout=out, stderr=err, argv=argv, exception=e)
    return CliResult(exit_code=proc.returncode, stdout=proc.stdout, stderr=proc.stderr, argv=argv)


# ---- lang=python: the entry point, in this process --------------------------

def _load_entry():
    module_name, _, func_name = ENTRY.partition(":")
    return getattr(import_module(module_name), func_name)


def _invoke_py(args, stdin: str = "", cwd=None, env=None) -> CliResult:
    _note_entry()
    entry = _load_entry()
    argv = [ENTRY.split(":")[0].split(".")[0], *[str(a) for a in args]]
    old_argv, old_stdin, old_cwd = sys.argv, sys.stdin, os.getcwd()
    old_env = dict(os.environ)
    # Byte-backed text streams: programs that write through sys.stdout.buffer
    # and programs that print() both land in the same buffer.
    out_b, err_b = io.BytesIO(), io.BytesIO()
    out = io.TextIOWrapper(out_b, encoding="utf-8", errors="replace", write_through=True)
    err = io.TextIOWrapper(err_b, encoding="utf-8", errors="replace", write_through=True)
    code, exc = 0, None
    try:
        sys.argv = argv
        sys.stdin = io.TextIOWrapper(io.BytesIO(stdin.encode("utf-8")), encoding="utf-8")
        if cwd is not None:
            os.chdir(str(cwd))
        if env:
            os.environ.update({k: str(v) for k, v in env.items()})
        with redirect_stdout(out), redirect_stderr(err):
            try:
                ret = entry()
                # console_scripts wrap the entry as sys.exit(main()): an int
                # (or bool) return is the exit status, None means 0.
                if isinstance(ret, bool):
                    code = int(ret)
                elif isinstance(ret, int):
                    code = ret
                elif ret is not None:
                    err.write(f"{ret}\n")
                    code = 1
            except SystemExit as e:                     # the normal way a CLI exits
                if e.code is None:
                    code = 0
                elif isinstance(e.code, int):
                    code = e.code
                else:                                   # sys.exit("message"): stderr + 1
                    err.write(f"{e.code}\n")
                    code = 1
            except BaseException as e:                  # a crash is a result too
                code, exc = 1, e
    finally:
        sys.argv, sys.stdin = old_argv, old_stdin
        os.chdir(old_cwd)
        os.environ.clear()
        os.environ.update(old_env)
    for stream in (out, err):
        try:
            stream.flush()
        except (ValueError, OSError):
            pass
    return CliResult(exit_code=code, stdout=out_b.getvalue().decode("utf-8", "replace"),
                     stderr=err_b.getvalue().decode("utf-8", "replace"), argv=argv, exception=exc)


# Which tests actually started the program. The static pass in
# system_level.py cannot follow a fixture carried on an object
# (`self.run_cli(...)` inside a helper class), so drop-unit trusts this record
# first and falls back to the static verdict only for tests it does not name.
_ENTRY_LOG = os.environ.get("SWEFUZZ_ENTRY_LOG", "")
_CURRENT_TEST = {"nodeid": ""}
_STARTED: set = set()

# F-24: an instrumented run of a test file that sets RLIMIT_FSIZE runs it alone (suite/runner.py fsize_files), its
# counters under SWEFUZZ_GCOV_TREE: each test's processes write under <tree>/<key>/ (GCOV_PREFIX,
# GCOV_PREFIX_STRIP=0; <tree>/<key>.nodeid names the test), the rest under <tree>/shared/. A process that hits the
# limit while libgcov writes its .gcda leaves the file cut; libgcov then refuses to merge into it ("Merge mismatch" on
# the stderr of every later process writing that object, whose counters it drops). A prefix per test keeps that to the
# test that set the limit; coverage/gcda.py merge_into refuses the cut file and sums the rest into the build.
_GCOV_TREE = os.environ.get("SWEFUZZ_GCOV_TREE", "")


def _gcov_prefix(key: str) -> None:
    os.environ["GCOV_PREFIX"] = os.path.join(_GCOV_TREE, key)
    os.environ["GCOV_PREFIX_STRIP"] = "0"


if _GCOV_TREE:
    _gcov_prefix("shared")


def pytest_runtest_setup(item):
    _CURRENT_TEST["nodeid"] = item.nodeid
    if _GCOV_TREE:
        key = hashlib.sha256(item.nodeid.encode("utf-8")).hexdigest()[:20]
        with open(os.path.join(_GCOV_TREE, f"{key}.nodeid"), "w", encoding="utf-8") as f:
            f.write(item.nodeid + "\n")
        _gcov_prefix(key)


def pytest_runtest_call(item):
    _CURRENT_TEST["nodeid"] = item.nodeid


@pytest.hookimpl(hookwrapper=True)
def pytest_cmdline_main(config):
    """`pytest -s` is a look at the output, but under the default xdist workers (PYTEST_ADDOPTS -n N) the
    workers' output never reaches the terminal (a probe test's print shows nothing but "1 passed").
    A capture-off run therefore goes serial. A wrapper, so it runs before xdist's own tryfirst hook."""
    if getattr(config.option, "capture", None) == "no" and getattr(config.option, "numprocesses", None):
        config.option.numprocesses = 0
    yield


# The failing cases drop-fail took from a parametrized test whose other cases passed: the test file lists them below
# its module (`Class::test_x[3]`) in this name (suite/testfiles.py DROPPED), and no run of the suite collects them
# again, so its other cases are measured and they never are. Deselected before the count
# below is taken (session.testscollected; under xdist each worker's collection).
DROPPED = "_drop_fail_cases"


def pytest_collection_modifyitems(config, items):
    lists: dict = {}
    gone = []
    for item in items:
        mod = getattr(item, "module", None)          # a python test's module (none: a doctest, a plugin's item)
        if id(mod) not in lists:
            got = getattr(mod, DROPPED, None) if mod is not None else None
            lists[id(mod)] = set(got) if isinstance(got, (list, tuple)) else set()
        if lists[id(mod)] and item.nodeid.split("::", 1)[-1] in lists[id(mod)]:
            gone.append(item)
    if gone:
        config.hook.pytest_deselected(items=gone)
        out = {id(i) for i in gone}
        items[:] = [i for i in items if id(i) not in out]


# The controller's count of collected tests (xdist sets it from its workers' collections): run_problem compares the
# junit's cases with it, as xdist stops scheduling once its workers crashed past --max-worker-restart and the queued
# tests leave no case. Not written: run_problem reads no measurement.
_COLLECTED = os.environ.get("SWEFUZZ_COLLECTED", "")


def pytest_sessionfinish(session, exitstatus):
    if _COLLECTED and not os.environ.get("PYTEST_XDIST_WORKER"):
        try:
            with open(_COLLECTED, "w", encoding="utf-8") as f:
                f.write(f"{session.testscollected}\n")
        except OSError:
            pass
    if not (_ENTRY_LOG and _STARTED):
        return
    # Under pytest-xdist every worker reaches this hook at about the same moment. Each
    # writes its own file (<log>.<worker>; drop-fail gathers them) in one write() call, so
    # no two workers' lines can interleave: a torn nodeid would look like a test that never
    # started the program, and drop-unit would then fall back to its static verdict.
    worker = os.environ.get("PYTEST_XDIST_WORKER", "")
    path = f"{_ENTRY_LOG}.{worker}" if worker else _ENTRY_LOG
    data = ("\n".join(sorted(_STARTED)) + "\n").encode("utf-8")
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        try:
            while data:
                data = data[os.write(fd, data):]
        finally:
            os.close(fd)
    except OSError:
        pass


def _note_entry() -> None:
    node = _CURRENT_TEST.get("nodeid")
    if node:
        _STARTED.add(node)


if LANG == "c" and BINARY:
    # A test may spawn the binary itself (`subprocess.run([run_cli.binary, ...])`,
    # its own wrapper, `git` on PATH). Any Popen whose argv[0] is the binary
    # counts as starting the program; subprocess.run/check_output go through Popen.
    # In an isolated run (_GCOV_TREE) a child given its own environment gets the test's GCOV_PREFIX too: without it
    # its counters would go to the build's .gcda, which that run mounts read-only.
    class _Popen(subprocess.Popen):
        def __init__(self, args, *a, **kw):
            argv0 = args[0] if isinstance(args, (list, tuple)) else str(args).split(" ", 1)[0]
            if os.path.basename(str(argv0)) == os.path.basename(BINARY):
                _note_entry()
            env = kw.get("env")
            if _GCOV_TREE and isinstance(env, dict) and "GCOV_PREFIX" not in env \
                    and all(isinstance(k, str) for k in env):
                kw["env"] = {**env, "GCOV_PREFIX": os.environ["GCOV_PREFIX"], "GCOV_PREFIX_STRIP": "0"}
            super().__init__(args, *a, **kw)

    subprocess.Popen = _Popen


@pytest.fixture
def run_cli():
    """Run the program under test; returns CliResult(exit_code, stdout, stderr).

    `run_cli.binary` (lang=c) is the executable's path for a subprocess.
    """
    if LANG == "c":
        if not BINARY:
            pytest.fail("harness_entry: SWEFUZZ_BINARY is not set")

        def _run(*args, stdin: str = "", cwd=None, env=None, timeout: float = DEFAULT_TIMEOUT) -> CliResult:
            flat: list = []
            for a in args:
                flat.extend(a) if isinstance(a, (list, tuple)) else flat.append(a)
            return _invoke_c(flat, stdin=stdin, cwd=cwd, env=env, timeout=timeout)

        _run.binary = BINARY
        return _run
    if not ENTRY:
        pytest.fail("harness_entry: SWEFUZZ_ENTRY is not set")

    def _run_py(*args, stdin: str = "", cwd=None, env=None) -> CliResult:
        flat: list = []
        for a in args:
            flat.extend(a) if isinstance(a, (list, tuple)) else flat.append(a)
        return _invoke_py(flat, stdin=stdin, cwd=cwd, env=env)

    return _run_py
