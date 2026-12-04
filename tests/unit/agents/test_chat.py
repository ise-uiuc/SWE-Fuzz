"""The chat-completions driver (agents/chat.py) for Kimi Code and Grok Build against a stub CLI and a local
chat/completions upstream: the cap and its cut, the strict gate on parallel calls (F-40; Grok's in the proxy, F-41),
notices put in by the proxy, a provider end (F-37), conversion and list-price cost, no credential to the CLI."""
import json
import os
import subprocess
import threading
import tomllib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest import mock

from tests.helpers import AGENTS, FIXTURES, PY, ROOT, TmpCase, events
from swefuzz import envvars, records
from swefuzz.agents import budget, chat, registry

AK, SK = "AKIDEXAMPLE", "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY"
TOKEN = "test-token-0000-not-a-token"
GW_KEY = "gw-key-0000-not-a-real-key"
MODELS = {"kimi": ("kimi-k3", "us.moonshotai.kimi-k3"), "grok": ("grok-4.7", "grok-4.7")}
NOTICE15, NOTICE5 = "15 of 16 tool calls are left in this round.", "5 tool calls are left. Stop adding tests now"
DRIVER = ("import sys; sys.path.insert(0, sys.argv[1]); import swefuzz.agents.chat as c; c.CLI_GRACE = float(sys.argv[2]); "
          "raise SystemExit(c.main(sys.argv[3:]))")
# a command printing the session's credential variables (the CLI must not have them)
LEAK = "echo $" + "AWS_SECRET_ACCESS_KEY $" + "SWEFUZZ_GATEWAY_KEY"


class Upstream(BaseHTTPRequestHandler):
    """Bedrock's chat/completions in the test: a shell call (server.command, {n} the request's number: Qwen's
    always-on loop detection ends a run of identical calls; server.args more of its arguments) while a request has
    fewer tool results than server.calls, then a final text; request n fails with server.fail[n] = (status, body);
    request n answers server.par[n] calls at once ({n} then n.i)."""
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        srv = self.server
        body = json.loads(raw)
        with srv.lock:
            srv.n += 1
            n = srv.n
            srv.seen.append({"path": self.path, "headers": dict(self.headers), "body": body})
        if n in srv.fail:
            status, err = srv.fail[n]
            data = json.dumps(err).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        msgs = body.get("messages") or []
        results = sum(1 for m in msgs if m.get("role") == "tool")
        names = [t.get("function", {}).get("name") for t in body.get("tools") or []]
        shell = next((s for s in ("run_shell_command", "Bash", "Shell", "run_terminal_cmd") if s in names), None)
        cid = f"chatcmpl-{n}"

        def chunk(delta, fin=None):
            return {"id": cid, "object": "chat.completion.chunk", "model": body.get("model"),
                    "choices": [{"index": 0, "delta": delta, "finish_reason": fin}]}
        out = [chunk({"role": "assistant", "content": ""})]
        if results < srv.calls and shell:
            k = srv.par.get(n, 0)
            for i, tag in enumerate([f"{n}.{j}" for j in range(1, k + 1)] if k else [str(n)]):
                out += [chunk({"tool_calls": [{"index": i, "id": f"call_{tag}", "type": "function",
                                               "function": {"name": shell, "arguments": ""}}]}),
                        chunk({"tool_calls": [{"index": i, "function": {
                            "arguments": json.dumps({"command": srv.command.replace("{n}", tag), **srv.args})}}]})]
            out.append(chunk({}, "tool_calls"))
        else:
            out += [chunk({"content": "Summary: done."}), chunk({}, "stop")]
        out.append({"id": cid, "object": "chat.completion.chunk", "choices": [],
                    "usage": {"prompt_tokens": 1000, "completion_tokens": 50, "total_tokens": 1050,
                              "prompt_tokens_details": {"cached_tokens": 200}}})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        for o in [*("data: " + json.dumps(c) + "\n\n" for c in out), "data: [DONE]\n\n"]:
            b = o.encode()
            self.wfile.write(b"%x\r\n%s\r\n" % (len(b), b))
            self.wfile.flush()
        self.wfile.write(b"0\r\n\r\n")


