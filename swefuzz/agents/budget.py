#!/usr/bin/env python3
"""The round's budget (F-39..F-42): 100 tool calls, 10 minutes a command, 2 hours a round, the same for every agent
CLI, with notices at 15 and 5 calls left.

Hooks (run inside the session container; stdlib only):

    budget.py hook --cap      Claude Code's PreToolUse / PostToolUse / PostToolUseFailure hook: a call counts when its
                              PreToolUse admits it (under a lock, F-40); a call past the Nth is refused (DENIED) and
                              never runs; the Nth's Post hook ends the session; notices at 15 and 5 left.
    budget.py hook --calls    the Codex, Kimi and Grok drivers' hook: on PreToolUse the gate (a call past the Nth is
                              refused), on PostToolUse the notices from the driver's own count (F-42).

Wall cap and the round's end:

    budget.py run --wall S --marker FILE -- CMD...   CMD in its own process group; after S seconds SIGINT, TERM, KILL;
                                                      FILE records the wall cap
    budget.py ended TRAJ [--marker FILE]              "<ended> <calls>": wall, calls, max_turns, provider, agent,
                                                      error or none (F-37, F-38)
    budget.py tools TRAJ                              the round's tool calls by tool, "Bash 20, Read 4"
    budget.py reason TRAJ                             the result text on one line (what a provider end quotes)

Environment of the hooks: SWEFUZZ_MAX_CALLS (N), SWEFUZZ_CALL_COUNT (the gate's count, default
/tmp/turn-calls), SWEFUZZ_TURN_STATE (notices given), SWEFUZZ_CALL_COUNT_DRIVER (a driver's count),
SWEFUZZ_CALL_IDS_DRIVER (Kimi: the model's call ids in order), SWEFUZZ_CALLS_UNGATED (Codex: calls the gate
does not see), SWEFUZZ_CMD_TIMEOUTS / SWEFUZZ_CMD_TIMEOUT_S (commands a driver stopped),
SWEFUZZ_HOOK_LOG (one line per hook event).
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Budget:
    """One round's (and one targeted unit's) budget: the paper's values are the defaults (Protocol)."""
    calls: int = 100
    cmd_timeout: int = 600
    round_wall: int = 7200

    def id(self) -> str:
        """What run.json records ("calls cmd=600s round=7200s"): a run's rounds are all of one budget (F-36)."""
        return f"calls cmd={self.cmd_timeout}s round={self.round_wall}s"

    def max_turns(self) -> int:
        """Claude Code's --max-turns: a safety value well above the call cap (a turn holds at least one call)."""
        return 4 * self.calls


# ---------- the call cap and the notices ----------
CALL_MARKS = {
    15: "{left} of {total} tool calls are left in this round. Finish the tests you are on and make sure the "
        "suite passes.",
    5: "{left} tool calls are left. Stop adding tests now and write the closing summary.",
}
# the reason claude shows for the refused call (it starts with DENIED)
STOP = "the round's tool calls are used up ({total} of {total})"
TIMEOUT_NOTE = "A command ran longer than {minutes} minutes and was stopped."


# codex's tool_name for the calls the codex driver's is_call counts toward the cut (F-39): an exec_command, an
# apply_patch, an update_plan, a web search (off) and an MCP tool (mcp__<server>__<tool>; none configured); not the
# code-mode `exec` script around them (its exec_commands and apply_patches are the calls)
CALL_TOOLS = {"Bash", "apply_patch", "update_plan", "web_search"}
MCP_PREFIX = "mcp__"
IDS_WAIT = 5.0                         # s a chat scaffold's gate waits for the driver to have its call
GATED_TOOLS = {"Bash", "apply_patch"}  # codex's calls whose PreToolUse the gate counts (and an MCP tool's)


