#!/usr/bin/env python3
"""Codex CLI 0.162.1 (Sol and Luna rounds). The host side takes the model id from the registry and the provider from
the backend (`auth.resolve`).

    codex.py run --model ID --effort E --max-calls N --task FILE --hook CMD --provider P --base-url U
                 [--env-key K | --sigv4 [--upstream URL] | --chatgpt-auth K] [--catalog-slug S] [--cmd-timeout S]
                 [--max-wall S --marker FILE]
        inside the session container: codex exec in the work dir, stdin closed, CODEX_HOME in the session's own HOME
        (a tmpfs). stdout: codex's --json events as they come, with the driver's own lines (harness.*) between them.
        --sigv4 (backend bedrock): agents/proxy.py on 127.0.0.1:<a free port> signs for codex; codex and its commands
        get no AWS credentials.
    codex.py convert <raw> <out> --model ID [--backend B]
        host: <stem>.codex.jsonl (the raw record, kept) -> <stem>.traj.jsonl in Claude Code's stream-json shape.

The call cap (F-39, F-40). Codex runs one task as one turn of many model requests, so the cap counts tool calls
(is_call): every item but NOT_CALLS, so command_execution, file_change (apply_patch), todo_list (each update_plan)
and any other tool item. After the Nth the driver stops codex (SIGINT, then TERM and KILL to its process group): codex
ignores a hook's continue:false in exec mode. `budget.py hook --calls` is codex's PostToolUse hook (the 15/5 notices
from the driver's count, F-42) and its PreToolUse hook, the gate: codex runs it before each exec_command and
apply_patch and runs no call it refuses, so no call past the Nth runs (the calls of one `exec` script start at once).

The round's end: a turn that failed after it reached the model and that the driver did not cut is the provider's end
(F-37), the result's terminal_reason "api_error". Time limits: codex has no limit of its own on one command, so the
driver's watchdog (cmd_watch) stops a command --cmd-timeout seconds after it started and the notice hook tells the
model; --max-wall stops the round. Tokens: codex prints usage only when the task ends, so the driver logs its SSE
stream (RUST_LOG codex_api::sse::responses=trace) and keeps each response's usage. Off, as in a Claude round: web
search, sub-agents (the bundled catalog with multi-agent off), plugins, apps; a dropped stream is retried
STREAM_RETRIES times (F-47). The provider's key never reaches a tool's environment and every line the driver writes
has it replaced. The ChatGPT sign-in is written to CODEX_HOME/auth.json in the session's tmpfs home and never
refreshed there (F-47: parallel refreshes could revoke it; its expiry is checked at launch).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

if __package__ in (None, ""):          # run as a script inside the session container
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from swefuzz.agents import budget  # noqa: E402
from swefuzz.agents import proxy  # noqa: E402
from swefuzz.agents.base import (ROUND_CAP_MARKER, TOOLCHAIN, Adapter, NotInstalled, Out, RATE_LIMIT,  # noqa: E402
                                 cmd_watch, hook_command, lock)

CODEX_MOUNT = "/opt/codex"
CODEX_PINS = (("bin/codex", "CODEX_SHA256"), ("bin/codex-code-mode-host", "CODEX_HOST_SHA256"),
              ("codex-path/rg", "CODEX_RG_SHA256"))
# backend -> codex's provider: base_url and how it authenticates (auth.resolve forwards the matching variable)
PROVIDERS = {
    "bedrock": {"base_url": "http://127.0.0.1:{port}/openai/v1", "auth": ["--sigv4"]},
    "openai": {"base_url": "https://api.openai.com/v1", "auth": ["--env-key", "OPENAI_API_KEY"]},
    "chatgpt": {"base_url": "https://chatgpt.com/backend-api/codex", "auth": ["--chatgpt-auth", "CODEX_CHATGPT_AUTH"]},
}
NOT_CALLS = ("agent_message", "reasoning", "error")    # codex's items that are no tool call (is_call)
GATED_ITEMS = ("command_execution", "file_change", "mcp_tool_call")    # the calls whose PreToolUse the gate counts
PLAN = "todo_list"                     # update_plan's item: one per turn, started and updated by each call
TRACE = "codex_api::sse::responses=trace"
SSE = " SSE event: "
FEATURES_OFF = ("multi_agent", "plugins", "apps", "remote_plugin", "unbounded_connection_retries")
# a dropped stream is asked again at most this many times in a row (codex default 5): Bedrock's endpoint drops many
# streams when sessions run in parallel; 10 is Claude Code's bound, still a bound (a provider that is down ends the
# session)
STREAM_RETRIES = 10
GATE_POLL, GATE_SETTLE = 0.2, 2.0      # s: the gate's refusals looked at; how long nothing admitted runs before the cut
# codex's tool items -> Claude Code's tool names in the converted trajectory (an mcp_tool_call: mcp__<server>__<tool>,
# as Claude Code names one; other types keep their own)
TOOL_NAMES = {"command_execution": "Bash", "file_change": "apply_patch", PLAN: "update_plan"}
# Claude Code's --effort levels codex has too (gpt-6.1-sol: low ... max; its `ultra` delegates to sub-agents)
EFFORTS = ("low", "medium", "high", "xhigh", "max")


def is_call(ev: dict, plans: set) -> bool:
    """Whether one codex --json event is a tool call: an item.completed of any item but NOT_CALLS; of a todo_list
    each item.started and item.updated (an update_plan), its item.completed only when neither came before (`plans`:
    the todo_list ids seen, updated here)."""
    t, item = ev.get("type"), ev.get("item")
    if t not in ("item.started", "item.updated", "item.completed") or not isinstance(item, dict):
        return False
    if item.get("type") == PLAN:
        seen = item.get("id") in plans
        plans.add(item.get("id"))
        return t != "item.completed" or not seen
    return t == "item.completed" and item.get("type") not in NOT_CALLS


# ---------- host: the session's command ----------
def codex_pins() -> dict[str, str]:
    """CODEX_VERSION and the CODEX_*SHA256 of docker/env.lock."""
    lk = lock()
    pins = {k: lk.get(k, "") for k in ("CODEX_VERSION", *(p for _, p in CODEX_PINS))}
    if not all(pins.values()):
        raise SystemExit("docker/env.lock has no CODEX_VERSION / CODEX_*SHA256: the codex CLI is not pinned")
    return pins


def codex_dir() -> Path:
    """The CLI's directory (SWEFUZZ_CODEX_DIR, else toolchain/codex-<CODEX_VERSION>) once its files match the lock's
    sha256s; SystemExit naming the first that does not."""
    pins = codex_pins()
    d = Path(os.environ.get("SWEFUZZ_CODEX_DIR") or TOOLCHAIN / f"codex-{pins['CODEX_VERSION']}")
    if not d.is_dir():
        raise NotInstalled(f"codex {pins['CODEX_VERSION']}: no {d}; install it (agents/install.sh codex) or point "
                           "SWEFUZZ_TOOLCHAIN at an install")
    for rel, key in CODEX_PINS:
        f = d / rel
        try:
            h = hashlib.sha256(f.read_bytes()).hexdigest()
        except OSError as e:
            raise SystemExit(f"codex {pins['CODEX_VERSION']}: {f} unreadable ({e.strerror or e}); install it: "
                             "agents/install.sh codex") from None
        if h != pins[key]:
            raise SystemExit(f"{f}: sha256 {h[:12]} is not env.lock {key} {pins[key][:12]} "
                             f"(codex {pins['CODEX_VERSION']})")
    return d


class Codex(Adapter):
    cli = "codex"
    raw_suffix = "codex.jsonl"

    def session_argv(self, task, spec, backend, budget):
        """`codex.py run` inside the container: an effort codex lacks, a backend without a provider or an unpriced id
        stop here, before any session."""
        from swefuzz import records
        if backend not in PROVIDERS:
            raise SystemExit(f"codex runs on {', '.join(PROVIDERS)}, not {backend!r}")
        if spec.effort not in EFFORTS:
            raise SystemExit(f"effort {spec.effort!r}: codex runs {', '.join(EFFORTS)}")
        pid = spec.id_for(backend)
        try:
            records.model_prices(pid)
        except records.UnknownModelError as e:
            raise SystemExit(f"UNPRICED: {e.args[0]}") from None
        self.spec, self.backend = spec, backend
        p = PROVIDERS[backend]
        return [self.python, str(Path(__file__).resolve()), "run", "--model", pid, "--catalog-slug", spec.model,
                "--effort", spec.effort, "--max-calls", str(budget.calls), "--task", str(task),
                "--hook", hook_command(self.python, "calls"), "--provider", backend, "--base-url", p["base_url"],
                *p["auth"], "--codex", CODEX_MOUNT, "--cmd-timeout", f"{budget.cmd_timeout:g}",
                "--max-wall", f"{budget.round_wall:g}", "--marker", ROUND_CAP_MARKER]

    def binds(self):
        return [(str(codex_dir()), CODEX_MOUNT, True)]

    def convert(self, raw, traj, spec=None, backend=None):
        spec, backend = spec or self.spec, backend or self.backend
        return convert(raw, traj, spec.model, backend or "", spec.id_for(backend) if backend else "")


# ---------- container: the session ----------
def toml_str(s: str) -> str:
    return json.dumps(s)                # a TOML basic string: JSON's escapes are TOML's


# codex 0.162.1 refuses a custom provider under a built-in id ("model_providers contains reserved built-in provider
# IDs: `openai`"): such a provider gets its own id in codex's config; the harness still names it by its own id
# (--provider)
CODEX_CONFIG_ID = {"openai": "openai-api"}


def codex_argv(a, task: str, catalog: Path | None) -> list[str]:
    pid = CODEX_CONFIG_ID.get(a.provider, a.provider)
    p = f"model_providers.{pid}"
    hook = (f"hooks.PostToolUse=[{{matcher={toml_str('*')},hooks=[{{type={toml_str('command')},"
            f"command={toml_str(a.hook)},timeout=30}}]}}]")
    gate = hook.replace("hooks.PostToolUse=", "hooks.PreToolUse=", 1)
    hidden = [*([a.env_key] if a.env_key else []), *([a.chatgpt_auth] if a.chatgpt_auth else []),
              *(proxy.SECRETS if a.sigv4 else ())]
    argv = [str(Path(a.codex) / "bin" / "codex"), "exec", "--json", "--ephemeral", "--ignore-user-config",
            "--skip-git-repo-check", "--dangerously-bypass-approvals-and-sandbox", "--dangerously-bypass-hook-trust",
            "-m", a.model, "-c", f"model_provider={pid}", "-c", f"{p}.name={a.provider}",
            "-c", f"{p}.base_url={a.base_url}", *(["-c", f"{p}.env_key={a.env_key}"] if a.env_key else []),
            *(["-c", f"{p}.requires_openai_auth=true"] if a.chatgpt_auth else []),
            "-c", f"{p}.wire_api=responses",
            "-c", f"{p}.stream_max_retries={STREAM_RETRIES}",
            "-c", f"{p}.supports_websockets=false", "-c", f"model_reasoning_effort={a.effort}",
            "-c", "web_search=disabled", "-c", f"shell_environment_policy.exclude=[{','.join(map(toml_str, hidden))}]",
            "-c", hook, "-c", gate]
    if catalog is not None:
        argv += ["-c", f"model_catalog_json={catalog}"]
    for f in FEATURES_OFF:
        argv += ["--disable", f]
    return argv + ["--", task]


def single_agent_catalog(codex: Path, model: str, home: Path, env: dict, slug: str = "") -> tuple[Path | None, str]:
    """CODEX_HOME/catalog.json: codex's bundled catalog with multi-agent off for `model`; a provider's id (`model`
    us.openai.gpt-6.1-sol, `slug` gpt-6.1-sol) gets a copy of the slug's entry under its own name. (None, why) when
    it has no entry for either (codex then runs it with its defaults, which have no sub-agents)."""
    r = subprocess.run([str(codex / "bin" / "codex"), "debug", "models", "--bundled"], env=env, stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=120)
    cat = json.loads(r.stdout)
    models = cat.setdefault("models", [])
    hit = [m for m in models if m.get("slug") == model]
    how = ""
    if not hit and slug and slug != model:
        base = [m for m in models if m.get("slug") == slug]
        if base:
            hit = [dict(base[0], slug=model)]
            models.append(hit[0])
            how = f"{slug}'s entry as {model}, "
    if not hit:
        return None, f"no catalog entry for {model}" + (f" or {slug}" if slug and slug != model else "")
    was = hit[0].get("multi_agent_version")
    for m in hit:
        m["multi_agent_version"] = None
    out = home / "catalog.json"
    out.write_text(json.dumps(cat))
    return out, f"bundled catalog, {how}{model} multi_agent_version {was!r} -> null"


def read_trace(stream, out: Out) -> None:
    """codex's stderr: SSE events -> harness.response / harness.output_item lines; the rest to stderr as it is."""
    current = None
    for raw in stream:
        line = raw.rstrip("\n")
        i = line.find(SSE)
        if i < 0 or "codex_api::sse::responses" not in line[:i]:
            out.line(line, err=True)
            continue
        try:
            ev = json.loads(line[i + len(SSE):])
        except ValueError:
            out.line(line, err=True)
            continue
        t = ev.get("type") or ""
        resp = ev.get("response") if isinstance(ev.get("response"), dict) else {}
        if t == "response.created":
            current = resp.get("id")
            out.event({"type": "harness.response", "event": "created", "id": current, "model": resp.get("model")})
        elif t in ("response.completed", "response.failed", "response.incomplete"):
            out.event({"type": "harness.response", "event": t.split(".", 1)[1], "id": resp.get("id") or current,
                       "model": resp.get("model"), "usage": resp.get("usage"), "status": resp.get("status"),
                       "error": resp.get("error"), "incomplete": resp.get("incomplete_details")})
        elif t == "response.output_item.done" and isinstance(ev.get("item"), dict):
            item = {k: v for k, v in ev["item"].items() if k != "encrypted_content"}
            out.event({"type": "harness.output_item", "response_id": current, "item": item})


