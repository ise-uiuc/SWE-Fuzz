"""An agent-written conftest.py the harness removes (F-09, F-32): with the harness fixture shadowed every test would
error, drop-fail would delete every file and measure would find 0 test files. The next round's prompt says so in one
line (only then), and a suite the removal emptied is a scored round, every arm missed. (The round
runner's record and the rounds' handling are tested with the sandbox.)"""
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from swefuzz import prompts
from swefuzz.target import load
from tests.unit.suite import test_coverfix as cf

NOTICE = ("- After round {} the harness removed your `conftest.py` (only `test_*.py` files are kept), so the tests that "
          "needed it failed and were dropped; put fixtures and helpers in your `test_*.py` files.\n")


def write_only(text: str) -> int:
    """The index of the line after the task's "- Write only under" line."""
    lines = text.splitlines(keepends=True)
    return next(i for i, ln in enumerate(lines) if ln.startswith("- Write only under")) + 1


class TaskText(unittest.TestCase):
    def test_the_notice_is_one_line_after_the_write_only_line_and_only_when_told(self):
        t = load("sqlite-planner")
        env = prompts.task_env(t, agent_tests="agent_tests/r/gcov/system", round_no=3)
        plain = prompts.render(prompts.ROUND, env)
        told = prompts.render(prompts.ROUND, dict(env, TASK_CONFTEST_ROUND="2"))
        self.assertNotIn("conftest", plain)
        lines, i = plain.splitlines(keepends=True), write_only(plain)
        self.assertEqual(told, "".join(lines[:i] + [NOTICE.format(2)] + lines[i:]))
        self.assertEqual(prompts.render(prompts.ROUND, dict(env, TASK_CONFTEST_ROUND=" ")), plain)


C_EMPTY = {"files": {"src/a.c": {"summary": {"covered_branches": 0, "num_branches": 6, "covered_lines": 0,
                                             "num_statements": 10}, "missing_lines": [1, 2], "missing_branches": []}},
           "totals": {"covered_branches": 0, "num_branches": 6, "covered_lines": 0, "num_statements": 10,
                      "percent_covered": 0.0}}


class Measure(unittest.TestCase):
    def measure(self, files=(), record=None, cov=C_EMPTY):
        (repo := cf.tmp(self)).joinpath(cf.REL).mkdir(parents=True)
        (repo / cf.REL / "ROUND").write_text("1\n")
        for f in files:
            (repo / cf.REL / f).write_text(cf.CLS)
        (repo / "b").mkdir()
        argv = ["--agent-tests", cf.REL, "--c-build-dir", "b", "--c-binary", sys.executable]
        if record is not None:
            argv += ["--empty-ok", str(repo / "r1.conftest_removed")]
            if record:
                (repo / "r1.conftest_removed").write_text(record)
        empty = cf.a.RoundPlan({}, {}, "fp", [], [], "")             # every test file deleted
        with cf.pytest_faked(cf.pytest_run(cases=[])), mock.patch.object(cf.a, "round_plan", lambda *a_, **kw: empty), \
                mock.patch.object(cf.gcov, "collect", lambda *a_: a_[-1].write_text(json.dumps(cov))), \
                redirect_stdout(io.StringIO()):
            return cf.measure(repo, *argv)

    def test_a_suite_the_removal_emptied_is_measured_every_arm_missed(self):
        rc, err, metrics = self.measure(record=f"round 1, told as round 1: x\n{cf.REL}/conftest.py\n")
        self.assertEqual(rc, 0, err)
        self.assertIn("measure: no test file left in agent_tests/m/h/system after the harness removed the agent's "
                      "conftest.py (r1.conftest_removed): measured as it is, every arm missed (F-09)", err)
        self.assertEqual(metrics["empty_suite"], {"why": "the harness removed the agent-written conftest.py",
                                                  "record": "r1.conftest_removed",
                                                  "removed": [f"{cf.REL}/conftest.py"]})
        self.assertEqual((metrics["pytest"]["passed"], metrics["pytest"]["failed"]), (0, 0))
        self.assertEqual(metrics["coverage"]["branch"], {"pct": 0.0, "covered": 0, "total": 6})
        self.assertEqual(metrics["coverage"]["line"]["total"], 10)

    def test_every_other_suite_of_no_test_still_stops(self):
        for name, kw in (("no record given", {}), ("no record file", {"record": ""}),
                         ("a test file left", {"record": "round 1\nx\n", "files": ("test_r1_a.py",)}),
                         ("no arm in the report", {"record": "round 1\nx\n", "cov": {"files": {}}})):
            with self.subTest(name):
                rc, err, metrics = self.measure(**kw)
                self.assertEqual((rc, metrics), (3, None), err)
                self.assertIn("the round is not recorded", err)


if __name__ == "__main__":
    unittest.main()
