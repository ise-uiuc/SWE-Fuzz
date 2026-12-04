"""The Codex driver (agents/codex.py) against a fake `codex` that replays codex 0.162.1's --json events and SSE
trace, runs its hooks as codex does and each command as a child process (F-39, F-40, F-42, F-47). No network, no key: the provider's key is a fake one."""
import base64
import json
import os
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from tests.helpers import AGENTS, FIXTURES, PY, TmpCase, events
from swefuzz import envvars
from swefuzz.agents import budget, codex, registry
from swefuzz.agents.budget import Budget

KEY = "test-key-0000-not-a-key"
PID = "gpt-6.1-sol"
AK, SK = "AKIDEXAMPLE", "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY"     # the SigV4 test suite's example pair
TOKEN = "test-token-0000-not-a-token"


def jwt(exp: float) -> str:
    b = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")  # noqa
    return f"{b({'alg': 'none'})}.{b({'exp': exp, 'sub': 'token-0000-test'})}.sig"


CHATGPT = {"auth_mode": "chatgpt", "OPENAI_API_KEY": None, "last_refresh": "2026-10-19T00:00:00Z",
           "tokens": {"access_token": jwt(4102444800), "refresh_token": "ref-token-0000-not-a-token",
                      "id_token": "idt-token-0000-not-a-token", "account_id": "acct-1"}}


