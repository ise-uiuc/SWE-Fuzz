"""Targeted items: a C function's gcov span split at the source's function ends, and items capped at 100 arms.
A function's gcov span can swallow the always-inlined functions after it (they have no gcov record); the tests build
that shape and check the split."""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
from tests.unit.suite.compat import a

SRC = """\
#include <stdio.h>
static void await_references(int *h)
{
    if (h[0]) h[1] = 1;
}

static av_always_inline void mc_dir_part(int *h,
                                         int n)
{
    if (n > 3) h[0] = n;
}

#define THROW(x) \\
{ \\
  if (x) return; \\
}

static const int table[] = {
  1, 2,
};

static int proto(int);

static av_always_inline int pick(int a)
{
    /* a comment with } and name( inside */
    return a ? 1 : 2;
}
"""


class SourceSpans(unittest.TestCase):
    def test_always_inline_functions_get_their_own_span(self):
        src = SRC.split("\n")
        spans = a._source_spans(src, "await_references", 2, 28)
        self.assertEqual([q for q, _s, _e in spans], ["await_references", "mc_dir_part", "pick"])
        self.assertEqual(spans[0], ("await_references", 2, 5))
        self.assertEqual(spans[1][1:], (7, 11))
        self.assertEqual(spans[2][1:], (24, 28))

    def test_macro_braces_and_tables_do_not_cut(self):
        src = ["static Image *ReadX(int a)", "{", "#define T(x) \\", "{ \\", "  if (x) a = 1; \\", "}",
               "  if (a) return 0;", "  return 1;", "}"]
        self.assertEqual(a._source_spans(src, "ReadX", 1, 9), [("ReadX", 1, 9)])


class Parts(unittest.TestCase):
    def test_parts_within_the_cap_in_line_order(self):
        brs = [(l, i) for l in range(1, 320) for i in (0, 1)]          # 638 arms, two per line
        parts = a._parts(brs, 100)
        self.assertEqual(len(parts), 7)
        self.assertTrue(all(len(p) <= 100 for p in parts))
        self.assertEqual([b for p in parts for b in p], brs)
        self.assertTrue(all(p[-1][0] != q[0][0] for p, q in zip(parts, parts[1:])))   # no line split in two

    def test_at_and_over_the_cap(self):
        self.assertEqual(len(a._parts([(l, 0) for l in range(100)], 100)), 1)
        self.assertEqual(sorted(len(p) for p in a._parts([(l, 0) for l in range(101)], 100)), [50, 51])
        self.assertEqual(len(a._parts([(l, 0) for l in range(500)], 0)), 1)

    def test_one_line_with_more_arms_than_the_cap_is_still_cut(self):
        parts = a._parts([(7, i) for i in range(250)], 100)
        self.assertTrue(all(len(p) <= 100 for p in parts))
        self.assertEqual(sum(map(len, parts)), 250)


