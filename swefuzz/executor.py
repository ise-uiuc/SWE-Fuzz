"""Where measurement commands run: the sandbox's containers (`swefuzz.sandbox.Sandbox`) or this host (`LocalExecutor`).

Two kinds of command:
  tests  pytest over agent-written tests (no network, host uid; the build read-write unless build_ro);
         the child's stdout goes to our stderr (the measurement's log), the result is its return code.
  tool   the harness's own number-deciding work (a build line, the developer suite) in the pinned image;
         stdout and stderr are captured as text. Mounted read-write: cwd, $TMPDIR and `rw`; read-only: `ro`
         and each venv (its bin/ first on PATH).
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Protocol, Sequence

SYSTEM_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"


class Executor(Protocol):
    def tests(self, cmd: list[str], *, cwd: Path, env: dict[str, str], repo: Path, tests_dir: Path,
              rw: list[Path], build: Path | None, build_ro: bool = False, cpus: int | None = None,
              memory: str | None = None) -> subprocess.CompletedProcess: ...

    def tool(self, cmd: list[str], *, cwd: Path, env: dict[str, str] | None = None, net: bool = False,
             ro: Sequence[Path] = (), cpus: int | None = None, memory: str | None = None,
             venvs: Sequence[Path] = (), rw: Sequence[Path] = ()) -> subprocess.CompletedProcess: ...


class LocalExecutor:
    """Runs commands on this host: unit tests, and the tools inside a session (the session is the container).

    tool() gives the command the image's PATH with each venv's bin first, as a tool container does."""

    def tests(self, cmd, *, cwd, env, repo, tests_dir, rw, build, build_ro=False, cpus=None, memory=None):
        return subprocess.run(cmd, cwd=cwd, env=env, stdout=sys.stderr)

    def tool(self, cmd, *, cwd, env=None, net=False, ro=(), cpus=None, memory=None, venvs=(), rw=()):
        full = dict(os.environ)
        full.update(env or {})
        full["PATH"] = os.pathsep.join([*(str(Path(v) / "bin") for v in venvs), full.get("PATH") or SYSTEM_PATH])
        return subprocess.run(cmd, cwd=cwd, env=full, capture_output=True, text=True, errors="replace")