def chatgpt_secrets(name: str) -> list[str]:
    """The sign-in line in env `name` and each token in it (the secrets auth.resolve lists, from the environment)."""
    v = os.environ.get(name, "") if name else ""
    if not v:
        return []
    try:
        t = json.loads(v).get("tokens") or {}
    except (ValueError, AttributeError):
        return [v]
    return [v, *(t[k] for k in ("access_token", "refresh_token", "id_token") if isinstance(t.get(k), str)
                 and len(t[k]) >= 12)]


def write_chatgpt_auth(home: Path, line: str) -> Path:
    """CODEX_HOME/auth.json (mode 600) from the sign-in line; refused when the line is missing or no JSON object."""
    try:
        d = json.loads(line)
    except ValueError:
        d = None
    if not isinstance(d, dict) or not isinstance(d.get("tokens"), dict):
        raise SystemExit("codex.py: no ChatGPT sign-in in the environment (backend chatgpt; auth.chatgpt_auth)")
    f = home / "auth.json"
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(d, fh)
    os.chmod(f, 0o600)
    return f


def read_count(path: Path) -> int:
    try:
        return int(path.read_text().strip() or 0)
    except (OSError, ValueError):
        return 0


def run(a) -> int:
    names = proxy.SECRETS if a.sigv4 else (a.env_key,) if a.env_key else ()
    out = Out([os.environ.get(k, "") for k in names] + chatgpt_secrets(a.chatgpt_auth))
    codex = Path(a.codex)
    home = Path(a.home or Path(os.environ.get("HOME") or "/tmp") / ".codex")
    home.mkdir(parents=True, exist_ok=True)
    # the notice hook (budget.py hook --calls) reads this driver's count and logs each event it sees
    counted, hooks = home / "driver-calls", home / "hooks.jsonl"
    ungated, gated = home / "driver-ungated", home / "gate-calls"
    counted.write_text("0")
    ungated.write_text("0")
    for f in (hooks, gated, gated.with_name(gated.name + ".admitted"), gated.with_name(gated.name + ".refused")):
        f.unlink(missing_ok=True)
    env = dict(os.environ, CODEX_HOME=str(home), RUST_LOG=f"warn,{TRACE}",
               PATH=f"{codex / 'codex-path'}:{os.environ.get('PATH', '/usr/bin:/bin')}",
               SWEFUZZ_CALL_COUNT_DRIVER=str(counted), SWEFUZZ_HOOK_LOG=str(hooks),
               SWEFUZZ_CALL_COUNT=str(gated), SWEFUZZ_CALLS_UNGATED=str(ungated))
    if a.chatgpt_auth:                  # the sign-in as codex reads it (CODEX_HOME/auth.json); not in its environment
        write_chatgpt_auth(home, os.environ.get(a.chatgpt_auth, ""))
        env.pop(a.chatgpt_auth, None)
    local_proxy = None
    if a.sigv4:                         # the signer next to codex; codex and its commands never see the credentials
        local_proxy = proxy.start(proxy.Creds.from_env(), a.upstream or None,
                                    log=lambda s: out.line(s, err=True))
        a.base_url = a.base_url.replace("{port}", str(local_proxy.port))
        for k in proxy.SECRETS:
            env.pop(k, None)
    task = Path(a.task).read_text(encoding="utf-8")
    try:
        catalog, how = single_agent_catalog(codex, a.model, home, env, a.catalog_slug)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        catalog, how = None, f"no catalog ({e})"
    argv = codex_argv(a, task, catalog)
    out.event({"type": "harness.start", "scaffold": "codex", "argv": argv[:-1] + ["<task>"], "catalog": how,
               "provider": a.provider, "model": a.model, "base_url": a.base_url,
               "upstream": local_proxy.up.geturl() if local_proxy else None,
               "max_calls": a.max_calls, "counted": f"every item but {', '.join(NOT_CALLS)}; {PLAN} per update",
               "cwd": os.getcwd(),
               "cmd_timeout_s": a.cmd_timeout or None, "max_wall_s": a.max_wall or None})
    t0 = time.monotonic()
    proc = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace", start_new_session=True)
    errs = threading.Thread(target=read_trace, args=(proc.stderr, out), daemon=True)
    errs.start()
    done, lock = threading.Event(), threading.Lock()
    state = {"calls": 0, "cut": None, "ungated": 0}
    plans: set = set()
    running: set = set()               # the call items started and not completed
    stoppers: list[threading.Thread] = []

    def cut(by: str) -> None:           # the first cap that binds; the reader keeps passing codex's lines on
        with lock:
            if state["cut"]:
                return
            state["cut"] = by
        out.event({"type": "harness.cut", "by": by, "calls": state["calls"], "max_calls": a.max_calls,
                   "wall_s": round(time.monotonic() - t0, 1)})
        if by == "wall" and a.marker:
            budget.write_marker(Path(a.marker), a.max_wall, time.monotonic() - t0, calls=state["calls"])
        t = threading.Thread(target=budget.stop, args=(proc,), daemon=True)
        stoppers.append(t)
        t.start()
    if a.cmd_timeout > 0:
        log = Path(os.environ.get("SWEFUZZ_CMD_TIMEOUTS", "/tmp/swefuzz-cmd-timeouts"))
        threading.Thread(target=cmd_watch, args=(proc, codex, a.cmd_timeout, out, done, log, a.hook),
                         daemon=True).start()
    if a.max_wall > 0:
        timer = threading.Timer(a.max_wall, cut, args=("wall",))
        timer.daemon = True
        timer.start()

    def refused() -> None:              # the gate refused a call: the cap is reached once nothing admitted runs
        refusals, idle = gated.with_name(gated.name + ".refused"), 0.0
        while not done.wait(GATE_POLL) and not state["cut"]:
            idle = idle + GATE_POLL if refusals.is_file() and not running else 0.0
            if idle >= GATE_SETTLE:
                cut("calls")
    threading.Thread(target=refused, daemon=True).start()
    for line in proc.stdout:
        out.line(line)
        if state["cut"] or '"item.' not in line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        item = ev.get("item") if isinstance(ev.get("item"), dict) else {}
        if item.get("type") not in (*NOT_CALLS, PLAN):
            (running.add if ev.get("type") == "item.started" else running.discard)(item.get("id"))
        if is_call(ev, plans):
            state["calls"] += 1
            files = [(counted, state["calls"])]
            if item.get("type") not in GATED_ITEMS:
                state["ungated"] += 1
                files.append((ungated, state["ungated"]))
            for f, n in files:
                tmp = f.with_suffix(".tmp")      # replaced whole: a hook never reads a half-written count
                tmp.write_text(str(n))
                os.replace(tmp, f)
            if state["calls"] >= a.max_calls:
                cut("calls")
    rc = proc.wait()
    if gated.with_name(gated.name + ".refused").is_file():
        cut("calls")                    # the gate refused a call: the round ran to its cap, whoever ended it
    done.set()
    if a.max_wall > 0:
        timer.cancel()
    for t in stoppers:
        t.join()
    errs.join(30)
    if local_proxy is not None:               # with codex: no request is left to sign
        local_proxy.shutdown()
        local_proxy.server_close()
    for ln in (hooks.read_text().splitlines() if hooks.is_file() else []):    # what the notice hook saw and said
        try:
            out.event({"type": "harness.hook", **json.loads(ln)})
        except ValueError:
            pass
    # admitted: the places the gate gave (the calls of an `exec` script codex gave up after a refusal leave no item)
    out.event({"type": "harness.end", "calls": state["calls"], "cut": bool(state["cut"]), "cut_by": state["cut"],
               "rc": rc, "max_calls": a.max_calls, "wall_s": round(time.monotonic() - t0, 1),
               "admitted": read_count(gated) + state["ungated"]})
    return 0 if state["cut"] else rc


