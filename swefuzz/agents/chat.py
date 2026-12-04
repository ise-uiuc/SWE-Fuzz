#!/usr/bin/env python3
"""The chat-completions drivers: Kimi Code 2.2.0 (Kimi rounds) and Grok Build 1.0.70 (Grok rounds).

    chat.py run --scaffold kimi|grok --model ID --max-calls N --task FILE --hook CMD --cli DIR [--node DIR]
                [--home DIR] [--provider sigv4|bearer] [--upstream URL] [--effort E] [--cmd-timeout S]
                [--max-wall S --marker FILE]
        inside the session container: the CLI in the work dir, its config in a fresh dir, agents/proxy.py on
        127.0.0.1:<a free port> in front of the provider (SigV4 for Bedrock, a bearer key for a gateway). The CLI gets
        base_url http://127.0.0.1:<port>/openai/v1 and DUMMY_KEY; neither it nor its commands get a credential.
        stdout: the CLI's stream-json lines as they come, with the driver's own (harness.*) between them
    chat.py convert <raw> <out> --scaffold S --model ID --provider-model PID
        host: <stem>.kimi.jsonl / <stem>.grok.jsonl (kept) -> <stem>.traj.jsonl in Claude Code's stream-json shape

The call cap (100, F-39). The driver counts from the CLI's stdout, before the call runs (Kimi: each entry of
tool_calls in a {"role": "assistant"} line; Grok: each tool_use block of an assistant line) and stops the CLI once the
Nth call's result is on stdout, or at once when the CLI sends another model request with N counted (the proxy drops
it). Calls the model put in the same answer after the Nth never run (F-40): Kimi runs `budget.py hook --calls` as its
PreToolUse hook, which refuses a call at a place past N among the ids the proxy passed on (driver-ids); Grok Build's
hooks do not run in a headless session, so its gate is in the proxy: the calls past the Nth place are taken out of
the model's answer before the CLI sees it (CallGate, F-41).

Notices at 15 and 5 left: neither CLI's hooks reach the model, so the proxy runs the notice hook on each model request
with new tool results and puts its text at the end of the last new tool message, and keeps it there in later requests.
Time limits: Kimi's Bash kills a foreground command at the timeout the call gives, its maximum patched from 300 to 600
s (F-44; KIMI_PATCH in agents/kimi.py); Grok's [toolset.bash] timeout is set to the command limit; the driver's
watchdog CLI_GRACE s later is a second guard. Tokens: the proxy keeps each answer's usage (harness.request).
Turned off: web search and fetch, sub-agents, MCP, plugins, skills, telemetry, update checks, memory, plan mode,
questions to the user; the tools are a Claude round's six (shell, read, write, edit, glob, grep).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

if __package__ in (None, ""):          # run as a script inside the session container
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from swefuzz import envvars  # noqa: E402
from swefuzz.agents import budget  # noqa: E402
from swefuzz.agents import proxy  # noqa: E402
from swefuzz.agents.base import RATE_LIMIT, Out, cmd_watch  # noqa: E402

HERE = Path(__file__).resolve().parent
EFFORT = "n/a"
GROK_EFFORTS = ("low", "medium", "high", "xhigh", "max")   # Grok Build's --effort values
DUMMY_KEY = "swefuzz-dummy-key-not-a-secret"      # the CLIs' api key: the proxy ignores it (12+ chars: Out replaces it)
CHAT_PATH = "/chat/completions"
CLI_GRACE = 30.0                       # s after the CLI's own command timeout before the watchdog's
KIMI_CMD_MAX = 600                     # s: Kimi Code 2.2.0's longest foreground command as patched (KIMI_PATCH)
CATCH_UP = 3.0                         # s Kimi's notice waits for the count to reach the request's tool calls
HOOK_TIMEOUT = 30
# variables of other providers and CLIs that never reach the CLI (it gets only ours: of the SWEFUZZ_ ones, the
# harness's envvars.SESSION, never the host's settings or the gateway key)
FOREIGN = ("AWS_", "OPENAI_", "ANTHROPIC_", "KIMI_", "MOONSHOT_", "QWEN_", "DASHSCOPE_", "GEMINI_", "GOOGLE_",
           "NODE_OPTIONS", "XAI_", "GROK_", "SWEFUZZ_")
GATEWAY_SECRET = "SWEFUZZ_GATEWAY_KEY"      # the bearer key a gateway session's proxy gets (auth.GATEWAY_KEY_VAR)
NOTICE_MARK = re.compile(r"(?:tool calls|turns) are left(?: in this round)?\. (?:Finish|Stop)")
GROK_HOME_DIR = "/tmp/swefuzz-grok-home"    # the container's /tmp (exec allowed; the HOME tmpfs is noexec)
GROK_KEEP = ("system_prompt.txt", "tool_definitions.json", "prompt_context.json")
# the CLI's entry under its dir, its env.lock prefix, and the lock key of the tree the session checks
ENTRY = {"kimi": "node_modules/@moonshot-ai/kimi-code/dist/main.mjs", "grok": "grok"}
PINS = {"kimi": "KIMI_CODE", "grok": "GROK_BUILD"}
TREE_KEY = {"kimi": "KIMI_CODE_TREE_PATCHED_SHA256", "grok": "GROK_BUILD_TREE_SHA256"}


class Cli:
    """What differs between the CLIs: their config, command, stream-json and tool names."""
    name = ""
    counted = ""
    tool_names: dict[str, str] = {}    # the CLI's tool -> Claude Code's name in the converted trajectory
    timeout_re = re.compile(r"$^")     # the CLI's own word to the model for a command it stopped at its timeout
    notices_by_proxy = False
    gate_by_proxy = False              # the call gate in the proxy (Grok: its hooks do not run headless, F-41)
    agent_tools: int | None = None     # the agent's tool count per request; another count marks a CLI's side request

    def setup(self, a, home: Path, base_url: str, env: dict) -> tuple[list[str], str | None]:
        raise NotImplementedError

    def calls(self, ev: dict) -> list[str]:
        """The tool call ids in one stdout event (each one call)."""
        raise NotImplementedError

    def results(self, ev: dict) -> list[tuple[str, object, bool]]:
        """(tool call id, content, is_error) of the tool results in one stdout event."""
        raise NotImplementedError

    def session_id(self, ev: dict) -> str | None:
        return ev.get("session_id") if isinstance(ev.get("session_id"), str) else None

    def finished(self, ev: dict) -> bool | None:
        """True/False when the event is the CLI's own end of the task (success or not), else None."""
        return None

    def timeouts(self, ev: dict) -> int:
        """Commands the CLI itself stopped at its timeout, among the tool results of one stdout event."""
        return sum(1 for _i, content, _b in self.results(ev)
                   if self.timeout_re.search(json.dumps(content, ensure_ascii=False)))


