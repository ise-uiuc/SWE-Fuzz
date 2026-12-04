"""PytestRun: one pytest run of the agent's suite on the instrumented build (run_pytest).

Isolated runs for tests that set RLIMIT_FSIZE (F-24), xdist sizing (F-25, F-23), junit reading, run_problem (F-20),
drop-fail's prepass. Containers come from `containers` (the Executor bridge).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from typing import NamedTuple

from ..coverage import gcov
from ..coverage import gcda
from . import containers
from .. import known
from ..known import Known, Unknown
from ..coverage.metrics_util import parse_list, write_coveragerc
from .testfiles import _collected_by_pytest, _iter_test_files, _local_imports, _test_map


SCRIPT_DIR = Path(__file__).resolve().parent   # swefuzz/suite (the run_cli plugin is plugin/harness_entry.py)
# The agent's pytest and the harness's runs of its suite share these: the
# target's own pytest configuration is neutralized and run_cli comes from the
# plugin outside the clone (suite/plugin on PYTHONPATH).
PYTEST_OPTS = ("-W default -o python_files=test_*.py -o python_functions=test_* -o addopts= "
               "-o filterwarnings=default -p no:cacheprovider -p harness_entry")
PLUGIN_DIR = SCRIPT_DIR / "plugin"
# What run_pytest adds for every agent-suite run (part of the incremental measurement's fingerprint).
RUN_FLAGS = ("-q", "--tb=line", "-o", "addopts=", "-p", "no:cacheprovider")
# Agent suites run under pytest-xdist (0/1 workers = serial). The suite is one instrumented binary started
# thousands of times; libgcov takes a file lock on every .gcda write, so parallel workers merge counters
# correctly and the measurement equals the serial one's.
# Workers: a scoring run outside a session uses one per CPU of its container (containers.test_cpus, sized when the run
# starts); a session's runs use SWEFUZZ_PYTEST_WORKERS, which the round sets to the session's CPUs. A number in
# SWEFUZZ_PYTEST_WORKERS pins the count everywhere (a huge suite's memory still caps it: fit_workers).
# Scheduling: --dist worksteal (xdist >= 3.2; SWEFUZZ_XDIST_DIST overrides): an idle worker takes queued tests
# from a busy one. Under the default `load` the slow tail of a suite (llc calls of 30-90 s) sits on one worker's
# queue.
XDIST_DIST = os.environ.get("SWEFUZZ_XDIST_DIST", "worksteal").strip()


def _xdist_version(python: Path) -> tuple[int, int] | None:
    """pytest-xdist's version in that interpreter's venv, by path (the venv is usually not the running one);
    (0, 0) when installed without metadata, None when absent."""
    site = Path(python).absolute().parent.parent
    for d in site.glob("lib/python*/site-packages/pytest_xdist-*.dist-info"):
        m = re.match(r"pytest_xdist-(\d+)\.(\d+)", d.name)
        if m:
            return int(m.group(1)), int(m.group(2))
    return (0, 0) if any(site.glob("lib/python*/site-packages/xdist")) else None


def _env_count(name: str) -> int | None:
    v = (os.environ.get(name) or "").strip()
    return int(v) if v.isdigit() else None


CGROUP_CPUS = Path("/sys/fs/cgroup/cpu.max")


def _cpu_quota(path: Path) -> int | None:
    quota, period = path.read_text().split()                # "max 100000": no quota
    return max(1, round(int(quota) / int(period))) if quota != "max" else None


def _cgroup_cpus() -> int | None:
    """This container's CPU quota (docker --cpus), from cgroup v2 (none: no quota). One it cannot read is said, and
    pytest_workers' default stands: a worker count is no guard, it changes the run's time, not what it measures."""
    cpus = known.read("cpu.max", CGROUP_CPUS, _cpu_quota, CGROUP_CPUS, absent=(CGROUP_CPUS, None))
    if isinstance(cpus, Unknown):
        print(f"==> pytest workers: {cpus.line()}", file=sys.stderr, flush=True)
        return None
    return cpus.get()


def pytest_workers() -> int:
    """Workers for a run that no scoring container sizes (inside a session): SWEFUZZ_PYTEST_WORKERS, else the
    container's CPU quota, else 4."""
    n = _env_count("SWEFUZZ_PYTEST_WORKERS")
    return n if n is not None else (_cgroup_cpus() or 4)


def xdist_args(python: Path, workers: int | None = None) -> list[str]:
    w = pytest_workers() if workers is None else workers
    ver = _xdist_version(python)
    if w <= 1 or ver is None:
        return []
    args = ["-n", str(w)]
    if XDIST_DIST and XDIST_DIST != "load" and (XDIST_DIST != "worksteal" or ver >= (3, 2)):
        args += ["--dist", XDIST_DIST]          # xdist < 3.2: the default (load)
    return args