# ---------- host: the trajectory ----------
def usage_of(u: dict | None) -> dict[str, int] | None:
    """A Responses API usage -> Claude's usage keys. OpenAI's input_tokens include the cached ones; a cache write,
    where a provider reports one, is counted apart."""
    if not isinstance(u, dict):
        return None
    det = u.get("input_tokens_details") or {}
    total = int(u.get("input_tokens") or 0)
    read = int(det.get("cached_tokens") or u.get("cached_input_tokens") or 0)
    write = int(det.get("cache_write_tokens") or det.get("cache_creation_tokens") or u.get("cache_write_input_tokens") or 0)
    return {"input_tokens": max(total - read - write, 0), "cache_read_input_tokens": read,
            "cache_creation_input_tokens": write, "output_tokens": int(u.get("output_tokens") or 0)}


def blocks_of(item: dict) -> tuple[list[dict], list[dict]]:
    """(assistant blocks, user tool_result blocks) for one codex item."""
    t, iid = item.get("type"), f"codex_{item.get('id')}"
    if t == "agent_message":
        return [{"type": "text", "text": item.get("text") or ""}], []
    if t == "reasoning":
        return [{"type": "thinking", "thinking": item.get("text") or ""}], []
    if t == "command_execution":
        code = item.get("exit_code")
        body = item.get("aggregated_output") or ""
        bad = code not in (0, None) or item.get("status") == "failed"
        if code not in (0, None):
            body = f"Exit code {code}\n{body}"
        return ([{"type": "tool_use", "id": iid, "name": "Bash", "input": {"command": item.get("command") or ""}}],
                [{"type": "tool_result", "tool_use_id": iid, "content": body, "is_error": bad}])
    if t == "file_change":
        ch = item.get("changes") or []
        paths = ", ".join(str(c.get("path")) for c in ch if isinstance(c, dict))
        return ([{"type": "tool_use", "id": iid, "name": "apply_patch", "input": {"file_path": paths, "changes": ch}}],
                [{"type": "tool_result", "tool_use_id": iid, "content": f"apply_patch {item.get('status')}: "
                  + "; ".join(f"{c.get('kind')} {c.get('path')}" for c in ch if isinstance(c, dict)),
                  "is_error": item.get("status") == "failed"}])
    rest = {k: v for k, v in item.items() if k not in ("id", "type")}
    name = f"mcp__{item.get('server')}__{item.get('tool')}" if t == "mcp_tool_call" else TOOL_NAMES.get(t, str(t))
    return [{"type": "tool_use", "id": iid, "name": name, "input": rest}], []


