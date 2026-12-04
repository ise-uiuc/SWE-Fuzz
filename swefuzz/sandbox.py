"""Containers for every process that runs agent-written code or decides a number.

One image (`swefuzz-sandbox:e1`, docker/Dockerfile) and four kinds of container:

  session   one agent session (Workspace(P, Pcov, T) of the paper): the clone read-only with `.git`, the developer tests
            (the conf's upstream_tests) and every other suite masked by empty tmpfs, agent instruction files blanked
            (F-45); this run's suite and the instrumented build read-write; the session's own /tmp; egress on 443 to
            the backend's hosts only (docker/entry.sh sets the firewall as root, then drops to the host uid with no
            capabilities, F-46). Credentials reach it as `-e NAME`, their values only in docker's environment.
  tests     every scoring run (drop-fail, the targeted verdict, merge into test_r0.py, measurement): no network, the
            host uid, 65536 tasks, core files off (F-19), a hard memory cap whose kill voids the run (F-23).
  tool      builds and the developer suite: the work tree, TMPDIR and cwd read-write, the image's compiler and gcov.
  target    a target binary or a suite outside a round (bug capture and replay): no network, a private /tmp.

The measurement build is listed before and after a session and a scoring run (every file but .gcda/.gcov and the
measure lock, by size, mtime and mode): a change voids the round (F-12). Inside a container
(SWEFUZZ_IN_SANDBOX=1) `tests()` runs the command directly (the in-session tools call it).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from swefuzz import envvars
from swefuzz.auth import Credentials
from swefuzz.target import build_snapshot

ROOT = Path(__file__).resolve().parent.parent          # the artifact
PACKAGE = ROOT / "swefuzz"
PLUGIN_DIR = PACKAGE / "suite" / "plugin"              # harness_entry.py (the agent's tests import run_cli from it)
IMAGE = os.environ.get("SWEFUZZ_IMAGE", "swefuzz-sandbox:e1")
DOCKER = shutil.which("docker", path="/usr/bin:/bin:/usr/local/bin") or "/usr/bin/docker"
CONTAINER_PIDS = 65536                 # F-19: 4096 tasks make passing tests fail with EAGAIN at -n 64
CORE_ULIMIT = ("--ulimit", "core=1")   # F-19: no core files (apport stalls; cores in a suite void cache batches)
SESSION_MEMORY, TEST_MEMORY = "8g", "24g"   # F-23: the defaults; a conf's session_memory / test_memory override them
SYSTEM_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
# What a tests container gets from the caller's environment.
ENV_NAMES = ("PATH", "PYTHONPATH", "VIRTUAL_ENV")      # LANG is fixed (C.UTF-8): the host's locale must not leak in
ENV_PREFIXES = ("COVERAGE_", "PYTEST_ADDOPTS")    # and the harness's wiring (envvars.WIRING), no other SWEFUZZ_
SESSION_TMP_MAX_GB = 100.0             # a session /tmp past this is stopped (a session can fill the disk there)
TARGET_INODES = 1048576
# A scoring run reads its own cgroup's counters after its command exits ($0: the file): a kill at the cap is told
# from a failing test. dash exports a PWD the command never had: unset.
OOM_WRAP = 'unset PWD; "$@"; rc=$?; cat /sys/fs/cgroup/memory.events > "$0"; exit $rc'
# Agent instruction files (F-45): every session sees them empty
AGENT_DOCS = ("AGENTS.md", "AGENTS.override.md", "CLAUDE.md", "CLAUDE.local.md", "QWEN.md", "QWEN.local.md",
              "agents.md")


class BuildChanged(RuntimeError):
    pass


class MemoryCapHit(RuntimeError):
    pass


@dataclass
class SessionOutcome:
    rc: int
    build_changed: list[str]
    oom: bool
    tmp_limit: bool
    cpu: dict = field(default_factory=dict)


def run_dir_home() -> Path:
    """Where a session's run dir (bin/, task.txt, mounted read-only at its own path) is made: not under the host's
    /tmp, whose session dir is the container's /tmp (docker would make the run dir's mountpoint show in it)."""
    home = Path.home() / ".cache" / "swefuzz"
    home.mkdir(parents=True, exist_ok=True)
    return home


def agent_docs(root: Path, skip: Sequence[Path] = ()) -> list[Path]:
    """The agent instruction files under root (any depth; .git, agent_tests and the masked paths not searched):
    regular files, and links to a file inside root. A path docker's --mount cannot carry (a comma or quote, bytes
    that are not UTF-8) is left out, with a warning."""
    root = Path(root)
    if not root.is_dir():
        return []
    expr = [x for n in AGENT_DOCS for x in ("-o", "-name", n)][1:]
    prune = ["-name", ".git", "-o", "-name", "agent_tests"] + [x for p in skip for x in ("-o", "-path", str(p))]
    r = subprocess.run(["find", "-H", str(root), "(", *prune, ")", "-prune", "-o", "(", "-type", "f", "-o", "-type",
                        "l", ")", "(", *expr, ")", "-print0"], capture_output=True)
    out, top = [], Path(os.path.realpath(root))
    for raw in r.stdout.split(b"\0"):
        if not raw:
            continue
        try:
            p = Path(raw.decode())
        except UnicodeDecodeError:
            print(f"sandbox: agent doc with a non-UTF-8 path left visible: {raw!r}", file=sys.stderr)
            continue
        if p.is_symlink() and not (Path(os.path.realpath(p)).is_file()
                                   and Path(os.path.realpath(p)).is_relative_to(top)):
            continue
        if any(c in str(p) for c in ',"'):
            print(f"sandbox: agent doc left visible (a comma or quote in its path): {p}", file=sys.stderr)
            continue
        out.append(p)
    return sorted(out)


# A python home mounted at one of these (or inside the system trees) would hide the image's own files: a distro
# interpreter's home is /usr, and binding it would run builds and scoring on the host's gcc and gcov.
SYSTEM_TOPS = ("/bin", "/boot", "/dev", "/etc", "/home", "/lib", "/lib32", "/lib64", "/libx32", "/media", "/mnt",
               "/opt", "/proc", "/root", "/run", "/sbin", "/srv", "/sys", "/tmp", "/usr", "/var")
SYSTEM_TREES = ("/bin", "/boot", "/dev", "/etc", "/lib", "/lib32", "/lib64", "/libx32", "/proc", "/run", "/sbin",
                "/sys", "/usr", "/var")


class SystemPython(RuntimeError):
    """A venv's interpreter lives in a system directory the image has too (a distro or /usr/local Python)."""