# Every xdist worker collects the whole suite, so a large suite can exhaust memory before any test runs. From
# SUITE_WARN_MB a run says so and takes the workers memory holds, at COLLECT_MB per process plus COLLECT_PER_MB per MB
# of the suite's Python (importing a module of literal tuples peaks at 108-130 MB per MB under the pinned 3.12).
SUITE_WARN_MB, COLLECT_MB, COLLECT_PER_MB = 16, 150, 140


CGROUP_MEMORY = Path("/sys/fs/cgroup/memory.max")


def _suite_size(given: list[Path], tests_dir: Path) -> tuple[int, float, int | None]:
    """(Python files, MB, lines: None under SUITE_WARN_MB, not counted) of what a worker imports: the test files run
    (a nodeid's file) and the helper and data modules of the suite the run mounts (cases.py), which a run of only some
    test files imports too (the suite root, not each file's dir)."""
    files = {f for g in given for f in (g.rglob("test_*.py") if g.is_dir() else [g]) if f.is_file()}
    files |= {f for f in tests_dir.rglob("*.py") if not f.name.startswith("test_")}
    mb = sum(f.stat().st_size for f in files) / 2**20
    return len(files), mb, sum(f.read_bytes().count(b"\n") for f in files) if mb >= SUITE_WARN_MB else None


def _cgroup_memory(path: Path) -> float | None:
    """GB of a cgroup's memory.max, None for "max" (no cap)."""
    v = path.read_text(encoding="utf-8").strip()
    if v == "max":
        return None
    if not v.isdigit():
        raise ValueError(f"not a byte count: {v[:40]!r}")
    return int(v) / 2**30


def fit_workers(repo: Path, paths: list[str], tests_dir: Path, workers: int, cpus: int) -> int:
    """workers, or fewer for a suite whose collection would not fit them all in memory (and a warning). A size or a
    cap it cannot read is no fit: one worker, and the line says why (a guard fails closed)."""
    size = known.read("suite size", tests_dir, _suite_size, [repo / p.split("::", 1)[0] for p in paths], tests_dir)
    if isinstance(size, Known) and size.get()[1] < SUITE_WARN_MB:
        return workers
    if isinstance(size, Known) and os.environ.get("SWEFUZZ_IN_SANDBOX"):   # a session's cgroup
        mem = known.read("memory.max", CGROUP_MEMORY, _cgroup_memory, CGROUP_MEMORY)
    else:   # the tests container's start cap: the suite's base ask (memory_asks); its retry at twice it gets twice the
        # memory per worker, not twice the workers
        ask = containers.test_memory(base=True) or containers._memory(cpus)
        mem = known.read("memory ask", ask, containers._gb, ask, True)
    if isinstance(size, Unknown) or isinstance(mem, Unknown):
        print(f"==> SUITE SIZE: {(size if isinstance(size, Unknown) else mem).line()}: 1 xdist worker of {workers}",
              file=sys.stderr, flush=True)
        return 1
    (n, mb, lines), mem = size.get(), mem.get()
    per = COLLECT_MB + COLLECT_PER_MB * mb                     # MB per pytest process
    fit = workers if mem is None else max(1, min(workers, int(mem * 1024 / per) - 1))   # -1: xdist's controller
    print(f"==> SUITE SIZE: {n} Python files, {lines} lines, {mb:.0f} MB: about {per / 1024:.1f} GB per pytest "
          f"process to collect it; {fit} xdist workers of {workers} in {'no cap' if mem is None else f'{mem:g} GB'}"
          + ("; it may not fit even serially" if mem is not None and per > mem * 1024 else ""),
          file=sys.stderr, flush=True)
    return fit


def venv_python(python) -> Path:
    """The venv's launcher with its directory resolved, its own name kept: resolve() would follow the launcher out
    of the venv, and an unresolved path through a symlinked clone (work/<m>/repo -> elsewhere)
    does not exist in the tests container, which mounts the resolved clone ('/usr/bin/env: .../.venv/bin/python:
    No such file')."""
    p = Path(python).absolute()
    return Path(os.path.realpath(p.parent)) / p.name


def agent_pytest_addopts(python: Path) -> str:
    """PYTEST_ADDOPTS for the agent's own pytest calls: PYTEST_OPTS plus xdist when the venv has it."""
    return " ".join([PYTEST_OPTS, *xdist_args(python)])


