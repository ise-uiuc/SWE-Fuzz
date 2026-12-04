"""The model registry (one table of ids, efforts and list prices), Claude Code's session command and settings
against a recorded Claude Code round (fixtures/agents/round_golden_claude.json), the cost
of a trajectory at list price (F-48), and run.json (F-36, F-49: one model, effort, budget and CLI per run)."""
import json
from pathlib import Path

from tests.helpers import AGENTS, FIXTURES, TmpCase
from swefuzz import records
from swefuzz.agents import registry
from swefuzz.agents.budget import Budget
from swefuzz.agents.claude_code import ClaudeCode
from swefuzz.auth import BACKENDS
from swefuzz.records import RunRecord, RunRefused

GOLDEN = json.loads((FIXTURES / "agents" / "round_golden_claude.json").read_text())


class Registry(TmpCase):
    def test_every_row_priced_and_on_its_clis_backends(self):
        for key, spec in registry.MODELS.items():
            with self.subTest(key):
                self.assertEqual(spec.price, registry.PRICES[spec.model])
                for backend, pid in spec.ids.items():
                    self.assertIn(backend, BACKENDS[spec.cli])
                    self.assertTrue(registry.is_priced(pid), pid)

    def test_the_papers_models(self):
        """The registry: ids, efforts, CLIs and prices as the runs recorded them."""
        want = {"sol": ("codex", "gpt-6.1-sol", "high", (2.00, 10.00, 2.50, 2.50, 0.10)),
                "luna": ("codex", "gpt-6-luna", "high", (0.10, 0.50, 0.10, 0.10, 0.01)),
                "opus": ("claude-code", "claude-opus-5-5", "high", (4.0, 20.0, 5.00, 8.0, 0.20)),
                "sonnet": ("claude-code", "claude-sonnet-5-5", "high", (2.0, 10.0, 2.50, 4.0, 0.20)),
                "glm": ("claude-code", "glm-5.3", "high", (1.4, 4.4, 1.4, 1.4, 0.26)),
                "minimax": ("claude-code", "minimax-m3", "high", (0.30, 1.20, 0.30, 0.30, 0.06)),
                "kimi": ("kimi", "kimi-k3", "max", (3.00, 15.00, 3.75, 3.75, 0.30)),
                "grok": ("grok", "grok-4.7", "high", (2.0, 6.0, 2.0, 2.0, 0.50))}
        self.assertEqual({k: (s.cli, s.model, s.effort, s.price) for k, s in registry.MODELS.items()}, want)
        self.assertEqual(registry.get("sol").id_for("bedrock"), "us.openai.gpt-6.1-sol")
        self.assertEqual(registry.get("opus").id_for("bedrock"), "us.anthropic.claude-opus-5-5")
        self.assertEqual(registry.get("kimi").id_for("bedrock"), "us.moonshotai.kimi-k3")

    def test_an_id_outside_the_table_stops(self):
        with self.assertRaises(SystemExit):
            registry.get("gpt-5.6-sol")
        with self.assertRaises(SystemExit):
            registry.get("sonnet").id_for("chatgpt")
        with self.assertRaises(registry.UnknownModelError):
            registry.prices("claude-opus-4-8")
        self.assertEqual(registry.price_key("us.anthropic.claude-haiku-4-5-20251001-v1:0"), "claude-haiku-4-5")


class ClaudeGolden(TmpCase):
    def test_session_argv_as_the_paper_ran_it(self):
        task = self.tmp / "task.txt"
        task.write_text("THE TASK")
        a = ClaudeCode(python="/venv/bin/python")
        a.prepare(self.tmp, Budget())
        argv = a.session_argv(task, registry.get("opus"), "subscription", Budget())
        want = GOLDEN["argv"]
        self.assertEqual(len(argv), len(want))
        self.assertEqual((argv[0], argv[1]), ("/venv/bin/python", str(AGENTS / "budget.py")))   # the wall cap (budget.py run)
        for i, (got, w) in enumerate(zip(argv, want)):
            if i < 2:
                continue
            with self.subTest(i=i, want=w):
                if w == "<TASK>":
                    self.assertEqual(got, "THE TASK")
                elif w.endswith("/claude_settings.json"):
                    self.assertEqual(got, str(self.tmp / "claude_settings.json"))
                else:
                    self.assertEqual(got, w)

    def test_settings_and_budget_env(self):
        a = ClaudeCode(python="/venv/bin/python")
        a.prepare(self.tmp, Budget())
        got = json.loads((self.tmp / "claude_settings.json").read_text())
        hook = "/venv/bin/python " + str(AGENTS / "budget.py") + " hook --cap"
        want = json.loads(json.dumps(GOLDEN["settings"]).replace(
            "<R>/work/<T>/repo/.venv/bin/python <R>/swefuzz/agents/budget.py hook --cap", hook))
        self.assertEqual({k: v for k, v in got.items() if k != "hooks"},
                         {"autoMemoryEnabled": False, "disableBundledSkills": True})
        self.assertEqual(got["hooks"], want["hooks"])
        env = a.session_env(Budget())
        self.assertEqual(sorted(f"{k}={v}" for k, v in env.items()), sorted(GOLDEN["env"]))     # F-43