class Kimi(Cli):
    name = "kimi"
    counted = "each tool_calls entry of a stream-json assistant line"
    timeout_re = re.compile(r"Command killed by timeout")
    notices_by_proxy = True
    PLACEHOLDER = "@swefuzz-task@"     # kimi_prompt.mjs puts the task there
    # 2.2.0's tools but a Claude round's six (Bash, Read, Write, Edit, Glob, Grep), and MCP's
    DISABLED = ("Agent", "AgentSwarm", "AskUserQuestion", "CreateGoal", "GetGoal", "SetGoalBudget", "UpdateGoal",
                "CronCreate", "CronDelete", "CronList", "EnterPlanMode", "ExitPlanMode", "FetchURL", "Skill",
                "WaitFor", "TaskList", "TaskOutput", "TaskStop", "TodoList", "mcp__*")

    def config(self, a, base_url: str) -> str:
        s = json.dumps                  # a TOML basic string: JSON's escapes are TOML's
        model = a.model.split(".", 2)[-1] if a.model.count(".") >= 2 else a.model
        return "\n".join([
            f"default_model = {s(model)}", "telemetry = false", "",
            "[providers.bedrock]", 'type = "openai"', f"base_url = {s(base_url)}", f"api_key = {s(DUMMY_KEY)}", "",
            f"[models.{s(model)}]", 'provider = "bedrock"', f"model = {s(a.model)}",
            # Bedrock's us.moonshotai.kimi-k3 in the CLI's own catalog (models.dev, its bundle): 1M context, 128k out
            "max_context_size = 1048576", "max_output_size = 128000", "",
            "[model_catalog]", "refresh_on_start = false", "refresh_interval_ms = 0", "",
            "[tools]", f"disabled = [{', '.join(map(s, self.DISABLED))}]", "",
            "[task]", f"bash_task_timeout_s = {max(int(a.cmd_timeout), 1) if a.cmd_timeout > 0 else 600}",
            'print_background_mode = "exit"', "",
            # the call cap's gate (budget.py hook --calls on PreToolUse); its notices go by the proxy
            "[[hooks]]", 'event = "PreToolUse"', f"command = {s(a.hook)}", f"timeout = {HOOK_TIMEOUT}", ""])

    def setup(self, a, home, base_url, env):
        (home / "config.toml").write_text(self.config(a, base_url))
        (home / "no-skills").mkdir(exist_ok=True)
        env.update(KIMI_CODE_HOME=str(home), KIMI_CODE_NO_AUTO_UPDATE="1", KIMI_DISABLE_TELEMETRY="1",
                   KIMI_CODE_BUILTIN_PRODUCT_SKILLS="false", KIMI_DISABLE_CRON="1",
                   NODE_OPTIONS=f"--import={(HERE / 'kimi_prompt.mjs').as_uri()}", SWEFUZZ_KIMI_TASK=str(a.task))
        argv = [str(Path(a.node) / "bin" / "node"), str(Path(a.cli) / ENTRY["kimi"]), "-p", self.PLACEHOLDER,
                "--output-format", "stream-json", "--skills-dir", str(home / "no-skills")]
        return argv, None

    def calls(self, ev):
        tc = ev.get("tool_calls") if ev.get("role") == "assistant" else None
        return [str(c.get("id")) for c in tc if isinstance(c, dict)] if isinstance(tc, list) else []

    def results(self, ev):
        if ev.get("role") != "tool":
            return []
        content = ev.get("content")
        bad = bool(ev.get("is_error")) or (isinstance(content, str) and bool(self.timeout_re.search(content)))
        return [(str(ev.get("tool_call_id")), content, bad)]

    def finished(self, ev):
        return True if ev.get("role") == "meta" and ev.get("type") == "session.resume_hint" else None



class StreamJson(Cli):
    """A CLI whose stdout is Claude Code's stream-json shape: assistant lines with tool_use blocks, user lines with
    tool_result blocks, a terminal result (Grok Build's)."""

    def calls(self, ev):
        msg = ev.get("message") if ev.get("type") == "assistant" else None
        content = msg.get("content") if isinstance(msg, dict) else None
        return [str(b.get("id")) for b in content if isinstance(b, dict) and b.get("type") == "tool_use"] \
            if isinstance(content, list) else []

    def results(self, ev):
        msg = ev.get("message") if ev.get("type") == "user" else None
        content = msg.get("content") if isinstance(msg, dict) else None
        return [(str(b.get("tool_use_id")), b.get("content"), bool(b.get("is_error")))
                for b in content if isinstance(b, dict) and b.get("type") == "tool_result"] \
            if isinstance(content, list) else []

    def finished(self, ev):
        return (ev.get("subtype") == "success" and not ev.get("is_error")) if ev.get("type") == "result" else None