# A test could forge the coverage counters (data the program writes as the same
# user) or reach for the harness; such tests are scored but flagged.
# The harness: a build's developer-test line (Build.developer_dir) and the artifact tree's runs, final suites, work
# sets (but the clone itself), scripts and confs.
AUDIT_RE = re.compile(r"\.gcda|gcov|GCOV_|/work/[^/\s]+/developer/|(?:SWE-Fuzz|swefuzz)[^/\s]*/(?!work/[^/\s]+/repo/)"
                      r"(?:data|results|work|scripts|targets)/|ctypes|\bcffi\b|LD_PRELOAD")


class SuiteRun(NamedTuple):
    returncode: int
    failed: list | Unknown   # junit cases with a failure or an error (_junit_of: Unknown with outcomes)
    counts: dict | Unknown   # COUNTS
    raw: dict             # coverage.py-shaped per-file report ({} without coverage)
    cov_json: Path
    cases: tuple | Unknown = ()   # [nodeid, outcome] per junit case (passed / failed / error / skipped)
    cpus: int = 0         # the tests container's CPUs (0: no container, e.g. inside a session)
    workers: int = 0      # pytest-xdist workers (0/1: serial)
    wall_s: float = 0.0
    outcomes: Known | Unknown = Unknown("junit", "this run", "not read")   # _junit_of: drop-fail keeps the
    # tests that passed
    collected: Known | Unknown = Unknown("collected", "this run", "not an agent run")   # harness_entry's count
    isolated: dict = {}   # F-24: the test files that ran alone (fsize_files) and their merge (gcda.merge_into)


def c_cov_of(build_dir: Path | None, binary: Path | None, source: str, omit: str,
             plain: Path | None = None) -> dict | None:
    """plain: the plain build's binary (identity only: part of the incremental measurement's fingerprint)."""
    if build_dir is None:
        return None
    return {"build_dir": build_dir, "binary": binary, "source": source, "omit": parse_list(omit), "plain": plain}


# F-24: an agent test may run the program under RLIMIT_FSIZE. On the gcov build every process sums its counters into
# the build's shared .gcda at exit; a limited one cuts them, and libgcov then prints "Merge mismatch" on the stderr of
# every later process writing those objects (and drops their counters), so tests that assert an empty stderr fail and
# drop-fail would remove them. An instrumented run (c_cov) therefore runs each test file that sets the limit alone:
# its own pytest process, its counters under its own GCOV_PREFIX tree (a prefix per test: harness_entry), the build
# read-only; gcda.merge_into then sums them into the build's .gcda as libgcov would, refusing a cut or
# mismatched profile (named, left out), before the one collect. The other files run together. Read by pattern (a
# match in a string isolates a file for nothing; a limit set in a helper module or conftest.py counts for the files
# that import it / sit below it): RLIMIT_FSIZE, setrlimit/prlimit of resource 1 (Linux's RLIMIT_FSIZE), the shell's
# ulimit -f, prlimit(1)'s --fsize.
FSIZE_RES = (("RLIMIT_FSIZE", re.compile(r"\bRLIMIT_FSIZE\b")),
             ("setrlimit of resource 1 (RLIMIT_FSIZE)", re.compile(r"\bsetrlimit\s*\(\s*1\s*,")),
             ("prlimit of resource 1 (RLIMIT_FSIZE)", re.compile(r"\bprlimit\s*\(\s*[^,()]+,\s*1\s*,")),
             ("ulimit -f", re.compile(r"\bulimit\s+(?:-[A-Za-z]+\s+)*-[A-Za-z]*f")),
             ("prlimit --fsize", re.compile(r"--fsize\b")))
_FSIZE_HINT = re.compile(r"FSIZE|fsize|rlimit|ulimit")


def fsize_hits(text: str) -> list[str]:
    """'<line>: <what>' for each place text sets (or names) the file-size limit."""
    if not _FSIZE_HINT.search(text):
        return []
    return [f"{text.count(chr(10), 0, m.start()) + 1}: {what}" for what, rx in FSIZE_RES for m in rx.finditer(text)]