def shadows_image(home: str) -> bool:
    p = os.path.normpath(home)
    return p == "/" or p in SYSTEM_TOPS or any(p.startswith(t + "/") for t in SYSTEM_TREES)


def python_homes(venv: Path) -> list[tuple[str, str]]:
    """(source, destination) for the venv's interpreter, under both of uv's names. Refuses (SystemPython) a home that
    would hide an image directory: venvs are made from the pinned CPython (env.pinned_python)."""
    real = Path(os.path.realpath(Path(venv) / "bin" / "python")).parent.parent
    pairs = [(str(real), str(real))]
    cfg = Path(venv) / "pyvenv.cfg"
    if cfg.is_file():
        for line in cfg.read_text().splitlines():
            if line.startswith("home = "):
                link = str(Path(line[7:].strip()).parent)
                if link != str(real):
                    pairs.append((str(real), link))
    for _, dst in pairs:
        if shadows_image(dst):
            raise SystemPython(f"{venv}: its interpreter's home {dst} would be mounted over the image's {dst}; "
                               f"remake it from the pinned CPython (swefuzz setup env, then swefuzz setup <module>)")
    return pairs


def _oom_kill(ev: Path) -> int | None:
    try:
        return int(dict(line.split() for line in ev.read_text().splitlines())["oom_kill"])
    except (OSError, ValueError, KeyError):
        return None


