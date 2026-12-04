"""Capture (Algorithm FindBugs): every test suite run once through a recording wrapper with the CLI's name, so each call
of the target binary becomes a record (argv, input files, stdin) under a corpus dir.

The wrapper (written by make_wrapper()) records each call under $SWEFUZZ_CORPUS/<uuid>/ and then runs the real binary with
the same arguments, passing stdout/stderr/exit status through unchanged. Input files are copied sparse-safe and capped
(F-67). In-suite mode (the conf's bugs_in_suite=1, F-71): the real binary is the checking build (with its env and extra args, as
Replay gives them) or the release twin, and the record also keeps what the call did: <rec>/err (the last 1 MiB of its
stderr, passed through too), <rec>/san/ (the sanitizer logs), <rec>/rc, <rec>/sent (the signals the wrapper passed on)
and <rec>/call.json (PYTEST_CURRENT_TEST and the call's index among that test's calls), because a server CLI's call
cannot be replayed without the test's server.

Capture runs pytest in a target container per suite dir (no network, own loopback and /tmp; F-65), writable only the
corpus dir and the suite dir.
"""
from __future__ import annotations

import os
import stat
import subprocess
import time
from pathlib import Path
from typing import TYPE_CHECKING, Sequence

from swefuzz.bugs.replay import PACKAGE_ROOT, sanitizer_env

if TYPE_CHECKING:
    from swefuzz.bugs.oracle import CheckingBuild
    from swefuzz.sandbox import Sandbox
    from swefuzz.target import Build, Target