def fsize_files(repo: Path, paths: list[str], tests_dir: Path) -> dict[str, list[str]]:
    """The test files of the run (paths: repo-relative dirs, files or nodeids) that set RLIMIT_FSIZE, by repo-relative
    path: the hits ('<file>:<line>: <what>', the file relative to tests_dir) of the file, of the suite modules it
    imports (transitively; all of them when it imports dynamically: _local_imports) and of the conftest.py files above
    it in tests_dir. {} when none has a hit (no import is followed then)."""
    tests_dir = Path(tests_dir)
    root = tests_dir.resolve()
    pyfiles = {p.relative_to(tests_dir).as_posix(): p for p in sorted(tests_dir.rglob("*.py"))
               if p.is_file() and "__pycache__" not in p.parts} if tests_dir.is_dir() else {}
    files: dict[str, Path] = {}
    for given in paths:
        base = given.split("::", 1)[0]
        p = repo / base
        if p.is_dir():
            files.update({Path(base, rel).as_posix(): q for rel, q in _iter_test_files(p).items()
                          if _collected_by_pytest(p, Path(rel))})
        elif p.is_file():
            files[Path(base).as_posix()] = p
    hits: dict[str, list[str]] = {}
    for rel, p in pyfiles.items():
        if got := fsize_hits(p.read_text(encoding="utf-8", errors="replace")):
            hits[rel] = [f"{rel}:{h}" for h in got]
    out: dict[str, list[str]] = {}
    for f, p in files.items():                       # a test file outside tests_dir: itself only
        if p.resolve().is_relative_to(root):
            continue
        if got := fsize_hits(p.read_text(encoding="utf-8", errors="replace")):
            out[f] = [f"{f}:{h}" for h in got]
    if not hits:
        return out
    by_name: dict[str, set[str]] = defaultdict(set)
    for rel in pyfiles:
        parts = rel.split("/")
        by_name[parts[-1][:-3]].add(rel)
        for d in parts[:-1]:
            by_name[d].add(rel)
    deps: dict[str, set[str]] = {}
    for f, p in files.items():
        if not p.resolve().is_relative_to(root):
            continue
        rel = p.resolve().relative_to(root).as_posix()
        seen, todo = {rel}, [rel]
        while todo:
            x = todo.pop()
            if x not in deps:
                got = _local_imports(tests_dir / x, by_name) if x in pyfiles else set()
                deps[x] = set(pyfiles) if got is None else got
            for y in deps[x] - seen:
                seen.add(y)
                todo.append(y)
        for d in Path(rel).parents:
            if (c := (d / "conftest.py").as_posix().removeprefix("./")) in pyfiles:
                seen.add(c)
        if found := [h for x in sorted(seen, key=lambda x: (x != rel, x)) for h in hits.get(x, [])]:
            out[f] = found
    return out


def run_pytest(repo: Path, paths: list[str], python: Path, tmp: Path, *, source: str = "", omit: str = "",
               c_cov: dict | None = None, subprocess_coverage: bool = False, coverage: bool = True,
               entry_log: bool = False, agent: bool = True, extra_args: list[str] = (),
               mount_tests: Path | None = None) -> SuiteRun:
    """One pytest run of test files or directories (relative to repo).

    agent: the tests are agent-written, so the run happens in a container with
    the plugin and PYTEST_OPTS. coverage: pytest-cov for a Python target, the
    instrumented copy's .gcda for a C one (c_cov = {build_dir, binary, source,
    omit}). entry_log: record which tests started the program in tmp/entry.log.
    An instrumented agent run of test files that set RLIMIT_FSIZE runs each of them alone (F-24: _run_isolating).
    """
    t0 = time.time()
    kw = dict(source=source, omit=omit, c_cov=c_cov, subprocess_coverage=subprocess_coverage, coverage=coverage,
              entry_log=entry_log, agent=agent, extra_args=list(extra_args), mount_tests=mount_tests)
    iso = {}
    if agent and coverage and c_cov is not None:
        first = repo / paths[0]
        if (iso := fsize_files(repo, paths, mount_tests or (first if first.is_dir() else first.parent))) \
                and gcda is None:
            print(f"gcda-iso: {len(iso)} test file(s) set RLIMIT_FSIZE, but this container has no "
                  "swefuzz.coverage.gcda (F-24): they run with the others", file=sys.stderr, flush=True)
            iso = {}
    # a C target's .gcda: one measurement of the build at a time, from the reset to the collect (coverage-gaps and
    # input-coverage in a session, the host's measurement and drop-fail; gcov.measure_lock). Taken here once, so an
    # isolating run holds it from its reset through every part and the merge to its one collect (F-24); the
    # environment _pytest_once copies then carries HELD_ENV
    with (gcov.measure_lock(c_cov["build_dir"]) if coverage and c_cov is not None
          else contextlib.nullcontext()):
        if iso:
            rc, cpus, workers, rec = _run_isolating(repo, paths, python, tmp, iso, **kw)
        else:
            proc, cpus, workers = _pytest_once(repo, paths, python, tmp, **kw)
            rc, rec = proc.returncode, {}
            if coverage and c_cov is not None:
                _collect_c(c_cov, python, tmp / "coverage.json", rc)
    return _suite_run(rc, tmp, agent, cpus, workers, t0)._replace(isolated=rec)


