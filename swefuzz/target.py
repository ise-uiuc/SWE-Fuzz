"""Targets (one `.conf` per module, read through bash) and their builds (a plain clone and an instrumented copy).

A conf's values are shell text (build lines, the developer-test command): `Target.load` sources the file with bash and
reads the values back NUL-separated, so `\\$` escapes and quotes reach the build exactly as bash reads them. Conf
lines may use two variables the harness sets when it runs them:
`$SWEFUZZ_REPO` (the module's clone) and `$SWEFUZZ_INCLUDE` (targets/include).

`Build` sets up and copies a module's work set: work/<module>/repo (the clone with the plain build the agent runs),
work/<module>/build (a second tree of the same commit built with --coverage: what is measured), work/<module>/env.stamp
and baseline.lst.
"""

from __future__ import annotations

import dataclasses
import fcntl
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from . import env, workspace
from .coverage import gcov
from .executor import Executor

ROOT = Path(__file__).resolve().parent.parent
TARGETS_DIR = ROOT / "targets"
INCLUDE_DIR = TARGETS_DIR / "include"
REQUIREMENTS = ROOT / "docker" / "requirements.lock"
COV_FILTER_SH = Path(__file__).resolve().parent / "cov_filter.sh"

# Every key a module conf may set (the module's clone, build and developer suite, cli_bins' CLI split, the checking
# build's keys, the capture mode and the CPython atomic-counter option of F-16).
KEYS = ("url", "commit", "cli", "entry", "extras", "cov_source", "cov_omit", "upstream_tests", "upstream_pytest_args",
        "upstream_cmd", "cli_bins", "lang", "build", "binary", "submodules", "cli_env", "slice", "shallow",
        "session_memory", "test_memory", "oracle_build", "oracle_bin", "oracle_env", "oracle_args", "oracle_args_at",
        "oracle_desc", "oracle_checks", "oracle_version_args", "bugs_in_suite", "developer_profile_update")
_ASSIGN = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=")
# F-14: no file lists through argv globs, no unchecked xargs in a measurement command
_XARGS = re.compile(r"\bxargs\b")


class ConfError(ValueError):
    pass


@dataclass(frozen=True)
class OracleSpec:
    """The checking build of the bug stage (the replay reads it): build line, binary, env, args and where they go."""
    build: str
    bin: str
    env: str
    args: str
    args_at: str
    desc: str
    checks: str = ""
    version_args: str = ""