def upstream(case, calls: int = 3, command: str = "echo hi #{n}", fail: dict | None = None,
             args: dict | None = None, par: dict | None = None) -> ThreadingHTTPServer:
    s = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    s.daemon_threads = True
    s.lock, s.n, s.seen, s.calls, s.command, s.fail = threading.Lock(), 0, [], calls, command, fail or {}
    s.args, s.par = args or {}, par or {}
    threading.Thread(target=s.serve_forever, daemon=True).start()
    case.addCleanup(s.server_close)
    case.addCleanup(s.shutdown)
    return s



class Driver(TmpCase):
    """chat.py run (the container's side) on the stub CLI, then convert (the host's)."""

    def setUp(self):
        super().setUp()
        stub = (FIXTURES / "agents" / "fake_chat_cli.py").read_text().replace("PYTHON", PY, 1)
        node = self.tmp / "node" / "bin"
        node.mkdir(parents=True)
        (node / "node").write_text(stub)
        (node / "node").chmod(0o755)
        self.cli = self.tmp / "cli"
        self.cli.mkdir()
        (self.cli / "grok").write_text(stub)
        (self.cli / "grok").chmod(0o755)
        (self.tmp / "task.txt").write_text("Write tests.\n")
        (self.tmp / "work").mkdir()

    def drive(self, sc: str, max_calls: int, srv, cmd_timeout: float = 600, max_wall: float = 0, grace: float = 30,
              **fake):
        e = {k: v for k, v in os.environ.items() if k not in envvars.WIRING and not k.startswith(("AWS_", "FAKE_"))}
        e.update(AWS_ACCESS_KEY_ID=AK, AWS_SECRET_ACCESS_KEY=SK, AWS_SESSION_TOKEN=TOKEN, AWS_REGION="us-east-1",
                 SWEFUZZ_GATEWAY_KEY=GW_KEY, HOME=str(self.tmp), SWEFUZZ_MAX_CALLS=str(max_calls),
                 SWEFUZZ_TURN_STATE=str(self.tmp / "notices"), SWEFUZZ_CMD_TIMEOUTS=str(self.tmp / "timeouts"),
                 SWEFUZZ_CMD_TIMEOUT_S=f"{cmd_timeout:g}", FAKE_LOG=str(self.tmp / "fake.jsonl"),
                 OPENAI_API_KEY="sk-not-for-the-cli", ANTHROPIC_API_KEY="not-for-the-cli",
                 **{f"FAKE_{k.upper()}": str(v) for k, v in fake.items()})
        for f in ("notices", "timeouts", "timeouts.told", "fake.jsonl"):
            (self.tmp / f).unlink(missing_ok=True)
        self.raw = self.tmp / f"round.{sc}.jsonl"
        url = f"http://127.0.0.1:{srv.server_port}"
        provider = ["--upstream", url] if sc == "kimi" else ["--provider", "bearer", "--upstream", url,
                                                            "--effort", "high"]
        argv = [PY, "-c", DRIVER, str(ROOT), str(grace), "run", "--scaffold", sc, "--model", MODELS[sc][1],
                "--max-calls", str(max_calls), "--task", str(self.tmp / "task.txt"),
                "--hook", f"{PY} {AGENTS / 'budget.py'} hook --calls", "--node", str(self.tmp / "node"),
                "--cli", str(self.cli), "--home", str(self.tmp / "home"), *provider,
                "--cmd-timeout", f"{cmd_timeout:g}", "--max-wall", f"{max_wall:g}", "--marker", str(self.tmp / "m.json")]
        with open(self.raw, "w") as fh:
            r = subprocess.run(argv, env=e, stdout=fh, stderr=subprocess.PIPE, text=True, timeout=120,
                               cwd=self.tmp / "work")
        self.stderr = r.stderr
        return r.returncode, events(self.raw)

    def fake(self) -> list[dict]:
        p = self.tmp / "fake.jsonl"
        return events(p) if p.is_file() else []

    def convert(self, sc: str) -> list[dict]:
        out = self.tmp / "round.traj.jsonl"
        self.assertEqual(chat.convert(self.raw, out, MODELS[sc][0], sc, MODELS[sc][1]), 0)
        return events(out)

    @staticmethod
    def of(evs, t):
        return [e for e in evs if e.get("type") == t]

    def test_a_round_to_its_own_end(self):
        for sc in ("kimi", "grok"):
            with self.subTest(sc):
                srv = upstream(self, calls=3)
                rc, evs = self.drive(sc, 100, srv)
                self.assertEqual(rc, 0, self.stderr)
                [end] = self.of(evs, "harness.end")
                self.assertEqual((end["calls"], end["cut"], end["requests"]), (3, False, 4))
                res = self.convert(sc)[-1]
                self.assertEqual((res["subtype"], res["is_error"], res["tool_calls"], res["result"]),
                                 ("success", False, 3, "Summary: done."))
                self.assertEqual(budget.ended(self.tmp / "round.traj.jsonl", None), ("agent", 3))

    def test_cut_at_the_call_cap(self):
        """The Nth call's result ends the round: no request after it reaches the model."""
        for sc in ("kimi", "grok"):
            with self.subTest(sc):
                srv = upstream(self, calls=50)
                rc, evs = self.drive(sc, 3, srv)
                self.assertEqual(rc, 0, self.stderr)
                [cut] = self.of(evs, "harness.cut")
                self.assertEqual((cut["by"], cut["calls"]), ("calls", 3))
                self.assertEqual(srv.n, 3)
                res = self.convert(sc)[-1]
                self.assertEqual((res["subtype"], res["cut_by"], res["tool_calls"]), ("error_max_turns", "calls", 3))
                self.assertEqual(budget.ended(self.tmp / "round.traj.jsonl", None), ("calls", 3))

    def test_parallel_calls_past_the_cap_never_run(self):
        """5 calls in one answer at 1 of 3 used: 2 run. Kimi: its PreToolUse gate refuses 3 (F-40). Grok: the proxy
        takes the 3 out of the answer before the CLI sees it (F-41)."""
        for sc in ("kimi", "grok"):
            with self.subTest(sc):
                ran = self.tmp / f"ran-{sc}"
                srv = upstream(self, calls=50, command=f"echo {{n}} >> {ran}", par={2: 5})
                rc, evs = self.drive(sc, 3, srv)
                self.assertEqual(rc, 0, self.stderr)
                self.assertEqual(ran.read_text().split(), ["1", "2.1", "2.2"])
                self.assertEqual(srv.n, 2)
                [end] = self.of(evs, "harness.end")
                res = self.convert(sc)[-1]
                self.assertEqual(res["tool_calls"], 3)
                self.assertEqual(budget.ended(self.tmp / "round.traj.jsonl", None), ("calls", 3))
                if sc == "kimi":
                    self.assertEqual(end["calls"], 6)                 # every call the model made; 3 refused
                    refused = [e for e in evs if e.get("type") == "harness.hook" and e.get("event") == "PreToolUse"]
                    self.assertEqual(len(refused), 3)
                else:
                    self.assertEqual(end["calls"], 3)                 # the CLI never saw the 3
                    [g] = self.of(evs, "harness.gate")
                    self.assertEqual((g["room"], g["passed"], g["dropped"]), (2, 2, 3))

    def test_notices_put_in_by_the_proxy(self):
        """Neither CLI's hooks reach the model: the proxy puts the notice into the last new tool message."""
        for sc in ("kimi", "grok"):
            with self.subTest(sc):
                srv = upstream(self, calls=12)
                rc, evs = self.drive(sc, 16, srv)
                self.assertEqual(rc, 0, self.stderr)
                last = [m for m in srv.seen[-1]["body"]["messages"] if m.get("role") == "tool"]
                said = {i: json.dumps(m["content"]) for i, m in enumerate(last, 1)
                        if "tool calls are left" in json.dumps(m["content"])}
                self.assertEqual(sorted(said), [1, 11])
                self.assertIn(NOTICE15, said[1])
                self.assertIn(NOTICE5, said[11])
                self.assertEqual([e["calls"] for e in self.of(evs, "harness.notice")], [1, 11])
                self.assertEqual(self.convert(sc)[-1]["notices_injected"], 2)

    def test_a_round_the_provider_ended(self):
        for sc in ("kimi", "grok"):
            for status, limit in ((500, False), (429, True)):
                with self.subTest(sc=sc, status=status):
                    err = {"error": {"message": "Too many tokens" if limit else "Internal failure", "code": status}}
                    srv = upstream(self, calls=5, fail={2: (status, err)})
                    rc, evs = self.drive(sc, 100, srv)
                    self.assertNotEqual(rc, 0)
                    traj = self.convert(sc)
                    res = traj[-1]
                    self.assertEqual((res["terminal_reason"], res["is_error"]), ("api_error", True))
                    self.assertTrue(res["result"].startswith(budget.API_ERROR), res["result"])
                    self.assertEqual(bool(self.of(traj, "rate_limit_event")), limit)
                    self.assertEqual(budget.ended(self.tmp / "round.traj.jsonl", None)[0], "provider")

    def test_conversion_and_cost(self):
        for sc in ("kimi", "grok"):
            with self.subTest(sc):
                srv = upstream(self, calls=2)
                self.drive(sc, 100, srv)
                traj = self.convert(sc)
                self.assertEqual((traj[0]["model"], traj[0]["scaffold"]), (MODELS[sc][0], sc))
                asst = self.of(traj, "assistant")
                self.assertEqual(len(asst), 3)
                uses = [b for a in asst for b in a["message"]["content"] if b["type"] == "tool_use"]
                self.assertEqual([u["name"] for u in uses], ["Bash", "Bash"])
                res = traj[-1]
                self.assertEqual(res["usage"], {"input_tokens": 2400, "cache_read_input_tokens": 600,
                                                "cache_creation_input_tokens": 0, "output_tokens": 150})
                pin, pout, _w5, _w1, pcr = registry.prices(MODELS[sc][1])
                self.assertAlmostEqual(res["total_cost_usd"], (2400 * pin + 150 * pout + 600 * pcr) / 1e6, places=6)
                s = records.summarize(traj, "round.traj.jsonl")
                self.assertIn(f"- cost_from_usage: ${res['total_cost_usd']:.4f}", s)

    def test_the_cli_never_sees_a_credential(self):
        for sc in ("kimi", "grok"):
            with self.subTest(sc):
                srv = upstream(self, calls=1, command=LEAK)
                rc, evs = self.drive(sc, 100, srv)
                self.assertEqual(rc, 0, self.stderr)
                [f] = [f for f in self.fake() if "names" in f]
                self.assertEqual([n for n in f["names"] if n.startswith(("AWS_", "OPENAI_", "ANTHROPIC_")) or
                                  n.startswith("SWEFUZZ_") and n not in envvars.SESSION | {"SWEFUZZ_GROK_KEY"}],
                                 [])          # of SWEFUZZ_: the harness's own and Grok's dummy key (env_key) only
                self.assertIn("SWEFUZZ_MAX_CALLS", f["names"])
                self.assertEqual(f["task"], "Write tests.\n")
                text = self.raw.read_text()
                for secret in (AK, SK, TOKEN, GW_KEY, chat.DUMMY_KEY):
                    self.assertNotIn(secret, text)
                    self.assertNotIn(secret, self.stderr)
                h = srv.seen[0]["headers"]
                if sc == "kimi":                # signed by the proxy, never with the CLI's key
                    self.assertTrue(h.get("Authorization", "").startswith("AWS4-HMAC-SHA256 Credential=" + AK))
                else:                           # the gateway's bearer key, the path without /openai
                    self.assertEqual(h.get("Authorization"), f"Bearer {GW_KEY}")
                    self.assertEqual(srv.seen[0]["path"], "/v1/chat/completions")


