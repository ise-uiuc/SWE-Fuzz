"""What every agent CLI adapter offers the round (`Adapter`), and the pieces the in-session drivers share.

An adapter turns (task file, model, backend, budget) into the command the session container runs, converts the CLI's
own record into Claude Code's stream-json (one summary, cost and round-end reader for every CLI), and takes the
credentials out of the files a session wrote. Codex, Kimi Code and Grok Build run under a driver in the container
(`agents/codex.py run`, `agents/chat.py run`) that counts the calls, gates them, stops commands at the per-command
limit and the session at the wall cap; Claude Code does this with its own hooks (`agents/budget.py hook --cap`).
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from swefuzz.agents.budget import Budget
    from swefuzz.agents.registry import ModelSpec
    from swefuzz.auth import Credentials

ROOT = Path(__file__).resolve().parents[2]          # the artifact; the session sees swefuzz/ read-only here
AGENTS = Path(__file__).resolve().parent
ENV_LOCK = ROOT / "docker" / "env.lock"
# the pinned agent CLIs outside the image (agents/install.sh puts them here; SWEFUZZ_TOOLCHAIN: an existing install)
TOOLCHAIN = Path(os.environ.get("SWEFUZZ_TOOLCHAIN") or ROOT / "toolchain")
ROUND_CAP_MARKER = "/tmp/swefuzz-round-cap.json"     # the wall cap's record in the session's /tmp
CMD_KILL_WAIT = 5.0                    # s after a timed-out command's TERM before its KILL
RATE_LIMIT = re.compile(r"\b429\b|rate.?limit|usage.?limit|quota|insufficient.?(credit|balance)", re.I)


def lock() -> dict[str, str]:
    """docker/env.lock as KEY=VALUE."""
    out = {}
    for line in ENV_LOCK.read_text().splitlines() if ENV_LOCK.is_file() else []:
        k, eq, v = line.strip().partition("=")
        if eq and not k.startswith("#"):
            out[k.strip()] = v.strip()
    return out


def hook_command(python: str, mode: str) -> str:
    """The budget hook as a CLI runs it inside the session: `<python> <ROOT>/swefuzz/agents/budget.py hook --cap`."""
    return f"{python} {AGENTS / 'budget.py'} hook --{mode}"


class Adapter(ABC):
    """One agent CLI. `python`: the interpreter the session runs drivers and hooks with (the target's venv);
    `creds`: the resolved credentials (a proxy's mode and upstream)."""
    cli = ""
    raw_suffix = ""                    # the CLI's own record kept beside the trajectory (<stem>.codex.jsonl); "" none

    def __init__(self, python: str = sys.executable, creds: "Credentials | None" = None):
        self.python, self.creds = str(python), creds
        self.spec: "ModelSpec | None" = None
        self.backend: str | None = None

    @abstractmethod
    def session_argv(self, task: Path, spec: "ModelSpec", backend: str, budget: "Budget") -> list[str]:
        """The command the session container runs. `task`: the task file as the container sees it."""

    def prepare(self, run_dir: Path, budget: "Budget") -> None:
        """Files the session reads from its run dir (Claude Code: its settings with the budget hooks)."""

    def session_env(self, budget: "Budget") -> dict[str, str]:
        """Variables the session's CLI gets besides the round's (the budget's)."""
        return {"SWEFUZZ_MAX_CALLS": str(budget.calls), "SWEFUZZ_CMD_TIMEOUT_S": str(budget.cmd_timeout)}

    def keep(self, tmp: Path, stem: Path) -> Path | None:
        """Files of the CLI's own from the session's /tmp kept beside the trajectory (before the redaction)."""
        return None

    def binds(self) -> list[tuple[str, str, bool]]:
        """(host path, container path, read-only) of the CLI's own files (the pinned CLI outside the image)."""
        return []

    def convert(self, raw: Path, traj: Path, spec: "ModelSpec | None" = None, backend: str | None = None) -> int:
        """The CLI's record -> Claude Code's stream-json at traj; 0, or 2 when the cost cannot be known. spec and
        backend default to the last session_argv's."""
        return 0

    def redact(self, paths: list[Path], secrets: list[str]) -> list[Path]:
        """Credential values out of these files and the files under these dirs; the files that held one. A file
        that cannot be read or rewritten raises (fail closed)."""
        from swefuzz.agents.redact import redact_tree
        hit, errors = redact_tree(paths, secrets)
        if errors:
            raise RuntimeError("redaction failed: " + "; ".join(errors[:5]))
        return [Path(p) for p in hit]


def ended(traj: Path, wall_marker: Path | None) -> tuple[str, int]:
    """How the round ended and its tool calls (budget.ended)."""
    from swefuzz.agents.budget import ended as _ended
    return _ended(traj, wall_marker)


def adapter_for(cli: str, python: str = sys.executable, creds: "Credentials | None" = None) -> Adapter:
    if cli == "claude-code":
        from swefuzz.agents.claude_code import ClaudeCode as A
    elif cli == "codex":
        from swefuzz.agents.codex import Codex as A
    elif cli == "kimi":
        from swefuzz.agents.kimi import KimiCode as A
    elif cli == "grok":
        from swefuzz.agents.grok import GrokBuild as A
    else:
        raise SystemExit(f"no adapter for agent CLI {cli!r}")
    return A(python, creds)


# ---------- pinned CLI trees outside the image ----------
def tree_hash(root: Path, skip: tuple[str, ...] = ()) -> str:
    """sha256 of a directory tree as installed: one line per entry under root but the paths `skip` (relative), in
    byte order of the relative path: the path, NUL, then `d` (a directory), `f<x>` NUL <sha256> (a file, x 1 when
    its owner may execute it) or `l` NUL <target> (a link, not followed), LF. Owners, times and the other mode bits
    are not in it (an install by another user hashes the same). SystemExit on anything else (a FIFO, a device)."""
    import hashlib
    import stat as S
    root = Path(root)
    lines = []
    for rel, st in _tree(root, skip):
        p, b = root / rel, os.fsencode(rel)
        if S.S_ISLNK(st.st_mode):
            lines.append(b"%s\0l\0%s\n" % (b, os.fsencode(os.readlink(p))))
        elif S.S_ISDIR(st.st_mode):
            lines.append(b"%s\0d\n" % b)
        elif S.S_ISREG(st.st_mode):
            h = hashlib.sha256()
            with open(p, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            lines.append(b"%s\0f%d\0%s\n" % (b, 1 if st.st_mode & 0o100 else 0, h.hexdigest().encode()))
        else:
            raise SystemExit(f"{p}: neither a file, a directory nor a link")
    return hashlib.sha256(b"".join(lines)).hexdigest()


def _tree(root: Path, skip: tuple[str, ...] = ()) -> list[tuple[str, os.stat_result]]:
    """(relative path, lstat) of every entry under root but `skip`, in byte order of the path; SystemExit when root
    is no directory."""
    if not root.is_dir():
        raise SystemExit(f"{root}: no such directory")
    out, todo = [], [""]
    while todo:
        d = todo.pop()
        with os.scandir(root / d if d else root) as it:
            for e in it:
                rel = f"{d}/{e.name}" if d else e.name
                if rel in skip:
                    continue
                st = e.stat(follow_symlinks=False)
                out.append((rel, st))
                if e.is_dir(follow_symlinks=False):
                    todo.append(rel)
    return sorted(out, key=lambda x: os.fsencode(x[0]))


class NotInstalled(SystemExit):
    """A pinned CLI's directory is absent (installed elsewhere: SWEFUZZ_TOOLCHAIN); doctor tells it from a tree that
    differs from the lock."""


def checked_tree(d: Path, key: str, what: str, top: Path | None = None, skip: tuple[str, ...] = ()) -> Path:
    """d once the tree at `top` (default d) hashes to env.lock's `key`; SystemExit naming what differs (NotInstalled
    when d is absent)."""
    pin = lock().get(key)
    if not pin:
        raise SystemExit(f"docker/env.lock has no {key}: {what} is not pinned")
    top = top or d
    if not d.is_dir():
        raise NotInstalled(f"{what}: no {d}; install it (agents/install.sh) or point SWEFUZZ_TOOLCHAIN at an "
                           "install")
    if not top.is_dir():
        raise SystemExit(f"{what}: no {top}; install it (agents/install.sh)")
    got = tree_hash(top, skip)
    if got != pin:
        raise SystemExit(f"{top}: tree sha256 {got[:12]} is not env.lock {key} {pin[:12]} ({what}; reinstall it: "
                         "agents/install.sh)")
    return d


# ---------- the in-session drivers' shared pieces ----------
class Out:
    """One writer for both reader threads (and the proxy's log): whole lines, the keys replaced."""

    def __init__(self, secrets: list[str]):
        self.lock = threading.Lock()
        self.secrets = sorted((x for x in secrets if len(x) >= 12), key=len, reverse=True)

    def clean(self, s: str) -> str:
        for x in self.secrets:
            s = s.replace(x, "[REDACTED]")
        return s

    def line(self, s: str, err: bool = False) -> None:
        s = self.clean(s.rstrip("\n")) + "\n"
        with self.lock:
            f = sys.stderr if err else sys.stdout
            f.write(s)
            f.flush()

    def event(self, ev: dict) -> None:
        self.line(json.dumps(dict(ev, t=round(time.time(), 3)), ensure_ascii=False))


def procs() -> dict[int, tuple[int, int, list[str], str]]:
    """pid -> (ppid, start in clock ticks after boot, argv, exe) of the live processes /proc shows (no zombie)."""
    seen = {}
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            stat = (d / "stat").read_text()
            f = stat[stat.rindex(")") + 2:].split()      # after "pid (comm) ": state ppid ... starttime (field 22)
            argv = (d / "cmdline").read_bytes().decode("utf-8", "replace").split("\0")[:-1]
            if f[0] in "ZX" or not argv:                # ended or ending (its memory gone): no command runs there
                continue
            try:
                exe = os.readlink(d / "exe")
            except OSError:
                exe = ""
            seen[int(d.name)] = (int(f[1]), int(f[19]), argv, exe)
        except (OSError, ValueError, IndexError):
            continue
    return seen


def descendants(table: dict, root: int) -> list[int]:
    kids: dict[int, list[int]] = {}
    for pid, (ppid, *_rest) in table.items():
        kids.setdefault(ppid, []).append(pid)
    out, todo = [], [root]
    while todo:
        for k in kids.get(todo.pop(), []):
            out.append(k)
            todo.append(k)
    return out


def cmd_watch(proc: subprocess.Popen, codex: Path, limit: float, out: Out, done: threading.Event,
              log: Path, hook: str = "") -> None:
    """Stop each command codex runs `limit` s after it started: a process under codex that is not codex's own (its
    binary, or a script under the codex dir) and whose parent is, with all below it. The notice hook (codex runs it
    too, after each call) is no command: a slow one is codex's hook timeout's."""
    tick, every = os.sysconf("SC_CLK_TCK"), min(5.0, max(limit / 4, 0.2))
    home = str(codex.resolve())

    def own(info) -> bool:
        _ppid, _start, argv, exe = info
        return any(str(x).startswith(home + "/") for x in (exe, *argv[:2]))
    stopped: set[int] = set()
    while not done.wait(every):
        try:
            table = procs()
            up = float(Path("/proc/uptime").read_text().split()[0])
        except (OSError, ValueError):
            continue
        under = descendants(table, proc.pid)
        for pid in under:
            info = table[pid]
            parent = table.get(info[0])
            if pid in stopped or own(info) or (hook and hook in " ".join(info[2])) \
                    or not (info[0] == proc.pid or (parent and own(parent))):
                continue
            age = up - info[1] / tick
            if age < limit:
                continue
            stopped.add(pid)
            tree = [pid, *descendants(table, pid)]
            out.event({"type": "harness.cmd_timeout", "pid": pid, "age_s": round(age, 1), "limit_s": limit,
                       "cmd": " ".join(info[2])[:300], "procs": len(tree)})
            with open(log, "a") as fh:
                fh.write(f"{pid} {round(age, 1)}\n")
            threading.Thread(target=kill_tree, args=(tree,), daemon=True).start()


def kill_tree(pids: list[int]) -> None:
    for sig, wait in ((signal.SIGTERM, CMD_KILL_WAIT), (signal.SIGKILL, 0)):
        for p in pids:
            try:
                os.kill(p, sig)
            except (ProcessLookupError, PermissionError):
                pass
        time.sleep(wait)