RECORD = r'''#!/usr/bin/python3
import os, sys, json, shutil, signal, subprocess, uuid
REAL = os.environ.get("SWEFUZZ_REAL", %(real)r)
CORPUS = os.environ.get("SWEFUZZ_CORPUS", "/tmp/swefuzz-corpus")
args = sys.argv[1:]
rec = os.path.join(CORPUS, uuid.uuid4().hex)
want_stdin = False
MAX = int(os.environ.get("SWEFUZZ_CAPTURE_MAX_MB") or 1024) << 20
MIN_FREE = int(os.environ.get("SWEFUZZ_CAPTURE_MIN_FREE_GB") or 100) << 30
def keep(src, dst):
    """Copy src's data only: holes and all-zero blocks stay holes, and past MAX bytes of data it stops (a suite's
    sparse disk images would otherwise be copied densely and fill the disk)."""
    st = os.statvfs(os.path.dirname(dst))      # many calls of a few MB each can fill the corpus disk quickly
    if st.f_bavail * st.f_frsize < MIN_FREE:
        raise OSError(f"under {MIN_FREE >> 30} GB free on the corpus disk: not recorded (SWEFUZZ_CAPTURE_MIN_FREE_GB)")
    with open(src, "rb") as i, open(dst, "wb") as o:
        fd, end, pos, kept = i.fileno(), os.fstat(i.fileno()).st_size, 0, 0
        while pos < end:
            try:
                pos = os.lseek(fd, pos, os.SEEK_DATA)
            except OSError:                      # only a hole is left
                break
            stop = os.lseek(fd, pos, os.SEEK_HOLE)
            i.seek(pos)
            while pos < stop:
                b = i.read(min(1 << 20, stop - pos))
                if not b:
                    break
                if b.count(0) != len(b):
                    kept += len(b)
                    if kept > MAX:
                        raise OSError(f"{src}: over {MAX >> 20} MB of data, not recorded (SWEFUZZ_CAPTURE_MAX_MB)")
                    o.seek(pos); o.write(b)
                pos += len(b)
        o.truncate(end)
try:
    os.makedirs(rec)
    inputs, skip, positional = [], False, []
    for i, a in enumerate(args):
        if skip: skip = False; continue
        if a == "-o": skip = True; continue
        if a == "-" or not a.startswith("-"): positional.append(a)
        if not a.startswith("-") and os.path.isfile(a):
            dst = f"in{len(inputs)}_" + os.path.basename(a)
            keep(a, os.path.join(rec, dst)); inputs.append((i, dst))
    want_stdin = (not inputs or "-" in positional) and not sys.stdin.isatty()
    json.dump({"argv": args, "inputs": inputs, "cwd": os.getcwd(),
               "test": os.environ.get("PYTEST_CURRENT_TEST", "")}, open(os.path.join(rec, "argv.json"), "w"))
except Exception as e:  # recording must never change the test's outcome
    try:
        for f in os.listdir(rec):            # a partial copy (an input over MAX) holds no disk; replay skips on ERR
            if f.startswith("in"): os.unlink(os.path.join(rec, f))
        open(os.path.join(rec, "ERR"), "w").write(repr(e))
    except Exception: pass
'''
TEMPLATE = RECORD + r'''if not want_stdin:
    os.execv(REAL, [REAL] + args)
def _die_with_parent():   # run_cli's timeout kills this wrapper; the real binary must not live on
    try:
        import ctypes; ctypes.CDLL("libc.so.6").prctl(1, signal.SIGKILL)   # PR_SET_PDEATHSIG
    except Exception:
        pass
# stdin is streamed, not read to EOF first: a client that talks over stdio (nvim --embed) never closes it
p = subprocess.Popen([REAL] + args, stdin=subprocess.PIPE, preexec_fn=_die_with_parent)
def _pump():
    try: f = open(os.path.join(rec, "stdin"), "wb")
    except Exception: f = None
    try:
        while True:
            b = os.read(0, 65536)
            if not b: break
            if f: f.write(b); f.flush()
            p.stdin.write(b); p.stdin.flush()
    except Exception: pass
    finally:
        for c in (f, p.stdin):
            try: c and c.close()
            except Exception: pass
import threading; threading.Thread(target=_pump, daemon=True).start()
p.wait()
if p.returncode < 0:
    try:
        signal.signal(-p.returncode, signal.SIG_DFL)    # SIGKILL/SIGSTOP cannot be set; they need no reset
    except (OSError, ValueError):
        pass
    os.kill(os.getpid(), -p.returncode)
sys.exit(p.returncode)
'''
IN_SUITE = RECORD + r'''ENV, EXTRA, AT, SAN = %(env)r, %(extra)r, %(at)r, %(san)r
import fcntl, hashlib, re, select, time
KEEP = 1 << 20
def _put(name, text):
    try:
        with open(os.path.join(rec, name), "w") as f: f.write(text)
    except Exception: pass
def _call_index(t):
    """This call's index (from 0) among its test's calls in one phase (PYTEST_CURRENT_TEST): one byte per call in a
    counter file of the corpus dir (a plain file: no record), under a lock, as pytest-xdist's workers share the dir."""
    with open(os.path.join(CORPUS, ".call-" + hashlib.sha1(t.encode()).hexdigest()), "ab") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        n = os.fstat(f.fileno()).st_size
        f.write(b"."); f.flush()
        return n
try:
    t = os.environ.get("PYTEST_CURRENT_TEST", "")
    _put("call.json", json.dumps({"test": t, "node": re.sub(r" \((setup|call|teardown)\)$", "", t),
                                  "call": _call_index(t)}))
except Exception: pass
cenv = dict(os.environ, **{k: v.replace(SAN, os.path.join(rec, "san")) for k, v in ENV.items()})
if any(SAN in v for v in ENV.values()):
    try: os.makedirs(os.path.join(rec, "san"))
    except Exception: pass
# the oracle's extra args as replay.with_extra puts them: in front, before a "--" that ends the options, or last
argv = (list(EXTRA) + args if AT == "front" else args + list(EXTRA) if "--" not in args
        else args[:args.index("--")] + list(EXTRA) + args[args.index("--"):])
def _die_with_parent():   # run_cli's timeout kills this wrapper; the real binary must not live on
    try:
        import ctypes; ctypes.CDLL("libc.so.6").prctl(1, signal.SIGKILL)   # PR_SET_PDEATHSIG
    except Exception:
        pass
p = subprocess.Popen([REAL] + argv, stdin=subprocess.PIPE if want_stdin else None, stderr=subprocess.PIPE,
                     preexec_fn=_die_with_parent, env=cenv)
# a test stops the server it started (terminate()): the signal goes on to the call, which ends as it would unwrapped
sent = []
def _pass_on(s, _):
    sent.append(s); _put("sent", " ".join(map(str, sent)))
    try: os.kill(p.pid, s)
    except OSError: pass
FWD = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGQUIT, signal.SIGUSR1, signal.SIGUSR2, signal.SIGWINCH)
for s in FWD: signal.signal(s, _pass_on)
def _pump():
    try: f = open(os.path.join(rec, "stdin"), "wb")
    except Exception: f = None
    try:
        while True:
            b = os.read(0, 65536)
            if not b: break
            if f: f.write(b); f.flush()
            p.stdin.write(b); p.stdin.flush()
    except Exception: pass
    finally:
        for c in (f, p.stdin):
            try: c and c.close()
            except Exception: pass
if want_stdin:
    import threading; threading.Thread(target=_pump, daemon=True).start()
ERR = os.path.join(rec, "err")
try: errf = open(ERR, "ab")
except Exception: errf = None
def _trim():
    """ERR down to its last KEEP bytes, through a rename: a wrapper killed meanwhile leaves the old file whole."""
    global errf
    try:
        with open(ERR, "rb") as f:
            f.seek(-KEEP, 2); tail = f.read()
        with open(ERR + ".tmp", "wb") as f: f.write(tail)
        os.replace(ERR + ".tmp", ERR); errf.close(); errf = open(ERR, "ab")
    except Exception: pass
def _tee(b):
    """stderr to ours and to ERR as it comes (flushed: a killed wrapper keeps what came), cut at 2 * KEEP."""
    try:
        v = memoryview(b)
        while v: v = v[os.write(2, v):]
    except OSError: pass
    if errf:
        try:
            errf.write(b); errf.flush()
            if errf.tell() > 2 * KEEP: _trim()
        except Exception: pass
fd = p.stderr.fileno()
def _drain(grace):
    """Tee stderr until EOF, or until `grace` s after the call ended (None: no limit); whether EOF came."""
    end = None
    while True:
        if select.select([fd], [], [], 0.1)[0]:
            b = os.read(fd, 65536)
            if not b: return True
            _tee(b); continue
        if grace is not None and p.poll() is not None:
            end = end or time.monotonic() + grace
            if time.monotonic() > end: return False
eof = _drain(0.5)
rc = p.wait()
_put("rc", str(rc))
# a daemon the call started holds the pipe: a child of ours tees on until EOF (as the daemon held our stderr
# unwrapped), and the wrapper exits with the call's status now
if not eof and os.fork() == 0:
    for s in FWD: signal.signal(s, signal.SIG_DFL)
    try:
        _drain(None)
        if errf and errf.tell() > KEEP: _trim()
    except Exception: pass
    os._exit(0)
if errf and eof and errf.tell() > KEEP: _trim()
if rc < 0:
    try:
        signal.signal(-rc, signal.SIG_DFL)    # SIGKILL/SIGSTOP cannot be set; they need no reset
    except (OSError, ValueError):
        pass
    os.kill(os.getpid(), -rc)
sys.exit(rc)
'''
SAN = "@SWEFUZZ_SAN@"                     # replaced by <rec>/san at each call


