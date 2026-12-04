"""The round's budget (F-39..F-42): `budget.py hook --cap` (Claude Code), `hook --calls` (the drivers' notices and
gate), `budget.py run` (the wall cap) and `ended` (how a round ended)."""
import json
import subprocess
import time

from tests.helpers import AGENTS, FIXTURES, PY, TmpCase
from swefuzz.agents import budget
from swefuzz.agents.budget import Budget

BUDGET = str(AGENTS / "budget.py")


class CapHook(TmpCase):
    """hook --cap, Claude Code's: the events claude sends, the answers it acts on."""

    def setUp(self):
        super().setUp()
        import os
        self.env = dict(os.environ, SWEFUZZ_MAX_CALLS="20", SWEFUZZ_CALL_COUNT=str(self.tmp / "c"),
                        SWEFUZZ_TURN_STATE=str(self.tmp / "s"))

    def hook(self, event: str, *flags: str, call: str = "") -> dict:
        r = subprocess.run([PY, BUDGET, "hook", *(flags or ("--cap",))], env=self.env, text=True,
                           input=json.dumps({"hook_event_name": event, "tool_name": "Read",
                                             **({"tool_use_id": call} if call else {})}), capture_output=True)
        self.assertEqual(r.returncode, 0)
        return json.loads(r.stdout) if r.stdout.strip() else {}

    def test_every_call_counts_and_the_last_ends_the_session(self):
        said = {}
        for i in range(1, 21):
            self.assertEqual(self.hook("PreToolUse", call=f"toolu_{i}"), {})
            said[i] = self.hook("PostToolUseFailure" if i % 3 == 0 else "PostToolUse", call=f"toolu_{i}")
        self.assertEqual(said[5]["hookSpecificOutput"]["additionalContext"][:28], "15 of 20 tool calls are left")
        self.assertEqual(said[15]["hookSpecificOutput"]["hookEventName"], "PostToolUseFailure")
        self.assertEqual({k for k, v in said.items() if v}, {5, 15, 20})
        self.assertIs(said[20]["continue"], False)
        self.assertIn(budget.DENIED, said[20]["stopReason"])
        pre = self.hook("PreToolUse", call="toolu_21")             # past the cap: refused, the session ends
        self.assertIs(pre["continue"], False)
        self.assertEqual(pre["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_parallel_calls_never_pass_the_cap(self):
        """F-40: the calls of one message run every PreToolUse before the first PostToolUse; each is counted when
        admitted, so 2 of 5 pass at 18 of 20."""
        (self.tmp / "c").write_text("18")
        procs = [subprocess.Popen([PY, BUDGET, "hook", "--cap"], env=self.env, text=True, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE) for _ in range(5)]
        pre = {}
        for i, p in enumerate(procs):
            o = p.communicate(json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Read",
                                          "tool_use_id": f"toolu_{i}"}))[0]
            pre[f"toolu_{i}"] = json.loads(o) if o.strip() else {}
        ran = [i for i, a in pre.items() if not a]
        self.assertEqual(len(ran), 2)
        self.assertTrue(all(a["hookSpecificOutput"]["permissionDecision"] == "deny" for a in pre.values() if a))
        self.assertEqual((self.tmp / "c").read_text(), "20")
        post = [subprocess.run([PY, BUDGET, "hook", "--cap"], env=self.env, text=True, capture_output=True,
                               input=json.dumps({"hook_event_name": "PostToolUse", "tool_name": "Read",
                                                 "tool_use_id": i})).stdout for i in ran]
        self.assertEqual((self.tmp / "c").read_text(), "20")      # counted once, when admitted
        self.assertEqual(sum('"continue": false' in o for o in post), 1)

    def test_a_call_no_pretooluse_admitted_counts_after(self):
        (self.tmp / "c").write_text("3")
        self.assertEqual(self.hook("PostToolUse"), {})
        self.assertEqual((self.tmp / "c").read_text(), "4")

    def test_no_budget_no_answer(self):
        self.env["SWEFUZZ_MAX_CALLS"] = ""
        self.assertEqual(self.hook("PostToolUse"), {})

    def test_bad_input_never_stops_the_chat(self):
        r = subprocess.run([PY, BUDGET, "hook", "--cap"], env=self.env, input="not json", capture_output=True,
                           text=True)
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_calls_mode_counts_only_codex_calls(self):
        self.env["SWEFUZZ_MAX_CALLS"] = "100"
        counts = []
        for name in ("exec", "write_stdin", "Bash", "apply_patch", "update_plan", "mcp__fs__read", "web_search"):
            r = subprocess.run([PY, BUDGET, "hook", "--calls"], env=self.env, capture_output=True, text=True,
                               input=json.dumps({"tool_name": name}))
            self.assertEqual(r.stdout, "")
            counts.append((self.tmp / "c").read_text() if (self.tmp / "c").exists() else "")
        self.assertEqual(counts, ["", "", "1", "2", "3", "4", "5"])

    def test_calls_mode_reads_the_drivers_count_and_says_each_notice_once(self):
        """F-42: notices from the driver's own count, said once."""
        driver, log = self.tmp / "driver", self.tmp / "hooks.jsonl"
        self.env.update(SWEFUZZ_CALL_COUNT_DRIVER=str(driver), SWEFUZZ_HOOK_LOG=str(log))

        def at(n: int, name: str = "exec") -> str:
            driver.write_text(str(n))
            r = subprocess.run([PY, BUDGET, "hook", "--calls"], env=self.env, capture_output=True, text=True,
                               input=json.dumps({"hook_event_name": "PostToolUse", "tool_name": name}))
            return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"] if r.stdout.strip() else ""

        said = [at(4), at(5), at(5, "Bash"), at(9), at(16), at(16)]
        self.assertEqual([s[:28] for s in said], ["", "15 of 20 tool calls are left", "", "",
                                                   "4 tool calls are left. Stop ", ""])
        rows = [json.loads(x) for x in log.read_text().splitlines()]
        self.assertEqual([(r["tool"], r["calls"], bool(r["notice"])) for r in rows],
                         [("exec", 4, False), ("exec", 5, True), ("Bash", 5, False), ("exec", 9, False),
                          ("exec", 16, True), ("exec", 16, False)])

    def test_gate_refuses_a_kimi_call_past_its_place(self):
        """F-40 for Kimi: a call at a place past N among the ids the proxy passed on is refused."""
        ids = self.tmp / "ids"
        ids.write_text("".join(f"call_{i}\n" for i in range(1, 23)))
        self.env.update(SWEFUZZ_CALL_IDS_DRIVER=str(ids), SWEFUZZ_CALL_COUNT_DRIVER=str(self.tmp / "d"))
        self.assertEqual(self.hook("PreToolUse", "--calls", call=""), {})       # no id: not refused by place
        r = subprocess.run([PY, BUDGET, "hook", "--calls"], env=self.env, text=True, capture_output=True,
                           input=json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash",
                                             "tool_call_id": "call_21"}))
        self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")


