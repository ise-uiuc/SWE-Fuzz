#!PYTHON
import json, os, re, signal, subprocess, sys, time
signal.signal(signal.SIGINT, lambda *a: sys.exit(130))
argv = sys.argv[1:]
if argv[:2] == ["debug", "models"]:
    print(json.dumps({"models": [{"slug": "gpt-6.1-sol", "multi_agent_version": "v2"}]}))
    sys.exit(0)
hook = next(json.loads(re.search(r'command=("(?:[^"\\]|\\.)*")', v)[1]) for v in argv if v.startswith("hooks.PostToolUse="))
pre = next((json.loads(re.search(r'command=("(?:[^"\\]|\\.)*")', v)[1]) for v in argv if v.startswith("hooks.PreToolUse=")),
           None)
def admitted(tool_id):                  # codex's PreToolUse: a deny and the call never runs (no item)
    if not pre:
        return True
    h = subprocess.run(pre, shell=True, capture_output=True, text=True, input=json.dumps(
        {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_use_id": tool_id}))
    ans = (json.loads(h.stdout) if h.stdout.strip() else {}).get("hookSpecificOutput") or {}
    return ans.get("permissionDecision") != "deny"
with open(os.environ["FAKE_ARGV"], "w") as f:
    json.dump(argv, f)
with open(os.environ["FAKE_ARGV"] + ".env", "w") as f:
    json.dump(sorted(os.environ), f)
if os.environ.get("FAKE_POST"):         # one request to the provider's base_url, as codex sends it (bedrock: the proxy)
    import http.client, urllib.parse
    base = urllib.parse.urlsplit(next(v.split("=", 1)[1] for v in argv if re.match(r"model_providers\.[\w-]+\.base_url=", v)))
    c = http.client.HTTPConnection(base.hostname, base.port, timeout=30)
    c.request("POST", base.path + "/responses", body=b'{"model": "m", "stream": true}',
              headers={"Content-Type": "application/json", "Authorization": "Bearer none"})
    r = c.getresponse()
    with open(os.environ["FAKE_POST"], "w") as f:
        json.dump([r.status, r.read().decode()], f)
def out(ev):
    print(json.dumps(ev), flush=True)
def trace(ev):
    print("2026-01-01T00:00:00.000000Z TRACE codex_api::sse::responses: SSE event: " + json.dumps(ev), file=sys.stderr, flush=True)
USAGE = {"input_tokens": 1000, "input_tokens_details": {"cached_tokens": 800}, "output_tokens": 50}
out({"type": "thread.started", "thread_id": "01a14357-771c-7e03-af91-c8e8a2b06618"})
out({"type": "turn.started"})
n, slow = int(os.environ["FAKE_CALLS"]), os.environ.get("FAKE_SLOW", "")
plan = {"id": "item_plan", "type": "todo_list", "items": [{"text": "write tests", "completed": False}]}
for i in range(1, n + 1):
    trace({"type": "response.created", "response": {"id": f"resp_{i}", "model": "gpt-6.1-sol"}})
    if os.environ.get("FAKE_PLAN"):     # an update_plan before each command: codex's one todo_list, started, updated
        out({"type": "item.started" if i == 1 else "item.updated", "item": plan})
    if str(i) == os.environ.get("FAKE_RETRY"):      # a stream retry codex recovers from: no end of the turn
        out({"type": "error", "message": "Reconnecting... 1/5 (stream disconnected before completion)"})
    trace({"type": "response.output_item.done", "item": {"type": "function_call", "name": "exec_command",
                                                         "call_id": f"call_{i}", "encrypted_content": "x"}})
    cmd = "sleep 60" if str(i) == slow else os.environ.get("FAKE_CMD", "echo {i}").replace("{i}", str(i))
    item = {"id": f"item_{i}", "type": "command_execution", "command": f"/usr/bin/bash -lc {cmd!r}",
            "aggregated_output": "", "exit_code": None, "status": "in_progress"}
    if not admitted(f"exec-{i}"):
        continue
    out({"type": "item.started", "item": item})
    r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True)
    out({"type": "item.completed", "item": dict(item, aggregated_output=r.stdout, exit_code=r.returncode,
                                               status="completed" if r.returncode == 0 else "failed")})
    trace({"type": "response.completed", "response": {"id": f"resp_{i}", "model": "gpt-6.1-sol", "usage": USAGE,
                                                      "status": "completed"}})
    h = subprocess.run(hook, shell=True, capture_output=True, text=True,
                       input=json.dumps({"hook_event_name": "PostToolUse", "tool_name": "Bash", "transcript_path": None}))
    with open(os.environ["FAKE_HOOKS"], "a") as f:
        f.write(json.dumps({"call": i, "answer": h.stdout.strip()}) + "\n")
    time.sleep(float(os.environ.get("FAKE_DELAY", "0")))
if os.environ.get("FAKE_PAR"):          # one `exec` script's k commands at once (Promise.all), each hook first;
    k, procs = int(os.environ["FAKE_PAR"]), []   # FAKE_PAR_NOITEMS: codex gave the script up, its items never come
    trace({"type": "response.created", "response": {"id": "resp_par", "model": "gpt-6.1-sol"}})
    gates = [subprocess.Popen(pre, shell=True, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
             if pre else None for _ in range(k)]
    oks = [True if g is None else ((json.loads(o) if (o := g.communicate(json.dumps(
        {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_use_id": f"exec-p{j}"}))[0]).strip() else {})
        .get("hookSpecificOutput") or {}).get("permissionDecision") != "deny" for j, g in enumerate(gates, 1)]
    for j, ok in enumerate(oks, 1):
        if ok:
            cmd = os.environ.get("FAKE_CMD", "echo {i}").replace("{i}", f"p{j}")
            item = {"id": f"item_p{j}", "type": "command_execution", "command": cmd, "aggregated_output": "",
                    "exit_code": None, "status": "in_progress"}
            if not os.environ.get("FAKE_PAR_NOITEMS"):
                out({"type": "item.started", "item": item})
            procs.append((item, subprocess.Popen(["bash", "-c", cmd])))
    for item, p in procs:
        p.wait()
        if not os.environ.get("FAKE_PAR_NOITEMS"):
            out({"type": "item.completed", "item": dict(item, exit_code=p.returncode, status="completed")})
    time.sleep(float(os.environ.get("FAKE_TAIL", "0")))
if os.environ.get("FAKE_EXTRA"):        # codex's other tool items, and a warning item that is no call
    out({"type": "item.completed", "item": {"id": "item_warn", "type": "error", "message": "a warning"}})
    mcp = {"id": "item_mcp", "type": "mcp_tool_call", "server": "fs", "tool": "read", "arguments": {}, "status": "in_progress"}
    out({"type": "item.started", "item": mcp})
    out({"type": "item.completed", "item": dict(mcp, status="completed")})
    out({"type": "item.completed", "item": {"id": "item_web", "type": "web_search", "query": "toy"}})
trace({"type": "response.created", "response": {"id": "resp_last", "model": "gpt-6.1-sol"}})
if os.environ.get("FAKE_FAIL"):         # the provider refuses the next response (a content filter): the turn fails
    trace({"type": "response.incomplete", "response": {"id": "resp_last", "model": "gpt-6.1-sol", "status": "incomplete",
                                                       "incomplete_details": {"reason": "content_filter"}}})
    out({"type": "error", "message": os.environ["FAKE_FAIL"]})
    out({"type": "turn.failed", "error": {"message": os.environ["FAKE_FAIL"]}})
    sys.exit(1)
out({"type": "item.completed", "item": {"id": "item_last", "type": "agent_message", "text": "Summary: done."}})
if os.environ.get("FAKE_PLAN"):
    out({"type": "item.completed", "item": dict(plan, items=[{"text": "write tests", "completed": True}])})
trace({"type": "response.completed", "response": {"id": "resp_last", "model": "gpt-6.1-sol", "usage": USAGE}})
out({"type": "turn.completed", "usage": {"input_tokens": 1000 * (n + 1), "cached_input_tokens": 800 * (n + 1),
                                         "cache_write_input_tokens": 0, "output_tokens": 50 * (n + 1),
                                         "reasoning_output_tokens": 0}})
