#!PYTHON
import json, os, re, signal, subprocess, sys, time, urllib.error, urllib.request
argv = sys.argv[1:]
kimi = "kimi" in argv[0]
grok = sys.argv[0].endswith("/grok")
LOG = os.environ.get("FAKE_LOG")
def note(**k):
    if LOG:
        with open(LOG, "a") as fh:
            fh.write(json.dumps(k) + "\n")
def say(ev):
    print(json.dumps(ev), flush=True)
if os.environ.get("FAKE_IGNORE_INT"):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
if kimi:
    home = os.environ["KIMI_CODE_HOME"]
    conf = open(os.path.join(home, "config.toml")).read()
    base = json.loads(re.search(r"^base_url = (.*)$", conf, re.M)[1])
    key = json.loads(re.search(r"^api_key = (.*)$", conf, re.M)[1])
    model = json.loads(re.search(r"^model = (.*)$", conf, re.M)[1])
    i = argv.index("-p")
    task = open(os.environ["SWEFUZZ_KIMI_TASK"]).read() if argv[i + 1] == "@swefuzz-task@" else argv[i + 1]
    tools, hook = ["Bash", "Read", "Write", "Edit", "Glob", "Grep"], None
    m = re.search(r'^\[\[hooks\]\]\nevent = "PreToolUse"\ncommand = (.*)$', conf, re.M)
    pre = json.loads(m[1]) if m else None
    say({"role": "meta", "type": "system.version", "version": "2.2.0"})
elif grok:                              # Grok Build: its config.toml's custom model, the task from --prompt-file
    conf = open(os.path.join(os.environ["GROK_HOME"], "config.toml")).read()
    base = json.loads(re.search(r"^base_url = (.*)$", conf, re.M)[1])
    key = os.environ[json.loads(re.search(r"^env_key = (.*)$", conf, re.M)[1])]
    model = json.loads(re.search(r"^model = (.*)$", conf, re.M)[1])
    task = open(argv[argv.index("--prompt-file") + 1]).read()
    hook, pre = None, None                # its hooks do not run headless: the proxy gives notices and the gate
    tools = ["run_terminal_cmd", "read_file", "write", "search_replace", "list_dir", "grep"]
    say({"type": "system", "subtype": "init", "session_id": "s-qwen"})
else:
    base, key = argv[argv.index("--openai-base-url") + 1], argv[argv.index("--openai-api-key") + 1]
    model = argv[argv.index("-m") + 1]
    task = sys.stdin.read()
    st = json.load(open(os.environ["QWEN_CODE_SYSTEM_SETTINGS_PATH"]))
    hook = st["hooks"]["PostToolUse"][0]["hooks"][0]["command"]
    pre = st["hooks"]["PreToolUse"][0]["hooks"][0]["command"] if st["hooks"].get("PreToolUse") else None
    tools = ["run_shell_command", "read_file", "write_file", "edit", "glob", "grep_search"]
    say({"type": "system", "subtype": "init", "session_id": "s-qwen", "qwen_code_version": "0.25.2"})
note(argv=argv, names=sorted(os.environ), task=task, cwd=os.getcwd())
msgs = [{"role": "system", "content": "the CLI's own"}, {"role": "user", "content": task}]
own = float(os.environ.get("FAKE_OWN_TIMEOUT") or 0) or None
def end(ok, why=""):
    if kimi:
        if ok:
            say({"role": "meta", "type": "session.resume_hint", "session_id": "s-kimi"})
        else:
            print(f"error: {why}", file=sys.stderr)
    else:
        say({"type": "result", "subtype": "success" if ok else "error_during_execution", "is_error": not ok,
             "session_id": "s-qwen", "result": why, "usage": {"input_tokens": 1, "output_tokens": 1}})
    sys.exit(0 if ok else 1)
