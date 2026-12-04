"""The round loop (gen.sh / run.sh rules): StopRule in hundredths (F-35), and RoundRunner's state machine with a fake
sandbox that replays scripted sessions, a fake acceptor and a fake scorer: rounds that never reached the model (F-38),
provider ends (F-37), a usage limit, a memory kill (F-23), a changed build (F-12), a held acceptance (F-20, F-29),
resume (flat count and provider rounds read back), --stop-after, the developer-test ceiling (F-13), run.json (F-36, F-49)."""
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace

from tests.helpers import TmpCase
from swefuzz.agents.base import Adapter
from swefuzz.auth import Credentials
from swefuzz.records import RunRefused
from swefuzz.rounds import RoundRunner, RunStopped, StopRule
from swefuzz.coverage.scorer import MeasureBroken
from swefuzz.sandbox import BuildChanged, MemoryCapHit, SessionOutcome
from swefuzz.target import Build

SECRET = "sk-test-secret-value-0000"


class StopRuleTable(TmpCase):
    def test_hundredths(self):
        """F-35: a rise of exactly flat_pp is not flat, in float it fell either side of it."""
        whole = StopRule(0.1, 3)
        self.assertFalse(whole.is_flat("60.23", "60.33"))
        self.assertFalse(whole.is_flat("86.43", "86.53"))        # 86.53 - 86.43 < 0.1 in floating point
        self.assertTrue(whole.is_flat("86.43", "86.52"))
        r = StopRule(0.5, 2)
        self.assertFalse(r.is_flat("60.00", "60.50"))              # exactly 0.50: not flat
        self.assertTrue(r.is_flat("60.00", "60.49"))
        self.assertTrue(r.is_flat("60.00", "59.00"))               # a fall is flat
        self.assertFalse(r.is_flat("10", "90"))

    def test_resume_counts_on(self):
        r = StopRule(0.5, 2)
        self.assertEqual(r.flat_run(["50", "60", "60.2"]), 1)     # a resumed run ends with 1 flat round
        self.assertEqual(r.flat_run(["50", "60.2", "60.4", "61"]), 0)
        self.assertEqual(r.flat_run(["50"]), 0)
        self.assertTrue(r.stops(2) and not r.stops(1) and not StopRule(0.5, 0).stops(9))


