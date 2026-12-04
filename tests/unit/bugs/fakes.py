"""Small fakes of the other jobs' interfaces for the bug-stage tests."""
from __future__ import annotations

import os
import subprocess
import sys
import types
from dataclasses import dataclass, field
from pathlib import Path

from swefuzz.auth import Credentials


@dataclass(frozen=True)
class OracleSpec:
    build: str = "true"
    bin: str = "tool"
    env: str = ""
    args: str = ""
    args_at: str = "end"
    desc: str = ""


@dataclass(frozen=True)
class FakeTarget:
    name: str = "tool-sol"
    url: str = "https://example.org/acme/tool"
    commit: str = "0" * 40
    cli: str = "tool"
    binary: str = "tool"
    cli_env: str = ""
    bugs_in_suite: bool = False
    oracle: OracleSpec | None = field(default_factory=OracleSpec)


@dataclass
class FakeBuild:
    repo: Path
    plain_binary: Path
    venv_python: Path = Path(sys.executable)


ROOT = Path(__file__).resolve().parents[3]


def child_env(extra: dict | None = None) -> dict:
    """This process's environment for a child, with the package on PYTHONPATH (after the one `extra` names)."""
    extra = dict(extra or {})
    path = [extra.pop("PYTHONPATH", None), str(ROOT)]
    out = dict(os.environ)
    out["PYTHONPATH"] = os.pathsep.join(x for x in path if x)
    out.update(extra)
    return out


class FakeSandbox:
    """Sandbox.target and Sandbox.session, recorded. target runs the command here; session runs `session_script`
    (the test's stand-in for the agent) instead of a container."""

    def __init__(self, session_script=None):
        self.calls = []
        self.session_script = session_script

    def target(self, cmd, *, cwd, rw=(), ro=(), venv=None, env=None, cpus=2, memory="8g"):
        self.calls.append({"kind": "target", "cmd": list(cmd), "cwd": str(cwd), "rw": [str(p) for p in rw],
                           "ro": [str(p) for p in ro], "venv": str(venv) if venv else None,
                           "vars": dict(env or {}), "cpus": cpus})
        return subprocess.run(list(cmd), cwd=cwd, env=child_env(env))

    def session(self, cmd, *, out, repo, suite, build, run_dir, tmp, env, creds, cpus, memory, name, ro=()):
        call = {"kind": "session", "cmd": list(cmd), "out": Path(out), "repo": str(repo), "suite": Path(suite),
                "build": build, "run_dir": Path(run_dir), "tmp": Path(tmp), "ro": list(ro), "vars": dict(env),
                "names": list(creds.names), "name": name, "memory": memory}
        self.calls.append(call)
        rc = self.session_script(call) if self.session_script else 0
        return types.SimpleNamespace(rc=rc, build_changed=[], oom=False, tmp_limit=False, cpu={})


def creds(secret: str = "sk-ant-oat01-TESTTOKEN-abcdefghijklmnopqrstuvwxyz0123456789") -> Credentials:
    """Credentials of the subscription row with a planted value: env holds the value (the child's environment
    only), names the variable, secrets what redaction removes."""
    return Credentials(names=["CLAUDE_CODE_OAUTH_TOKEN"], env={"CLAUDE_CODE_OAUTH_TOKEN": secret}, files=[],
                       egress=["api.anthropic.com"], secrets=[secret], source="CLAUDE_CODE_OAUTH_TOKEN=sk-ant-oat...6789 (test)")