class Grok(StreamJson):
    """Grok Build 1.0.70, xAI's coding CLI, headless. Its --output-format streaming-messages-json is Claude Code's
    stream-json shape, so the count, the results and the end are StreamJson's. Notices and the call gate by the proxy
    (its hooks do not run in a headless session). The model is a custom [model.<MODEL>] on the proxy's
    chat/completions with the dummy key by env_key. Settings: the protocol's (six
    tools, the command limit, no web, subagents, memory, plan, questions or background work, nothing loaded from
    Claude, Codex or Cursor configs, no telemetry, updates or remote config); the CLI's own behaviour as shipped."""
    name = "grok"
    counted = "each tool_use block of a streaming-messages-json assistant line"
    notices_by_proxy = True
    gate_by_proxy = True
    agent_tools = 6                     # len(TOOLS); a request with another count is Grok's own (its session title)
    MODEL = "swefuzz-grok"              # the [model.<id>] the session selects (-m)
    TOOLS = ("run_terminal_cmd", "read_file", "write", "search_replace", "list_dir", "grep")
    tool_names = {"run_terminal_cmd": "Bash", "run_terminal_command": "Bash", "read_file": "Read", "write": "Write",
                  "search_replace": "Edit", "list_dir": "Glob", "grep": "Grep"}
    DISALLOWED = ("search_tool", "use_tool", "web_search", "web_fetch", "task", "get_task_output", "wait_tasks",
                  "kill_task", "monitor", "scheduler_create", "scheduler_list", "scheduler_delete",
                  "send_subagent_message", "todo_write", "enter_plan_mode", "exit_plan_mode", "ask_user_question",
                  "workflow", "update_goal", "lsp", "image_gen", "image_edit", "video_gen")
    OFF = {"GROK_DISABLE_AUTOUPDATER": "1", "GROK_TELEMETRY_ENABLED": "0", "DISABLE_TELEMETRY": "1",
           "DISABLE_ERROR_REPORTING": "1", "GROK_TELEMETRY_TRACE_UPLOAD": "0", "GROK_DISABLE_EXPERIMENTS": "1",
           "GROK_CAMPAIGNS": "0", "GROK_WORKFLOWS": "0", "GROK_GOAL": "0", "GROK_SUBAGENTS": "0", "GROK_MEMORY": "0",
           "GROK_ASK_USER_QUESTION": "0", "GROK_AUTO_WAKE": "0", "GROK_BACKEND_SEARCH": "0", "GROK_WEB_FETCH": "0",
           "GROK_SESSION_RECAP": "0", "GROK_TURN_SUMMARY": "0", "GROK_TITLE_REFRESH": "0", "GROK_SESSION_SEARCH": "0",
           "GROK_FEEDBACK_ENABLED": "0", "GROK_LSP_TOOLS": "0", "GROK_SANDBOX": "off",
           **{f"GROK_{t}_{k}_ENABLED": "0" for t in ("CLAUDE", "CURSOR")
              for k in ("AGENTS", "HOOKS", "MCPS", "RULES", "SKILLS")}}

    def config(self, a, base_url: str) -> str:
        s = json.dumps                  # a TOML basic string: JSON's escapes are TOML's
        cmd = max(int(a.cmd_timeout), 1) if a.cmd_timeout > 0 else 600
        compat = [f"[compat.{t}]\n" + "".join(f"{k} = false\n" for k in ks) for t, ks in
                  (("claude", ("agents", "hooks", "mcps", "rules", "skills", "sessions")),
                   ("codex", ("hooks", "skills", "sessions")),
                   ("cursor", ("agents", "hooks", "mcps", "rules", "skills", "sessions")))]
        return "\n".join([
            "disable_web_search = true", "",
            "[models]", f"default = {s(self.MODEL)}", "",
            f"[model.{self.MODEL}]", f"model = {s(a.model)}", f"base_url = {s(base_url)}",
            'api_backend = "chat_completions"', 'env_key = "SWEFUZZ_GROK_KEY"',
            # the round's effort (high) as reasoning_effort; the CLI drops an effort its model does not list
            "supports_reasoning_effort = true", f"reasoning_efforts = [{s(a.effort)}]", "",
            "[cli]", "auto_update = false", "show_tips = false", "",
            "[features]", "telemetry = false", "managed_config = false", "remote_fetch = false", "campaigns = false",
            "ask_user_question = false", "auto_wake = false", "backend_tools = false", "web_fetch = false",
            "session_recap = false", "turn_summary = false", "title_refresh = false", "session_search = false",
            "feedback = false", "lsp_tools = false", "codebase_indexing = false", "",
            "[telemetry]", "trace_upload = false", "", "[memory]", "enabled = false", "",
            "[subagents]", "enabled = false", "", "[relay]", "enabled = false", "",
            "[session]", "load_envrc = false", "",
            # the protocol's command limit, also for a timeout the model asks for; the environment as the session
            # gives it (PATH holds the round's tools), not a login shell's
            "[toolset.bash]", f"timeout_secs = {cmd}", f"max_timeout_secs = {cmd}", "login_shell_capture = false",
            "", *compat])

    def setup(self, a, home, base_url, env):
        (home / "config.toml").write_text(self.config(a, base_url))
        env.update(self.OFF, GROK_HOME=str(home), SWEFUZZ_GROK_KEY=DUMMY_KEY, NO_COLOR="1")
        argv = [str(Path(a.cli) / ENTRY["grok"]), "--prompt-file", str(a.task), "--verbatim", "-m", self.MODEL,
                "--output-format", "streaming-messages-json", "--always-approve", "--sandbox", "off",
                "--effort", a.effort, "--tools", ",".join(self.TOOLS), "--disallowed-tools", ",".join(self.DISALLOWED),
                "--no-subagents", "--no-plan", "--disable-web-search", "--max-turns", str(4 * a.max_calls)]
        return argv, None

    def finished(self, ev):
        if ev.get("type") == "error":   # the CLI's own failure line; a result may not follow
            return False
        return super().finished(ev)

    @staticmethod
    def tool_text(content) -> tuple[object, bool, bool]:
        """Grok's tool_result content is its own result JSON as a string: Bash {output: bytes, output_for_prompt: the
        text the model gets, exit_code, timed_out, signal, ...}, GrepSearch {stdout, stderr: bytes, exit_code}, ListDir
        {Content: {content}} ... -> (the text the model was given, is_error, timed_out); anything else unchanged."""
        try:
            d = json.loads(content) if isinstance(content, str) and content.lstrip().startswith("{") else None
        except ValueError:
            d = None
        if not isinstance(d, dict) or "type" not in d:
            return content, False, False

        def txt(v):
            return bytes(v).decode("utf-8", "replace") if isinstance(v, list) and all(
                isinstance(x, int) for x in v) else (v if isinstance(v, str) else None)
        nested = [v.get("content") for v in d.values() if isinstance(v, dict)]   # ListDir Content, ReadFile FileContent
        text = None                     # the first field present wins, even when empty (a failed grep: stdout "")
        for v in (d.get("output_for_prompt"), d.get("output"), d.get("stdout"), *nested):
            text = txt(v)
            if text is not None:
                break
        if text is None:                # a result with no text (SearchReplace {EditsApplied: {...}}): a short summary
            short = {k: (v[:200] + "..." if isinstance(v, str) and len(v) > 200 else v)
                     for k, v in d.items() if k != "type"}
            text = f"[{d['type']}] " + json.dumps(short, ensure_ascii=False, default=str)[:2000]
        err = txt(d.get("stderr"))
        if err and err not in text:
            text = f"{text}\n{err}" if text else err
        timed_out = bool(d.get("timed_out"))
        bad = timed_out or bool(d.get("signal")) or (d.get("exit_code") not in (None, 0))
        return text, bad, timed_out

    def results(self, ev):
        out = []
        for i, content, bad in super().results(ev):
            text, err, _t = self.tool_text(content)
            out.append((i, text, bad or err))
        return out

    def timeouts(self, ev):
        return sum(1 for _i, content, _b in super().results(ev) if self.tool_text(content)[2])