class CapRace(TmpCase):
    """The request after the Nth call is cut even when the stdout reader has not counted that call yet (Kimi prints
    a call only after running it): the cut follows the call ids the proxy passed on, not the reader's count."""

    def session(self, sc):
        s = chat.Session(SimpleNamespace(max_calls=3, marker=None, max_wall=0), chat.ADAPTERS[sc],
                         SimpleNamespace(event=self.events.append))
        s.ids = ["c1", "c2", "c3"]                  # answered(): the model's three calls, passed on to the CLI
        s.calls = 2                                 # the reader has seen two of them
        return s

    def body(self, *ids):
        msgs = [{"role": "user", "content": "task"},
                {"role": "assistant", "tool_calls": [{"id": i, "function": {"name": "bash"}} for i in ids]},
                *({"role": "tool", "tool_call_id": i, "content": "ok"} for i in ids)]
        return json.dumps({"messages": msgs, "tools": []}).encode()

    def setUp(self):
        super().setUp()
        self.events = []
        for p in (mock.patch.object(chat, "CATCH_UP", 0.05), mock.patch.object(chat.budget, "stop")):
            p.start()
            self.addCleanup(p.stop)

    def test_the_cap_last_result_is_cut_before_the_count(self):
        for sc in ("kimi", "grok"):
            with self.subTest(sc):
                self.events.clear()
                s = self.session(sc)
                with self.assertRaises(ConnectionResetError):
                    s.rewrite("/v1" + chat.CHAT_PATH, self.body("c1", "c2", "c3"))
                self.assertEqual(s.cut_by, "calls")
                self.assertEqual([e["type"] for e in self.events], ["harness.cut"])

    def test_earlier_results_pass(self):
        s = self.session("kimi")
        body = self.body("c1", "c2")
        with mock.patch.object(s, "notice", lambda req, msgs, b: b):
            self.assertEqual(s.rewrite("/v1" + chat.CHAT_PATH, body), body)
        self.assertIsNone(s.cut_by)