@dataclass(frozen=True)
class Target:
    name: str
    conf: Path
    url: str
    commit: str
    cli: str
    binary: str
    build: str
    cov_source: str
    cov_omit: str
    upstream_tests: str
    upstream_cmd: str
    cli_bins: str
    cli_env: str
    slice: str
    oracle: OracleSpec | None
    session_memory: str
    test_memory: str
    submodules: str
    shallow: str
    bugs_in_suite: bool                  # conf "1": the bug stage runs the checking build inside the suite, for a tool
                                         # whose calls need the test's server (F-71)
    lang: str = "c"
    extras: str = ""
    developer_profile_update: str = ""   # F-16: "atomic" = the developer-test line is measured on an atomic-counter copy

    @classmethod
    def load(cls, conf: Path) -> Target:
        """Source the conf with bash (its values exactly as bash reads them) and check what a run needs."""
        conf = Path(conf)
        if not conf.is_file():
            raise ConfError(f"no conf {conf}")
        script = " ".join(f"{k}=" for k in KEYS) + ' && source "$1" >/dev/null && printf \'%s\\0\' ' + \
            " ".join(f'"${{{k}}}"' for k in KEYS)
        r = subprocess.run(["bash", "-c", script, "load", str(conf)], capture_output=True,
                           env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8"})
        if r.returncode != 0:
            raise ConfError(f"{conf}: bash could not source it: {r.stderr.decode(errors='replace').strip()[-300:]}")
        vals = r.stdout.decode().split("\0")[:len(KEYS)]
        v = dict(zip(KEYS, vals))
        missing = [k for k in ("url", "commit", "cli", "cov_source") if not v[k]]
        if missing:
            raise ConfError(f"incomplete {conf} (need url, commit, cli, cov_source; missing {', '.join(missing)})")
        lang = v["lang"] or "python"
        if lang != "c":
            raise ConfError(f"{conf}: lang={lang}: the artifact measures compiled targets only (lang=c)")
        if not (v["build"] and v["binary"]):
            raise ConfError(f"{conf}: lang=c needs build='...' and binary=path")
        oracle = OracleSpec(v["oracle_build"], v["oracle_bin"], v["oracle_env"], v["oracle_args"],
                            v["oracle_args_at"] or "end", v["oracle_desc"], v["oracle_checks"],
                            v["oracle_version_args"]) if v["oracle_build"] or v["oracle_bin"] else None
        return cls(name=conf.stem, conf=conf, url=v["url"], commit=v["commit"], cli=v["cli"], binary=v["binary"],
                   build=v["build"], cov_source=v["cov_source"], cov_omit=v["cov_omit"],
                   upstream_tests=v["upstream_tests"], upstream_cmd=v["upstream_cmd"], cli_bins=v["cli_bins"],
                   cli_env=v["cli_env"], slice=v["slice"], oracle=oracle, session_memory=v["session_memory"],
                   test_memory=v["test_memory"], submodules=v["submodules"], shallow=v["shallow"],
                   bugs_in_suite=v["bugs_in_suite"] == "1", lang=lang, extras=v["extras"],
                   developer_profile_update=v["developer_profile_update"])

    def lint(self) -> list[str]:
        """Problems of the conf as text: unknown keys, an unchecked xargs in the developer-test command (F-14), bad values."""
        bad = []
        for n, line in enumerate(self.conf.read_text().splitlines(), 1):
            m = _ASSIGN.match(line)
            if m and m.group(1) not in KEYS:
                bad.append(f"{self.conf.name}:{n}: unknown key {m.group(1)}")
        if _XARGS.search(self.upstream_cmd) and "exit 0" not in self.upstream_cmd:
            bad.append(f"{self.conf.name}: upstream_cmd runs xargs without a per-child `exit 0` (F-14: xargs stops "
                       "after a signal-killed child and the inputs after it are silently not run)")
        for k in ("session_memory", "test_memory"):
            val = getattr(self, k)
            if val and not re.fullmatch(r"[1-9][0-9]*[bkmgBKMG]", val):
                bad.append(f"{self.conf.name}: {k}={val!r} is not a docker memory value (e.g. 24g)")
        if self.oracle and self.oracle.args_at not in ("end", "front"):
            bad.append(f"{self.conf.name}: oracle_args_at={self.oracle.args_at!r} (end or front)")
        if self.developer_profile_update not in ("", "atomic"):
            bad.append(f"{self.conf.name}: developer_profile_update={self.developer_profile_update!r} (atomic or unset)")
        if self.cli_bins and any(":" in b for b in self.cli_bins.split()):
            bad.append(f"{self.conf.name}: cli_bins may not hold ':'")
        return bad

    def module(self, mod_id: str, files: list[str], slice: str) -> Target:
        """A whole program's module (RQ4, Section 5.4): the same build, its own scored files and slice sentence."""
        return dataclasses.replace(self, name=f"{self.name}-{mod_id}", cov_source=" ".join(files), slice=slice)

    def build_env(self, repo: Path) -> dict[str, str]:
        """The variables a conf line may use when it runs (the bug stage's checking build runs its lines with them
        too)."""
        return {"SWEFUZZ_REPO": str(Path(repo).resolve()), "SWEFUZZ_INCLUDE": str(INCLUDE_DIR)}


class BuildError(RuntimeError):
    pass


class StampMismatch(RuntimeError):
    pass


class CeilingMissing(RuntimeError):
    pass


# Files a run writes beside the sources and nothing reads back (Julia's coverage outputs), and the measurement lock:
# no change to the build (build_snapshot, F-12).
RUN_OUTPUTS = re.compile(r"\.jl\.\d+\.(?:cov|mem)$")
MEASURE_LOCK = ".measure.lock"


def build_snapshot(build_dir: Path) -> list[str]:
    """Every file's size, mtime and mode under the measurement build. An entry that cannot be stat'ed (lit leaves
    test dirs such as `drw-------` under build/test/**/Output) is listed as such:
    it still counts as a change if it appears, goes or becomes readable."""
    def entry(path: str) -> str:
        try:
            st = os.lstat(path)
        except OSError as e:
            return f"unreadable ({e.errno})"
        return f"{st.st_size} {st.st_mtime_ns} {oct(st.st_mode & 0o7777)}"

    out = []
    for dp, _dns, fns in os.walk(build_dir):
        rel = os.path.relpath(dp, build_dir)
        try:
            out.append(f"{rel}/ {oct(os.stat(dp).st_mode & 0o7777)}")
        except OSError as e:
            out.append(f"{rel}/ unreadable ({e.errno})")
        for f in fns:
            if f.endswith((".gcda", ".gcov")) or RUN_OUTPUTS.search(f) or (rel == "." and f == MEASURE_LOCK):
                continue
            out.append(f"{rel}/{f} {entry(os.path.join(dp, f))}")
    return sorted(out)


class Build:
    """One module's two builds. `Build(target, work, executor)` uses work/<name>/; `Build.at(...)` names the
    clone and the instrumented tree directly."""

    def __init__(self, target: Target, work: Path, executor: Executor, *, profile_update: str = ""):
        self.target, self.executor, self.profile_update = target, executor, profile_update
        name = target.name + ("-ha" if profile_update else "")      # F-16: the developer-test line's atomic-counter copy
        self.hold = Path(work).absolute() / name
        self.repo = self.hold / "repo"
        self.build_dir = self.hold / "build"
        self.python = env.pinned_python()           # the venvs' interpreter: the pinned CPython, never sys.executable

    @classmethod
    def at(cls, target: Target, repo: Path, build_dir: Path, executor: Executor) -> Build:
        b = cls(target, Path(build_dir).absolute().parent.parent, executor)
        b.repo, b.build_dir, b.hold = Path(repo).absolute(), Path(build_dir).absolute(), Path(build_dir).absolute().parent
        return b

    @property
    def measure_binary(self) -> Path:
        return self.build_dir / self.target.binary

    @property
    def plain_binary(self) -> Path:
        return self.repo / self.target.binary

    @property
    def venv(self) -> Path:
        return self.repo / ".venv"

    @property
    def venv_python(self) -> Path:
        return self.venv / "bin" / "python"

    @property
    def stamp_file(self) -> Path:
        return self.hold / "env.stamp"

    @property
    def baseline_file(self) -> Path:
        return self.hold / "baseline.lst"

    @property
    def developer_dir(self) -> Path:
        """The developer-test line of this build: upstream.metrics.json and its coverage JSONs (F-13)."""
        return self.hold / "developer"

    def developer_build(self) -> Build:
        """The build the developer-test line is measured on: an atomic-counter copy when the conf asks for one (F-16)."""
        if self.target.developer_profile_update and not self.profile_update:
            b = Build(self.target, self.hold.parent, self.executor, profile_update=self.target.developer_profile_update)
            b.repo = self.repo
            return b
        return self

    # ---- setup -------------------------------------------------------------------------------------------------
    @property
    def setup_lock(self) -> Path:
        return self.hold / "setup.lock"

    def setup_once(self, jobs: int) -> bool:
        """setup() under an exclusive flock on work/<module>/setup.lock: two callers never build in one tree. A
        caller that had to wait and then finds a current stamp (the other caller built it meanwhile) does nothing.
        Returns True when this caller built."""
        stamped = self.stamp_file.is_file()
        self.hold.mkdir(parents=True, exist_ok=True)
        with open(self.setup_lock, "a") as fh:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print(f"==> {self.target.name}: another setup holds {self.setup_lock}; waiting", file=sys.stderr,
                      flush=True)
                fcntl.flock(fh, fcntl.LOCK_EX)
                if not stamped and not env.stamp_problems(self.stamp_file):
                    print(f"==> {self.target.name}: built by the other setup ({self.stamp_file})", file=sys.stderr)
                    return False
            self.setup(jobs)
            return True

    def setup(self, jobs: int) -> None:
        """Clone at the pinned commit, pristine tree, venv, plain build in the clone, instrumented copy, stamp."""
        t = self.target
        self.repo.parent.mkdir(parents=True, exist_ok=True)
        if not (self.repo / ".git").is_dir():
            if t.shallow == "1":        # only the pinned commit (LLVM); origin then points at the clone itself
                _git(None, "init", "-q", str(self.repo))
                _git(self.repo, "fetch", "--depth", "1", t.url, t.commit)
                _git(self.repo, "checkout", "-q", "--detach", "FETCH_HEAD")
                _git(self.repo, "remote", "add", "origin", str(self.repo))
            else:
                _git(None, "clone", t.url, str(self.repo))
        plain_stamp = self.repo / ".git" / "swefuzz-plain-build"
        plain_stamp.unlink(missing_ok=True)
        if t.shallow != "1":
            _git(self.repo, "fetch", "--tags", "--quiet", "origin")
        _git(self.repo, "checkout", "--quiet", "--detach", t.commit)
        head = _git(self.repo, "rev-parse", "HEAD").strip()
        peeled = subprocess.run(["git", "-C", str(self.repo), "rev-parse", f"{t.commit}^{{commit}}"],
                                capture_output=True, text=True).stdout.strip()
        if head not in (t.commit, peeled):
            raise BuildError(f"{t.name}: expected {t.commit}, got {head}")
        if t.submodules:
            _git(self.repo, "submodule", "update", "--init", "--recursive", "--quiet")
        _git(self.repo, "checkout", "--quiet", "--", ".")
        _git(self.repo, "clean", "-xdff", "--quiet", "-e", ".venv", "-e", "agent_tests")
        exclude = self.repo / ".git" / "info" / "exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        if "/.venv/" not in (exclude.read_text().splitlines() if exclude.is_file() else []):
            with open(exclude, "a") as f:
                f.write("/.venv/\n")
        self._venv()
        self.stamp_file.unlink(missing_ok=True)
        print("==> plain build in the clone", file=sys.stderr, flush=True)
        self._run_build(self.repo, "", "", jobs)
        if not os.access(self.plain_binary, os.X_OK):
            raise BuildError(f"{t.name}: build did not produce {t.binary}")
        plain_stamp.write_text(head + "\n")
        self._instrumented(jobs)
        self._pip()
        self.stamp()
        if self.target.developer_profile_update:          # F-16: the developer-test line's own instrumented copy
            hb = self.developer_build()
            hb._instrumented(jobs)
            hb.stamp()
        self.baseline()

    def _venv(self) -> None:
        cfg = self.venv / "pyvenv.cfg"
        home = f"home = {self.python.parent}"
        if not (self.venv / "bin" / "pip").exists() or home not in cfg.read_text().splitlines():
            _check_python()
            shutil.rmtree(self.venv, ignore_errors=True)
            subprocess.run([str(self.python), "-m", "venv", str(self.venv)], check=True)

    def _pip(self) -> None:
        pip = str(self.venv / "bin" / "pip")
        subprocess.run([pip, "install", "--no-cache-dir", "--quiet", "--require-hashes", "-r", str(REQUIREMENTS)],
                       check=True)
        if self.target.extras:
            subprocess.run([pip, "install", "--no-cache-dir", "--quiet", *self.target.extras.split()], check=True)

    def _run_build(self, cwd: Path, cflags: str, ldflags: str, jobs: int) -> None:
        """The conf's build line in the pinned image (a tool container with the network on, the venv mounted)."""
        envv = {"COV_CFLAGS": cflags, "COV_LDFLAGS": ldflags, "SWEFUZZ_JOBS": str(jobs),
                "SWEFUZZ_BUILD_VENV": str(self.venv), **self.target.build_env(self.repo)}
        r = self.executor.tool(["bash", "-o", "pipefail", "-c", self.target.build], cwd=cwd, env=envv, net=True,
                               cpus=jobs, venvs=[self.venv], rw=[self.repo], ro=[INCLUDE_DIR])
        tail = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()[-25:]
        if r.returncode != 0:
            raise BuildError(f"{self.target.name}: build failed in {cwd} (exit {r.returncode}):\n" + "\n".join(tail))

    def _instrumented(self, jobs: int) -> None:
        shutil.rmtree(self.build_dir, ignore_errors=True)
        self.build_dir.mkdir(parents=True)
        flags = self.cov_flags()
        print(f"==> instrumented measurement copy: {self.build_dir} (CFLAGS: {flags})", file=sys.stderr, flush=True)
        archive = subprocess.Popen(["git", "-C", str(self.repo), "archive", self.target.commit], stdout=subprocess.PIPE)
        subprocess.run(["tar", "-x", "-C", str(self.build_dir)], stdin=archive.stdout, check=True)
        if archive.wait() != 0:
            raise BuildError(f"{self.target.name}: git archive failed")
        if self.target.submodules:
            paths = _git(self.repo, "submodule", "--quiet", "foreach", 'echo "$sm_path"').split()
            for p in paths:
                subprocess.run(["rsync", "-a", "--exclude", ".git", f"{self.repo / p}/", f"{self.build_dir / p}/"],
                               check=True)
        self._run_build(self.build_dir, flags, "--coverage", jobs)
        if not os.access(self.measure_binary, os.X_OK):
            raise BuildError(f"{self.target.name}: instrumented build did not produce {self.target.binary}")
        n, scored = self.check_instrumented()
        print(f"    gcno: {n} instrumented objects, {scored} of cov_source (measurement copy)", file=sys.stderr)

    def cov_flags(self) -> str:
        """COV_CFLAGS of the instrumented copy: `--coverage -O0 -g` plus the profile filter for a file list (F-10,
        cov_filter.sh's cov_filter_flag), plus -fprofile-update=atomic on a developer-test line copy (F-16)."""
        root = os.path.realpath(self.build_dir)
        r = subprocess.run(["bash", "-c", f'source "{COV_FILTER_SH}" && cov_filter_flag "$1" "$2"', "cov",
                            self.target.cov_source, root], capture_output=True, text=True,
                           env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "TARGET_REPO": str(self.repo)})
        if r.returncode != 0:
            raise BuildError(f"cov_filter_flag failed: {r.stderr.strip()}")
        flags = "--coverage -O0 -g" + (f" {r.stdout}" if r.stdout else "")
        return flags + (f" -fprofile-update={self.profile_update}" if self.profile_update else "")

    def check_instrumented(self) -> tuple[int, int]:
        """(.gcno that record functions, of them cov_source's); none of cov_source's stops the setup (F-11)."""
        n, scored, unread = gcov.instrumented(self.build_dir, self.target.cov_source)
        if not scored and unread:
            raise BuildError(f"{self.target.name}: cannot read {len(unread)} .gcno files (gcc 11's format only): "
                             + "; ".join(u.line() for u in unread[:3]))
        if not scored:
            raise BuildError(f"{self.target.name}: no cov_source file ({self.target.cov_source}) is instrumented in "
                             f"{self.build_dir} ({n} instrumented objects): does the build pass COV_CFLAGS?")
        return n, scored

    # ---- stamps, ceiling, snapshot -------------------------------------------------------------------------------
    def stamp(self) -> None:
        """Write env.stamp after the image passes its check (both builds come from this environment, F-04)."""
        fp = env.image_fingerprint(self.executor)
        bad = env.image_problems(fp)
        if bad:
            raise StampMismatch("; ".join(bad))
        env.write_stamp(self.stamp_file, fp)

    def check_stamp(self) -> None:
        bad = env.stamp_problems(self.stamp_file)
        if bad:
            raise StampMismatch("; ".join(bad))

    def check_ceiling(self, metrics: Path | None = None) -> Path:
        """The developer-test ceiling must exist and not predate the build (F-13); returns its metrics file. metrics: another
        ceiling of this build instead of developer_dir's (a whole program's module: the whole run filtered to it)."""
        m = Path(metrics) if metrics else self.developer_dir / "upstream.metrics.json"
        if not m.is_file():
            raise CeilingMissing(f"no developer-test ceiling {m}: run `swefuzz developer {self.target.name}` before rounds")
        if self.stamp_file.is_file() and m.stat().st_mtime < self.stamp_file.stat().st_mtime:
            raise CeilingMissing(f"the developer-test ceiling {m} predates the build ({self.stamp_file}): measure it again")
        return m

    def snapshot(self) -> list[str]:
        return build_snapshot(self.build_dir)

    def check_gcda_path(self) -> None:
        """F-56: the instrumented binary must write its counters under this build (its given or physical path): a tree
        copied from another build counts into that other tree, and every check here would read 0."""
        try:
            data = self.measure_binary.read_bytes()
        except OSError:
            return
        m = re.search(rb"/[^\x00-\x20\x7f]*\.gcda", data)
        if not m:
            return
        ref = m.group().decode(errors="replace")
        given, phys = str(self.build_dir), os.path.realpath(self.build_dir)
        if not (ref.startswith(given + "/") or ref.startswith(phys + "/")):
            raise BuildError(f"instrumented binary writes .gcda under {os.path.dirname(ref)}, not {self.build_dir} "
                             f"(a copied build? set it up again: swefuzz setup {self.target.name})")

    def baseline(self) -> None:
        workspace.baseline(self.repo, self.baseline_file)

    def sweep(self) -> None:
        workspace.sweep(self.repo, self.baseline_file)

    # ---- a second work set ---------------------------------------------------------------------------------------
    def copy_to(self, other: Build) -> None:
        """A second work set (parallel runs, whole-program workers) from this built clone: copy the clone without its
        suites, a new venv, a new instrumented copy, stamp, baseline; the developer-test ceiling copied when the slice, build
        and developer-test command are the same, replacing an older one (F-13)."""
        a, b = self.target, other.target
        if a.commit != b.commit:
            raise BuildError(f"{a.name} and {b.name} pin different commits")
        if not os.access(self.plain_binary, os.X_OK):
            raise BuildError(f"{a.name} plain build missing ({self.plain_binary})")
        self.check_stamp()
        if (other.repo / ".git").is_dir():
            other.check_stamp()
        else:
            other.repo.mkdir(parents=True)
            for p in self.repo.iterdir():
                if p.name != "agent_tests":
                    subprocess.run(["cp", "-a", "-t", str(other.repo), str(p)], check=True)
            _git(other.repo, "remote", "set-url", "origin", str(other.repo))
        other.stamp_file.unlink(missing_ok=True)
        _check_python()
        shutil.rmtree(other.venv, ignore_errors=True)
        subprocess.run([str(other.python), "-m", "venv", str(other.venv)], check=True)
        other._pip()
        other._instrumented(int(os.environ.get("SWEFUZZ_JOBS", "8")))
        other.stamp()
        other.baseline()
        same = (a.cov_source, a.cov_omit, a.build, a.binary, a.upstream_cmd) == \
               (b.cov_source, b.cov_omit, b.build, b.binary, b.upstream_cmd)
        if same and self.developer_dir.is_dir():
            src_m = self.developer_dir / "upstream.metrics.json"
            if src_m.is_file() and src_m.stat().st_mtime < self.stamp_file.stat().st_mtime:
                print(f"==> {src_m} predates {a.name}'s builds: not copied", file=sys.stderr)
                return
            dst_m = other.developer_dir / "upstream.metrics.json"
            if not dst_m.is_file() or dst_m.stat().st_mtime < other.stamp_file.stat().st_mtime:
                shutil.rmtree(other.developer_dir, ignore_errors=True)
                shutil.copytree(self.developer_dir, other.developer_dir)
                print(f"==> developer-test ceiling: copied {self.developer_dir} -> {other.developer_dir}", file=sys.stderr)


def _check_python() -> None:
    """A venv is made only from the pinned CPython with its sha256 (a distro Python's home is /usr, which the
    containers would mount over the image's)."""
    bad = env.python_problems()
    if bad:
        raise BuildError(bad[0])


def _git(repo: Path | None, *args: str) -> str:
    cmd = ["git", *(["-C", str(repo)] if repo is not None else []), *args]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise BuildError(f"{' '.join(cmd)}: exit {r.returncode}: {r.stderr.strip()[-300:]}")
    return r.stdout


def load(module: str) -> Target:
    """targets/<module>.conf, or a path."""
    p = Path(module)
    return Target.load(p if p.suffix == ".conf" else TARGETS_DIR / f"{module}.conf")