ADAPTERS = {"kimi": Kimi(), "grok": Grok()}


class CallGate:
    """The proxy's filter of one model answer (F-41): of the tool calls in it, only the first `room` reach the CLI
    (room: the round's places left when the answer starts). Works on an SSE stream (each `data:` line rewritten, the
    tool_calls deltas with an index past room dropped) and on a JSON body (message.tool_calls cut). An answer left
    with no call says finish_reason "stop", not "tool_calls"."""

    def __init__(self, room: int, out: Out | None = None):
        self.room, self.out, self.buf, self.json_body = max(room, 0), out, b"", None
        self.dropped: set[int] = set()
        self.passed: set[int] = set()

    def _calls(self, calls: list) -> list:
        keep = []
        for i, c in enumerate(calls):
            k = c.get("index", i) if isinstance(c, dict) else i
            if k < self.room:
                keep.append(c)
                self.passed.add(k)
            else:
                self.dropped.add(k)
        return keep

    def _choice(self, c: dict, key: str) -> None:
        d = c.get(key)
        if isinstance(d, dict) and isinstance(d.get("tool_calls"), list):
            kept = self._calls(d["tool_calls"])
            if kept:
                d["tool_calls"] = kept
            else:
                d.pop("tool_calls")
        if c.get("finish_reason") == "tool_calls" and not self.passed:
            c["finish_reason"] = "stop"

    def _event(self, ev):
        for c in ev.get("choices") or [] if isinstance(ev, dict) else []:
            if isinstance(c, dict):
                self._choice(c, "delta" if "delta" in c else "message")
        return ev

    def _line(self, line: bytes) -> bytes:
        body = line[5:].strip() if line.startswith(b"data:") else b""
        if not body or body == b"[DONE]":
            return line
        try:
            ev = json.loads(body)
        except ValueError:
            return line
        before = len(self.dropped)
        ev = self._event(ev)
        return b"data: " + json.dumps(ev, ensure_ascii=False).encode() if len(self.dropped) != before or \
            b"finish_reason" in body else line

    def feed(self, data: bytes) -> bytes:
        self.buf += data
        if self.json_body is None and self.buf.strip():
            self.json_body = self.buf.lstrip().startswith(b"{")
        if self.json_body:
            return b""                  # a JSON body is cut whole at close()
        *lines, self.buf = self.buf.split(b"\n")
        return b"".join(self._line(ln) + b"\n" for ln in lines)

    def close(self) -> bytes:
        rest, self.buf = self.buf, b""
        if self.json_body:
            try:
                rest = json.dumps(self._event(json.loads(rest)), ensure_ascii=False).encode()
            except ValueError:
                pass
        else:
            rest = self._line(rest) if rest else rest
        if self.dropped and self.out is not None:
            self.out.event({"type": "harness.gate", "room": self.room, "passed": len(self.passed),
                            "dropped": len(self.dropped)})
        return rest


# ---------- container: the session ----------
def parse_answer(status: int, data: bytes) -> dict:
    """One chat/completions answer (an SSE stream or a JSON body) -> its id, model, assembled message, finish
    reason, the last usage it gave, and the error it carried."""
    text = data.decode("utf-8", "replace")
    chunks: list[dict] = []
    if "data:" in text[:4096] and not text.lstrip().startswith("{"):
        for line in text.splitlines():
            if line.startswith("data:"):
                body = line[5:].strip()
                if body and body != "[DONE]":
                    try:
                        chunks.append(json.loads(body))
                    except ValueError:
                        pass
    else:
        try:
            chunks.append(json.loads(text))
        except ValueError:
            pass
    r: dict = {"id": None, "model": None, "content": "", "reasoning": "", "tool_calls": [], "finish_reason": None,
               "usage": None, "error": None}
    calls: dict[int, dict] = {}
    for ch in chunks:
        if not isinstance(ch, dict):
            continue
        r["id"] = r["id"] or ch.get("id")
        r["model"] = r["model"] or ch.get("model")
        if isinstance(ch.get("usage"), dict):
            r["usage"] = ch["usage"]    # the last one: Bedrock's final chunk (choices [])
        if ch.get("error") is not None:
            r["error"] = ch["error"]
        for c in ch.get("choices") or []:
            if not isinstance(c, dict):
                continue
            d = c.get("delta") if isinstance(c.get("delta"), dict) else c.get("message") or {}
            r["content"] += d.get("content") or "" if isinstance(d.get("content") or "", str) else ""
            r["reasoning"] += d.get("reasoning_content") or d.get("reasoning") or ""
            for i, t in enumerate(d.get("tool_calls") or []):
                k = t.get("index", i) if isinstance(t, dict) else i
                cur = calls.setdefault(k, {"id": None, "name": "", "arguments": ""})
                f = t.get("function") or {}
                cur["id"] = cur["id"] or t.get("id")
                cur["name"] += f.get("name") or ""
                cur["arguments"] += f.get("arguments") or ""
            r["finish_reason"] = c.get("finish_reason") or r["finish_reason"]
    r["tool_calls"] = [calls[k] for k in sorted(calls)]
    if status != 200 and r["error"] is None:
        r["error"] = text[:2000]
    return r