def traj(kind: str) -> str:
    use = {"type": "assistant", "message": {"id": "m1", "model": "claude-sonnet-5-5",
                                            "usage": {"input_tokens": 10, "output_tokens": 5},
                                            "content": [{"type": "tool_use", "id": "u1", "name": "Bash",
                                                         "input": {"command": "ls"}}]}}
    init = {"type": "system", "subtype": "init", "model": "claude-sonnet-5-5", "session_id": "s"}
    ok = {"type": "result", "subtype": "success", "session_id": "s", "num_turns": 1,
          "usage": {"input_tokens": 10, "output_tokens": 5}, "result": "done"}
    evs = {"reached": [init, use, ok],
           "unreached": [init, {"type": "result", "subtype": "success", "result": "API Error: 401"}],
           "silent": [init, {"type": "result", "subtype": "success", "result": "no tool call"}],
           "limit": [init, {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected"}},
                     {"type": "result", "subtype": "success", "result": "usage limit"}],
           "limit_reached": [init, use, {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected"}}, ok],
           "provider": [init, use, dict(ok, terminal_reason="api_error", result="API Error: blocked")],
           "oom": [init, use], "build": [init, use, ok], "held": [init, use, ok], "leak": [init, use, ok]}[kind]
    return "".join(json.dumps(e) + "\n" for e in evs)


class FakeSandbox:
    """Replays a script: one kind per session (reached, unreached, limit, limit_reached, provider, oom, build, held)."""

    def __init__(self, script):
        self.script, self.calls, self.test_memory = list(script), [], "24g"

    def session(self, cmd, *, out, repo, suite, build, run_dir, tmp, env, creds, cpus, memory, name, binds=(),
                probe=None):
        kind = self.script.pop(0)
        self.calls.append({"kind": kind, "memory": memory, "env": env, "task": (run_dir / "task.txt").read_text()})
        out.write_text(traj(kind))
        n = len(self.calls)
        (suite / f"test_s{n}.py").write_text("def test_x():\n    pass\n" + (f"# {SECRET}\n" if kind == "leak" else ""))
        if "targeted" in self.calls[-1]["task"]:
            (suite / "test_r0_temp.py").write_text("def test_unit():\n    pass\n")
        return SessionOutcome(rc=137 if kind == "oom" else 0, build_changed=["bin/x 1 2 0o755"] if kind == "build" else [],
                              oom=kind == "oom", tmp_limit=False)


class FakeAcceptor:
    def __init__(self, sandbox):
        self.sandbox, self.accepted = sandbox, []

    def snapshot(self, suite):
        return suite

    def accept(self, suite, prior, round_id, *, prepass, cache, session, targeted=False):
        self.accepted.append((round_id, targeted))
        held = self.sandbox.calls and self.sandbox.calls[-1]["kind"] == "held"
        return SimpleNamespace(status="held" if held else "ok", dropped_failing=0, dropped_unit=0, conftest_removed=[],
                               violations=[], log="")


class FakeScorer:
    def __init__(self, pcts, kill_first=False):
        self.pcts, self.kill = list(pcts), kill_first
        self.memory = []

    def measure_suite(self, suite, *, cache, prepass, round_id, empty_ok=None, full=False):
        if self.kill:
            self.kill = False
            raise MemoryCapHit("killed")
        pct = self.pcts.pop(0)
        if isinstance(pct, Exception):                 # what job A's Scorer and the Sandbox raise
            raise pct
        report = SimpleNamespace(save=lambda p: Path(p).write_text("{}\n"))
        return report, {"coverage": {"branch": {"pct": pct, "covered": 1, "total": 2}, "line": {}}, "pytest": {}}


class FakeAdapter(Adapter):
    cli = "claude-code"

    def session_argv(self, task, spec, backend, budget):
        return ["agent", str(task)]


PROTOCOL = SimpleNamespace(calls=100, cmd_timeout=600, round_wall=7200, max_rounds=20, flat_pp=0.5, flat_rounds=2,
                           unit_min=40, unit_max=100, unit_members=12, proximity=True)


class RunnerBase(TmpCase):
    """The fakes' target, build, results dir and credentials (shared with the targeted runner's tests)."""

    def setUp(self):
        super().setUp()
        os.environ["HOME"] = str(self.tmp / "home")          # the session's run dirs go under ~/.cache/swefuzz
        self.addCleanup(os.environ.__setitem__, "HOME", os.environ.get("HOME", "/tmp"))
        hold = self.tmp / "work" / "toy"                     # Build's layout: work/<module>/{repo,build,env.stamp,developer}
        repo, build = hold / "repo", hold / "build"
        for d in (repo / "bin", build, self.tmp / "venv" / "bin"):
            d.mkdir(parents=True)
        (hold / "env.stamp").write_text("stamp\n")
        self.target = SimpleNamespace(name="toy", cli="toy", binary="bin/toy", cov_source="src", cov_omit="", slice="",
                                      cli_env="", upstream_tests="", session_memory="", test_memory="")
        self.build = SimpleNamespace(target=self.target, repo=repo, build_dir=build, plain_binary=repo / "bin" / "toy",
                                     measure_binary=build / "toy", venv_python=self.tmp / "venv" / "bin" / "python",
                                     stamp_file=hold / "env.stamp", developer_dir=hold / "developer",
                                     check_stamp=lambda: None, check_gcda_path=lambda: None,
                                     sweep=lambda: None)
        self.build.check_ceiling = lambda m=None: Build.check_ceiling(self.build, m)     # job A's F-13 rule
        self.results = self.tmp / "results" / "toy" / "run1"
        self.developer = hold / "developer" / "upstream.metrics.json"      # the build's developer-test ceiling (F-13), the default
        self.developer.parent.mkdir(parents=True)
        time.sleep(0.01)
        self.developer.write_text("{}\n")
        self.creds = Credentials(names=["CLAUDE_CODE_OAUTH_TOKEN"], env={"CLAUDE_CODE_OAUTH_TOKEN": SECRET}, files=[],
                                 egress=["api.anthropic.com"], secrets=[SECRET], source="test", agent="claude-code",
                                 backend="subscription")
        self.log = []

    def runner(self, script, pcts, protocol=PROTOCOL, kill_first=False, agent="sonnet"):
        sb = FakeSandbox(script)
        r = RoundRunner(self.target, self.build, agent, "subscription", protocol, self.results, 4, sb,
                        scorer=FakeScorer(pcts, kill_first), acceptor=FakeAcceptor(sb), adapter=FakeAdapter(),
                        creds=self.creds, render=lambda t, env: f"round {env['TASK_COUNTED_ROUND']} of at most "
                                                                f"{env['TASK_MAX_ROUNDS']} ({t.name})",
                        tools=lambda *a, **k: None, log=self.log.append)
        return r, sb

    def curve(self):
        return [line.split("\t")[0] + ":" + line.split("\t")[4]
                for line in (self.results / "curve.tsv").read_text().splitlines()[1:]]


class Runner(RunnerBase):
    def test_rounds_until_the_stop_rule(self):
        r, sb = self.runner(["reached"] * 6, ["50", "60", "60.3", "60.6"])
        s = r.run()
        self.assertEqual((s.first, s.last, s.stop, s.exit), (1, 4, "flat", 0))
        self.assertEqual(self.curve(), ["1:50", "2:60", "3:60.3", "4:60.6"])
        self.assertEqual([c["task"] for c in sb.calls][:2], ["round 1 of at most 20 (round.txt)",
                                                             "round 2 of at most 20 (round.txt)"])
        self.assertEqual((r.suite / "ROUND").read_text(), "4\n")
        rec = json.loads((self.results / "run.json").read_text())
        self.assertEqual((rec["model"], rec["agent"], rec["effort"], rec["budget"], rec["max_turns"], rec["scaffold"]),
                         ("claude-sonnet-5-5", "sonnet", "high", "calls cmd=600s round=7200s", "100", "claude-code"))
        self.assertIn("harness_commit", rec)
        self.assertTrue((self.results / "rounds" / "r01" / "summary.md").is_file())
        self.assertIn("- round end: agent, 1 of 100 tool calls", (self.results / "rounds/r01/summary.md").read_text())
        self.assertTrue((self.results / "suite" / "test_s1.py").is_file())
        env = sb.calls[0]["env"]
        self.assertEqual((env["SWEFUZZ_MAX_CALLS"], env["SWEFUZZ_LANG"]), ("100", "c"))

    def test_unreached_rounds_keep_their_number_and_two_stop(self):
        r, sb = self.runner(["reached", "unreached", "reached", "unreached", "unreached"], ["50", "60", "70"])
        s = r.run()
        self.assertEqual((s.stop, s.exit), ("unreached", 3))
        self.assertEqual(self.curve(), ["1:50", "2:60"])
        self.assertEqual([c["task"].split(" of")[0] for c in sb.calls],
                         ["round 1", "round 2", "round 2", "round 3", "round 3"])

    def test_provider_rounds_are_measured_not_counted(self):
        r, sb = self.runner(["reached", "provider", "reached", "provider", "provider"], ["50", "52", "60", "61", "62"])
        s = r.run()
        self.assertEqual((s.stop, s.last), ("provider", 5))
        self.assertEqual(self.curve(), ["1:50", "2:52", "3:60", "4:61", "5:62"])
        # the task states counted rounds and the cap in counted rounds
        self.assertEqual([c["task"] for c in sb.calls],
                         ["round 1 of at most 20 (round.txt)", "round 2 of at most 20 (round.txt)",
                          "round 2 of at most 20 (round.txt)", "round 3 of at most 20 (round.txt)",
                          "round 3 of at most 20 (round.txt)"])
        self.assertEqual(json.loads((self.results / "run.json").read_text())["provider_rounds"], [2, 4, 5])
        self.assertTrue((self.results / "rounds/r02/provider_end").is_file())

    def test_a_provider_round_is_out_of_the_stop_rule(self):
        # 50 -> (provider 50.1) -> 50.2 -> 50.3: flat counted from round 1 to 3 and 3 to 4 only
        r, sb = self.runner(["reached", "provider", "reached", "reached", "reached"], ["50", "50.1", "50.2", "50.3"])
        s = r.run()
        self.assertEqual((s.stop, s.last), ("flat", 4))

    def test_a_usage_limit_stops_after_the_measured_round(self):
        r, sb = self.runner(["reached", "limit_reached", "reached"], ["50", "60"])
        s = r.run()
        self.assertEqual((s.stop, s.exit, s.last), ("usage_limit", 0, 2))
        self.assertEqual(self.curve(), ["1:50", "2:60"])
        self.assertTrue((self.results / "rounds/r02/usage_limit").is_file())

    def test_a_usage_limit_before_the_model_stops_unmeasured(self):
        r, sb = self.runner(["limit"], [])
        s = r.run()
        self.assertEqual((s.stop, s.exit), ("usage_limit", 0))
        self.assertFalse((self.results / "curve.tsv").exists())

    def test_a_memory_kill_reruns_the_round_once_at_twice_the_cap(self):
        r, sb = self.runner(["reached", "oom", "reached", "oom", "oom"], ["50", "60", "70"])
        s = r.run()
        self.assertEqual([c["memory"] for c in sb.calls], ["8g", "8g", "16g", "16g"])   # a kill at twice: stop
        self.assertEqual((s.stop, s.exit), ("memory", 3))
        self.assertFalse((r.suite / "test_s2.py").exists())       # the killed session's tests restored away
        self.assertTrue((r.suite / "test_s3.py").exists())

    def test_a_scoring_kill_measures_again_at_twice_the_cap(self):
        r, sb = self.runner(["reached", "reached"], ["50", "60"], kill_first=True,
                            protocol=SimpleNamespace(**{**vars(PROTOCOL), "max_rounds": 1}))
        s = r.run()
        self.assertEqual(self.curve(), ["1:50"])
        self.assertEqual(sb.test_memory, "48g")

    def test_a_changed_build_restores_and_stops_and_refuses_the_next_run(self):
        r, sb = self.runner(["reached", "build"], ["50", "60"])
        s = r.run()
        self.assertEqual((s.stop, s.exit), ("build_changed", 3))
        self.assertFalse((r.suite / "test_s2.py").exists())
        self.assertTrue((self.results / "rounds/r02/build_changed").is_file())
        r2, _ = self.runner(["reached"], ["70"])
        with self.assertRaises(RunStopped):
            r2.run()
        self.build.stamp_file.write_text("rebuilt\n")                   # a rebuild (newer stamp) lifts it
        future = time.time() + 5
        os.utime(self.build.stamp_file, (future, future))
        os.utime(self.developer, (future + 1, future + 1))
        self.assertEqual(r2.run(rounds=1).measured, [2])

    def test_a_broken_measurement_restores_and_stops(self):
        """F-20: Scorer's MeasureBroken (job A) is no round: the suite as before the session, the run stops."""
        r, sb = self.runner(["reached", "reached"], ["50", MeasureBroken("the agent suite ran no test")])
        s = r.run()
        self.assertEqual((s.stop, s.exit, s.measured), ("measure_broken", 3, [1]))
        self.assertFalse((r.suite / "test_s2.py").exists())
        self.assertTrue((self.results / "rounds/r02/measure_broken").is_file())
        self.assertEqual(self.curve(), ["1:50"])

    def test_a_build_changed_while_scoring_restores_stops_and_refuses_the_next_run(self):
        """F-12: the Sandbox's BuildChanged from a scoring run: no round, suite restored, no run until a rebuild."""
        r, sb = self.runner(["reached", "reached"], ["50", BuildChanged("the measurement build changed")])
        s = r.run()
        self.assertEqual((s.stop, s.exit), ("build_changed", 3))
        self.assertFalse((r.suite / "test_s2.py").exists())
        self.assertTrue((self.results / "rounds/r02/build_changed").is_file())
        with self.assertRaises(RunStopped):
            self.runner(["reached"], ["70"])[0].run()

    def test_a_held_acceptance_restores_and_stops(self):
        r, sb = self.runner(["reached", "held"], ["50", "60"])
        s = r.run()
        self.assertEqual((s.stop, s.exit), ("measure_broken", 3))
        self.assertFalse((r.suite / "test_s2.py").exists())
        self.assertTrue((self.results / "rounds/r02/measure_broken").is_file())

    def test_resume_reads_flat_count_and_provider_rounds_back(self):
        r, _ = self.runner(["reached", "reached"], ["50", "60"])
        r.run(rounds=2)
        r, _ = self.runner(["provider", "provider"], ["60.2", "60.25"])
        self.assertEqual(r.run(rounds=1).stop, "provider")       # two provider ends in a row (rounds 3, 4)
        r2, sb = self.runner(["reached", "reached", "reached"], ["60.3", "60.4", "70"])
        s = r2.run()
        self.assertEqual(sb.calls[0]["task"], "round 3 of at most 20 (round.txt)")   # round 5, counted 3
        self.assertEqual((s.first, s.stop, s.last), (5, "flat", 6))   # 60 -> 60.3 -> 60.4: two flat (providers out)

    def test_stop_after_k_counted_rounds_states_the_cap(self):
        r, sb = self.runner(["reached", "provider", "reached"], ["50", "55", "60"])
        s = r.run(stop_after=2)
        self.assertEqual((s.stop, s.last), ("stop_after", 3))
        self.assertEqual(sb.calls[0]["task"], "round 1 of at most 20 (round.txt)")

    def test_one_round_of_the_paper_protocol(self):
        """One round of the paper's protocol: `--stop-after 1` and `--rounds 1` both state the paper's cap, the one run.json
        records (a task saying "at most 1" while run.json says 20 is not the paper's round 1)."""
        r, sb = self.runner(["reached"], ["50"])
        self.assertEqual((r.run(stop_after=1).stop, sb.calls[0]["task"]),
                         ("stop_after", "round 1 of at most 20 (round.txt)"))
        self.results = self.results.with_name("rounds-1")
        r, sb = self.runner(["reached", "reached"], ["50", "60"])
        self.assertEqual(r.run(rounds=1).measured, [1])
        self.assertEqual(sb.calls[0]["task"], "round 1 of at most 20 (round.txt)")
        self.assertEqual(json.loads((self.results / "run.json").read_text())["protocol"]["max_rounds"], 20)

    def test_the_developer_ceiling_must_be_there_and_newer_than_the_build(self):
        self.developer.unlink()
        r, _ = self.runner(["reached"], ["50"])
        with self.assertRaises(RunStopped):
            r.run()
        self.developer.write_text("{}\n")
        old = time.time() - 100
        os.utime(self.developer, (old, old))
        with self.assertRaises(RunStopped):
            r.run()

    def test_run_json_refuses_another_model(self):
        r, _ = self.runner(["reached"], ["50"], protocol=SimpleNamespace(**{**vars(PROTOCOL), "max_rounds": 1}))
        r.run()
        r2, _ = self.runner(["reached"], ["60"], agent="opus")
        with self.assertRaises(RunRefused):
            r2.run()

    def test_credential_values_are_redacted_from_what_the_round_wrote(self):
        r, sb = self.runner(["leak"], ["50"], protocol=SimpleNamespace(**{**vars(PROTOCOL), "max_rounds": 1}))
        r.run()
        self.assertNotIn(SECRET, (r.suite / "test_s1.py").read_text())
        self.assertIn("test_s1.py", (self.results / "rounds/r01/secret_leak").read_text())