def convert(raw: Path, out: Path, model: str, prov: str = "", pid_default: str = "") -> int:
    """model: the canonical id run.json records (gpt-6.1-sol); prov: the backend; pid_default: the provider's id."""
    from swefuzz import records
    pins = codex_pins()
    sid, start, end, totals, last_text = None, {}, {}, None, None
    reqs: list[dict] = []
    by_id: dict = {}
    early: list[dict] = []          # items before the first request (none expected)
    notes: list[dict] = []
    rejected, timeouts = None, 0
    plans, plan_calls = set(), 0
    failed: dict[str, str | None] = {"turn": None, "response": None, "error": None}   # after a request: the provider's
    for line in raw.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        t = ev.get("type")
        if t == "thread.started":
            sid = ev.get("thread_id")
        elif t == "harness.start":
            start = ev
        elif t == "harness.end":
            end = ev
        elif t == "harness.response" and ev.get("event") == "created":
            r = {"id": ev.get("id") or f"codex_req_{len(reqs) + 1}", "model": ev.get("model"), "usage": None,
                 "items": [], "status": "created"}
            reqs.append(r)
            by_id[r["id"]] = r
        elif t == "harness.response":
            r = by_id.get(ev.get("id")) or (reqs[-1] if reqs else None)
            if r is not None:
                r["usage"], r["status"] = usage_of(ev.get("usage")) or r["usage"], ev.get("event")
                r["model"] = ev.get("model") or r["model"]
            err = ev.get("error") if isinstance(ev.get("error"), dict) else {}
            inc = ev.get("incomplete") if isinstance(ev.get("incomplete"), dict) else {}
            why = err.get("message") or err.get("code") or inc.get("reason")
            failed["response"] = None if ev.get("event") == "completed" else f"response {ev.get('event')}: {why}"
        elif t in ("item.started", "item.updated", "item.completed") and isinstance(ev.get("item"), dict):
            item = ev["item"]
            if t == "item.completed" and item.get("type") == "error":
                notes.append({"type": "system", "subtype": "codex_error", "message": item.get("message")})
                continue
            if item.get("type") == PLAN:            # one tool_use per update_plan (is_call), each with its own id
                if not is_call(ev, plans):
                    continue
                plan_calls += 1
                item = dict(item, id=f"{item.get('id')}_{plan_calls}")
            elif t != "item.completed":
                continue
            (reqs[-1]["items"] if reqs else early).append(item)
            if item.get("type") == "agent_message":
                last_text = item.get("text")
        elif t in ("error", "turn.failed"):
            msg = ev.get("message") or (ev.get("error") or {}).get("message")
            notes.append({"type": "system", "subtype": "codex_error", "message": msg})
            if reqs:
                failed["turn" if t == "turn.failed" else "error"] = str(msg or t)
            if t == "turn.failed" and RATE_LIMIT.search(str(msg or "")):
                rejected = msg
        elif t == "turn.completed":
            totals = usage_of(ev.get("usage"))
        elif t == "harness.cmd_timeout":
            timeouts += 1
    if early:
        if not reqs:
            reqs.append({"id": "codex_req_1", "model": None, "usage": None, "items": [], "status": "unknown"})
        reqs[0]["items"][:0] = early
    traced = any(r["usage"] for r in reqs)
    if not traced and totals and reqs:            # no SSE trace: the turn's sum on its last request
        reqs[-1]["usage"] = totals
    calls = sum(1 for r in reqs for i in r["items"] if i.get("type") not in NOT_CALLS)     # each one tool_use
    # the id the provider was asked for (bedrock: us.openai.gpt-6-luna; MODEL_ALIASES prices it as gpt-6-luna), so
    # the record and the cost accounting see a Bedrock round as one
    pid = start.get("model") or pid_default or model
    events = [{"type": "system", "subtype": "init", "session_id": sid, "model": model, "price_model": pid,
               "scaffold": "codex", "codex_version": pins["CODEX_VERSION"], "codex_sha256": pins["CODEX_SHA256"],
               "provider": start.get("provider") or prov, "cwd": start.get("cwd"), "catalog": start.get("catalog"),
               "max_calls": start.get("max_calls"), "counted": start.get("counted"),
               "usage_source": "sse trace" if traced else "turn.completed" if totals else "none"}]
    tot = dict.fromkeys(("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens"), 0)
    unfinished = 0
    for r in reqs:
        a_blocks, u_blocks = [], []
        for item in r["items"]:
            a, u = blocks_of(item)
            a_blocks += a
            u_blocks += u
        msg = {"id": r["id"], "type": "message", "role": "assistant", "model": pid, "content": a_blocks}
        if r["usage"]:
            msg["usage"] = r["usage"]
            for k in tot:
                tot[k] += r["usage"][k]
        else:
            unfinished += 1
        events.append({"type": "assistant", "message": msg, "session_id": sid, "codex_status": r["status"],
                       "served_model": r["model"]})
        if u_blocks:
            events.append({"type": "user", "message": {"role": "user", "content": u_blocks}, "session_id": sid})
    events += notes
    if rejected:
        events.append({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "source": "codex",
                                                                       "message": rejected}})
    cost = None
    try:
        cost = records.price_usage(pid, {"input_tokens": tot["input_tokens"],
                                                  "output_tokens": tot["output_tokens"],
                                                  "cache_read_input_tokens": tot["cache_read_input_tokens"],
                                                  "cache_write_unsplit": tot["cache_creation_input_tokens"]})
    except records.UnknownModelError:
        pass
    cut, by = bool(end.get("cut")), end.get("cut_by") or ("calls" if end.get("cut") else None)
    ok = not cut and end.get("rc") == 0 and totals is not None
    res = {"type": "result", "subtype": "error_max_turns" if by == "calls" else "success" if ok else "error_during_execution",
           "is_error": not ok, "num_turns": len(reqs), "session_id": sid,
           "duration_ms": int(float(end.get("wall_s") or 0) * 1000), "result": last_text or "",
           "usage": tot, "total_cost_usd": round(cost, 6) if cost is not None else None,
           "modelUsage": {pid: {"inputTokens": tot["input_tokens"], "outputTokens": tot["output_tokens"],
                                "cacheReadInputTokens": tot["cache_read_input_tokens"],
                                "cacheCreationInputTokens": tot["cache_creation_input_tokens"],
                                "costUSD": round(cost, 6) if cost is not None else None}} if reqs else {},
           "scaffold": "codex", "tool_calls": calls, "max_calls": end.get("max_calls"), "cut": cut, "cut_by": by,
           "cmd_timeouts": timeouts,
           "codex_rc": end.get("rc"), "requests_without_usage": unfinished}
    if totals is not None and traced:
        res["codex_turn_usage"] = totals            # codex's own sum: the check on the trace's
    why = None if cut or totals is not None else failed["turn"] or failed["response"] or failed["error"]
    if why:                                         # the provider ended the turn: budget.ended's `provider`
        res["terminal_reason"] = "api_error"
        res["result"] = why if why.lstrip().startswith(budget.API_ERROR) else f"{budget.API_ERROR} {why}"
    events.append(res)
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events), encoding="utf-8")
    os.replace(tmp, out)
    if calls and not any(r["usage"] for r in reqs):
        print(f"codex.py: {raw.name}: {calls} tool calls and no usage at all (neither the SSE trace nor "
              f"turn.completed): the round's cost is unknown", file=sys.stderr)
        return 2
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    for k in ("model", "effort", "task", "hook", "provider", "base-url"):
        r.add_argument(f"--{k}", required=True)
    r.add_argument("--env-key", default="", help="the env var of the provider's key (none: no key)")
    r.add_argument("--sigv4", action="store_true", help="sign for codex: agents/proxy.py, the base URL's {port}")
    r.add_argument("--chatgpt-auth", default="", help="env var holding the ChatGPT sign-in: written to "
                   "CODEX_HOME/auth.json, not passed on")
    r.add_argument("--upstream", default=None, help="the proxy's upstream (default Bedrock's in $AWS_REGION)")
    r.add_argument("--catalog-slug", default="", help="the catalog entry the model runs as (its id at OpenAI)")
    r.add_argument("--max-calls", type=int, required=True)
    r.add_argument("--codex", default=CODEX_MOUNT)
    r.add_argument("--home", default=None, help="CODEX_HOME (default $HOME/.codex)")
    r.add_argument("--cmd-timeout", type=float, default=0, help="s a command may run (0: no limit)")
    r.add_argument("--max-wall", type=float, default=0, help="s the round may run (0: no limit)")
    r.add_argument("--marker", default=None, help="the wall cap's record when --max-wall stops the round")
    v = sub.add_parser("convert")
    v.add_argument("raw", type=Path)
    v.add_argument("out", type=Path)
    v.add_argument("--model", required=True, help="the canonical id (gpt-6.1-sol)")
    v.add_argument("--backend", default="")
    v.add_argument("--provider-model", default="")
    a = ap.parse_args(argv)
    if a.cmd == "run":
        if a.max_calls < 1:
            raise SystemExit("max-calls must be positive")
        return run(a)
    return convert(a.raw, a.out, a.model, a.backend, a.provider_model)


if __name__ == "__main__":
    raise SystemExit(main())