def _pytest_once(repo: Path, paths: list[str], python: Path, tmp: Path, *, source: str, omit: str,
                 c_cov: dict | None, subprocess_coverage: bool, coverage: bool, entry_log: bool, agent: bool,
                 extra_args: list[str], mount_tests: Path | None, reset: bool = True,
                 gcov_tree: Path | None = None) -> tuple[subprocess.CompletedProcess, int, int]:
    """run_pytest's pytest process: (proc, cpus, workers). reset: the build's .gcda deleted first; gcov_tree: the
    counters go under that GCOV_PREFIX tree (harness_entry), the build mounted read-only (F-24)."""
    junit, cov_json, rcfile = tmp / "junit.xml", tmp / "coverage.json", tmp / ".coveragerc"
    cmd = [str(python), "-m", "pytest", *paths, f"--junitxml={junit}", *RUN_FLAGS, *extra_args]
    env = os.environ.copy()
    env["PATH"] = str(python.parent) + os.pathsep + env.get("PATH", "")
    cpus = workers = 0
    first = repo / paths[0]
    tests_dir = mount_tests or (first if first.is_dir() else first.parent)   # a file subset: the suite dir itself
    if agent:
        cmd.append("--continue-on-collection-errors")      # one broken file must not stop the rest (or the entry log)
        if os.environ.get("SWEFUZZ_IN_SANDBOX"):
            workers = pytest_workers()
        else:                                             # a tests container sized now
            cpus = containers.test_cpus()
            pinned = _env_count("SWEFUZZ_PYTEST_WORKERS")
            workers = cpus if pinned is None else pinned
        workers = fit_workers(repo, paths, tests_dir, workers, cpus) if workers > 1 else workers   # a pinned one too
        cmd += xdist_args(python, workers)
        env["PYTEST_ADDOPTS"] = PYTEST_OPTS
        env["PYTHONPATH"] = str(PLUGIN_DIR) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        env["SWEFUZZ_COLLECTED"] = str(tmp / "collected")   # harness_entry: the tests pytest collected
    if entry_log:
        env["SWEFUZZ_ENTRY_LOG"] = str(tmp / "entry.log")
    if coverage and c_cov is None:
        write_coveragerc(rcfile, source, parse_list(omit), parallel=subprocess_coverage)
        cmd += [f"--cov={s}" for s in parse_list(source) or [source]]
        cmd += [f"--cov-config={rcfile}", f"--cov-report=json:{cov_json}"]
        env["COVERAGE_FILE"] = str(tmp / ".coverage")
        if subprocess_coverage:                             # follow a spawned CLI (coverage.py's .pth hook)
            env["COVERAGE_PROCESS_START"] = str(rcfile)
    elif coverage:
        if reset:
            print(f"reset {gcov.reset(c_cov['build_dir'], c_cov['source'])} .gcda files", file=sys.stderr,
                  flush=True)
        env["SWEFUZZ_BINARY"] = str(c_cov["binary"])
        if gcov_tree is not None:
            env["SWEFUZZ_GCOV_TREE"] = str(gcov_tree)
    print("+", " ".join(cmd), file=sys.stderr, flush=True)
    if agent:
        proc = containers.run_tests(cmd, cwd=repo, env=env, repo=repo, tests_dir=tests_dir, rw_dirs=[tmp],
                                 build_dir=c_cov["build_dir"] if coverage and c_cov else None, stdout=sys.stderr,
                                 cpus=cpus or None, **({"build_ro": True} if gcov_tree is not None else {}))
    else:
        proc = subprocess.run(cmd, cwd=repo, env=env, stdout=sys.stderr)
    return proc, cpus, workers


def _collect_c(c_cov: dict, python: Path, cov_json: Path, returncode: int) -> None:
    try:
        gcov.collect(c_cov["build_dir"], python, c_cov["source"], c_cov["omit"], cov_json)
    except SystemExit as e:
        if returncode in (0, 1, 5):
            raise
        # pytest itself failed (never started, crashed): report that (run_problem), not the empty coverage
        print(f"coverage not collected after pytest exit {returncode}: {e}", file=sys.stderr, flush=True)


