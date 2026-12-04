"""The task a Round writes is the paper's, byte for byte: the curl module's round-1 task (run id sol-high;
tests/unit/prompts/fixtures) through RoundRunner and Round (task_env ->
prompts.render -> rounds/r01/task.txt), not prompts alone.
Also the targeted unit's task through UnitSession (one session, the item's arms, arm kinds from the build's developer
ceiling)."""
import json
from pathlib import Path
from types import SimpleNamespace

from swefuzz.protocol import Protocol
from swefuzz.rounds import Round, RoundRunner
from swefuzz.target import load
from swefuzz.targeted import TargetedRunner, UnitSession
from tests.unit.rounds.test_runner import FakeAdapter, RunnerBase

GOLDEN = Path(__file__).resolve().parents[1] / "prompts" / "fixtures" / "curl-http.round1.task.txt"


class Golden(RunnerBase):
    def runner(self, cls=RoundRunner, run_id="sol-high", **kw):
        target = load("curl-http")
        build = SimpleNamespace(**{**vars(self.build), "target": target})
        return cls(target, build, "sol", "openai", Protocol(), self.tmp / "results" / "curl-http" / run_id, 16,
                   SimpleNamespace(), adapter=FakeAdapter(), creds=self.creds, log=self.log.append, **kw)

    def test_round_one_task_is_the_recorded_one(self):
        r = self.runner()
        rnd = Round(r, 1, counted=1, cap=r.protocol.max_rounds)
        rnd.dir.mkdir(parents=True)
        text = rnd.task()
        (rnd.dir / "task.txt").write_text(text + "\n")             # as Round.session writes it
        self.assertEqual((rnd.dir / "task.txt").read_text(), GOLDEN.read_text())

    def test_a_provider_round_states_the_counted_round(self):
        r = self.runner()
        text = Round(r, 3, counted=2, cap=20).task()
        self.assertIn("This is round 2: new tests go in `test_r3_*.py`", text)
        self.assertIn("It is round 2 of at most 20", text)

    def test_unit_task_names_the_arms_and_their_kinds(self):
        self.build.developer_dir.mkdir(parents=True, exist_ok=True)
        (self.build.developer_dir / "upstream.coverage.json").write_text(json.dumps(
            {"files": {"lib/http.c": {"arm_kinds": {"4": ["fallthrough", "jump"]}}}}))
        r = self.runner(cls=TargetedRunner, run_id="sol-high-tgt")
        unit = {"id": "u", "file": "lib/http.c", "function": "f", "start": 3, "end": 9, "branches": [[4, 1]],
                "line_text": {"4": "if (x) {"}, "line_executed": {"4": True}}
        s = UnitSession(r, unit, "u")
        s.item_path = self.tmp / "target-item.json"
        s.item_path.write_text(json.dumps(unit))
        text = s.task()
        self.assertIn("This session ends after 100 tool calls or 2 hours", text)
        self.assertIn("- `lib/http.c:4` branch#1 (jump arm, 2 of 2) (line executed): `if (x) {`", text)
        self.assertNotIn("{{", text)