def grok_args(**kw):
    return SimpleNamespace(**{"model": "grok-4.7", "max_calls": 100, "cmd_timeout": 600.0, "effort": "high",
                              "task": "/tmp/task.txt", "cli": "/opt/grok", "hook": "h", **kw})


class GrokScaffold(TmpCase):
    """Grok Build's settings (the Grok rounds' test_grok_scaffold.py): config, argv, env, result JSON."""

    def test_config_is_the_protocols(self):
        c = tomllib.loads(chat.Grok().config(grok_args(), "http://127.0.0.1:5555/openai/v1"))
        m = c["model"]["swefuzz-grok"]
        self.assertEqual((m["model"], m["base_url"], m["api_backend"], m["env_key"]),
                         ("grok-4.7", "http://127.0.0.1:5555/openai/v1", "chat_completions", "SWEFUZZ_GROK_KEY"))
        self.assertEqual(c["toolset"]["bash"]["timeout_secs"], 600)
        self.assertEqual(c["toolset"]["bash"]["max_timeout_secs"], 600)
        self.assertFalse(c["subagents"]["enabled"])
        self.assertFalse(c["memory"]["enabled"])
        self.assertTrue(c["disable_web_search"])
        self.assertNotIn("hooks", c)
        self.assertTrue(chat.Grok.notices_by_proxy and chat.Grok.gate_by_proxy)

    def test_command_line_and_env(self):
        env = {}
        argv, stdin = chat.Grok().setup(grok_args(), self.tmp, "http://127.0.0.1:5555/openai/v1", env)
        self.assertIsNone(stdin)
        self.assertEqual(argv[0], "/opt/grok/grok")
        self.assertEqual(argv[argv.index("--tools") + 1], "run_terminal_cmd,read_file,write,search_replace,list_dir,grep")
        self.assertEqual(argv[argv.index("--max-turns") + 1], "400")
        self.assertEqual(argv[argv.index("--effort") + 1], "high")
        self.assertIn("--always-approve", argv)
        self.assertEqual(env["SWEFUZZ_GROK_KEY"], chat.DUMMY_KEY)
        self.assertEqual((env["GROK_MEMORY"], env["GROK_SUBAGENTS"], env["GROK_DISABLE_AUTOUPDATER"]), ("0", "0", "1"))

    def test_grok_result_json_becomes_the_text_the_model_got(self):
        bash = json.dumps({"type": "Bash", "output": list(b"raw\n"), "output_for_prompt": "raw\n(for the model)",
                           "exit_code": 0, "timed_out": False, "signal": None})
        slow = json.dumps({"type": "Bash", "output": list(b""), "output_for_prompt": "Command timed out",
                           "exit_code": None, "timed_out": True})
        grep = json.dumps({"type": "GrepSearch", "stdout": list(b"a.c:1:x\n"), "stderr": list(b""), "exit_code": 0})
        bad = json.dumps({"type": "GrepSearch", "stdout": list(b""), "stderr": list(b"rg: denied"), "exit_code": 127})
        ls_ = json.dumps({"type": "ListDir", "Content": {"content": "- dir/\n"}})
        u = {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": i, "content": c, "is_error": False}
            for i, c in (("1", bash), ("2", slow), ("3", grep), ("4", bad), ("5", ls_), ("6", "plain"))]}}
        g = chat.Grok()
        self.assertEqual(g.results(u), [("1", "raw\n(for the model)", False), ("2", "Command timed out", True),
                                        ("3", "a.c:1:x\n", False), ("4", "rg: denied", True),
                                        ("5", "- dir/\n", False), ("6", "plain", False)])
        self.assertEqual(g.timeouts(u), 1)

    def test_cli_env_has_no_provider_keys(self):
        base = {"SWEFUZZ_GATEWAY_KEY": GW_KEY, "XAI_API_KEY": "x" * 20, "GROK_HOME": "/root/.grok",
                "AWS_ACCESS_KEY_ID": "a", "PATH": "/usr/bin", "SWEFUZZ_GROK_KEY": "y" * 20}
        self.assertEqual(chat.clean_env(base), {"PATH": "/usr/bin"})

    def test_side_requests_are_no_turns(self):
        """A request with another tool count (Grok's session title) is billed but no turn and no call."""
        raw = self.tmp / "r.grok.jsonl"

        def req(n, tools, calls):
            return {"type": "harness.request", "n": n, "path": "/openai/v1/chat/completions", "status": 200,
                    "tools": tools, "content": "", "tool_calls": calls,
                    "usage": {"prompt_tokens": 100, "completion_tokens": 10}, "error": None}
        lines = [{"type": "harness.start", "max_calls": 100, "gate": "proxy"},
                 req(1, 1, [{"id": "t", "name": "session_title", "arguments": "{}"}]),
                 req(2, 6, [{"id": "c1", "name": "run_terminal_cmd", "arguments": "{\"command\": \"ls\"}"}]),
                 {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "c1", "content": "x"}]}},
                 req(3, 6, []), {"type": "result", "subtype": "success"},
                 {"type": "harness.end", "calls": 1, "cut": False, "rc": 0, "max_calls": 100}]
        raw.write_text("".join(json.dumps(x) + "\n" for x in lines))
        out = self.tmp / "t.jsonl"
        chat.convert(raw, out, "grok-4.7", "grok", "grok-4.7")
        res = events(out)[-1]
        self.assertEqual((res["num_turns"], res["tool_calls"], res["side_requests"]), (3, 1, 1))
        self.assertEqual(res["usage"]["output_tokens"], 30)