def _suite_run(returncode: int, tmp: Path, agent: bool, cpus: int, workers: int, t0: float) -> SuiteRun:
    junit, cov_json = tmp / "junit.xml", tmp / "coverage.json"
    outcomes, failed, counts = _junit_of(junit)
    # a coverage.json it cannot read stops the step (Held): no score of part of it
    raw = known.read("coverage", cov_json, lambda p: known.need(json.loads(p.read_text(encoding="utf-8")),
                                                                "files")["files"], cov_json, absent=(cov_json, {})).get()
    cases = outcomes if isinstance(outcomes, Unknown) else \
        tuple([_junit_nodeid(c["file"], c["classname"], c["name"]), k] for c, k in outcomes.get())
    collected = known.read("collected", tmp / "collected", lambda p: int(p.read_text(encoding="utf-8")),
                           tmp / "collected") if agent else SuiteRun._field_defaults["collected"]
    return SuiteRun(returncode, failed, counts, raw, cov_json, cases, cpus, workers, round(time.time() - t0, 1),
                    outcomes, collected)


def _pytest_rc(rcs: list[int]) -> int:
    """One exit status for the runs of a suite's parts: a run that stopped (not 0, 1 or 5) first, then failures (1),
    then 0 (5 when none collected a test)."""
    if bad := [rc for rc in rcs if rc not in (0, 1, 5)]:
        return bad[0]
    return 1 if 1 in rcs else 0 if 0 in rcs else 5


def _run_isolating(repo: Path, paths: list[str], python: Path, tmp: Path, iso: dict[str, list[str]],
                   **kw) -> tuple[int, int, int, dict]:
    """run_pytest with the files of iso (fsize_files) each run alone (F-24): the rest first, as one run (the build
    reset before it), then each file in its own pytest process, its counters under tmp/gcda-iso/<n>/tree and the build
    read-only; their profiles summed into the build (gcda.merge_into), then the one collect. The parts' junit,
    collected count and entry logs are joined into tmp's (_join_parts), so the run reads as one. (rc, cpus, workers,
    the gcda_iso record). The caller (run_pytest) holds the build's measure_lock across all of it."""
    c_cov = kw["c_cov"]
    print(f"gcda-iso: {len(iso)} test file(s) set RLIMIT_FSIZE; each runs alone, its counters under its own "
          "GCOV_PREFIX tree (a prefix per test), then summed into the build as libgcov would (F-24):",
          file=sys.stderr, flush=True)
    for f, hits in iso.items():
        print(f"gcda-iso:   {f}: {'; '.join(hits[:3])}{' ...' if len(hits) > 3 else ''}", file=sys.stderr, flush=True)
    rest, ignore, alone = [], [], {f: [] for f in iso}   # alone: what each isolated run is given (nodeids stay)
    for given in paths:
        base = given.split("::", 1)[0]
        if (f := Path(base).as_posix()) in iso:
            alone[f].append(given if "::" in given else f)
            continue
        rest.append(given)
        if (repo / base).is_dir():
            ignore += [f"--ignore={f}" for f in iso if Path(f).is_relative_to(base)]
            for f in iso:
                if Path(f).is_relative_to(base):
                    alone[f].append(f)
    first = repo / paths[0]
    kw["mount_tests"] = kw["mount_tests"] or (first if first.is_dir() else first.parent)
    rcs, cpus, workers, parts, trees = [], 0, 0, [], []
    if rest:
        proc, cpus, workers = _pytest_once(repo, rest, python, tmp,
                                           **dict(kw, extra_args=[*kw["extra_args"], *ignore]))
        rcs.append(proc.returncode)
        parts.append(tmp)
    else:
        print(f"reset {gcov.reset(c_cov['build_dir'], c_cov['source'])} .gcda files", file=sys.stderr, flush=True)
    for n, f in enumerate(iso):
        d = tmp / "gcda-iso" / str(n)
        (d / "tree").mkdir(parents=True)
        given = [f] if f in alone[f] else list(dict.fromkeys(alone[f]))
        proc, c, w = _pytest_once(repo, given, python, d, reset=False, gcov_tree=d / "tree", **kw)
        rcs.append(proc.returncode)
        cpus, workers = max(cpus, c), max(workers, w)
        parts.append(d)
        trees.append(d / "tree")
    rc = _pytest_rc(rcs)
    try:
        merged = gcda.merge_into(c_cov["build_dir"], trees, gcov.scored_sources(c_cov["source"]))
    except gcda.TreeProblem as e:
        raise SystemExit(f"gcda-iso: {e}: the measurement is broken, not the tests") from None
    print(f"gcda-iso: summed {merged['profiles'] - len(merged['refused'])} of {merged['profiles']} isolated profiles "
          f"into {merged['merged_into']} of the build's .gcda ({merged['outside']} more of objects collect does not "
          "read)", file=sys.stderr, flush=True)
    for r in merged["refused"]:
        print(f"gcda-iso: refused {r['gcda']} of {r['test']}: {r['why']}; its counters are not in the measurement",
              file=sys.stderr, flush=True)
    for t in trees:
        shutil.rmtree(t, ignore_errors=True)
    _join_parts(tmp, parts, kw["entry_log"])
    _collect_c(c_cov, python, tmp / "coverage.json", rc)
    rec = {"files": iso, "rest_paths": len(rest), **merged}
    (tmp / "gcda-iso.json").write_text(json.dumps(rec, indent=1), encoding="utf-8")
    return rc, cpus, workers, rec


