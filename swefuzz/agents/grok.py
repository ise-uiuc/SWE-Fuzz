"""Grok Build 1.0.70 (Grok rounds): the host side of the chat driver (`agents/chat.py`, its Grok CLI class).

Grok Build is a static binary outside the image (docker/env.lock GROK_BUILD_*: the release file's sha256 and the
tree hash of the dir holding it alone as `grok`), mounted read-only at /opt/grok. Its home is under the session's /tmp
(the HOME tmpfs is noexec, and Grok runs the ripgrep it unpacks there); after the session that home (without its
unpacked vendor/), the session files that show what the CLI sent the model besides the task, and its config are kept
as <stem>.grok/, then redacted with the rest. The proxy holds the gateway key; the CLI gets the dummy key. The call
gate is the proxy's (F-41, agents/chat.py CallGate).
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from swefuzz.agents import chat
from swefuzz.agents.base import ROUND_CAP_MARKER, TOOLCHAIN, Adapter, checked_tree, hook_command, lock
from swefuzz.agents.kimi import proxy_args

CLI_MOUNT = "/opt/grok"
KEPT = ("swefuzz-grok-home", "swefuzz-grok-session", "swefuzz-grok-config.toml")


def grok_dir() -> Path:
    v = lock().get("GROK_BUILD_VERSION", "?")
    d = Path(os.environ.get("SWEFUZZ_GROK_DIR") or TOOLCHAIN / f"grok-build-{v}")
    return checked_tree(d, "GROK_BUILD_TREE_SHA256", f"Grok Build {v}")


class GrokBuild(Adapter):
    cli = "grok"
    raw_suffix = "grok.jsonl"

    def session_argv(self, task, spec, backend, budget):
        from swefuzz import records
        if spec.effort not in chat.GROK_EFFORTS:
            raise SystemExit(f"effort {spec.effort!r}: Grok Build takes {', '.join(chat.GROK_EFFORTS)}")
        pid = spec.id_for(backend)
        try:
            records.model_prices(pid)
        except records.UnknownModelError as e:
            raise SystemExit(f"UNPRICED: {e.args[0]}") from None
        self.spec, self.backend = spec, backend
        return [self.python, str(Path(chat.__file__).resolve()), "run", "--scaffold", "grok", "--model", pid,
                "--max-calls", str(budget.calls), "--task", str(task), "--hook", hook_command(self.python, "calls"),
                "--cli", CLI_MOUNT, "--effort", spec.effort, *proxy_args(self.creds), "--home", chat.GROK_HOME_DIR,
                "--cmd-timeout", f"{budget.cmd_timeout:g}", "--max-wall", f"{budget.round_wall:g}",
                "--marker", ROUND_CAP_MARKER]

    def binds(self):
        return [(str(grok_dir()), CLI_MOUNT, True)]

    def keep(self, tmp: Path, stem: Path) -> Path | None:
        """Grok's home, session files and config from the session's /tmp to <stem>.grok/ (before the redaction)."""
        dest = stem.with_name(stem.name + ".grok")
        shutil.rmtree(dest, ignore_errors=True)
        dest.mkdir(parents=True)
        shutil.rmtree(tmp / "swefuzz-grok-home" / "vendor", ignore_errors=True)
        for x in KEPT:
            if (tmp / x).exists():
                shutil.move(str(tmp / x), str(dest / x))
        return dest

    def convert(self, raw, traj, spec=None, backend=None):
        spec, backend = spec or self.spec, backend or self.backend
        return chat.convert(raw, traj, spec.model, "grok", spec.id_for(backend), backend)
