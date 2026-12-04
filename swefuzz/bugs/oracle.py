"""The checking build P_chk (Algorithm FindBugs): the target's source at the conf commit built with the conf's
oracle_build line (assertions, verifiers, sanitizers, as the conf sets them), in a tool container with network for
the build's own downloads.

    work/<target>/checking/          the tree, built in place
    work/<target>/checking.json      {tree, bin, env, args, args_at, commit, build}: what Capture and Replay read

`build` is the binary's sha256 (32 hex): in-suite records made on another build are refused by the finder.
"""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from swefuzz.executor import Executor
    from swefuzz.target import Target

# git on the host in a tree a build could write: no hooks, no fsmonitor, no file/ext transports, no credential
# helper, no user or system config
GIT_SAFE = ["-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=", "-c", "protocol.file.allow=never",
            "-c", "protocol.ext.allow=never", "-c", "credential.helper="]


def git_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return {**env, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0"}


def git(tree: Path, *args: str, check: bool = True) -> str:
    r = subprocess.run(["git", *GIT_SAFE, "-C", str(tree), *args], env=git_env(), capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"git {' '.join(args)} in {tree}: {r.stderr.strip()[-500:]}")
    return r.stdout.strip()


def binary_id(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()[:32]


class CheckingBuild:
    """The checking build of `target` under root (default work/<target>/checking)."""

    def __init__(self, target: Target, executor: Executor, root: Path, jobs: int = 16, venv: Path | None = None):
        if target.oracle is None:
            raise ValueError(f"{target.name}: the conf has no oracle_build/oracle_bin")
        if target.oracle.args_at not in ("end", "front"):
            raise ValueError(f"{target.name}: oracle_args_at={target.oracle.args_at} (end or front)")
        self.target, self.executor, self.jobs, self.venv = target, executor, jobs, venv
        self.tree = Path(root)
        self.record = self.tree.with_name(self.tree.name + ".json")

    def checkout(self) -> None:
        """The tree at the conf commit (a shallow fetch of that commit)."""
        t = self.target
        if not (self.tree / ".git").is_dir():
            self.tree.mkdir(parents=True, exist_ok=True)
            git(self.tree, "init", "-q")
        if git(self.tree, "rev-parse", "HEAD", check=False) != t.commit:
            git(self.tree, "fetch", "-q", "--depth", "1", t.url, t.commit)
            git(self.tree, "checkout", "-q", "--force", "--detach", "FETCH_HEAD")
        if git(self.tree, "rev-parse", "HEAD") != t.commit:
            raise RuntimeError(f"{self.tree} is not at {t.commit}")
        # the build's venv (thousands of untracked files) out of git's view
        ex = self.tree / ".git" / "info" / "exclude"
        ex.parent.mkdir(parents=True, exist_ok=True)
        if "/.ovenv/" not in (ex.read_text() if ex.exists() else ""):
            with open(ex, "a") as f:
                f.write("/.ovenv/\n")

    def build(self) -> dict:
        """Checkout, build, smoke-run (`env <oracle_env> <bin> --version` in the image), then write the record."""
        o = self.target.oracle
        self.checkout()
        script = o.build
        if self.venv:                    # the target's venv first on PATH (the image's python3 has no ensurepip)
            script = f"export PATH={shlex.quote(str(Path(self.venv) / 'bin'))}:\"$PATH\"\n" + script
        # the variables a conf line may use (Target.build_env): SWEFUZZ_REPO is the module's clone (the venv's
        # parent; nginx reuses its static deps), SWEFUZZ_INCLUDE the artifact's targets/include (Wireshark's deps)
        repo = Path(self.venv).parent if self.venv else self.tree
        r = self.executor.tool(["bash", "-o", "pipefail", "-c", script], cwd=self.tree,
                               env={"SWEFUZZ_JOBS": str(self.jobs), **self.target.build_env(repo)}, net=True,
                               ro=[self.venv] if self.venv else (), cpus=self.jobs)
        if r.returncode:
            raise RuntimeError(f"checking build of {self.target.name} failed (exit {r.returncode})")
        binary = self.tree / o.bin
        if not os.access(binary, os.X_OK):
            raise RuntimeError(f"no {binary} after the checking build")
        smoke = f"env {o.env} {shlex.quote(str(binary))} --version </dev/null | head -3"
        r = self.executor.tool(["bash", "-o", "pipefail", "-c", smoke], cwd=self.tree)
        if r.returncode:
            raise RuntimeError(f"the checking binary {binary} does not run in the image")
        spec = {"tree": str(self.tree), "bin": str(binary), "env": o.env, "args": o.args, "args_at": o.args_at,
                "commit": self.target.commit, "build": binary_id(binary)}
        self.record.write_text(json.dumps(spec, indent=1) + "\n")
        return spec

    def spec(self) -> dict:
        """The record of the last build; RuntimeError when there is none (build first)."""
        try:
            return json.loads(self.record.read_text())
        except (OSError, ValueError) as e:
            raise RuntimeError(f"no checking build record {self.record} ({e}): `swefuzz bugs <module> --steps "
                               "checking` builds it") from None


class GivenChecking:
    """A checking build made elsewhere: the same spec() as
    CheckingBuild, nothing built."""

    def __init__(self, binary: str | Path, env: str = "", args: str = "", args_at: str = "end",
                 tree: str | Path | None = None, commit: str = ""):
        self._spec = {"tree": str(tree or Path(binary).parent), "bin": str(binary), "env": env, "args": args,
                      "args_at": args_at, "commit": commit,
                      "build": binary_id(binary) if Path(binary).is_file() else ""}

    def build(self) -> dict:
        return self._spec

    def spec(self) -> dict:
        return dict(self._spec)


def oracle_run(o: dict) -> str:
    """The checking build as replayed: env, binary, its extra arguments on the side of the item's (<args>) the
    record's args_at puts them, as replay.with_extra."""
    a = o.get("args") or ""
    a = a and (f"{a} <args>" if o.get("args_at") == "front" else f"<args> {a}")
    return " ".join(x for x in (f"env {o['env']}" if o.get("env") else "", o["bin"], a) if x)