def _join_parts(tmp: Path, parts: list[Path], entry_log: bool) -> None:
    """The parts' junit.xml and collected count as tmp's (every testsuite kept: _read_junit sums them), their entry
    logs beside tmp's (entry.log.iso<n>...: _entry_lines reads entry.log*). A part's junit or count missing or
    unreadable leaves tmp's missing (run_problem: no measurement), the part named."""
    suites, total, problems = [], 0, []
    for d in parts:
        try:
            root = ET.parse(d / "junit.xml").getroot()
            suites += [root] if root.tag == "testsuite" else list(root.findall("testsuite"))
        except (OSError, ET.ParseError) as e:
            problems.append(f"{d / 'junit.xml'}: {e}")
        try:
            total += int((d / "collected").read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            problems.append(f"{d / 'collected'}: {e}")
    for name in ("junit.xml", "collected"):
        if (tmp / name).exists():
            (tmp / name).rename(tmp / f"{name}.rest")
    if problems:
        print(f"gcda-iso: a part of the run left no result ({'; '.join(problems)[:500]}): the run's junit and count "
              "are not written", file=sys.stderr, flush=True)
    else:
        root = ET.Element("testsuites")
        root.extend(suites)
        ET.ElementTree(root).write(tmp / "junit.xml", encoding="utf-8", xml_declaration=True)
        (tmp / "collected").write_text(f"{total}\n", encoding="utf-8")
    if entry_log:
        for n, d in enumerate(p for p in parts if p != tmp):
            for f in sorted(d.glob("entry.log*")):
                shutil.copyfile(f, tmp / f"entry.log.iso{n}{f.name[len('entry.log'):]}")


def audit_tests(tests_dir: Path, names: list[str] | None = None) -> list[str]:
    """Lines of the suite's Python files (or just `names`) that AUDIT_RE matches."""
    hits = []
    for f in sorted(tests_dir.rglob("*.py")):
        if names is not None and f.name not in names:
            continue
        for n, line in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if AUDIT_RE.search(line):
                hits.append(f"{f.relative_to(tests_dir)}:{n}: {line.strip()[:160]}")
    return hits


COUNTS = ("tests", "passed", "failed", "errors", "skipped")   # a run's pytest counts (metrics.json "pytest")


def _read_junit(path: Path) -> tuple[list[tuple[dict[str, str], str]], dict[str, int]]:
    """([(case, outcome), ...], counts): outcome passed / failed / error / skipped; counts of COUNTS from the
    testsuite attributes (a teardown error adds a second case to a test: the cases do not count tests)."""
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as e:                   # a SyntaxError: a cut-off file is a read that failed
        raise ValueError(f"partial XML: {e}") from None
    out, counts = [], dict.fromkeys(COUNTS, 0)
    for suite in ([root] if root.tag == "testsuite" else list(root.findall("testsuite"))):
        for k, attr in (("tests", "tests"), ("failed", "failures"), ("errors", "errors"), ("skipped", "skipped")):
            counts[k] += int(suite.attrib.get(attr) or 0)
        for case in suite.findall("testcase"):
            rec = {"file": (case.attrib.get("file") or "").replace("\\", "/"),   # pytest writes classname and
                   "classname": case.attrib["classname"], "name": case.attrib["name"]}   # name always: a must
            kind = ("failed" if case.find("failure") is not None else "error" if case.find("error") is not None
                    else "skipped" if case.find("skipped") is not None else "passed")
            out.append((rec, kind))
    counts["passed"] = max(counts["tests"] - counts["failed"] - counts["errors"] - counts["skipped"], 0)
    return out, counts


def _junit_of(path: Path) -> tuple[Known | Unknown, list | Unknown, dict | Unknown]:
    """(outcomes, failed cases, counts) of a run's junit, each the one Unknown when it is not read: pytest that wrote
    none ran nothing it can say. The one junit reader (a second one could read a cut junit as zero counts)."""
    got = known.read("junit", path, _read_junit, path)
    if isinstance(got, Unknown):
        return got, got, got
    cases, counts = got.get()
    return Known(cases), [c for c, k in cases if k in ("failed", "error")], counts


def _junit_nodeid(file_attr: str, classname: str, name: str) -> str:
    rel = file_attr.replace("\\", "/")
    if rel:
        return f"{rel}::{name}"
    return f"{classname}::{name}" if classname else name


def suite_fingerprint(tests_dir: Path, c_cov: dict | None) -> str:
    """Identity of a measurement: every .py of the suite plus the measured binary's size and mtime."""
    h = hashlib.sha256()
    for f in sorted(p for p in tests_dir.rglob("*.py") if "__pycache__" not in p.parts):
        h.update(str(f.relative_to(tests_dir)).encode()); h.update(b"\0"); h.update(f.read_bytes()); h.update(b"\0")
    if c_cov and c_cov.get("binary"):
        st = Path(c_cov["binary"]).stat()
        h.update(f"{st.st_size}:{st.st_mtime_ns}".encode())
    return h.hexdigest()


def save_prepass(prepass: Path, tmp: Path, tests_dir: Path, c_cov: dict | None, ok: bool) -> None:
    """Keep drop-fail's run (junit + coverage) for the round's measurement to reuse when nothing was dropped: finding
    failures and measuring are the same run when there was nothing to drop; the fingerprint says so."""
    shutil.rmtree(prepass, ignore_errors=True)
    if not ok:
        return
    prepass.mkdir(parents=True)
    for name in ("junit.xml", "coverage.json"):
        if (tmp / name).is_file():
            shutil.copyfile(tmp / name, prepass / name)
    (prepass / "fingerprint").write_text(suite_fingerprint(tests_dir, c_cov), encoding="utf-8")
    print(f"drop-fail: kept this run for the measurement in {prepass}", flush=True)


def load_prepass(prepass: Path, tests_dir: Path, c_cov: dict | None) -> Path | None:
    """The drop-fail run's results if the suite on disk is still what it measured, else None."""
    fp = prepass / "fingerprint"
    if not (fp.is_file() and (prepass / "junit.xml").is_file() and (prepass / "coverage.json").is_file()):
        return None
    return prepass if fp.read_text(encoding="utf-8").strip() == suite_fingerprint(tests_dir, c_cov) else None


BROKEN_RUN = 3     # drop-fail's exit code when pytest could not measure the suite (the round stops)
HELD = 2           # drop-fail's, keep-prior's and drop-unit's when they could not read what to drop or keep (known.py: a
#                   guard that could not read; the same stop)


def run_problem(run: SuiteRun, tests_dir: Path, files: list[str]) -> str:
    """Why this run is no measurement of `files`, or "". A pytest that never started in the container ("/usr/bin/env:
    .../.venv/bin/python: No such file", a docker error), stopped (interrupted, internal or usage error, killed),
    or ran no test from files that define tests is no measurement (it would read as "nothing to drop (passed=0 ...)"
    and give the round a zero measurement). A junit not read is no measurement either, nor a run of no test when a
    test file cannot be read (it may define some), nor one that ran fewer tests than it collected: xdist stops
    scheduling once its workers crashed past --max-worker-restart, and the queued tests leave no junit case."""
    rc = run.returncode
    if rc not in (0, 1, 5):
        n = run.counts if isinstance(run.counts, Unknown) else run.counts["tests"]
        return f"pytest exited {rc} after {known.show(n)} tests (it did not start, was interrupted or crashed)"
    for got in (run.outcomes, run.collected):
        if isinstance(got, Unknown):
            return got.line()
    # the tests with a case (a collection error's has no classname: no test; a teardown error may add a second case)
    ran = len({(c["file"], c["classname"], c["name"]) for c, _ in run.outcomes.get() if c["classname"]})
    if ran < run.collected.get():
        return f"pytest ran {ran} of {run.collected.get()} collected tests (xdist stopped scheduling the others)"
    if run.counts["tests"] == 0:
        defined = 0
        for f in files:
            m = known.read("test file", tests_dir / f, Path.read_text, tests_dir / f, "utf-8", "replace")
            if isinstance(m, Unknown):
                return m.line()
            m = _test_map(m.get())
            defined += 1 if m is None else len(m)     # unparsable: pytest reports a collection error, a test
        if defined:
            return f"pytest ran no test from {len(files)} test files that define {defined}"
    return ""


def _entry_lines(tmp: Path) -> list[str]:
    """The nodeids harness_entry saw starting the program: entry.log, or entry.log.gw<N> per xdist worker."""
    return [l for f in sorted(tmp.glob("entry.log*")) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