class Session:
    """The driver's state, shared by the stdout reader, the proxy's threads and the timers."""

    def __init__(self, a, ad: Cli, out: Out):
        self.a, self.ad, self.out = a, ad, out
        self.lock = threading.Lock()
        self.calls, self.cut_by, self.nth = 0, None, None
        self.ids: list[str] = []                # the model's calls, in order (the PreToolUse gate's places)
        self.requests = 0
        self.seen_results: set = set()          # Kimi: tool messages the notice hook has had
        self.given: dict = {}                   # Kimi: tool message -> the notice put into it
        self.local = threading.local()
        self.proc: subprocess.Popen | None = None
        self.env: dict = {}
        self.t0 = time.monotonic()
        self.stoppers: list[threading.Thread] = []

    def cut(self, by: str) -> None:             # the first cap that binds; the reader keeps passing lines on
        with self.lock:
            if self.cut_by:
                return
            self.cut_by = by
        self.out.event({"type": "harness.cut", "by": by, "calls": self.calls, "max_calls": self.a.max_calls,
                        "wall_s": round(time.monotonic() - self.t0, 1)})
        if by == "wall" and self.a.marker:
            budget.write_marker(Path(self.a.marker), self.a.max_wall, time.monotonic() - self.t0,
                                   calls=self.calls)
        t = threading.Thread(target=budget.stop, args=(self.proc,), daemon=True)
        self.stoppers.append(t)
        t.start()

    # the proxy's hooks
    def rewrite(self, path: str, body: bytes) -> bytes:
        self.local.req = {}
        if not path.endswith(CHAT_PATH):
            return body
        if self.cut_by or self.calls >= self.a.max_calls:
            self.cut("calls")           # the CLI went on past the Nth call: no request after it reaches Bedrock
            raise ConnectionResetError("the round's tool calls are used up")
        try:
            req = json.loads(body)
        except ValueError:
            return body
        msgs = req.get("messages") if isinstance(req, dict) else None
        if not isinstance(msgs, list):
            return body
        if self.past_cap(msgs):
            until = time.monotonic() + CATCH_UP        # the reader's count, for the cut's record only
            while self.calls < self.a.max_calls and time.monotonic() < until:
                time.sleep(0.02)
            self.cut("calls")
            raise ConnectionResetError("the round's tool calls are used up")
        self.local.req = {"messages": len(msgs), "tools": len(req.get("tools") or []), "stream": req.get("stream")}
        out = self.notice(req, msgs, body) if self.ad.notices_by_proxy else body
        if NOTICE_MARK.search(out.decode("utf-8", "replace")):      # a notice is in what goes to the model
            self.local.req["notice_in_request"] = True
        return out

    def past_cap(self, msgs: list) -> bool:
        """The request carries the result of the cap's last call: it is the request after the Nth call, even before
        the stdout reader has counted that call (Kimi prints a call only after running it). answered() recorded the
        ids as the proxy passed the answer on, before the CLI ran any, so this does not depend on timing."""
        with self.lock:
            if len(self.ids) < self.a.max_calls:
                return False
            last = self.ids[self.a.max_calls - 1]
            return any(isinstance(m, dict) and m.get("role") == "tool" and str(m.get("tool_call_id")) == last
                       for m in msgs)

    def notice(self, req: dict, msgs: list, body: bytes) -> bytes:
        tools = [m for m in msgs if isinstance(m, dict) and m.get("role") == "tool"]
        keys = [(str(m.get("tool_call_id")), hashlib.sha256(json.dumps(m.get("content"), sort_keys=True)
                                                            .encode()).hexdigest()[:16]) for m in tools]
        new = [k for k in keys if k not in self.seen_results]
        if new:
            want = sum(len(m.get("tool_calls") or []) for m in msgs if isinstance(m, dict) and m.get("role") == "assistant")
            until = time.monotonic() + CATCH_UP
            while self.calls < want and time.monotonic() < until:
                time.sleep(0.02)
            self.seen_results.update(keys)
            name = next((str((c.get("function") or {}).get("name")) for m in reversed(msgs)
                         if isinstance(m, dict) and m.get("role") == "assistant"
                         for c in reversed(m.get("tool_calls") or []) if isinstance(c, dict)), "")
            text = self.run_hook(name)
            if text:
                self.given[new[-1]] = text
                self.out.event({"type": "harness.notice", "tool_call_id": new[-1][0], "calls": self.calls,
                                "text": text})
        changed = False
        for m, k in zip(tools, keys):
            text = self.given.get(k)
            if not text:
                continue
            c = m.get("content")
            if isinstance(c, list):
                m["content"] = [*c, {"type": "text", "text": text}]
            else:
                m["content"] = f"{c or ''}\n\n{text}"
            changed = True
        return json.dumps(req, ensure_ascii=False).encode() if changed else body

    def run_hook(self, tool: str) -> str:
        """`budget.py hook --calls` as a hook would run it: its additionalContext, '' for none."""
        try:
            r = subprocess.run(self.a.hook, shell=True, env=self.env, capture_output=True, text=True,
                               timeout=HOOK_TIMEOUT,
                               input=json.dumps({"hook_event_name": "PostToolUse", "tool_name": tool}))
            ans = json.loads(r.stdout) if r.stdout.strip() else {}
            return str(((ans or {}).get("hookSpecificOutput") or {}).get("additionalContext") or "")
        except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
            return ""

    def tap(self, path: str, status: int, data: bytes) -> None:
        info = getattr(self.local, "req", None) or {}
        self.local.req = {}
        with self.lock:
            self.requests += 1
            n = self.requests
        ev = {"type": "harness.request", "n": n, "path": path, "status": status, **info}
        if path.endswith(CHAT_PATH):
            ev.update(parse_answer(status, data))
            if status == 200 and ev["error"] is None and ev["tool_calls"] and self.agent_request(info):
                self.answered([str(c.get("id")) for c in ev["tool_calls"]])
        else:
            ev["bytes"] = len(data)
        self.out.event(ev)

    def agent_request(self, info: dict) -> bool:
        """A request of the agent's (its tool count), not a CLI's side request."""
        return self.ad.agent_tools is None or info.get("tools") == self.ad.agent_tools

    def answer_filter(self, path: str):
        """The proxy's filter of an answer (Grok, F-41): the model's calls past the round's Nth place are taken out
        before the CLI sees them, so none of them runs (Grok Build's hooks, Kimi's gate, do not run headless)."""
        info = getattr(self.local, "req", None) or {}
        if not path.endswith(CHAT_PATH) or not self.ad.gate_by_proxy or not self.agent_request(info):
            return None
        with self.lock:
            room = self.a.max_calls - len(self.ids)
        return CallGate(room, self.out)

    def answered(self, ids: list[str]) -> None:
        """The model's calls in one answer, as the proxy passed it on (before the CLI runs any; Kimi prints them only
        after): the PreToolUse gate's places (<home>/driver-ids)."""
        with self.lock:
            self.ids += ids
            tmp = self.counted_ids.with_suffix(".tmp")      # replaced whole: a hook never reads half a list
            tmp.write_text("".join(f"{i}\n" for i in self.ids))
            os.replace(tmp, self.counted_ids)

    def count(self, ids: list[str]) -> None:
        before = self.calls
        self.calls += len(ids)
        tmp = self.counted.with_suffix(".tmp")  # replaced whole: a hook never reads a half-written count
        tmp.write_text(str(self.calls))
        os.replace(tmp, self.counted)
        if before < self.a.max_calls <= self.calls and self.nth is None:
            self.nth = ids[self.a.max_calls - before - 1]