class RoundCap(TmpCase):
    """budget.py run around a session that outlives the round, and ended()."""

    def cap(self, script: str, wall: str = "1") -> tuple[int, float]:
        t0 = time.monotonic()
        rc = subprocess.run([PY, BUDGET, "run", "--wall", wall, "--marker", str(self.tmp / "m.json"), "--", "bash",
                             "-c", script], timeout=60).returncode
        return rc, time.monotonic() - t0

    def test_sigint_first(self):
        rc, took = self.cap(f"trap 'echo interrupted > {self.tmp}/int; exit 130' INT; sleep 30 & wait")
        self.assertEqual(rc, 0)
        self.assertLess(took, 5)
        self.assertEqual((self.tmp / "int").read_text(), "interrupted\n")
        self.assertEqual(json.loads((self.tmp / "m.json").read_text())["cap"], "wall")

    def test_in_time_no_marker(self):
        rc, _ = self.cap("exit 3", wall="20")
        self.assertEqual(rc, 3)
        self.assertFalse((self.tmp / "m.json").exists())

    def traj(self, *evs):
        t = self.tmp / "t.jsonl"
        t.write_text("".join(json.dumps(e) + "\n" for e in evs))
        return budget.ended(t, self.tmp / "absent.json")

    def test_ended_reads_claude_trajectories(self):
        use = lambda i: {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"u{i}"}]}}  # noqa
        denied = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "u3", "is_error": True,
                  "content": "PreToolUse:Bash hook error: the round's tool calls are used up (2 of 2)"}]}}
        stopped = {"type": "result", "subtype": "success", "terminal_reason": "hook_stopped"}
        self.assertEqual(self.traj(use(1), use(2), use(3), denied, stopped), ("calls", 2))
        self.assertEqual(self.traj(use(1), {"type": "result", "subtype": "success"}), ("agent", 1))
        self.assertEqual(self.traj(use(1), {"type": "result", "subtype": "error_max_turns"}), ("max_turns", 1))
        self.assertEqual(self.traj(use(1)), ("none", 1))

    def test_a_provider_ended_round_is_provider(self):
        """F-37: terminal_reason api_error, an api_error_status, an "API Error:" result text, or an API error
        message: provider, whatever the result's subtype."""
        use = lambda i: {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"u{i}"}]}}  # noqa
        api_msg = {"type": "assistant", "is_api_error_message": True,
                   "message": {"content": [{"type": "text", "text": "API Error: Output blocked"}]}}
        for res in ({"terminal_reason": "api_error"}, {"api_error_status": 529},
                    {"result": "API Error: Output blocked by content filtering policy"}):
            self.assertEqual(self.traj(use(1), use(2), {"type": "result", "subtype": "success", **res}),
                             ("provider", 2))
        self.assertEqual(self.traj(use(1), api_msg, {"type": "result", "subtype": "success"}), ("provider", 1))

    def test_the_real_filtered_round_fixture(self):
        """A Claude Code round the content filter ended after 26 of 100 calls (a scrubbed recording)."""
        traj = FIXTURES / "agents" / "filtered-round.traj.jsonl"
        self.assertEqual(budget.ended(traj, self.tmp / "absent.json"), ("provider", 26))
        self.assertEqual(budget.by_tool(traj), [("Bash", 26)])
        self.assertEqual(budget.reason(traj), "API Error: Output blocked by content filtering policy")


class BudgetId(TmpCase):
    def test_the_paper_budget(self):
        b = Budget()
        self.assertEqual((b.calls, b.cmd_timeout, b.round_wall, b.max_turns()), (100, 600, 7200, 400))
        self.assertEqual(b.id(), "calls cmd=600s round=7200s")       # run.json's "budget" in every paper run