def make_wrapper(cli: str, real: str | Path, out: str | Path, *, in_suite: bool = False, env: Sequence[str] = (),
                 extra: Sequence[str] = (), extra_at: str = "end", links: Sequence[str] = ()) -> Path:
    """Write the recording wrapper out/<cli> for the binary `real`. in_suite: run `real` in
    the suite and keep its err, rc and call index; env (K=V), extra and extra_at: the checking build's, as Replay
    gives them. The binary's siblings and `links` (NAME=PATH) are linked next to it: the harness puts the binary's
    directory first on PATH, so tests call sibling tools by name."""
    os.makedirs(out, exist_ok=True)
    w = os.path.join(out, cli)
    if in_suite:
        senv = sanitizer_env(dict(e.split("=", 1) for e in env), SAN)      # the replay's one rule for log_path
        Path(w).write_text(IN_SUITE % {"real": os.path.abspath(real), "env": senv, "extra": list(extra),
                                       "at": extra_at, "san": SAN})
    else:
        Path(w).write_text(TEMPLATE % {"real": os.path.abspath(real)})
    os.chmod(w, os.stat(w).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    bindir = os.path.dirname(os.path.abspath(real))
    sibs = [f"{n}={os.path.join(bindir, n)}" for n in sorted(os.listdir(bindir))
            if n != cli and os.path.isfile(os.path.join(bindir, n)) and os.access(os.path.join(bindir, n), os.X_OK)]
    for link in sibs + list(links):
        n, p = link.split("=", 1)
        t = os.path.join(out, n)
        if os.path.lexists(t):
            os.remove(t)
        os.symlink(os.path.abspath(p), t)
    return Path(w)


DONE = "DONE v2"            # the status line of a complete pass (every pytest at rc 0 or 1)
PYTEST_TIMEOUT = 3600       # seconds per suite dir, inside the container


def suite_dirs(suite: Path) -> list[Path]:
    """The dirs under suite that hold test_*.py files, sorted."""
    return sorted({p.parent for p in suite.rglob("test_*.py") if p.is_file()})


def corpus_key(suite: Path, d: Path) -> str:
    """A suite dir's corpus dir name: the suite's name, then its path inside the suite, joined by "__"; pretriage's
    origin and suite counts read the first part."""
    return "__".join([suite.name, *d.relative_to(suite).parts])


def cli_env(target: Target, real: str | Path) -> str:
    """The conf's cli_env as the rounds pass it, {bindir} the real binary's directory, not the wrapper's."""
    return (target.cli_env or "").replace("{bindir}", os.path.dirname(os.path.abspath(real)))


class Capture:
    """Record every call of the target binary that the given suites make. out: the capture dir (wrapper*/, corpus/,
    corpus-release/). jobs: pytest workers per suite dir (worksteal; every test still runs once)."""

    def __init__(self, target: Target, build: Build, sandbox: Sandbox, out: Path, jobs: int = 16):
        self.target, self.build, self.sandbox, self.out, self.jobs = target, build, sandbox, Path(out), jobs

    def run(self, suites: Sequence[Path], checking: CheckingBuild | None = None) -> Path:
        """Capture `suites` into out/corpus. With the target's bugs_in_suite (F-71) the checking build runs in the
        suite (its tree mounted read-only) and a second pass with the release binary fills out/corpus-release; the
        checking build's id goes to corpus/oracle.build (Replay refuses records made on another build).
        Returns the corpus root; raises RuntimeError when a pass is not complete."""
        release = self.build.plain_binary
        corpus = self.out / "corpus"
        if not self.target.bugs_in_suite:
            w = make_wrapper(self.target.cli, release, self.out / "wrapper")
            self.capture(suites, w, corpus, real=release)
            return corpus
        if checking is None:
            raise RuntimeError(f"{self.target.name}: bugs_in_suite needs the checking build")
        spec = checking.spec()
        w = make_wrapper(self.target.cli, spec["bin"], self.out / "wrapper-oracle", in_suite=True,
                         env=spec["env"].split(), extra=spec["args"].split(), extra_at=spec["args_at"])
        self.capture(suites, w, corpus, real=spec["bin"], ro=[Path(spec["tree"])])
        w = make_wrapper(self.target.cli, release, self.out / "wrapper-release", in_suite=True)
        self.capture(suites, w, self.out / "corpus-release", real=release)
        (corpus / "oracle.build").write_text(spec["build"] + "\n")
        return corpus

    def capture(self, suites: Sequence[Path], wrapper: Path, corpus: Path, *, real: str | Path,
                ro: Sequence[Path] = ()) -> None:
        """One recorded pass: each suite dir's pytest in a target container with the wrapper as the
        binary, its records in corpus/<key>/; progress and the DONE line in corpus/capture.status."""
        corpus.mkdir(parents=True, exist_ok=True)
        status = corpus / "capture.status"
        status.write_text("")
        venv_python = Path(self.build.venv_python)
        if not venv_python.exists():
            self._status(status, f"FAIL no {venv_python} (the target's venv)")
            raise RuntimeError(f"capture: no {venv_python} (the target's venv)")
        wbin = os.path.realpath(wrapper)
        env = {"PYTHONPATH": os.path.join(PACKAGE_ROOT, "swefuzz", "suite", "plugin"),
               "PYTEST_ADDOPTS": "-p harness_entry", "SWEFUZZ_LANG": "c", "SWEFUZZ_BINARY": wbin,
               "SWEFUZZ_CLI_ENV": cli_env(self.target, real)}
        dirs = [(s, d) for s in map(Path, suites) for d in suite_dirs(s)]
        bad = []
        for n, (suite, d) in enumerate(dirs, 1):
            rec = corpus / corpus_key(suite, d)
            if rec.exists():
                subprocess.run(["rm", "-rf", str(rec)], check=True)
            rec.mkdir(parents=True)
            t0 = time.time()
            # the output to a plain file of the corpus dir (no record: Replay reads only dirs)
            cmd = ["bash", "-c", f'timeout {PYTEST_TIMEOUT} "$@" > "$SWEFUZZ_CORPUS/pytest.log" 2>&1', "_",
                   str(venv_python), "-m", "pytest", "-q", "-n", str(self.jobs), "--dist", "worksteal",
                   "-p", "no:cacheprovider", str(d.relative_to(suite.parent))]
            # cwd: the suite's parent (read-only), so the node ids are <suite>/<dir>/test_x.py::...
            r = self.sandbox.target(cmd, cwd=suite.parent, rw=[rec, d],
                                    ro=[Path(wbin).parent, Path(real).parent, self.build.repo, Path(PACKAGE_ROOT),
                                        suite.parent, *ro],
                                    venv=venv_python.parent.parent, env={**env, "SWEFUZZ_CORPUS": str(rec)},
                                    cpus=self.jobs)
            log = rec / "pytest.log"
            last = (log.read_text(errors="replace").strip().splitlines() or [""])[-1] if log.exists() else ""
            recs = sum(1 for e in rec.iterdir() if e.is_dir())
            self._status(status, f"{time.strftime('%H:%M:%S')} [{n}/{len(dirs)}] {d}  {int(time.time() - t0)}s  "
                                 f"recs={recs}  | {last}")
            if r.returncode > 1:
                self._status(status, f"FAIL {d} rc={r.returncode}")
                bad.append(f"{d} rc={r.returncode}")
        if bad:
            raise RuntimeError(f"capture: {len(bad)} suite dirs did not pass (pytest rc > 1): {bad[:3]} ({status})")
        self._status(status, f"{DONE} {time.strftime('%H:%M:%S')} (pytest -n {self.jobs} --dist worksteal)")

    @staticmethod
    def _status(status: Path, line: str) -> None:
        with open(status, "a") as f:
            f.write(line + "\n")


def captured(corpus: Path) -> bool:
    """Whether corpus/capture.status ends a complete pass (its DONE v2 line)."""
    st = corpus / "capture.status"
    return st.exists() and any(x.startswith(DONE + " ") for x in st.read_text().splitlines())