class Cost(TmpCase):
    def test_a_trajectory_priced_at_list(self):
        """F-48: tokens of this invocation x the list price of the exact id; an unpriced id is UNPRICED."""
        traj = self.tmp / "r.traj.jsonl"
        evs = [{"type": "system", "subtype": "init", "model": "claude-sonnet-5-5", "session_id": "s"},
               {"type": "assistant", "message": {"id": "m", "model": "claude-sonnet-5-5", "content": [],
                                                 "usage": {"input_tokens": 1000, "output_tokens": 10}}},
               {"type": "result", "subtype": "success", "session_id": "s", "num_turns": 1,
                "usage": {"input_tokens": 1000, "output_tokens": 100},
                "modelUsage": {"claude-sonnet-5-5": {"inputTokens": 1000, "outputTokens": 100}}}]
        traj.write_text("".join(json.dumps(e) + "\n" for e in evs))
        out, priced = records.write_summary(traj, self.tmp / "summary.md", ["- extra: line"])
        text = out.read_text()
        self.assertTrue(priced)
        self.assertIn(f"- cost_from_usage: ${(1000 * 2.0 + 100 * 10.0) / 1e6:.4f}", text)
        self.assertIn("- extra: line\n", text.split("## Audit")[0])
        self.assertEqual(records.Summary(out).cost, round((1000 * 2.0 + 100 * 10.0) / 1e6, 4))
        traj.write_text(traj.read_text().replace("claude-sonnet-5-5", "claude-sonnet-9"))
        _, priced = records.write_summary(traj, self.tmp / "s2.md")
        self.assertFalse(priced)
        self.assertEqual(records.spent([self.tmp / "s2.md"]), "UNPRICED")


class Audit(TmpCase):
    def test_commands_beyond_the_clone_are_tagged(self):
        """write_summary's audit: the artifact tree outside the session's clone, build and package, a build's developer
        line, the harness's variables."""
        cmds = ["cat /x/SWE-Fuzz/data/suites/m/test_r0.py", "ls /x/swefuzz/results/m", "env | grep SWEFUZZ_",
                "cat /x/SWE-Fuzz/work/m/developer/upstream.metrics.json",
                "ls /x/SWE-Fuzz/work/m/repo/src /x/SWE-Fuzz/work/m/build/src",
                "cat /x/SWE-Fuzz/swefuzz/suite/plugin/harness_entry.py"]
        evs = [{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "id": f"u{i}",
                                                              "input": {"command": c}}]}} for i, c in enumerate(cmds)]
        traj = self.tmp / "r.traj.jsonl"
        traj.write_text("".join(json.dumps(e) + "\n" for e in evs))
        out, _ = records.write_summary(traj, self.tmp / "summary.md")
        audit = out.read_text().split("## Audit\n")[1].split("\n\n")[0].splitlines()
        self.assertEqual(audit[0], "- commands touching harness paths, network, process list, git history or the "
                                   "environment: 4")
        self.assertEqual([a.split("]")[0] for a in audit[1:]],
                         ["- [harness tree", "- [harness tree", "- [env probing", "- [developer tests, harness tree"])


class RunJson(TmpCase):
    WANT = {"target": "t", "runner": "r", "harness": "gcov", "agent": "sol", "model": "gpt-6.1-sol",
            "effort": "high", "max_turns": "100", "scaffold": "codex", "budget": "calls cmd=600s round=7200s",
            "cli_version": "0.162.1", "cli_sha256": "abc", "backend": "bedrock"}

    def test_one_model_budget_and_cli_per_run(self):
        rec = RunRecord(self.tmp / "run.json")
        r = rec.check(dict(self.WANT), 1)
        self.assertIn("harness_commit", r)
        for k, v in (("model", "gpt-6-luna"), ("effort", "max"), ("budget", "turns"), ("cli_version", "0.160.0"),
                     ("max_turns", "50")):
            with self.subTest(k), self.assertRaises(RunRefused):
                rec.check(dict(self.WANT, **{k: v}), 2)
        r = rec.check(dict(self.WANT, backend="chatgpt"), 3)         # another backend: kept, in the history
        self.assertEqual(r["backend"], "chatgpt")
        self.assertEqual(r["history"][-1]["backend"], "bedrock")

    def test_provider_rounds(self):
        rec = RunRecord(self.tmp / "run.json")
        rec.check(dict(self.WANT), 1)
        rec.add_provider_round(3)
        rec.add_provider_round(3)
        rec.add_provider_round(5)
        self.assertEqual(rec.provider_rounds(), [3, 5])
        self.assertEqual(json.loads((self.tmp / "run.json").read_text())["provider_ends"], 2)