class CodexDriver(TmpCase):
    """codex.py run (the container's side) on the fake codex, then convert (the host's)."""

    def setUp(self):
        super().setUp()
        self.codex = self.tmp / "codex"
        (self.codex / "bin").mkdir(parents=True)
        (self.codex / "codex-path").mkdir()
        fake = self.codex / "bin" / "codex"
        fake.write_text((FIXTURES / "agents" / "fake_codex.py").read_text().replace("PYTHON", PY, 1))
        fake.chmod(0o755)
        (self.tmp / "task.txt").write_text("Write tests.\n")

    def drive(self, calls: int, max_calls: int, *opts: str, hook_before: str = "", model: str = PID,
              auth: tuple = ("--provider", "openai", "--base-url", "http://127.0.0.1:9/v1", "--env-key",
                             "TEST_CODEX_KEY"), **env):
        e = {k: v for k, v in os.environ.items() if k not in envvars.WIRING}
        e.update(TEST_CODEX_KEY=KEY, HOME=str(self.tmp), FAKE_CALLS=str(calls), FAKE_HOOKS=str(self.tmp / "hooks.jsonl"),
                 FAKE_ARGV=str(self.tmp / "argv.json"), SWEFUZZ_MAX_CALLS=str(max_calls),
                 SWEFUZZ_CALL_COUNT=str(self.tmp / "calls"), SWEFUZZ_TURN_STATE=str(self.tmp / "notices"),
                 SWEFUZZ_CMD_TIMEOUTS=str(self.tmp / "timeouts"), SWEFUZZ_CMD_TIMEOUT_S="600", **env)
        hook = f"{hook_before}{PY} {AGENTS / 'budget.py'} hook --calls"
        self.raw = self.tmp / "round.codex.jsonl"
        t0 = time.monotonic()
        with open(self.raw, "w") as fh:
            r = subprocess.run([PY, str(AGENTS / "codex.py"), "run", "--model", model, "--effort", "high",
                                "--max-calls", str(max_calls), "--task", str(self.tmp / "task.txt"), "--hook", hook,
                                *auth, "--codex", str(self.codex), "--home", str(self.tmp / "codex-home"), *opts],
                               env=e, stdout=fh, stderr=subprocess.PIPE, text=True, timeout=120, cwd=self.tmp)
        self.stderr = r.stderr
        return r.returncode, events(self.raw), time.monotonic() - t0

    def hooks(self) -> list[dict]:
        p = self.tmp / "hooks.jsonl"
        return events(p) if p.is_file() else []

    def convert(self, provider_model: str = PID) -> list[dict]:
        out = self.tmp / "round.traj.jsonl"
        with mock.patch.object(codex, "codex_pins", return_value={"CODEX_VERSION": "0.162.1", "CODEX_SHA256": "x"}):
            self.assertEqual(codex.convert(self.raw, out, PID, "openai", provider_model), 0)
        return events(out)

    def test_cut_at_the_call_cap(self):
        rc, evs, _ = self.drive(40, 20, "--max-wall", "300", "--marker", str(self.tmp / "cap.json"))
        self.assertEqual(rc, 0)
        cuts = [e for e in evs if e.get("type") == "harness.cut"]
        self.assertEqual([(c["by"], c["calls"]) for c in cuts], [("calls", 20)])
        end = evs[-1]
        self.assertEqual((end["type"], end["calls"], end["cut"], end["cut_by"]), ("harness.end", 20, True, "calls"))
        self.assertFalse(any(e.get("type") == "turn.completed" for e in evs))
        self.assertLessEqual(len([e for e in evs if e.get("type") == "item.completed"]), 22)
        self.assertFalse((self.tmp / "cap.json").exists())
        argv = json.loads((self.tmp / "argv.json").read_text())
        self.assertIn("--dangerously-bypass-approvals-and-sandbox", argv)
        self.assertEqual(argv[-2:], ["--", "Write tests.\n"])

    def test_parallel_calls_past_the_cap_never_run(self):
        """F-40: 2 calls, then one `exec` script's 5 at once at a cap of 4: the gate admits 2, refuses 3."""
        ran = self.tmp / "ran"
        rc, evs, _ = self.drive(2, 4, FAKE_PAR="5", FAKE_CMD=f"echo {{i}} >> {ran}; sleep 0.5")
        self.assertEqual(rc, 0, self.stderr)
        self.assertEqual(len(ran.read_text().split()), 4)
        end = evs[-1]
        self.assertEqual((end["calls"], end["admitted"], end["cut_by"]), (4, 4, "calls"))
        refused = [e for e in evs if e.get("type") == "harness.hook" and e.get("event") == "PreToolUse"]
        self.assertEqual(len(refused), 3)
        self.assertIn(budget.DENIED, refused[0]["notice"])

    def test_openai_gets_its_own_config_id(self):
        """F-47: codex 0.162.1 refuses a custom provider named `openai`: the config names it openai-api."""
        self.drive(1, 20)
        argv = json.loads((self.tmp / "argv.json").read_text())
        cfg = [argv[i + 1] for i, x in enumerate(argv) if x == "-c"]
        self.assertIn("model_provider=openai-api", cfg)
        self.assertIn("model_providers.openai-api.env_key=TEST_CODEX_KEY", cfg)
        self.assertIn("model_providers.openai-api.stream_max_retries=10", cfg)
        self.assertFalse([c for c in cfg if c.startswith("model_providers.openai.") or c == "model_provider=openai"])

    def test_notices_at_15_and_5_left(self):
        self.drive(25, 20)
        said = {h["call"]: json.loads(h["answer"])["hookSpecificOutput"]["additionalContext"]
                for h in self.hooks() if h["answer"]}
        self.assertEqual(sorted(said), [5, 15])
        self.assertEqual(said[5], "15 of 20 tool calls are left in this round. Finish the tests you are on and make "
                                  "sure the suite passes.")
        self.assertEqual(said[15], "5 tool calls are left. Stop adding tests now and write the closing summary.")

    def test_trajectory_and_cost(self):
        rc, _evs, _ = self.drive(3, 20, "--cmd-timeout", "600", "--max-wall", "300")
        self.assertEqual(rc, 0)
        traj = self.convert()
        init, res = traj[0], traj[-1]
        self.assertEqual((init["subtype"], init["scaffold"], init["usage_source"]), ("init", "codex", "sse trace"))
        uses = [b for e in traj if e["type"] == "assistant" for b in e["message"]["content"] if b["type"] == "tool_use"]
        self.assertEqual([u["name"] for u in uses], ["Bash"] * 3)
        self.assertEqual((res["subtype"], res["tool_calls"], res["cut"], res["num_turns"]), ("success", 3, False, 4))
        self.assertEqual(res["usage"], {"input_tokens": 800, "cache_read_input_tokens": 3200,
                                        "cache_creation_input_tokens": 0, "output_tokens": 200})
        # list price of gpt-6.1-sol (registry): 2.00 in, 10.00 out, 0.10 cache read per million
        self.assertAlmostEqual(res["total_cost_usd"], (800 * 2.0 + 3200 * 0.1 + 200 * 10.0) / 1e6)
        self.assertEqual(budget.ended(self.tmp / "round.traj.jsonl", self.tmp / "none.json"), ("agent", 3))

    def test_cut_trajectory_reads_as_a_capped_round(self):
        self.drive(30, 10)
        res = self.convert()[-1]
        self.assertEqual((res["subtype"], res["tool_calls"], res["cut_by"]), ("error_max_turns", 10, "calls"))
        self.assertEqual(budget.ended(self.tmp / "round.traj.jsonl", None), ("calls", 10))

    def test_a_turn_the_provider_ended_is_provider(self):
        """F-37: a turn.failed after a request reads as Claude Code's API error: provider."""
        rc, _, _ = self.drive(3, 20, FAKE_FAIL="Output blocked by content filtering policy")
        self.assertEqual(rc, 1)
        res, out = self.convert()[-1], self.tmp / "round.traj.jsonl"
        self.assertEqual((res["terminal_reason"], res["result"]),
                         ("api_error", "API Error: Output blocked by content filtering policy"))
        self.assertEqual(budget.ended(out, None), ("provider", 3))

    def test_unpriced_model_has_no_cost(self):
        self.drive(2, 20)
        out = self.tmp / "round.traj.jsonl"
        with mock.patch.dict(registry.PRICES, {k: v for k, v in registry.PRICES.items() if k != PID}, clear=True), \
                mock.patch.object(codex, "codex_pins", return_value={"CODEX_VERSION": "0.162.1", "CODEX_SHA256": "x"}):
            self.assertEqual(codex.convert(self.raw, out, PID, "openai", PID), 0)
        self.assertIsNone(events(out)[-1]["total_cost_usd"])

    def test_key_never_written(self):
        self.drive(2, 20, FAKE_CMD="echo $TEST_CODEX_KEY {i}")
        text = self.raw.read_text()
        self.assertNotIn(KEY, text)
        self.assertIn("[REDACTED] 1", text)

    def test_command_stopped_after_its_limit(self):
        rc, evs, took = self.drive(3, 20, "--cmd-timeout", "1", FAKE_SLOW="2")
        self.assertEqual(rc, 0)
        self.assertLess(took, 30)
        stops = [e for e in evs if e.get("type") == "harness.cmd_timeout"]
        self.assertEqual(len(stops), 1)
        self.assertIn("sleep 60", stops[0]["cmd"])
        said = {h["call"]: h["answer"] for h in self.hooks()}
        self.assertIn("A command ran longer than 10 minutes and was stopped.", said[2])

    def test_wall_cap(self):
        marker = self.tmp / "cap.json"
        rc, evs, took = self.drive(200, 100, "--max-wall", "1.5", "--marker", str(marker), FAKE_DELAY="0.2")
        self.assertEqual(rc, 0)
        self.assertLess(took, 30)
        self.assertEqual([c["by"] for c in evs if c.get("type") == "harness.cut"], ["wall"])
        self.assertEqual(json.loads(marker.read_text())["cap"], "wall")
        res = self.convert()[-1]
        self.assertEqual(budget.ended(self.tmp / "round.traj.jsonl", marker), ("wall", res["tool_calls"]))

    def test_bedrock_round_signs_outside_codex(self):
        """Backend bedrock: the SigV4 proxy beside codex; codex and its commands never see the AWS credentials."""
        seen = []

        class Up(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                seen.append({"path": self.path, "auth": self.headers.get("Authorization") or "", "body": body})
                data = b"event: response.completed\ndata: {}\n\n"
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        up = ThreadingHTTPServer(("127.0.0.1", 0), Up)
        threading.Thread(target=up.serve_forever, daemon=True).start()
        self.addCleanup(up.server_close)
        self.addCleanup(up.shutdown)
        url = f"http://127.0.0.1:{up.server_address[1]}"
        bid = "us.openai." + PID
        rc, evs, _ = self.drive(2, 20, model=bid, auth=(
            "--provider", "bedrock", "--base-url", codex.PROVIDERS["bedrock"]["base_url"], "--sigv4",
            "--upstream", url, "--catalog-slug", PID), FAKE_POST=str(self.tmp / "post.json"),
            FAKE_CMD="echo $FAKE_LEAK {i}", FAKE_LEAK=SK, AWS_ACCESS_KEY_ID=AK, AWS_SECRET_ACCESS_KEY=SK,
            AWS_SESSION_TOKEN=TOKEN, AWS_REGION="us-east-1")
        self.assertEqual(rc, 0, self.stderr)
        argv = json.loads((self.tmp / "argv.json").read_text())
        self.assertFalse([v for v in argv if ".env_key=" in v])
        names = json.loads((self.tmp / "argv.json.env").read_text())
        self.assertFalse({"AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"} & set(names))
        self.assertEqual(len(seen), 1)
        self.assertRegex(seen[0]["auth"], rf"^AWS4-HMAC-SHA256 Credential={AK}/\d{{8}}/us-east-1/bedrock/aws4_request")
        cat = json.loads((self.tmp / "codex-home" / "catalog.json").read_text())
        self.assertEqual([(m["slug"], m["multi_agent_version"]) for m in cat["models"]], [(PID, "v2"), (bid, None)])
        text = self.raw.read_text() + self.stderr
        self.assertNotIn(SK, text)
        self.assertNotIn(TOKEN, text)

    def test_chatgpt_sign_in_goes_to_codex_home_only(self):
        """F-47: the sign-in reaches codex as CODEX_HOME/auth.json (600), never its environment or the record."""
        line = json.dumps(CHATGPT, separators=(",", ":"))
        rc, _evs, _ = self.drive(3, 20, auth=("--provider", "chatgpt", "--base-url",
                                              "https://chatgpt.com/backend-api/codex", "--chatgpt-auth",
                                              "TEST_CHATGPT_AUTH"), TEST_CHATGPT_AUTH=line)
        self.assertEqual(rc, 0, self.stderr)
        f = self.tmp / "codex-home" / "auth.json"
        self.assertEqual((f.stat().st_mode & 0o777, json.loads(f.read_text())), (0o600, CHATGPT))
        argv = json.loads((self.tmp / "argv.json").read_text())
        self.assertIn("model_providers.chatgpt.requires_openai_auth=true", argv)
        self.assertNotIn("TEST_CHATGPT_AUTH", json.loads((self.tmp / "argv.json.env").read_text()))
        raw = self.raw.read_text() + self.stderr
        for t in CHATGPT["tokens"].values():
            if len(t) >= 12:
                self.assertNotIn(t, raw)


class CodexArgv(TmpCase):
    """The host side: the session's command line from the registry and the backend."""

    def test_session_argv_per_backend(self):
        task = self.tmp / "task.txt"
        task.write_text("t")
        spec = registry.get("sol")
        a = codex.Codex(python="/venv/bin/python")
        for backend, pid, auth in (("bedrock", "us.openai.gpt-6.1-sol", ["--sigv4"]),
                                   ("chatgpt", "gpt-6.1-sol", ["--chatgpt-auth", "CODEX_CHATGPT_AUTH"]),
                                   ("openai", "gpt-6.1-sol", ["--env-key", "OPENAI_API_KEY"])):
            argv = a.session_argv(task, spec, backend, Budget())
            self.assertEqual(argv[:3], ["/venv/bin/python", str(AGENTS / "codex.py"), "run"])
            self.assertEqual(argv[argv.index("--model") + 1], pid)
            self.assertEqual(argv[argv.index("--catalog-slug") + 1], "gpt-6.1-sol")
            self.assertEqual(argv[argv.index("--max-calls") + 1], "100")
            i = argv.index("--cmd-timeout")
            self.assertEqual(argv[i:i + 6], ["--cmd-timeout", "600", "--max-wall", "7200", "--marker",
                                             "/tmp/swefuzz-round-cap.json"])
            self.assertEqual(argv[argv.index("--hook") + 1], f"/venv/bin/python {AGENTS / 'budget.py'} hook --calls")
            k = argv.index("--base-url")
            self.assertEqual(argv[k + 2:k + 2 + len(auth)], auth)

    def test_refuses_unpriced_and_unknown(self):
        task = self.tmp / "task.txt"
        task.write_text("t")
        spec = registry.get("sol")
        with mock.patch.dict(registry.PRICES, {}, clear=True), self.assertRaises(SystemExit) as cm:
            codex.Codex().session_argv(task, spec, "openai", Budget())
        self.assertIn("UNPRICED", str(cm.exception))
        with self.assertRaises(SystemExit):
            codex.Codex().session_argv(task, spec, "gateway", Budget())
