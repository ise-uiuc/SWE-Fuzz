"""prompts.render gives the paper's prompt byte for byte: the curl module's round 1 as Sol received
it (run id sol-high: the suite path agent_tests/sol-high/gcov/system appears in the text)."""
import json
import tempfile
import unittest
from pathlib import Path

from swefuzz import prompts
from swefuzz.protocol import Protocol
from swefuzz.target import load

FIXTURES = Path(__file__).resolve().parent / "fixtures"


class Golden(unittest.TestCase):
    def test_curl_round_one_is_the_recorded_task(self):
        env = prompts.task_env(load("curl-http"), agent_tests="agent_tests/sol-high/gcov/system", round_no=1)
        self.assertEqual(prompts.render(prompts.ROUND, env), (FIXTURES / "curl-http.round1.task.txt").read_text())

    def test_the_counted_round_and_cap_are_stated(self):   # F-36, F-37: provider rounds are not counted
        env = prompts.task_env(load("curl-http"), agent_tests="t", round_no=5, counted_round=4)
        text = prompts.render(prompts.ROUND, env)
        self.assertIn("This is round 4: new tests go in `test_r5_*.py`", text)
        self.assertIn("It is round 4 of at most 20; the rounds stop early once the score gains less than 0.5 points "
                      "in 2 rounds in a row.", text)

    def test_whole_program_protocol_text(self):   # RQ4 (Section 5.4): RQ1's protocol
        p = Protocol.whole()
        env = prompts.task_env(load("sqlite-planner"), agent_tests="t", round_no=1, max_rounds=p.max_rounds,
                               flat_pp=p.flat_pp, flat_rounds=p.flat_rounds)
        self.assertIn("It is round 1 of at most 20; the rounds stop early once the score gains less than 0.5 points "
                      "in 2 rounds in a row.", prompts.render(prompts.ROUND, env))

    def test_a_targeted_unit_is_one_session(self):
        with tempfile.TemporaryDirectory() as d:
            item = Path(d) / "item.json"
            item.write_text(json.dumps({"id": "u", "file": "lib/http.c", "function": "f", "start": 3, "end": 9,
                                        "branches": [[4, 1]], "line_text": {"4": "if (x) {"},
                                        "line_executed": {"4": True}}))
            text = prompts.render(prompts.TARGETED, prompts.task_env(load("curl-http"), agent_tests="t", round_no=0,
                                                                     item=item))
        self.assertIn("This session ends after 100 tool calls or 2 hours", text)
        self.assertIn("- `lib/http.c:4` branch#1 (line executed): `if (x) {`", text)
        self.assertNotIn("{{", text)

    def test_the_environment_is_left_as_it_was(self):
        import os
        os.environ["TASK_CLI"] = "outside"
        try:
            prompts.render(prompts.ROUND, prompts.task_env(load("curl-http"), agent_tests="t", round_no=1))
            self.assertEqual(os.environ["TASK_CLI"], "outside")
        finally:
            del os.environ["TASK_CLI"]


if __name__ == "__main__":
    unittest.main()