def clean_env(base: dict) -> dict:
    return {k: v for k, v in base.items() if not k.startswith(FOREIGN) or k in envvars.SESSION}


def run(a) -> int:
    ad = ADAPTERS[a.scaffold]
    out = Out([*(os.environ.get(k, "") for k in (*proxy.SECRETS, GATEWAY_SECRET)), DUMMY_KEY])
    home = Path(a.home or Path(os.environ.get("HOME") or "/tmp") / f".swefuzz-{a.scaffold}")
    if home.exists():                   # a fresh config dir for every round
        shutil.rmtree(home)
    home.mkdir(parents=True)
    s = Session(a, ad, out)
    # the notice hook (budget.py hook --calls) reads this driver's count and logs each event it sees
    s.counted, hooks = home / "driver-calls", home / "hooks.jsonl"
    s.counted_ids = home / "driver-ids"
    s.counted.write_text("0")
    s.counted_ids.write_text("")
    if a.provider == "bearer":          # a gateway's bearer key (Grok rounds; Kimi on Moonshot): the proxy's only
        if not a.upstream:
            raise SystemExit("chat.py run: --provider bearer needs --upstream")
        creds = proxy.Bearer(os.environ.get(GATEWAY_SECRET, ""))
    else:
        creds = proxy.Creds.from_env()
    env = dict(clean_env(os.environ), SWEFUZZ_CALL_COUNT_DRIVER=str(s.counted),
               SWEFUZZ_CALL_IDS_DRIVER=str(s.counted_ids), SWEFUZZ_CALL_COUNT=str(home / "gate-calls"),
               SWEFUZZ_HOOK_LOG=str(hooks))
    s.env = env
    local_proxy = proxy.start(creds, a.upstream or None, log=lambda x: out.line(x, err=True),
                                rewrite=s.rewrite, tap=s.tap, answer_filter=s.answer_filter)
    base_url = f"http://127.0.0.1:{local_proxy.port}/openai/v1"
    argv, stdin = ad.setup(a, home, base_url, env)
    out.event({"type": "harness.start", "scaffold": ad.name, "argv": argv, "model": a.model, "base_url": base_url,
               "upstream": local_proxy.up.geturl(), "max_calls": a.max_calls, "counted": ad.counted,
               "notices": "proxy" if ad.notices_by_proxy else "hook",
               "gate": "proxy" if ad.gate_by_proxy else "PreToolUse", "cwd": os.getcwd(),
               "cmd_timeout_s": a.cmd_timeout or None, "max_wall_s": a.max_wall or None, "effort": a.effort,
               "provider": a.provider})
    if a.scaffold == "grok":            # what the CLI loads here (config files, compat, trust): no model call
        try:
            r = subprocess.run([argv[0], "inspect"], env=env, capture_output=True, text=True, timeout=60)
            out.event({"type": "harness.grok_inspect", "rc": r.returncode, "text": (r.stdout + r.stderr)[-6000:]})
        except (OSError, subprocess.SubprocessError) as e:
            out.event({"type": "harness.grok_inspect", "rc": None, "text": repr(e)})
    s.t0 = time.monotonic()
    proc = subprocess.Popen(argv, env=env, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                            errors="replace", start_new_session=True)
    s.proc = proc
    if stdin is not None:
        def feed():
            try:
                proc.stdin.write(stdin)
                proc.stdin.close()
            except OSError:
                pass
        threading.Thread(target=feed, daemon=True).start()
    errs = threading.Thread(target=lambda: [out.line(x, err=True) for x in proc.stderr], daemon=True)
    errs.start()
    done = threading.Event()
    if a.cmd_timeout > 0:
        log = Path(os.environ.get("SWEFUZZ_CMD_TIMEOUTS", "/tmp/swefuzz-cmd-timeouts"))
        limit = a.cmd_timeout + CLI_GRACE
        threading.Thread(target=cmd_watch, args=(proc, Path(a.cli), limit, out, done, log, a.hook),
                         daemon=True).start()
    timer = None
    if a.max_wall > 0:
        timer = threading.Timer(a.max_wall, s.cut, args=("wall",))
        timer.daemon = True
        timer.start()
    for line in proc.stdout:
        out.line(line)
        if s.cut_by:
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        ids = ad.calls(ev)
        if ids:
            s.count(ids)
        if s.nth is not None and any(i == s.nth for i, _c, _e in ad.results(ev)):
            s.cut("calls")
    rc = proc.wait()
    done.set()
    if timer is not None:
        timer.cancel()
    for t in s.stoppers:
        t.join()
    errs.join(30)
    local_proxy.shutdown()                    # with the CLI: no request is left to sign
    local_proxy.server_close()
    if a.scaffold == "grok":            # what the CLI sent the model besides the task, kept in the session's /tmp
        keep = Path(os.environ.get("TMPDIR") or "/tmp") / "swefuzz-grok-session"
        for f in sorted(home.glob("sessions/**/*")):
            if f.is_file() and f.name in GROK_KEEP:
                try:
                    dst = keep / f.relative_to(home / "sessions")
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(f, dst)
                except OSError as e:
                    out.line(f"chat.py: keep {f.name}: {e}", err=True)
        size = sum(f.stat().st_size for f in home.rglob("*") if f.is_file() and not f.is_symlink())
        out.event({"type": "harness.grok_home", "bytes": size})
        try:
            shutil.copyfile(home / "config.toml", keep.parent / "swefuzz-grok-config.toml")
        except OSError as e:            # the record's loss, never the round's end event
            out.line(f"chat.py: keep config.toml: {e}", err=True)
    for ln in (hooks.read_text().splitlines() if hooks.is_file() else []):    # what the notice hook saw and said
        try:
            out.event({"type": "harness.hook", **json.loads(ln)})
        except ValueError:
            pass
    out.event({"type": "harness.end", "calls": s.calls, "cut": bool(s.cut_by), "cut_by": s.cut_by, "rc": rc,
               "max_calls": a.max_calls, "requests": s.requests, "wall_s": round(time.monotonic() - s.t0, 1)})
    return 0 if s.cut_by else rc


