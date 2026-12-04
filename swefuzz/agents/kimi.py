"""Kimi Code 2.2.0 (Kimi K3 rounds): the host side of the chat driver (`agents/chat.py`), and the CLI's install pins.

Kimi Code runs on node 22.23.3 from a pinned tree outside the image, patched so a foreground command may run 600 s
instead of the hard-coded 60/300 s (F-44): KIMI_PATCH, six exact text pairs, each found exactly once in main.mjs.
The session checks both trees against
docker/env.lock (NODE_TREE_SHA256, KIMI_CODE_TREE_PATCHED_SHA256) before it starts.
"""
from __future__ import annotations

import os
from pathlib import Path

from swefuzz.agents.base import ROUND_CAP_MARKER, TOOLCHAIN, Adapter, checked_tree, hook_command, lock
from swefuzz.agents import chat

NODE_MOUNT, CLI_MOUNT = "/opt/node", "/opt/kimi"
CHAT_TREE_SKIP = (".package-lock.json",)   # npm's own lock names the tarball's path on the installing machine

KIMI_PATCH = (
    ("function timeoutCapS$1(isBackground) {\n\treturn isBackground ? MAX_BACKGROUND_TIMEOUT_S : 300;\n}",
     "function timeoutCapS$1(isBackground) {\n\treturn isBackground ? MAX_BACKGROUND_TIMEOUT_S : 600;\n}"),
    ("timeout: number$1().int().positive().default(60).describe(`Optional timeout in seconds for the command to "
     "execute. Foreground default ${String(60)}s, max ${String(300)}s.",
     "timeout: number$1().int().positive().default(600).describe(`Optional timeout in seconds for the command to "
     "execute. Foreground default ${String(600)}s, max ${String(600)}s."),
    ("\t\t\tconst cap = isBackground ? MAX_BACKGROUND_TIMEOUT_S : 300;\n",
     "\t\t\tconst cap = isBackground ? MAX_BACKGROUND_TIMEOUT_S : 600;\n"),
    ("function timeoutCapS(isBackground) {\n\treturn isBackground ? MAX_BACKGROUND_TIMEOUT_S : 300;\n}",
     "function timeoutCapS(isBackground) {\n\treturn isBackground ? MAX_BACKGROUND_TIMEOUT_S : 600;\n}"),
    ("\treturn Math.min(timeout ?? (isBackground ? 600 : 60), timeoutCapS(isBackground)) * MS_PER_SECOND;\n",
     "\treturn Math.min(timeout ?? (isBackground ? 600 : 600), timeoutCapS(isBackground)) * MS_PER_SECOND;\n"),
    # with background tasks off (our rounds) the Bash description goes through withoutBackgroundDescription, which
    # rewrites the 60/300 sentence: without this pair the 600 s template sentence and its "moved to the background"
    # clause reach the model (F-44)
    ('.replace(` For possibly long-running foreground commands, set the \\`timeout\\` argument in seconds. Foreground commands default to ${String(60)}s and allow up to ${String(300)}s. When a foreground command hits its timeout it is moved to the background instead of being killed, and you will be automatically notified when it completes.`, ` For possibly long-running commands, set the \\`timeout\\` argument in seconds. The default is ${String(60)}s; foreground commands allow up to ${String(300)}s; a foreground command that hits its timeout is killed.`)',
     '.replace(` For possibly long-running foreground commands, set the \\`timeout\\` argument in seconds. Foreground commands default to ${String(600)}s and allow up to ${String(600)}s. When a foreground command hits its timeout it is moved to the background instead of being killed, and you will be automatically notified when it completes.`, ` For possibly long-running commands, set the \\`timeout\\` argument in seconds. The default is ${String(600)}s; foreground commands allow up to ${String(600)}s; a foreground command that hits its timeout is killed.`)'),
    ("\tSHELL_TIMEOUT_VARS = {\n\t\tDEFAULT_TIMEOUT_S: 60,\n\t\tDEFAULT_BACKGROUND_TIMEOUT_S: 600,\n"
     "\t\tMAX_TIMEOUT_S: 300,\n\t\tMAX_BACKGROUND_TIMEOUT_S\n\t};\n",
     "\tSHELL_TIMEOUT_VARS = {\n\t\tDEFAULT_TIMEOUT_S: 600,\n\t\tDEFAULT_BACKGROUND_TIMEOUT_S: 600,\n"
     "\t\tMAX_TIMEOUT_S: 600,\n\t\tMAX_BACKGROUND_TIMEOUT_S\n\t};\n"),
)


