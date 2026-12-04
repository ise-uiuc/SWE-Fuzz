"""WholeProgram.union and its rules (F-59 U intersection and lost-arm refusal, F-60 counted rounds, F-61 earlier
snapshot), on tiny fixtures."""
from __future__ import annotations

import gzip
import io
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from swefuzz import whole
from tests.unit.whole import fixtures as fx

# The r3 keys of the paper's whole-program runs (data/whole/union-r3.keys.tsv.gz), or a copy
# named by SWEFUZZ_UNION_KEYS.
RECORD = Path(os.environ.get("SWEFUZZ_UNION_KEYS") or Path(__file__).resolve().parents[3] / "data/whole/union-r3.keys.tsv.gz")


class UnionBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="whole-union-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.modules = [whole.ModuleSpec.from_json(m) for m in fx.PARTITION["modules"]]
        self.developer = fx.DEVELOPER["files"]
        self.snaps = whole.Snapshots(self.tmp / "whole", self.tmp / "modules")

    def snap(self, mod: str, r: int, doc: dict) -> None:
        fx.write(self.snaps.path(mod, r), doc)

    def union(self, R: int = 3, cli: bool = True) -> whole.UnionResult:
        return whole.union_round("toy", R, self.modules, self.developer, fx.DEVELOPER_CLI["files"] if cli else None, self.snaps)


class UnionSets(UnionBase):
    def test_union_of_modules_intersected_with_U(self):
        self.snap("m1", 3, fx.measured({"a.c": [[1, 0], [1, 1]], "c.c": [[9, 0]]}))
        self.snap("m2", 3, fx.measured({"c.c": [[9, 0], [10, 1]]}))
        res = self.union()
        self.assertEqual(res.union, {("a.c", 1, 0), ("a.c", 1, 1), ("c.c", 9, 0), ("c.c", 10, 1)})
        self.assertEqual(len(res.U), 60)
        c = res.cells()
        self.assertEqual((c["swe_fuzz"], c["arms"], c["swe_fuzz_pct"]), (4, 60, 6.67))
        # own arms: m1's own files are a.c, b.c; c.c's arm counts for the whole program only
        rows = {r["id"]: r for r in res.rows}
        self.assertEqual((rows["m1"]["own"], rows["m1"]["whole_arms"]), (2, 3))
        self.assertEqual((rows["m2"]["own"], rows["m2"]["whole_arms"]), (2, 2))

    def test_worker_only_arms_left_out_and_named(self):
        extra = {"gen.c": ([[1, 0]], [[1, 1]])}                    # only the worker build has gen.c
        self.snap("m1", 3, fx.measured({"a.c": [[1, 0]]}, extra=extra))
        self.snap("m2", 3, fx.measured({}))
        res = self.union()
        self.assertNotIn(("gen.c", 1, 0), res.union)
        self.assertEqual(res.worker_only, {("gen.c", 1, 0), ("gen.c", 1, 1)})
        self.assertEqual(res.worker_only_hit, {("gen.c", 1, 0)})
        self.assertEqual(res.cells()["worker_only_arms"], 2)
        self.assertIn("Arms only in the worker build", res.markdown())

    def test_lost_arms_under_half_percent_count_as_uncovered(self):
        # U = 60 arms: 0.5% of it is 0.3, so even one lost arm is too many here: use a big program instead
        self.developer = fx.cov({f"f{i}.c": (fx.arms_of(10), []) for i in range(30)})["files"]    # 600 arms
        self.modules = [whole.ModuleSpec("m1", "all", tuple(self.developer), 600, 600, "")]
        doc = fx.cov({f: ([], fx.arms_of(10)) for f in self.developer})
        doc["files"]["f0.c"]["missing_branches"] = doc["files"]["f0.c"]["missing_branches"][:-3]   # 3 of 600 lost
        self.snap("m1", 3, doc)
        res = self.union(cli=False)
        self.assertEqual(len(res.lost), 3)
        self.assertEqual(res.union, set())

    def test_lost_arms_over_half_percent_refused(self):
        self.snap("m1", 3, fx.measured({"a.c": [[1, 0]]}, drop=("b.c",)))     # 20 of 60 arms missing
        self.snap("m2", 3, fx.measured({}))
        with self.assertRaises(whole.ArmSetMismatch):
            self.union()

    def test_developer_cell_is_cli_or_whole(self):
        self.snap("m1", 3, fx.measured({})); self.snap("m2", 3, fx.measured({}))
        self.assertEqual(self.union().cells()["developer_cell"], 2 * 1 + 2 * 2)          # CLI: a.c line 1, c.c lines 1-2
        self.assertEqual(self.union(cli=False).cells()["developer_cell"], 2 * 3 + 2 * 5)  # whole run (SQLite case)