# ---------- host: the trajectory ----------
def usage_of(u: dict | None) -> dict[str, int] | None:
    """chat/completions usage -> Claude's usage keys. prompt_tokens include the cached ones (and a cache write,
    where one is reported); both are counted apart and priced by the model's row (Kimi's cache columns)."""
    if not isinstance(u, dict):
        return None
    det = u.get("prompt_tokens_details") or {}
    total = int(u.get("prompt_tokens") or 0)
    read = int(det.get("cached_tokens") or 0)
    write = int(det.get("cache_write_tokens") or det.get("cache_creation_tokens") or 0)
    return {"input_tokens": max(total - read - write, 0), "cache_read_input_tokens": read,
            "cache_creation_input_tokens": write, "output_tokens": int(u.get("completion_tokens") or 0)}


def tool_input(args: str) -> dict:
    try:
        v = json.loads(args) if args else {}
    except ValueError:
        return {"_raw_arguments": args}
    return v if isinstance(v, dict) else {"_arguments": v}


def convert(raw: Path, out: Path, model: str, sc: str, pid: str, provider: str = "") -> int:
    """model: the canonical id run.json records (kimi-k3); sc: kimi or grok; pid: the id the CLI ran."""
    from swefuzz import records
    from swefuzz.agents.base import lock as env_lock
    ad, lk = ADAPTERS[sc], env_lock()
    lock = PINS[sc]
    pins = {k: lk.get(k, "?") for k in (f"{lock}_VERSION", f"{lock}_TGZ_SHA256", TREE_KEY[sc], "NODE_VERSION")}
    sid, start, end, cli_end, cli_version = None, {}, {}, None, None
    reqs: list[dict] = []
    results: dict[str, list] = {}
    own_timeouts = watch_timeouts = notices = 0
    cli_usage = None
    for line in raw.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        t = ev.get("type")
        if t == "harness.start":
            start = ev
        elif t == "harness.end":
            end = ev
        elif t == "harness.request":
            if str(ev.get("path") or "").endswith(CHAT_PATH):
                reqs.append(ev)
        elif t == "harness.cmd_timeout":
            watch_timeouts += 1
        elif t == "harness.notice":
            notices += 1
        sid = sid or ad.session_id(ev)
        if t == "system" and ev.get("subtype") == "init":
            cli_version = ev.get("qwen_code_version") or cli_version
        if ev.get("role") == "meta" and t == "system.version":
            cli_version = ev.get("version") or cli_version
        if ad.finished(ev) is not None:
            cli_end = ev
            if t == "result":
                cli_usage = ev.get("usage")
        for i, content, bad in ad.results(ev):
            results.setdefault(i, []).append((content, bad))
        own_timeouts += ad.timeouts(ev)
    events = [{"type": "system", "subtype": "init", "session_id": sid, "model": model, "price_model": pid,
               "scaffold": sc, "cli_version": cli_version or pins[f"{lock}_VERSION"],
               f"{sc}_version": pins[f"{lock}_VERSION"], f"{sc}_tgz_sha256": pins[f"{lock}_TGZ_SHA256"],
               f"{sc}_tree_sha256": pins[TREE_KEY[sc]], "node_version": pins["NODE_VERSION"] if sc == "kimi" else "none",
               "provider": provider or start.get("provider"), "effort": start.get("effort"), "cwd": start.get("cwd"),
               "max_calls": start.get("max_calls"),
               "counted": start.get("counted"), "notices": start.get("notices"),
               "usage_source": "proxy (each request's stream)"}]
    tot = dict.fromkeys(("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens"), 0)
    unpriced, calls, last_text, ids = 0, 0, None, set()
    side, side_usage = 0, dict.fromkeys(tot, 0)
    place, gated = 0, bool(start.get("gate"))
    for r in reqs:
        if ad.agent_tools is not None and r.get("tools") != ad.agent_tools:
            # a CLI's own side request (Grok: its session title, a request with 1 tool `session_title`): billed, so
            # its tokens count, but it is no turn of the agent and its tool call no agent call
            side += 1
            u = usage_of(r.get("usage"))
            for k in tot:
                tot[k] += (u or {}).get(k, 0)
                side_usage[k] += (u or {}).get(k, 0)
            continue
        blocks, res_blocks = [], []
        if r.get("reasoning"):
            blocks.append({"type": "thinking", "thinking": r["reasoning"]})
        if r.get("content"):
            blocks.append({"type": "text", "text": r["content"]})
            if r.get("tools") != 0:
                last_text = r["content"]
        for c in r.get("tool_calls") or []:
            cid = str(c.get("id"))
            uid, k = cid, 1
            while uid in ids:           # a CLI's ids may repeat across requests; Claude's never do
                k += 1
                uid = f"{cid}#{k}"
            ids.add(uid)
            name = str(c.get("name") or "?")
            blocks.append({"type": "tool_use", "id": uid, "name": ad.tool_names.get(name, name),
                           "input": tool_input(c.get("arguments") or "")})
            got = results.get(cid) or []
            content = None
            if got:
                content, bad = got.pop(0)
                res_blocks.append({"type": "tool_result", "tool_use_id": uid, "content": content, "is_error": bad})
            place += 1                  # a call the gate refused, or at a place past N (gated rounds), never ran
            calls += budget.DENIED not in json.dumps(content, ensure_ascii=False) and (
                not gated or place <= int(start.get("max_calls") or place))
        mid = str(r.get("id") or f"{sc}_req_{r.get('n')}")
        while mid in ids:
            mid += f"_{r.get('n')}"
        ids.add(mid)
        msg = {"id": mid, "type": "message", "role": "assistant", "model": pid, "content": blocks,
               "stop_reason": r.get("finish_reason")}
        u = usage_of(r.get("usage"))
        if u:
            msg["usage"] = u
            for k in tot:
                tot[k] += u[k]
        else:
            unpriced += 1
        events.append({"type": "assistant", "message": msg, "session_id": sid, "http_status": r.get("status"),
                       "served_model": r.get("model")})
        if res_blocks:
            events.append({"type": "user", "message": {"role": "user", "content": res_blocks}, "session_id": sid})
    cost = None
    try:
        cost = records.price_usage(pid, {"input_tokens": tot["input_tokens"],
                                                  "output_tokens": tot["output_tokens"],
                                                  "cache_read_input_tokens": tot["cache_read_input_tokens"],
                                                  "cache_write_unsplit": tot["cache_creation_input_tokens"]})
    except records.UnknownModelError:
        pass
    cut, by = bool(end.get("cut")), end.get("cut_by") or ("calls" if end.get("cut") else None)
    ok = not cut and end.get("rc") == 0 and cli_end is not None and ad.finished(cli_end) is True
    last = reqs[-1] if reqs else None
    failed = None
    if last is not None and (last.get("status") != 200 or last.get("error") is not None
                             or last.get("finish_reason") == "content_filter"):
        err = last.get("error")
        msg = (err.get("message") or err.get("code")) if isinstance(err, dict) else err
        failed = (f"{last.get('status')} {msg}" if last.get("status") != 200 else
                  str(msg) if msg else f"finish_reason {last.get('finish_reason')}")
    res = {"type": "result", "subtype": "error_max_turns" if by == "calls" else "success" if ok else "error_during_execution",
           "is_error": not ok, "num_turns": len(reqs), "session_id": sid,
           "duration_ms": int(float(end.get("wall_s") or 0) * 1000), "result": last_text or "",
           "usage": tot, "total_cost_usd": round(cost, 6) if cost is not None else None,
           "modelUsage": {pid: {"inputTokens": tot["input_tokens"], "outputTokens": tot["output_tokens"],
                                "cacheReadInputTokens": tot["cache_read_input_tokens"],
                                "cacheCreationInputTokens": tot["cache_creation_input_tokens"],
                                "costUSD": round(cost, 6) if cost is not None else None}} if reqs else {},
           "scaffold": sc, "tool_calls": calls, "driver_calls": end.get("calls"), "max_calls": end.get("max_calls"),
           "cut": cut, "cut_by": by, "cmd_timeouts": own_timeouts + watch_timeouts,
           "cmd_timeouts_cli": own_timeouts, "cmd_timeouts_watch": watch_timeouts, "notices_injected": notices,
           "cli_rc": end.get("rc"), "requests_without_usage": unpriced}
    if side:
        res.update(side_requests=side, side_usage=side_usage)
    if cli_usage is not None:
        res["cli_usage"] = cli_usage    # the CLI's own sum: the check on the proxy's
    if not ok and not cut and failed:   # the provider ended the round: budget.ended's `provider`
        res["terminal_reason"] = "api_error"
        res["result"] = failed if failed.lstrip().startswith(budget.API_ERROR) else f"{budget.API_ERROR} {failed}"
        if last.get("status") == 429 or RATE_LIMIT.search(failed):
            events.append({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "source": sc,
                                                                           "message": failed}})
    events.append(res)
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events), encoding="utf-8")
    os.replace(tmp, out)
    if calls and not any(e["message"].get("usage") for e in events if e.get("type") == "assistant"):
        print(f"chat.py: {raw.name}: {calls} tool calls and no usage at all: the round's cost is unknown",
              file=sys.stderr)
        return 2
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--scaffold", choices=sorted(ADAPTERS), required=True)
    for k in ("model", "task", "hook"):
        r.add_argument(f"--{k}", required=True)
    r.add_argument("--max-calls", type=int, required=True)
    r.add_argument("--node", default="/opt/node", help="node's dir (bin/node)")
    r.add_argument("--cli", required=True, help="the CLI's install dir")
    r.add_argument("--home", default=None, help="the CLI's config dir, made afresh (default $HOME/.swefuzz-<scaffold>)")
    r.add_argument("--provider", choices=("sigv4", "bearer"), default="sigv4",
                   help="bearer: a gateway's key from $SWEFUZZ_GATEWAY_KEY, --upstream the gateway")
    r.add_argument("--upstream", default=None, help="the proxy's upstream (default Bedrock's in $AWS_REGION)")
    r.add_argument("--effort", default=EFFORT, help="grok: Grok Build's --effort; kimi: recorded only (no flag)")
    r.add_argument("--cmd-timeout", type=float, default=0, help="s a command may run (0: no limit)")
    r.add_argument("--max-wall", type=float, default=0, help="s the round may run (0: no limit)")
    r.add_argument("--marker", default=None, help="the wall cap's record when --max-wall stops the round")
    v = sub.add_parser("convert")
    v.add_argument("raw", type=Path)
    v.add_argument("out", type=Path)
    v.add_argument("--scaffold", choices=sorted(ADAPTERS), required=True)
    v.add_argument("--model", required=True)
    v.add_argument("--provider-model", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "run":
        if a.max_calls < 1:
            raise SystemExit("max-calls must be positive")
        return run(a)
    return convert(a.raw, a.out, a.model, a.scaffold, a.provider_model)


if __name__ == "__main__":
    raise SystemExit(main())