def chat_patch(cli: Path) -> bool:
    """KIMI_PATCH on the entry under cli (an install as npm made it): every old text of the patch exactly
    once in the file, each replaced by its new one, the file replaced as a whole (mode kept). True when written,
    False when the file is patched already (each new text once, no old one); SystemExit, nothing written, on any
    other file."""
    f = Path(cli) / chat.ENTRY["kimi"]
    edits = KIMI_PATCH
    data = f.read_bytes()
    pairs = [(old.encode(), new.encode()) for old, new in edits]
    if pairs and all(data.count(new) == 1 and data.count(old) == 0 for old, new in pairs):
        return False
    for old, new in pairs:
        if data.count(old) != 1 or data.count(new) != 0:
            raise SystemExit(f"{f}: {data.count(old)} times {old.decode()[:60]!r}..., {data.count(new)} times its "
                             f"patched text: not the kimi CLI as pinned, not patched")
    for old, new in pairs:
        data = data.replace(old, new)
    tmp = f.with_name(f"{f.name}.patch.{os.getpid()}")
    try:
        tmp.write_bytes(data)
        os.chmod(tmp, f.stat().st_mode & 0o7777)
        os.replace(tmp, f)
    finally:
        tmp.unlink(missing_ok=True)
    return True


def kimi_dirs() -> tuple[Path, Path]:
    """(node dir, CLI dir) once both trees hash to the lock's pins (the CLI patched)."""
    lk = lock()
    node = Path(os.environ.get("SWEFUZZ_NODE_DIR") or TOOLCHAIN / f"node-v{lk.get('NODE_VERSION', '?')}")
    cli = Path(os.environ.get("SWEFUZZ_KIMI_DIR") or TOOLCHAIN / f"kimi-code-{lk.get('KIMI_CODE_VERSION', '?')}")
    checked_tree(node, "NODE_TREE_SHA256", f"node {lk.get('NODE_VERSION')}")
    checked_tree(cli, "KIMI_CODE_TREE_PATCHED_SHA256", f"Kimi Code {lk.get('KIMI_CODE_VERSION')} (patched)",
                 top=cli / "node_modules", skip=CHAT_TREE_SKIP)
    return node, cli


def proxy_args(creds) -> list[str]:
    """The driver's proxy: SigV4 to Bedrock (default) or a bearer gateway (auth.resolve's proxy)."""
    p = (creds.proxy if creds is not None else None) or {}
    if p.get("mode") == "bearer":
        return ["--provider", "bearer", "--upstream", p["upstream"]]
    return []                           # SigV4: the driver's default, Bedrock in $AWS_REGION


KIMI_EFFORT = "max"                     # recorded only: the CLI is not given an effort


class KimiCode(Adapter):
    cli = "kimi"
    raw_suffix = "kimi.jsonl"

    def session_argv(self, task, spec, backend, budget):
        """`chat.py run` inside the container: an effort but max (Kimi Code has no effort flag: it runs its maximum),
        a command limit above Kimi's patched maximum or an unpriced id stop here."""
        from swefuzz import records
        if spec.effort != KIMI_EFFORT:
            raise SystemExit(f"effort {spec.effort!r}: Kimi Code has no effort setting; it runs {KIMI_EFFORT}")
        if budget.cmd_timeout > chat.KIMI_CMD_MAX:
            raise SystemExit(f"command limit {budget.cmd_timeout}s: Kimi Code (patched) kills a command at "
                             f"{chat.KIMI_CMD_MAX}s at most")
        pid = spec.id_for(backend)
        try:
            records.model_prices(pid)
        except records.UnknownModelError as e:
            raise SystemExit(f"UNPRICED: {e.args[0]}") from None
        self.spec, self.backend = spec, backend
        return [self.python, str(Path(chat.__file__).resolve()), "run", "--scaffold", "kimi", "--model", pid,
                "--max-calls", str(budget.calls), "--task", str(task), "--hook", hook_command(self.python, "calls"),
                "--effort", spec.effort, "--node", NODE_MOUNT, "--cli", CLI_MOUNT, *proxy_args(self.creds),
                "--cmd-timeout", f"{budget.cmd_timeout:g}", "--max-wall", f"{budget.round_wall:g}",
                "--marker", ROUND_CAP_MARKER]

    def binds(self):
        node, cli = kimi_dirs()
        return [(str(node), NODE_MOUNT, True), (str(cli), CLI_MOUNT, True)]

    def convert(self, raw, traj, spec=None, backend=None):
        spec, backend = spec or self.spec, backend or self.backend
        return chat.convert(raw, traj, spec.model, "kimi", spec.id_for(backend), backend)


def main(argv: list[str] | None = None) -> int:
    """`python -m swefuzz.agents.kimi tree-hash DIR [--skip REL]` | `patch CLI_DIR` (agents/install.sh)."""
    import argparse
    ap = argparse.ArgumentParser(prog="swefuzz.agents.kimi")
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("tree-hash")
    t.add_argument("dir", type=Path)
    t.add_argument("--skip", action="append", default=[])
    sub.add_parser("patch").add_argument("dir", type=Path)
    a = ap.parse_args(argv)
    if a.cmd == "tree-hash":
        from swefuzz.agents.base import tree_hash
        print(tree_hash(a.dir, tuple(a.skip)))
        return 0
    print("patched" if chat_patch(a.dir) else "patched already")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
