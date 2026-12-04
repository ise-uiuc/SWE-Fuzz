"""A stand-in for `claude -p` in a session container: the stream-json trajectory a session writes, and an agent
that writes files under the job's out/ (FakeSandbox.session's script)."""
import json
import re
from pathlib import Path


def trajectory(*, subtype="success", is_error=False, result="done", turns=3, cost=0.5, session="sess-1",
               ids=("msg_01abc",), synthetic=None) -> str:
    """One session: init, the assistant's messages (ids), then a result event (none when subtype is None; then the
    CLI's synthetic "API Error" message when synthetic is given)."""
    ev = [{"type": "system", "subtype": "init", "session_id": session, "model": "claude-sonnet-5-5"}]
    ev += [{"type": "assistant", "message": {"id": i, "model": "claude-sonnet-5-5",
                                             "content": [{"type": "text", "text": "working"}]}} for i in ids]
    if synthetic:
        ev.append({"type": "assistant", "message": {"id": "x", "model": "<synthetic>",
                                                    "content": [{"type": "text", "text": synthetic}]}})
    if subtype:
        ev.append({"type": "result", "subtype": subtype, "is_error": is_error, "result": result, "num_turns": turns,
                   "total_cost_usd": cost, "session_id": session})
    return "".join(json.dumps(e) + "\n" for e in ev)


def prompt_of(call) -> str:
    cmd = call["cmd"]
    return cmd[cmd.index("-p") + 1]


def batch_rows(text: str) -> list[str]:
    """The queue dir names of a batch's cluster rows, as the triage model reads them."""
    return [Path(p).name for p in re.findall(r"^\| (?:\d+ \| )?`([^`]+)`", text, re.M)]


def max_turns(call) -> int:
    cmd = call["cmd"]
    return int(cmd[cmd.index("--max-turns") + 1])


def job_dir(call) -> Path:
    return Path(call["suite"]).parent