def _finished(out: Path) -> bool:
    """The trajectory holds the CLI's result event (a driver's harness.end): the session itself ended."""
    try:
        with open(out, "rb") as f:
            for line in f:
                if b'"result"' in line or b'"harness.end"' in line:
                    try:
                        if json.loads(line).get("type") in ("result", "harness.end"):
                            return True
                    except (ValueError, AttributeError):
                        continue
    except OSError:
        pass
    return False


def gb(mem: str) -> float:
    """A docker --memory value in GB ("8g", "512m")."""
    m = re.fullmatch(r"\s*([0-9.]+)\s*([kmgt]?)(i?b)?\s*", mem.lower())
    if not m:
        raise ValueError(f"not a memory value: {mem!r}")
    return float(m.group(1)) * {"": 1 / 2**30, "k": 1 / 2**20, "m": 1 / 1024, "g": 1, "t": 1024}[m.group(2)]


def double(mem: str) -> str:
    """A docker memory value twice (8g -> 16g): the one retry after a kill at the cap (F-23)."""
    m = re.fullmatch(r"([1-9][0-9]*)([bkmgBKMG])", mem)
    if not m:
        raise ValueError(f"not a memory value: {mem!r} (docker's format, e.g. 8g)")
    return f"{int(m.group(1)) * 2}{m.group(2)}"


class Mounts:
    """docker --mount arguments; masks are empty read-only tmpfs."""

    def __init__(self):
        self.args: list[str] = []

    def bind(self, src, dst=None, ro=False) -> None:
        s, t = str(src), str(dst or src)
        if "," in s + t:
            raise RuntimeError(f"comma in a mount path: {s}")
        self.args += ["--mount", f"type=bind,src={s},dst={t}" + (",readonly" if ro else "")]

    def mask(self, path: Path) -> None:
        if Path(path).exists():
            self.args += ["--mount", f"type=tmpfs,dst={path},tmpfs-size=65536,tmpfs-mode=0555"]

    def blank_docs(self, root: Path, hide: Sequence[str], empty: Path) -> None:
        for f in agent_docs(root, [Path(root) / h for h in hide]):
            self.bind(empty, f, ro=True)