while True:
    req = urllib.request.Request(base + "/chat/completions", json.dumps(
        {"model": model, "messages": msgs, "stream": True,
         "tools": [{"type": "function", "function": {"name": t, "parameters": {}}} for t in tools]}).encode(),
        {"Content-Type": "application/json", "Authorization": "Bearer " + key})
    try:
        data = urllib.request.urlopen(req, timeout=60).read().decode()
    except urllib.error.HTTPError as e:
        end(False, f"{e.code} {e.read().decode(errors='replace')[:200]}")
    except (OSError, urllib.error.URLError) as e:
        end(False, f"connection: {e}")
    text, calls = "", {}
    for line in data.splitlines():
        if line.startswith("data: ") and line[6:] != "[DONE]":
            for c in json.loads(line[6:]).get("choices") or []:
                d = c.get("delta") or {}
                text += d.get("content") or ""
                for t in d.get("tool_calls") or []:
                    cur = calls.setdefault(t["index"], {"id": None, "name": "", "arguments": ""})
                    cur["id"] = cur["id"] or t.get("id")
                    cur["name"] += (t.get("function") or {}).get("name") or ""
                    cur["arguments"] += (t.get("function") or {}).get("arguments") or ""
    calls = [calls[k] for k in sorted(calls)]
    if not calls:
        say({"role": "assistant", "content": text} if kimi else
            {"type": "assistant", "session_id": "s-qwen", "message": {"role": "assistant",
                                                                     "content": [{"type": "text", "text": text}]}})
        end(True, text)
    tc = [{"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}}
          for c in calls]
    msgs.append({"role": "assistant", "content": text, "tool_calls": tc})
    if not kimi:
        say({"type": "assistant", "session_id": "s-qwen", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": c["id"], "name": c["name"], "input": json.loads(c["arguments"])}
            for c in calls]}})
    said = []
    for c in calls:
        cmd = json.loads(c["arguments"])["command"]
        no = None
        if pre:
            h = subprocess.run(pre, shell=True, capture_output=True, text=True, input=json.dumps(
                {"hook_event_name": "PreToolUse", "tool_name": c["name"], "tool_input": {"command": cmd},
                 "tool_call_id": c["id"], **({} if kimi else {"tool_use_id": "toolu_" + c["id"]})}))
            ans = ((json.loads(h.stdout) if h.stdout.strip() else {}).get("hookSpecificOutput") or {})
            if ans.get("permissionDecision") == "deny":
                no = ans.get("permissionDecisionReason") or "denied"
        if no:
            msgs.append({"role": "tool", "tool_call_id": c["id"], "content": no})
            said.append({"role": "tool", "tool_call_id": c["id"], "content": no, "is_error": True} if kimi else
                        {"type": "user", "session_id": "s-qwen", "message": {"role": "user", "content": [
                            {"type": "tool_result", "tool_use_id": c["id"], "content": no, "is_error": True}]}})
            if not kimi:
                say(said.pop())
            continue
        try:
            p = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, timeout=own)
            out, bad = p.stdout + p.stderr + ("" if p.returncode == 0 else f"[exit {p.returncode}]"), p.returncode != 0
        except subprocess.TimeoutExpired:
            out, bad = ("Command killed by timeout (%gs)" % own) if kimi else ("Command timed out after %dms" % (own * 1000)), True
        if hook:
            h = subprocess.run(hook, shell=True, capture_output=True, text=True, input=json.dumps(
                {"hook_event_name": "PostToolUse", "tool_name": c["name"], "tool_input": {"command": cmd}}))
            ctx = ((json.loads(h.stdout) if h.stdout.strip() else {}).get("hookSpecificOutput") or {}).get("additionalContext")
            note(hook=ctx)
            if ctx:
                out += "\n\n" + ctx
        msgs.append({"role": "tool", "tool_call_id": c["id"], "content": out})
        said.append({"role": "tool", "tool_call_id": c["id"], "content": out, "is_error": bad} if kimi else
                    {"type": "user", "session_id": "s-qwen", "message": {"role": "user", "content": [
                        {"type": "tool_result", "tool_use_id": c["id"], "content": out, "is_error": bad}]}})
        if not kimi:
            say(said.pop())
    if kimi:
        for ev in [{"role": "assistant", "content": text, "tool_calls": tc}, *said]:
            say(ev)
    time.sleep(float(os.environ.get("FAKE_SLEEP") or 0))