class UnionRounds(UnionBase):
    def test_module_without_round_uses_latest_earlier(self):
        self.snap("m1", 1, fx.measured({"a.c": [[1, 0]]}))
        self.snap("m1", 2, fx.measured({"a.c": [[2, 0]]}))
        self.snap("m2", 3, fx.measured({}))
        res = self.union(R=3)
        self.assertEqual(res.other_round, ["m1:r2"])
        self.assertIn(("a.c", 2, 0), res.union)
        self.assertNotIn(("a.c", 1, 0), res.union)
        self.assertIn("suite of another round used: m1:r2", res.markdown())

    def test_later_round_only_when_no_earlier(self):
        self.snap("m1", 4, fx.measured({"a.c": [[4, 0]]}))
        self.snap("m2", 3, fx.measured({}))
        self.assertEqual(self.union(R=3).other_round, ["m1:r4"])

    def test_missing_module_named(self):
        self.snap("m2", 3, fx.measured({}))
        res = self.union()
        self.assertEqual(res.missing, ["m1"])
        self.assertEqual(res.cells()["measured"], 1)

    def test_pick_round(self):
        have = {1, 2, 5}.__contains__
        self.assertEqual(whole.pick_round(have, 3), 2)
        self.assertEqual(whole.pick_round(have, 2), 2)
        self.assertEqual(whole.pick_round({5}.__contains__, 3), 5)
        self.assertIsNone(whole.pick_round(set().__contains__, 3))

    def test_provider_rounds_map_counted_round_to_curve_row(self):
        # rounds 2 and 3 were provider-ended: the 3rd counted round is curve row 5
        self.assertEqual(whole.curve_round(3, [2, 3]), 5)
        self.assertEqual(whole.curve_round(1, [2, 3]), 1)
        self.assertEqual(whole.curve_round(2, [2, 3]), 4)
        self.assertEqual(whole.curve_round(3, []), 3)
        self.assertEqual(whole.curve_round(3, [7]), 3)          # a later provider round does not shift it
        self.assertEqual(whole.counted_rounds(5, [2, 3]), 3)

    def test_spend_includes_provider_rounds_before_the_counted_round(self):
        self.snap("m1", 3, fx.measured({})); self.snap("m2", 3, fx.measured({}))
        fx.write(self.tmp / "modules" / "m1" / "curve.tsv", fx.curve({1: 1.0, 2: 2.0, 3: 3.5, 4: 4.0, 5: 6.25}))
        fx.write(self.tmp / "modules" / "m1" / "run.json", {"provider_rounds": [2, 3]})
        fx.write(self.tmp / "modules" / "m2" / "curve.tsv", fx.curve({1: 0.5, 2: 1.0, 3: "~1.75"}))
        res = self.union()
        rows = {r["id"]: r["spend"] for r in res.rows}
        self.assertEqual(rows, {"m1": 6.25, "m2": 1.75})
        self.assertEqual(res.cells()["spend_usd"], 8.0)


