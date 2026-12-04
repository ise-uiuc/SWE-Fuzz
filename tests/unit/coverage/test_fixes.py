"""Fixes F-01 unique arms, F-02 throw arms, F-06 nested
reset. Fixtures only; the golden build (golden/, gcc 11.4) where real counters are needed (gcov 11)."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from swefuzz.coverage import gcov
from swefuzz.coverage.scorer import CoverageReport
from swefuzz.suite.incremental import _merge_cov
from tests.unit.coverage.test_golden import GCOV, GOLDEN


def tmp(t) -> Path:
    t.addCleanup((d := tempfile.TemporaryDirectory()).cleanup)
    return Path(d.name)


def line(n, fn, counts, throw=()):
    return {"line_number": n, "count": max(counts) if counts else 1, "function_name": fn,
            "branches": [{"count": c, **({"throw": True} if i in throw else {})} for i, c in enumerate(counts)]}


class UniqueArms(unittest.TestCase):   # F-01
    def test_a_line_of_two_instances_counts_its_arms_once_taken_if_any_took_it(self):
        gcovr = {"files": [{"file": "a.cc", "lines": [line(5, "_Z4pickIiEiT_S0_", [1, 0]),
                                                      line(5, "_Z4pickIdEiT_S0_", [0, 0]),
                                                      line(6, "_Z4pickIiEiT_S0_", [0, 3])]}]}
        rep = gcov._translate(gcovr)
        f = rep["files"]["a.cc"]
        self.assertEqual((f["executed_branches"], f["missing_branches"]), ([[5, 0], [6, 1]], [[5, 1], [6, 0]]))
        self.assertEqual((f["summary"]["num_branches"], f["summary"]["branch_instances"]), (4, 6))

    def test_two_batches_merge_on_the_same_basis(self):
        d = tmp(self)
        mk = lambda ex, mi: {"files": {"a.cc": {"executed_branches": ex, "missing_branches": mi, "executed_lines": [5],
                                                 "missing_lines": [], "summary": {}}}}
        (d / "1.json").write_text(json.dumps(mk([[5, 0]], [[5, 1], [5, 1]])))   # a report with an arm per instance
        (d / "2.json").write_text(json.dumps(mk([[5, 1]], [[5, 0]])))
        out = _merge_cov([d / "1.json", d / "2.json"])
        f = out["files"]["a.cc"]
        self.assertEqual((f["executed_branches"], f["missing_branches"]), ([[5, 0], [5, 1]], []))
        self.assertEqual((out["totals"]["num_branches"], out["totals"]["covered_branches"]), (2, 2))

    @unittest.skipUnless(GCOV, "no gcov 11")
    def test_the_template_of_the_golden_program(self):
        rep = json.loads((GOLDEN / "expected.coverage.json").read_text())["files"]["lib/shout.cc"]
        arms = [b for b in rep["executed_branches"] + rep["missing_branches"] if b[0] == 5]
        self.assertEqual(sorted(arms), [[5, 0], [5, 1]])                         # pick<int> and pick<double>
        self.assertGreater(rep["summary"]["branch_instances"], rep["summary"]["num_branches"])


class ThrowArms(unittest.TestCase):   # F-02
    def test_an_arm_the_gcno_calls_throw_leaves_the_report_on_lines_that_never_ran(self):
        gcovr = {"files": [{"file": "a.cc", "lines": [dict(line(9, "f", [0, 0, 0]), count=0)]}]}
        plain = gcov._translate(gcovr)["files"]["a.cc"]
        self.assertEqual(len(plain["missing_branches"]), 3)                       # gcov's labels: none on a line not run
        kinds = {"a.cc": {"9": ["fallthrough", "throw", "jump"]}}
        f = gcov._translate(gcovr, kinds)["files"]["a.cc"]
        self.assertEqual((f["missing_branches"], f["summary"]["num_branches"]), ([[9, 0], [9, 2]], 2))

    @unittest.skipUnless(GCOV, "no gcov 11")
    def test_the_golden_programs_throw_arms_are_read_from_the_gcno_and_left_out(self):
        d = tmp(self) / "b"
        shutil.copytree(GOLDEN / "build", d)
        for g in d.rglob("*.gcda"):
            g.unlink()                                                             # arm_kinds needs no .gcda
        with mock.patch.dict(os.environ, {"SWEFUZZ_GCOV": GCOV, "SWEFUZZ_GCNO_INDEX": "0"}):
            kinds = gcov.arm_kinds(d, "src/main.c lib/nested/classify.c lib/shout.cc")
        throws = {(f, int(n), i) for f, ls in kinds.items() for n, ks in ls.items() for i, k in enumerate(ks)
                  if k == "throw"}
        self.assertTrue(throws, "the golden program has exception edges")
        rep = CoverageReport.load(GOLDEN / "expected.files.coverage.json")
        self.assertEqual(throws & rep.arms(), set())
        self.assertEqual(rep.data["files"]["lib/shout.cc"]["arm_kinds"]["9"][3], "throw")


class NestedReset(unittest.TestCase):   # F-06
    def test_a_gcda_in_a_nested_object_dir_is_cleared_and_others_stay(self):
        b = tmp(self)
        for rel in ("lib/shout.gcno", "lib/shout.gcda", "lib/x/deep.gcda", "other/keep.gcda", "other/keep.gcno"):
            (b / rel).parent.mkdir(parents=True, exist_ok=True)
            (b / rel).write_bytes(b"")
        with mock.patch.dict(os.environ, {"SWEFUZZ_GCNO_INDEX": "0"}):
            n = gcov.reset(b, "lib/shout.cc")
        self.assertEqual(n, 2)
        self.assertEqual(sorted(str(p.relative_to(b)) for p in b.rglob("*.gcda")), ["other/keep.gcda"])

    def test_a_gcda_it_cannot_delete_stops_the_reset(self):   # F-07
        b = tmp(self)
        (b / "lib").mkdir()
        (b / "lib/shout.gcno").write_bytes(b"")
        (b / "lib/shout.gcda").write_bytes(b"")
        with mock.patch.dict(os.environ, {"SWEFUZZ_GCNO_INDEX": "0"}), \
                mock.patch.object(gcov.os, "unlink", side_effect=PermissionError(1, "Operation not permitted")):
            with self.assertRaises(gcov.ResetFailed):
                gcov.reset(b, "lib/shout.cc")


class Report(unittest.TestCase):
    def test_arms_taken_union(self):
        a = CoverageReport({"files": {"x.c": {"executed_branches": [[1, 0]], "missing_branches": [[1, 1], [2, 0]],
                                              "executed_lines": [1], "missing_lines": [2], "summary": {}}},
                            "totals": {"covered_branches": 1, "num_branches": 3}})
        b = CoverageReport({"files": {"x.c": {"executed_branches": [[2, 0]], "missing_branches": [[1, 0], [1, 1]],
                                              "executed_lines": [2], "missing_lines": [1], "summary": {}}},
                            "totals": {"covered_branches": 1, "num_branches": 3}})
        self.assertEqual(a.arms(), {("x.c", 1, 0), ("x.c", 1, 1), ("x.c", 2, 0)})
        self.assertEqual(a.taken(), {("x.c", 1, 0)})
        self.assertEqual(a.union(b).taken(), {("x.c", 1, 0), ("x.c", 2, 0)})
        self.assertAlmostEqual(a.pct(), 100 / 3)


if __name__ == "__main__":
    unittest.main()
