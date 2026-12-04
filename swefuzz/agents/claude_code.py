"""Claude Code 2.1.286 (Opus, Sonnet, GLM and MiniMax rounds): the session's command line, the budget hooks in its
settings, and the environment that gives its Bash tool the protocol's command limit.

    budget.py run --wall 7200 --marker /tmp/swefuzz-round-cap.json -- /usr/local/bin/claude -p TASK --model ID
        --effort high --max-turns 400 --output-format stream-json --verbose --tools Bash,Read,Write,Edit,Glob,Grep
        --disallowed-tools WebFetch,WebSearch,Task,Agent --disable-slash-commands --settings <run dir>/claude_settings.json
        --dangerously-skip-permissions

The call cap is `budget.py hook --cap` on PreToolUse, PostToolUse and PostToolUseFailure (F-40); --max-turns is a
safety value at 4x the cap. The Bash tool's default and maximum timeout are the command limit and background tasks are
off (F-43). Claude Code's own trajectory is the stream-json every reader takes: no conversion.
"""
from __future__ import annotations

import json
from pathlib import Path

from swefuzz.agents.base import ROUND_CAP_MARKER, AGENTS, Adapter, hook_command

CLAUDE = "/usr/local/bin/claude"       # the image's pinned binary
TOOLS = "Bash,Read,Write,Edit,Glob,Grep"
DISALLOWED = "WebFetch,WebSearch,Task,Agent"
SETTINGS = {"autoMemoryEnabled": False, "disableBundledSkills": True}
HOOK_EVENTS = ("PreToolUse", "PostToolUse", "PostToolUseFailure")


class ClaudeCode(Adapter):
    cli = "claude-code"

    def settings(self) -> dict:
        s = json.loads(json.dumps(SETTINGS))
        for e in HOOK_EVENTS:
            s.setdefault("hooks", {}).setdefault(e, []).append(
                {"matcher": "*", "hooks": [{"type": "command", "command": hook_command(self.python, "cap"),
                                            "timeout": 30}]})
        return s

    def prepare(self, run_dir, budget):
        self.settings_path = Path(run_dir) / "claude_settings.json"
        self.settings_path.write_text(json.dumps(self.settings(), indent=1))

    def session_argv(self, task, spec, backend, budget):
        self.spec, self.backend = spec, backend
        settings = getattr(self, "settings_path", Path(task).parent / "claude_settings.json")
        return [self.python, str(AGENTS / "budget.py"), "run", "--wall", str(budget.round_wall),
                "--marker", ROUND_CAP_MARKER, "--",
                CLAUDE, "-p", Path(task).read_text(encoding="utf-8"), "--model", spec.id_for(backend),
                "--effort", spec.effort, "--max-turns", str(budget.max_turns()), "--output-format", "stream-json",
                "--verbose", "--tools", TOOLS, "--disallowed-tools", DISALLOWED, "--disable-slash-commands",
                "--settings", str(settings), "--dangerously-skip-permissions"]

    def session_env(self, budget):
        ms = str(budget.cmd_timeout * 1000)
        return {**super().session_env(budget), "BASH_DEFAULT_TIMEOUT_MS": ms, "BASH_MAX_TIMEOUT_MS": ms,
                "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"}
