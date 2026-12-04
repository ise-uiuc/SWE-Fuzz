"""The container side of the measurement code: `sandbox.*` in the suite functions.

The suite functions call `sandbox.run_tests(...)`, `sandbox.test_cpus()`, `sandbox.test_memory()`,
`sandbox._memory()`, `sandbox._gb()`, `sandbox.docker(...)` and read `sandbox.IMAGE`; they import this module under
that name. Those calls go to the Executor the caller installed with `use()` (`swefuzz.sandbox.Sandbox` on the host, a
LocalExecutor inside a session or in unit tests). `--cpus N` sets the sizing.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

from ..executor import Executor, LocalExecutor

IMAGE = os.environ.get("SWEFUZZ_IMAGE", "swefuzz-sandbox:e1")
DOCKER = "/usr/bin/docker"
TEST_CPUS = 16                     # a scoring run's CPUs when the caller names none (paper: 16 per round)

_executor: Executor | None = None
_cpus: int | None = None
_memory_ask: str | None = None


def use(executor: Executor | None, *, cpus: int | None = None, memory: str | None = None) -> None:
    """Install the executor (and the scoring container's CPUs and memory ask) the suite functions run tests with."""
    global _executor, _cpus, _memory_ask
    _executor, _cpus, _memory_ask = executor, cpus, memory


def executor() -> Executor:
    return _executor if _executor is not None else LocalExecutor()


def test_cpus() -> int:
    """A scoring run's CPUs: use(cpus=N), else SWEFUZZ_TEST_CPUS, else TEST_CPUS."""
    v = (os.environ.get("SWEFUZZ_TEST_CPUS") or "").strip()
    return _cpus or (int(v) if v.isdigit() and int(v) > 0 else TEST_CPUS)


def _memory(cpus: int) -> str:
    """SWEFUZZ_SANDBOX_MEMORY, else 1 GB per CPU, at least 8 GB (the paper's default for a run that asks none)."""
    return os.environ.get("SWEFUZZ_SANDBOX_MEMORY") or f"{max(8, cpus)}g"


def test_memory(base: bool = False) -> str | None:
    """A scoring run's memory ask (the conf's test_memory); base: without the retry's doubling (fit_workers)."""
    return (base and os.environ.get("SWEFUZZ_TEST_MEMORY_BASE")) or _memory_ask \
        or os.environ.get("SWEFUZZ_TEST_MEMORY") or None


def _gb(mem: str, strict: bool = False) -> float:
    """A docker --memory value in GB: "48g", "48gb", "48GiB", "512m", "1t" or bytes. strict: ValueError for a value
    it cannot read (fit_workers sizes to it), else 64 GB."""
    m = re.fullmatch(r"\s*([0-9.]+)\s*([kmgt]?)(i?b)?\s*", mem.lower())
    if not m and strict:
        raise ValueError(f"not a memory value: {mem[:40]!r}")
    if not m:
        print(f"sandbox: cannot read memory {mem!r}; counting it as 64 GB", file=sys.stderr)
        return 64.0
    return float(m.group(1)) * {"": 1 / 2**30, "k": 1 / 2**20, "m": 1 / 1024, "g": 1, "t": 1024}[m.group(2)]


def run_tests(cmd: list[str], *, cwd: Path, env: dict[str, str], repo: Path, tests_dir: Path,
              build_dir: Path | None = None, rw_dirs: list[Path] = (), cpus: int | None = None,
              build_ro: bool = False, **kw) -> subprocess.CompletedProcess:
    """Run a command over agent-written tests: inside a session directly (the session is the container), else in a
    tests container of the installed executor (no network, host uid, pids 65536, core limit 1; F-19). The child's
    stdout goes to this process's stderr."""
    if os.environ.get("SWEFUZZ_IN_SANDBOX"):
        return subprocess.run(cmd, cwd=cwd, env=env, **kw)
    return executor().tests(cmd, cwd=cwd, env=env, repo=repo, tests_dir=tests_dir, rw=list(rw_dirs), build=build_dir,
                            build_ro=build_ro, cpus=cpus or test_cpus(), memory=test_memory())


def docker(args: list[str], **kw) -> subprocess.CompletedProcess:
    """`docker <args>` (the incremental cache's fingerprint reads the image id with it)."""
    return subprocess.run([DOCKER, *args], **kw)