class Gather(unittest.TestCase):
    def test_gather_splits_spans_and_caps_items(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            lines = SRC.split("\n")
            big = "\n".join(f"    if (h[{k}]) h[{k}]++;" for k in range(150))
            lines[9:10] = [big]                                       # mc_dir_part gets 150 lines with a branch
            (repo / "h264_mb.c").write_text("\n".join(lines))
            n = len(lines) + 149
            mc = list(range(10, 160))
            cov = {"files": {"h264_mb.c": {
                "missing_branches": [[4, 0], [4, 1]] + [[l, i] for l in mc for i in (0, 1)],
                "executed_lines": [2, 3],
                "gcov_functions": [["await_references", 2, n]]}}}
            cj, out = repo / "cov.json", repo / "items.json"
            cj.write_text(json.dumps(cov))
            a.gather_targets(repo, cj, out, max_arms=a.UNIT_MAX)
            items = json.loads(out.read_text())["items"]
        by = {it["id"]: it for it in items}
        self.assertEqual(len(by["h264_mb__await_references"]["branches"]), 2)
        parts = [it for it in items if it["function"] == "mc_dir_part"]
        self.assertEqual(sorted(it["id"] for it in parts), [f"h264_mb__mc_dir_part_p{j}of3" for j in (1, 2, 3)])
        self.assertTrue(all(len(it["branches"]) == 100 and "part" not in it for it in parts))
        self.assertEqual(sum(len(it["branches"]) for it in parts), 300)
        self.assertTrue(all(set(it["line_text"]) == {str(l) for l, _ in it["branches"]} for it in parts))


class GatherArms(unittest.TestCase):
    """F-54 : targets-gather --arms targets exactly a listed set of arms, with the same function spans and cap."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d)
        lines = SRC.split("\n")
        lines[9:10] = ["\n".join(f"    if (h[{k}]) h[{k}]++;" for k in range(150))]   # mc_dir_part: lines 10-159
        (self.d / "h264_mb.c").write_text("\n".join(lines))
        n = len(lines) + 149
        self.cov = {"files": {"h264_mb.c": {
            "missing_branches": [[4, 0]] + [[l, i] for l in range(10, 160) for i in (0, 1)],
            "executed_branches": [[4, 1]], "executed_lines": [2, 3, 4],
            "gcov_functions": [["await_references", 2, n]]}, "other.c": {"missing_branches": [[1, 0]]}}}
        (self.d / "cov.json").write_text(json.dumps(self.cov))

    def gather(self, arms):
        (self.d / "arms.json").write_text(json.dumps(arms))
        out = self.d / "items.json"
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            rc = a.gather_targets(self.d, self.d / "cov.json", out, max_arms=a.UNIT_MAX, arms=self.d / "arms.json")
        return rc, (json.loads(out.read_text()) if out.exists() else None), err.getvalue()

    def test_the_listed_arms_are_the_targets(self):
        listed = [["h264_mb.c", 4, 1]] + [["h264_mb.c", l, 0] for l in range(10, 160)]   # an executed arm, 150 missing
        rc, data, _ = self.gather(listed)
        self.assertEqual(rc, 0)
        got = [(it["file"], l, i) for it in data["items"] for l, i in it["branches"]]
        self.assertEqual(sorted(got), sorted(map(tuple, listed)))          # each listed arm in exactly one item
        by = {it["function"]: it for it in data["items"]}
        self.assertEqual(by["await_references"]["branches"], [[4, 1]])    # [4, 0] is missing but not listed
        parts = [it for it in data["items"] if it["function"] == "mc_dir_part"]
        self.assertEqual([len(it["branches"]) for it in parts], [75, 75])  # 150 listed arms: two parts within the cap
        self.assertNotIn("other.c", {it["file"] for it in data["items"]})
        self.assertEqual(data["arms"], str(self.d / "arms.json"))

    def test_an_arm_the_coverage_json_lacks_writes_nothing(self):
        rc, data, err = self.gather([["h264_mb.c", 4, 1], ["h264_mb.c", 999, 0]])
        self.assertEqual((rc, data), (2, None))
        self.assertIn("1 listed arm(s) are not arms of", err)

    def test_the_command_line_takes_arms(self):
        (self.d / "arms.json").write_text(json.dumps([["other.c", 1, 0]]))
        p = subprocess.run([sys.executable, "-m", "swefuzz.suite.cli", "targets-gather", "--repo", str(self.d),
                            "--coverage-json", str(self.d / "cov.json"), "--out", str(self.d / "items.json"),
                            "--arms", str(self.d / "arms.json")], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual([it["branches"] for it in json.loads((self.d / "items.json").read_text())["items"]], [[[1, 0]]])

    def test_without_arms_the_missing_arms_as_before(self):
        out = self.d / "items.json"
        with contextlib.redirect_stdout(io.StringIO()):
            a.gather_targets(self.d, self.d / "cov.json", out, max_arms=a.UNIT_MAX)
        data = json.loads(out.read_text())
        self.assertNotIn("arms", data)
        self.assertEqual(sum(len(it["branches"]) for it in data["items"]), 1 + 300 + 1)



if __name__ == "__main__":
    unittest.main()