class Keys(UnionBase):
    def test_keys_stream_format(self):
        self.snap("m1", 3, fx.measured({"a.c": [[1, 0]]})); self.snap("m2", 3, fx.measured({}))
        lines = list(self.union().keys_lines())
        self.assertEqual(lines[0], "#P\ttoy\tU=60\tunion=1\thuman=16\thcli=6\tmodules=2\n")
        self.assertEqual(lines[1], "U\ttoy\ta.c\t1\t0\n")
        self.assertEqual(sum(1 for l in lines if l.startswith("A\t")), 60)
        self.assertEqual(sum(1 for l in lines if l.startswith("H\t")), 6)
        # read back: the table counts match the header
        p = self.tmp / "k.tsv.gz"
        with gzip.open(p, "wt") as f:
            f.writelines(lines)
        rows, problems = whole.whole_table_rows(whole.read_keys_counts(p))
        self.assertEqual(problems, [])
        self.assertEqual((rows[0]["U"], rows[0]["union"], rows[0]["developer"]), (60, 1, 6))

    def test_table_flags_header_mismatch(self):
        p = self.tmp / "bad.tsv"
        p.write_text("#P\tsqlite\tU=2\tunion=2\thuman=1\thcli=-1\tmodules=1\nU\tsqlite\ta.c\t1\t0\n"
                     "A\tsqlite\ta.c\t1\t0\nA\tsqlite\ta.c\t1\t1\n")
        out = io.StringIO()
        self.assertEqual(whole.print_tsv_table(p, out), 1)
        self.assertIn("MISMATCH sqlite: header union=2 but 1 U keys", out.getvalue())
        self.assertIn("1 (whole = CLI)", out.getvalue())


class UnionCommandLine(UnionBase):
    """`swefuzz whole union --ops DIR --partition F --developer F --keys` on a toy DIR (whole/r<k>/<id>.coverage.json)."""

    def test_keys_from_an_ops_dir(self):
        import contextlib
        ops = self.tmp / "ops"
        self.snaps = whole.Snapshots(ops / "whole")
        self.snap("m1", 3, fx.measured({"a.c": [[1, 0]]})); self.snap("m2", 2, fx.measured({"c.c": [[2, 1]]}))
        part = fx.write(self.tmp / "toy-functional.json", fx.PARTITION)
        developer = fx.write(self.tmp / "runs" / "w1.upstream.coverage.json", fx.DEVELOPER)
        fx.write(self.tmp / "runs" / "w1.upstream.cli.coverage.json", fx.DEVELOPER_CLI)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = whole.main(["union", "--rounds", "3", "--ops", str(ops), "--partition", str(part), "--developer", str(developer),
                             "--keys"])
        self.assertEqual(rc, 0)
        lines = out.getvalue().splitlines(keepends=True)
        self.assertEqual(lines, list(self.union().keys_lines()))
        self.assertTrue(lines[0].startswith("#P\ttoy\tU=60\tunion=2\t"))


@unittest.skipUnless(RECORD.is_file(), "the paper's whole-program key record is not readable here")
class WholeTableRecord(unittest.TestCase):
    """The r3 keys from the paper's runs reprint Table 6's SWE-Fuzz and developer-test CLI cells."""

    def test_reprints_the_whole_table(self):
        out = io.StringIO()
        self.assertEqual(whole.print_tsv_table(RECORD, out), 0)
        text = out.getvalue()
        for row in ("| SQLite | 8 | 52,060 | 44,646 | 85.76 | 17,551 (whole = CLI) | 33.71 | 85.8, 33.7 |",
                    "| CPython | 11 | 166,567 | 119,946 | 72.01 | 112,337 | 67.44 | 72.0, 67.4 |",
                    "| GCC | 68 | 1,519,911 | 952,364 | 62.66 | 704,961 | 46.38 | 62.7, 46.4 |",
                    "| FFmpeg | 49 | 464,062 | 329,258 | 70.95 | 200,306 | 43.16 | 71.0, 43.2 |",
                    "| ImageMagick | 15 | 168,452 | 118,715 | 70.47 | 9,889 | 5.87 | 70.5, 5.9 |",
                    "| OpenSSL | 13 | 154,068 | 88,434 | 57.40 | 61,067 | 39.64 | 57.4, 39.6 |",
                    "| all 6 | 164 | 2,525,120 | 1,653,363 | 65.48 | 1,106,111 | 43.80 | 65.5, 43.8 |"):
            self.assertIn(row, text)


if __name__ == "__main__":
    unittest.main()