class Sandbox:
    """The containers of one target. hide: the conf's upstream_tests (masked in every session and scoring run);
    work: the work tree a tool container may write (clone and builds)."""

    def __init__(self, image: str = IMAGE, *, hide: Sequence[str] = (), work: Path | None = None,
                 session_memory: str = SESSION_MEMORY, test_memory: str = TEST_MEMORY, tmp_root: Path | None = None,
                 docker: str = DOCKER, runner=subprocess.run):
        self.image, self.hide, self.work = image, list(hide), Path(work) if work else None
        self.session_memory, self.test_memory = session_memory, test_memory
        self.tmp_root = Path(tmp_root) if tmp_root else None
        self.docker, self.runner = docker, runner     # runner: subprocess.run, a fake in the unit tests
        self.oom_log: list[dict] = []                 # containers killed at their memory cap

    @classmethod
    def for_target(cls, target, work: Path | None = None, **kw) -> Sandbox:
        """The containers of a target as its conf asks: its developer tests masked, its memory asks (F-23)."""
        return cls(hide=(target.upstream_tests or "").split(), work=work,
                   session_memory=target.session_memory or SESSION_MEMORY,
                   test_memory=target.test_memory or TEST_MEMORY, **kw)

    # ---------- mounts every agent-code container shares ----------
    def _empty_file(self) -> Path:
        f = Path(tempfile.gettempdir()) / f"swefuzz-empty-{os.getuid()}"
        if not f.is_file() or f.stat().st_size:
            f.write_text("")
        return f

    def _mask_dotenv(self, m: Mounts) -> None:
        """The artifact's .env (credentials) blanked where a container sees the artifact root (tool, target)."""
        if (ROOT / ".env").exists():
            m.bind(self._empty_file(), ROOT / ".env", ro=True)

    def _code_mounts(self, repo: Path, tests_dir: Path, build: Path | None, build_ro: bool = False) -> Mounts:
        m, empty = Mounts(), self._empty_file()
        m.bind(repo, ro=True)
        m.mask(Path(repo) / "agent_tests")
        m.bind(tests_dir)
        m.mask(Path(repo) / ".git")
        for h in self.hide:
            m.mask(Path(repo) / h)
        m.blank_docs(repo, self.hide, empty)
        if build is not None:
            m.bind(build, ro=build_ro)
            m.mask(Path(build) / ".git")
            for h in self.hide:
                m.mask(Path(build) / h)
            m.blank_docs(build, self.hide, empty)
        # the package at its host path, read-only: the plugin, the in-session tools (feedback/tools.py wrappers put
        # its parent on sys.path), drivers and hooks. Not the whole artifact root: it holds .env, data/ (the paper's
        # final suites) and the default work/ and results/ (other runs' suites), none of which a session may see.
        m.bind(PACKAGE, ro=True)
        venv = Path(repo) / ".venv"
        if venv.exists():
            for src, dst in python_homes(venv):
                m.bind(src, dst, ro=True)
        return m

    def _base(self, cpus: int, memory: str) -> list[str]:
        uid, gid, home = os.getuid(), os.getgid(), os.path.expanduser("~")
        return ["run", "--rm", "--init", "--security-opt", "no-new-privileges", "--memory", memory,
                "--memory-swap", memory, "--pids-limit", str(CONTAINER_PIDS), "--cpus", str(cpus),
                "--tmpfs", f"{home}:uid={uid},gid={gid},mode=0755,size=512m", *CORE_ULIMIT]

    def _docker(self, args: list[str], **kw) -> subprocess.CompletedProcess:
        return self.runner([self.docker, *args], **kw)

    def _note_oom(self, kind: str, memory: str, rc, kills) -> None:
        self.oom_log.append({"kind": kind, "memory": memory, "rc": rc, "oom_kill": kills,
                             "at": time.strftime("%Y-%m-%dT%H:%M:%S")})
        print(f"==> MEMORY: the {kind} container was killed at its memory cap {memory} (rc {rc})", file=sys.stderr)

    # ---------- tests: every scoring run ----------
    def tests(self, cmd: list[str], *, cwd: Path, env: dict[str, str], repo: Path, tests_dir: Path, rw: list[Path],
              build: Path | None, build_ro: bool = False, cpus: int | None = None,
              memory: str | None = None) -> subprocess.CompletedProcess:
        """A command over agent-written tests (Executor.tests). A run killed at its memory cap raises MemoryCapHit
        (its results are not used, F-23); a run that changed the build raises BuildChanged (F-12)."""
        if os.environ.get("SWEFUZZ_IN_SANDBOX"):
            return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
        cpus, mem = cpus or os.cpu_count() or 4, memory or self.test_memory
        ev_dir = Path(tempfile.mkdtemp(prefix="swefuzz-oom."))
        ev = ev_dir / "memory.events"
        run_tmp = Path(tempfile.mkdtemp(prefix="swefuzz-tmp.", dir=self.tmp_root))
        run_tmp.chmod(0o1777)
        uid, gid, home = os.getuid(), os.getgid(), os.path.expanduser("~")
        d = [*self._base(cpus, mem), "--network", "none", "--cap-drop", "ALL", "--user", f"{uid}:{gid}",
             "--entrypoint", "/usr/bin/env", "-w", str(cwd)]
        m = self._code_mounts(repo, tests_dir, build, build_ro)
        for p in [*rw, ev_dir]:
            m.bind(p)
        d += m.args + ["--mount", f"type=bind,src={run_tmp},dst=/tmp"]
        for k, v in env.items():
            if k in ENV_NAMES or k in envvars.WIRING or k.startswith(ENV_PREFIXES):
                d += ["-e", f"{k}={v}"]
        d += ["-e", f"HOME={home}", "-e", "LANG=C.UTF-8", "-e", "SWEFUZZ_IN_SANDBOX=1", self.image,
              "/bin/sh", "-c", OOM_WRAP, str(ev), *cmd]
        try:
            before = build_snapshot(build) if build is not None else None
            proc = self._docker(d, stdout=sys.stderr)   # the child's stdout to our stderr (the measurement's log)
            kills = _oom_kill(ev)
        finally:
            shutil.rmtree(ev_dir, ignore_errors=True)
            shutil.rmtree(run_tmp, ignore_errors=True)
        if proc.returncode == 137 or kills:
            self._note_oom("scoring run", mem, proc.returncode, kills)
            raise MemoryCapHit(f"the scoring run was killed at its memory cap {mem}: its results are not used")
        if kills is None:
            raise RuntimeError(f"the scoring run's memory.events could not be read (rc {proc.returncode}): its "
                               "results are not used (cgroup v2 needed)")
        if before is not None and build_snapshot(build) != before:
            raise BuildChanged(f"the measurement build {build} changed while agent tests ran in the container")
        return proc

    # ---------- tool: builds and the developer suite ----------
    def tool(self, cmd: list[str], *, cwd: Path, env: dict[str, str] | None = None, net: bool = False,
             ro: Sequence[Path] = (), cpus: int | None = None, memory: str | None = None,
             venvs: Sequence[Path] = (), rw: Sequence[Path] = ()) -> subprocess.CompletedProcess:
        """The harness's own number-deciding work in the image (Executor.tool): the work tree, TMPDIR, cwd and `rw`
        writable at their host paths, the artifact read-only; network only for a build that installs packages."""
        if os.environ.get("SWEFUZZ_IN_SANDBOX"):
            raise RuntimeError("Sandbox.tool inside a container")
        cpus = cpus or os.cpu_count() or 4
        mem = memory or f"{max(16, 2 * cpus)}g"            # LLVM links need ~2 GB per job
        uid, gid, home = os.getuid(), os.getgid(), os.path.expanduser("~")
        d = ["run", "--rm", "--init", "--security-opt", "no-new-privileges", "--memory", mem, "--memory-swap", mem,
             "--pids-limit", str(CONTAINER_PIDS), "--cpus", str(cpus),
             "--tmpfs", f"{home}:uid={uid},gid={gid},mode=0755,size=2g", "--network", "bridge" if net else "none",
             "--cap-drop", "ALL", "--user", f"{uid}:{gid}", *CORE_ULIMIT, "--entrypoint", "/usr/bin/env",
             "-w", str(cwd)]
        m, seen = Mounts(), set()
        tmpdir = os.environ.get("TMPDIR") or "/tmp"
        writable = [Path(os.path.realpath(p)) for p in (self.work, tmpdir, cwd, *rw) if p and os.path.exists(p)]
        m.bind(ROOT, ROOT, ro=True)                     # docker mounts a parent before the paths under it
        self._mask_dotenv(m)
        seen.add(str(ROOT))
        for p in writable:
            if not any(p != q and p.is_relative_to(q) for q in writable) and str(p) not in seen:
                seen.add(str(p))
                m.bind(p, p)
        for p in ro:
            if not os.path.exists(p):
                raise RuntimeError(f"ro {p}: no such path")
            m.bind(os.path.realpath(p), os.path.realpath(p), ro=True)
        for venv in venvs:
            for src, dst in python_homes(Path(venv)):
                if dst not in seen:
                    seen.add(dst)
                    m.bind(src, dst, ro=True)
        d += m.args
        full = dict(env or {})
        full["PATH"] = os.pathsep.join([*(str(Path(v) / "bin") for v in venvs), SYSTEM_PATH])
        full.update({"HOME": home, "TMPDIR": tmpdir, "LANG": "C.UTF-8"})
        for k, v in full.items():
            d += ["-e", f"{k}={v}"]
        return self._docker([*d, self.image, *cmd], capture_output=True, text=True)

    # ---------- target: capture and replay ----------
    def target(self, cmd: list[str], *, cwd: Path, rw: Sequence[Path] = (), ro: Sequence[Path] = (),
               venv: Path | None = None, env: dict[str, str] | None = None, cpus: int = 2,
               memory: str = "8g", tmpfs: Sequence[Path] = (), **kw) -> subprocess.CompletedProcess:
        """A target binary or an agent suite outside a round: no network, no capabilities, the host uid, a private
        /tmp (tmpfs of the memory cap's size); the artifact and `ro` read-only, `rw` writable."""
        if os.environ.get("SWEFUZZ_IN_SANDBOX"):
            return subprocess.run(cmd, cwd=cwd, env={**os.environ, **(env or {})}, **kw)
        uid, gid, home = os.getuid(), os.getgid(), os.path.expanduser("~")
        opts = f"rw,exec,nosuid,nodev,size={int(gb(memory) * 1024)}m,nr_inodes={TARGET_INODES},mode=1777"
        d = [*self._base(cpus, memory), "--network", "none", "--cap-drop", "ALL", "--user", f"{uid}:{gid}",
             "--entrypoint", "/usr/bin/env", "-w", os.path.realpath(cwd)]
        for p in ["/tmp", *map(str, tmpfs)]:
            if "," in p or ":" in p:
                raise RuntimeError(f"comma or colon in a tmpfs path: {p}")
            d += ["--tmpfs", f"{p}:{opts}"]
        m, seen = Mounts(), {}
        for p, read_only in ((ROOT, True), *((x, True) for x in ro), *((x, False) for x in rw)):
            s = os.path.realpath(p)
            if not os.path.exists(s):
                raise RuntimeError(f"{'ro' if read_only else 'rw'} {p}: no such path")
            if s in seen:
                if seen[s] != read_only:
                    raise RuntimeError(f"{s}: given read-only and writable")
                continue
            seen[s] = read_only
            m.bind(s, s, ro=read_only)
        self._mask_dotenv(m)
        if venv is not None:
            for src, dst in python_homes(Path(venv)):
                if dst not in seen:
                    seen[dst] = True
                    m.bind(src, dst, ro=True)
        d += m.args
        full = {"PATH": os.pathsep.join([*([str(Path(venv) / "bin")] if venv else []), SYSTEM_PATH]), "HOME": home,
                "USER": os.environ.get("USER", "agent"), "LANG": "C.UTF-8", "TMPDIR": "/tmp", **(env or {}),
                "SWEFUZZ_IN_SANDBOX": "1"}
        for k, v in full.items():
            d += ["-e", f"{k}={v}"]
        return self._docker([*d, self.image, *cmd], **kw)

    # ---------- session: one agent session ----------
    def session_argv(self, cmd: list[str], *, repo: Path, suite: Path, build: Path | None, run_dir: Path,
                     tmp: Path, env: dict[str, str], creds: Credentials, cpus: int, memory: str | None, name: str,
                     binds: Sequence[tuple[str, str, bool]] = (), ro: Sequence[str] = ()) -> list[str]:
        """The docker argv of a session; no credential value is in it (checked). binds: (src, dst, read-only) of
        the pinned CLI trees; ro: more read-only binds, each "SRC" or "SRC:DST" (a bug-stage job's inputs)."""
        uid, gid, home = os.getuid(), os.getgid(), os.path.expanduser("~")
        mem = memory or self.session_memory
        d = [*self._base(cpus, mem), "--name", name, "--network", "bridge", "--cap-drop", "ALL",
             # the entrypoint's firewall and its drop to the user; nothing is left once the CLI starts
             "--cap-add", "NET_ADMIN", "--cap-add", "NET_RAW", "--cap-add", "SETUID", "--cap-add", "SETGID",
             "-w", str(repo)]
        m = self._code_mounts(repo, suite, build)
        m.bind(run_dir, ro=True)
        m.bind(tmp, "/tmp")
        for src, dst, read_only in binds:
            m.bind(src, dst, read_only)
        for spec in ro:
            src, _, dst = str(spec).partition(":")
            m.bind(src, dst or src, ro=True)
        for src, dst in creds.files:
            m.bind(Path(src).expanduser(), str(dst).replace("~", home, 1), ro=True)
        d += m.args
        fixed = {"HOME": home, "USER": os.environ.get("USER", "agent"), "LANG": "C.UTF-8",
                 "SANDBOX_UID": str(uid), "SANDBOX_GID": str(gid), "SWEFUZZ_IN_SANDBOX": "1",
                 "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1",
                 "DISABLE_TELEMETRY": "1", "SANDBOX_ALLOW_DOMAINS": " ".join(creds.egress)}
        for k, v in {**fixed, **env}.items():
            if k not in creds.names:
                d += ["-e", f"{k}={v}"]
        for k in creds.names:                          # values in docker's environment only, never on a command line
            d += ["-e", k]
        argv = [self.docker, *d, self.image, *cmd]
        text = "\0".join(argv)
        leaked = [s for s in creds.secrets if s and s in text]
        if leaked:
            raise RuntimeError("a credential value would be on the docker command line; refused")
        return argv

    def session(self, cmd: list[str], *, out: Path, repo: Path, suite: Path, build: Path | None, run_dir: Path,
                tmp: Path, env: dict[str, str], creds: Credentials, cpus: int, memory: str | None, name: str,
                binds: Sequence[tuple[str, str, bool]] = (), ro: Sequence[str] = (),
                probe: Path | None = None) -> SessionOutcome:
        """One agent session in a fresh container; stdout (the trajectory) to `out`. build=None: no build mounted
        (a bug-stage model job). probe: docker/probe.sh runs instead of the agent (doctor --probe)."""
        if probe is not None:
            cmd = ["bash", "-c", Path(probe).read_text()]
        argv = self.session_argv(cmd, repo=repo, suite=suite, build=build, run_dir=run_dir, tmp=tmp, env=env,
                                 creds=creds, cpus=cpus, memory=memory, name=name, binds=binds, ro=ro)
        penv = dict(os.environ, **creds.env)
        before = build_snapshot(build) if build is not None else None
        stop, hit = threading.Event(), []
        watch = threading.Thread(target=self._tmp_watch, args=(name, tmp, stop, hit), daemon=True)
        watch.start()
        t0, rc = time.monotonic(), None
        try:
            with open(out, "wb") as fh:
                rc = self.runner(argv, stdout=fh, stdin=subprocess.DEVNULL, env=penv).returncode
        except KeyboardInterrupt:
            self._docker(["kill", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            raise
        finally:
            stop.set()
            watch.join(5)
        wall = time.monotonic() - t0
        if hit:
            Path(str(out).replace(".traj.jsonl", "") + ".tmp_limit").write_text("\n".join(hit) + "\n")
        oom = rc == 137 and not hit and not _finished(out)
        if oom:
            self._note_oom("session", memory or self.session_memory, rc, None)
        changed = []
        if before is not None:
            after = build_snapshot(build)
            changed = sorted(set(before) ^ set(after)) if after != before else []
        return SessionOutcome(rc=rc, build_changed=changed, oom=oom, tmp_limit=bool(hit), cpu={"wall_s": round(wall, 1)})

    def _tmp_watch(self, name: str, tmp: Path, stop: threading.Event, hit: list, every: float = 30.0) -> None:
        while not stop.wait(every):
            try:
                r = subprocess.run(["du", "-sxB1G", str(tmp)], capture_output=True, text=True, timeout=120)
                used = float(r.stdout.split()[0]) if r.stdout.strip() else 0.0
            except (OSError, ValueError, subprocess.TimeoutExpired):
                continue
            if used > SESSION_TMP_MAX_GB:
                hit.append(f"session /tmp {tmp} at {used:.0f} GB (cap {SESSION_TMP_MAX_GB:g})")
                self._docker(["kill", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return

    def image_id(self) -> str | None:
        r = self._docker(["image", "inspect", "-f", "{{.Id}}", self.image], capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else None