def calls_used(counter: Path, add: int = 1) -> int:
    """The count with this call (add 0: the count so far)."""
    with open(counter, "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        fh.seek(0)
        n = int(fh.read().strip() or 0) + add
        if add:
            fh.seek(0)
            fh.truncate()
            fh.write(str(n))
    return n


def admitted_file(counter: Path) -> Path:
    """Beside the count: one line "<call id> <its number>" per call a PreToolUse admitted."""
    return counter.with_name(counter.name + ".admitted")


def admit(counter: Path, total: int, call_id: str = "") -> int:
    """PreToolUse: the call's number when the round has room for it (counted now), 0 when it has none (refuse it).
    Read, compared and written under the counter's lock: parallel hooks never pass the same last place."""
    with open(counter, "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        fh.seek(0)
        n = int(fh.read().strip() or 0)
        if n >= total:
            return 0
        fh.seek(0)
        fh.truncate()
        fh.write(str(n + 1))
        fh.flush()
        if call_id:
            with open(admitted_file(counter), "a") as ids:
                ids.write(f"{call_id} {n + 1}\n")
    return n + 1


def called(counter: Path, call_id: str = "") -> int:
    """Post: the number the call's PreToolUse admitted it as (claude gives both hooks the call's tool_use_id); a call
    none admitted (a PreToolUse that failed or timed out, no id) is counted here."""
    with open(counter, "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        ids = admitted_file(counter)
        if call_id and ids.is_file():
            for line in ids.read_text().splitlines():
                k, _, n = line.rpartition(" ")
                if k == call_id and n.isdigit():
                    return int(n)
        fh.seek(0)
        n = int(fh.read().strip() or 0) + 1
        fh.seek(0)
        fh.truncate()
        fh.write(str(n))
    return n


def driver_place(ids_file: Path, call_ids: list[str], wait: float = IDS_WAIT) -> int:
    """The call's place (from 1) among the model's calls the chat driver listed, 0 when it has not listed it in
    `wait` s."""
    until = time.monotonic() + wait
    while True:
        try:
            ids = ids_file.read_text().split("\n")
        except OSError:
            ids = []
        for i in range(len(ids) - 1, -1, -1):          # the latest: a CLI's ids may repeat across answers
            if ids[i] and ids[i] in call_ids:
                return i + 1
        if time.monotonic() >= until:
            return 0
        time.sleep(0.02)


def gate(data: dict, total: int) -> None:
    """--calls on PreToolUse: deny for a call past the Nth, nothing for one that may run."""
    name = str(data.get("tool_name") or "")
    counter = Path(os.environ.get("SWEFUZZ_CALL_COUNT", "/tmp/turn-calls"))
    ids_file = os.environ.get("SWEFUZZ_CALL_IDS_DRIVER", "")
    if ids_file:
        cids = [str(data[k]) for k in ("tool_call_id", "tool_use_id") if data.get(k)]     # Kimi: tool_call_id; either key is read
        place = driver_place(Path(ids_file), cids)
        room = place <= total if place else driver_count(Path(os.environ.get("SWEFUZZ_CALL_COUNT_DRIVER") or
                                                              "/nonexistent")) < total
        if room and admit(counter, total, cids[0] if cids else ""):
            return
    elif name in GATED_TOOLS or name.startswith(MCP_PREFIX):
        ungated = os.environ.get("SWEFUZZ_CALLS_UNGATED", "")
        if admit(counter, total - (driver_count(Path(ungated)) if ungated else 0), str(data.get("tool_use_id") or "")):
            return
    else:
        return
    why = STOP.format(total=total)
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": why}}))
    with open(counter.with_name(counter.name + ".refused"), "a") as fh:
        fh.write(name + "\n")
    hook_log(data, name, total, why)


def notice(left: int, total: int, marks: dict[int, str]) -> str | None:
    state = Path(os.environ.get("SWEFUZZ_TURN_STATE", "/tmp/turn-notices"))
    with open(state, "a+") as fh:       # locked: parallel calls' hooks could give one notice twice
        fcntl.flock(fh, fcntl.LOCK_EX)
        fh.seek(0)
        given = set(fh.read().split())
        due = [m for m in sorted(marks) if left <= m and str(m) not in given]
        if not due:
            return None
        mark = due[0]                   # the tightest one; a skipped wider notice is not worth a second message
        fh.seek(0)
        fh.truncate()
        fh.write(" ".join(sorted(given | {str(m) for m in marks if m >= mark})))
    return marks[mark].format(left=max(left, 0), total=total)


def timeouts_new() -> int:
    """Commands the codex driver stopped at the per-command limit since the last call of this hook."""
    log = Path(os.environ.get("SWEFUZZ_CMD_TIMEOUTS", "/tmp/swefuzz-cmd-timeouts"))
    if not log.is_file():
        return 0
    seen = Path(str(log) + ".told")
    n = len(log.read_text().splitlines())
    told = int(seen.read_text().strip() or 0) if seen.is_file() else 0
    if n > told:
        seen.write_text(str(n))
    return max(n - told, 0)


def driver_count(path: Path) -> int:
    """The calls the session's driver has counted so far (the driver writes the number; 0 before the first)."""
    try:
        return int(path.read_text().strip() or 0)
    except (OSError, ValueError):
        return 0


def hook_log(data: dict, name: str, used: int, msg: str | None) -> None:
    """One line per hook event in SWEFUZZ_HOOK_LOG (the driver copies it into the round's record), so
    the record shows which notices the agent was given and at which call."""
    log = os.environ.get("SWEFUZZ_HOOK_LOG", "")
    if log:
        with open(log, "a") as fh:
            fh.write(json.dumps({"event": data.get("hook_event_name") or "PostToolUse", "tool": name, "calls": used,
                                 "notice": msg or ""}) + "\n")


def answer(event: str, context: list[str], **more) -> None:
    out = dict(more)
    if context:
        out["hookSpecificOutput"] = {"hookEventName": event, "additionalContext": " ".join(context)}
    if out:
        print(json.dumps(out))


def cap(data: dict, total: int) -> None:
    event = data.get("hook_event_name") or "PostToolUse"
    counter = Path(os.environ.get("SWEFUZZ_CALL_COUNT", "/tmp/turn-calls"))
    call_id = str(data.get("tool_use_id") or "")
    if event == "PreToolUse":
        if not admit(counter, total, call_id):
            why = STOP.format(total=total)
            print(json.dumps({"continue": False, "stopReason": why, "hookSpecificOutput": {
                "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": why}}))
        return
    used = called(counter, call_id)
    msg = notice(total - used, total, CALL_MARKS)
    stop = {"continue": False, "stopReason": STOP.format(total=total)} if used >= total else {}
    answer(event, [msg] if msg else [], **stop)


def hook_main(argv: list[str]) -> int:
    """`budget.py hook --cap|--calls`: one hook event on stdin."""
    mode = "cap" if "--cap" in argv else "calls" if "--calls" in argv else ""
    try:
        total = int(os.environ.get("SWEFUZZ_MAX_CALLS", "0") or 0)
        if total <= 0 or not mode:
            return 0
        data = json.load(sys.stdin)
        if mode == "cap":
            cap(data, total)
            return 0
        if data.get("hook_event_name") == "PreToolUse":
            gate(data, total)
            return 0
        name = str(data.get("tool_name") or "")
        # in Codex's code mode the model's only tool is `exec` (its commands run inside it), so with a driver's count
        # every hook event reads that count, whatever the tool's name
        driver = os.environ.get("SWEFUZZ_CALL_COUNT_DRIVER", "")
        if not driver and name not in CALL_TOOLS and not name.startswith(MCP_PREFIX):
            return 0
        context = []
        if timeouts_new():
            minutes = f"{float(os.environ.get('SWEFUZZ_CMD_TIMEOUT_S') or 600) / 60:g}"
            context.append(TIMEOUT_NOTE.format(minutes=minutes))
        used = driver_count(Path(driver)) if driver else calls_used(
            Path(os.environ.get("SWEFUZZ_CALL_COUNT", "/tmp/turn-calls")))
        msg = notice(total - used, total, CALL_MARKS)
        answer("PostToolUse", context + ([msg] if msg else []))        # first: a failed log loses no notice
        hook_log(data, name, used, msg)
    except Exception:                       # a hook must never stop the chat
        return 0
    return 0


# ---------- the wall cap and the round's end ----------
STOP_WAIT = 10.0                       # s after SIGINT before TERM, and after TERM before KILL
# `hook --cap`'s reason for the call it refuses past the cap: that call never ran and is not counted
DENIED = "the round's tool calls are used up"
API_ERROR = "API Error:"               # claude's text for a request the provider refused or failed (result and message)
KINDS = ("wall", "calls", "max_turns", "provider", "agent", "error", "none")   # ended's, for the codex driver too


def stop(proc: subprocess.Popen, wait: float = STOP_WAIT) -> None:
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            return
        try:
            proc.wait(wait)
            return
        except subprocess.TimeoutExpired:
            continue


def write_marker(marker: Path, wall: float, elapsed: float, **more) -> None:
    rec = {"cap": "wall", "wall_s": wall, "elapsed_s": round(elapsed, 1),
           "at": time.strftime("%Y-%m-%dT%H:%M:%S"), **more}
    marker.write_text(json.dumps(rec) + "\n")


def run(wall: float, marker: Path, cmd: list[str]) -> int:
    t0 = time.monotonic()
    proc = subprocess.Popen(cmd, start_new_session=True)

    def forward(sig, _frame):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            pass
    for s in (signal.SIGINT, signal.SIGTERM):
        signal.signal(s, forward)
    try:
        return proc.wait(wall)
    except subprocess.TimeoutExpired:
        pass
    write_marker(marker, wall, time.monotonic() - t0, pid=proc.pid)
    print(f"budget.py: the round's {wall:g} s are up; stopping the session", file=sys.stderr, flush=True)
    stop(proc)
    proc.wait()
    return 0


def read(traj: Path) -> tuple[dict, set, dict | None, bool]:
    """The trajectory's tool uses (id -> name), the ids of those refused past the cap, its result event, and whether
    its last assistant message is an API error."""
    uses, denied, result, api_error = {}, set(), None, False
    try:
        lines = traj.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        content = (ev.get("message") or {}).get("content") if isinstance(ev.get("message"), dict) else None
        for b in content if isinstance(content, list) else []:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                uses[b.get("id")] = str(b.get("name") or "?")
            elif b.get("type") == "tool_result" and DENIED in json.dumps(b.get("content"), ensure_ascii=False):
                denied.add(b.get("tool_use_id"))
        if ev.get("type") == "assistant":
            api_error = ev.get("is_api_error_message") is True
        if ev.get("type") == "result":
            result = ev
    return uses, denied, result, api_error


def provider_ended(result: dict, api_error: bool) -> bool:
    text = result.get("result")
    return (result.get("terminal_reason") == "api_error" or result.get("api_error_status") is not None
            or (isinstance(text, str) and text.lstrip().startswith(API_ERROR)) or api_error)


def ended(traj: Path, marker: Path | None) -> tuple[str, int]:
    uses, denied, result, api_error = read(traj)
    calls = int(result["tool_calls"]) if isinstance((result or {}).get("tool_calls"), int) else len(set(uses) - denied)
    if (marker is not None and marker.is_file()) or (result or {}).get("cut_by") == "wall":
        return "wall", calls
    if result is None:
        return "none", calls
    if result.get("terminal_reason") == "hook_stopped" or result.get("cut"):
        return "calls", calls
    if result.get("subtype") == "error_max_turns":
        return "max_turns", calls
    if provider_ended(result, api_error):
        return "provider", calls
    return ("agent" if result.get("subtype") == "success" else "error"), calls


def by_tool(traj: Path) -> list[tuple[str, int]]:
    uses, denied, _, _ = read(traj)
    n: dict[str, int] = {}
    for i, name in uses.items():
        if i not in denied:
            n[name] = n.get(name, 0) + 1
    return sorted(n.items(), key=lambda kv: (-kv[1], kv[0]))


def reason(traj: Path) -> str:
    _, _, result, _ = read(traj)
    return " ".join(str((result or {}).get("result") or "no result text").split())[:200]


def cap_main(argv: list[str]) -> int:
    """`budget.py run|ended|tools|reason`."""
    cmd: list[str] = []
    if "--" in argv:
        i = argv.index("--")
        argv, cmd = argv[:i], argv[i + 1:]
    ap = argparse.ArgumentParser(prog="budget.py", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--wall", type=float, required=True)
    r.add_argument("--marker", type=Path, required=True)
    e = sub.add_parser("ended")
    e.add_argument("traj", type=Path)
    e.add_argument("--marker", type=Path)
    sub.add_parser("tools").add_argument("traj", type=Path)
    sub.add_parser("reason").add_argument("traj", type=Path)
    a = ap.parse_args(argv)
    if a.cmd == "run":
        if not cmd or a.wall <= 0:
            ap.error("run needs --wall > 0 and -- <command>")
        return run(a.wall, a.marker, cmd)
    if a.cmd == "reason":
        print(reason(a.traj))
        return 0
    if a.cmd == "tools":
        print(", ".join(f"{k} {v}" for k, v in by_tool(a.traj)) or "none")
        return 0
    print(*ended(a.traj, a.marker))
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["hook"]:
        return hook_main(argv[1:])
    return cap_main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
