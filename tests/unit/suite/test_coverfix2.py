"""The measurement's side of a round: a session's core dump is no suite file (F-19), and a flake in measure's second
run of drop-fail's files stops the round (F-22). (The round runner's and the sandbox's parts are tested there.)"""
import struct
import sys
import unittest
from pathlib import Path
from unittest import mock

from tests.unit.suite.compat import a
from tests.unit.suite.test_coverfix import C_BUILD, REL, pytest_faked, pytest_run, suite, tmp


def elf_core(p: Path, e_type: int = 4):
    p.write_bytes(b"\x7fELF\x02\x01\x01" + b"\0" * 9 + struct.pack("<H", e_type) + b"\0" * 46)


class CoreFiles(unittest.TestCase):
    def test_a_core_dump_is_no_suite_file(self):
        td = tmp(self)
        (td / "test_r1_a.py").write_text("def test_x():\n    pass\n")
        (td / "helper.py").write_text("X = 1\n")
        (td / "core.5").write_text("notes on core 5\n")                   # a data file named like one
        elf_core(td / "core.12902")
        elf_core(td / "core")
        for f in (a._suite_files, a.round_suite_files):
            with self.subTest(f.__name__):
                tests, support = f(td)
                self.assertEqual((sorted(tests), sorted(support)), (["test_r1_a.py"], ["core.5", "helper.py"]))
    # F-19: a session's core.N is no support file, so it voids no cached batch


class DropFailFlake(unittest.TestCase):
    def measure_round(self, prepass: Path | None):
        repo = suite(self)
        plan = a.RoundPlan({"test_r1_a.py": "h"}, {}, "fp", [], ["test_r1_a.py"], "")
        with pytest_faked(pytest_run()), mock.patch.object(a, "round_plan", lambda *a_, **kw: plan):
            try:
                return a.measure_round(repo, REL, Path(sys.executable), tmp(self), c_cov=C_BUILD, source="src",
                                       omit="", cache=repo / "cache", prepass=prepass, round_id="1")
            except SystemExit as e:
                return e

    def test_a_failure_after_drop_fail_stops_the_round(self):
        run, _ = self.measure_round(None)                                  # control: no drop-fail run, it counts
        self.assertEqual(run.counts["failed"], 1)
        (pre := tmp(self)).joinpath("pending.json").write_text("{}")
        r = self.measure_round(pre)
        self.assertIsInstance(r, SystemExit)
        self.assertIn("1 failed in a suite drop-fail left with none failing", str(r))
    # F-22: tests drop-fail passed that fail in measure's run stop the round as flaky


if __name__ == "__main__":
    unittest.main()
