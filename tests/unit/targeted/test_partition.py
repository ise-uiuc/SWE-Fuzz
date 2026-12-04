"""Partition.next_unit (F-51, F-57) equals the reference implementation tests/fixtures/targeted/reference_next_unit.py,
run as a subprocess with its files and environment, with the paper's values (unit_min 40, proximity, 12 members);
the record writer's rules (F-55)."""
import json
import os
import subprocess
from pathlib import Path

from tests.helpers import FIXTURES, PY, TmpCase
from swefuzz.targeted import Partition, next_unit_block, target_file_id, unit_records

REFERENCE = FIXTURES / "targeted" / "reference_next_unit.py"


def reference_next_unit(tmp: Path, items: list[dict], done_recs: list[dict], taken: set, unit_min=40, prox=True,
                  members=12, skip=()) -> tuple[dict | None, list[dict]]:
    (tmp / "items.json").write_text(json.dumps({"items": items}))
    (tmp / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in done_recs))
    (tmp / "taken.json").write_text(json.dumps(sorted(taken)))
    (tmp / "skip").write_text(" ".join(skip))
    unit = tmp / "unit.json"
    unit.unlink(missing_ok=True)
    env = dict(os.environ, ITEMS=str(tmp / "items.json"), RESULTS=str(tmp / "results.jsonl"),
               TAKEN=str(tmp / "taken.json"), BUNDLE_MIN=str(unit_min), PROXIMITY="1" if prox else "0",
               MAX_MEMBERS=str(members), SKIP=str(tmp / "skip"), ONLY="")
    r = subprocess.run([PY, str(REFERENCE), str(unit)], env=env, capture_output=True, text=True, check=True)
    lines = (tmp / "results.jsonl").read_text().splitlines()
    incidental = [json.loads(x) for x in lines[len(done_recs):]]
    return (json.loads(unit.read_text()) if r.stdout.strip() else None), incidental


class Synthetic(TmpCase):
    def item(self, i, n, start, file="a.c"):
        return {"id": f"{file}__f{i}", "file": file, "function": f"f{i}", "start": start, "end": start + 5,
                "branches": [[start + k, 0] for k in range(n)]}

    def test_bundling_skip_and_incidental_equal_the_reference(self):
        items = [self.item(1, 50, 10), self.item(2, 5, 300), self.item(3, 6, 100), self.item(4, 7, 200),
                 self.item(5, 3, 900, "b.c"), self.item(6, 2, 120)]
        cases = [(set(), set(), set()), ({"a.c__f1"}, set(), set()), ({"a.c__f1"}, {("a.c", 120, 0), ("a.c", 121, 0)}, set()),
                 ({"a.c__f1"}, set(), {"a.c__f3"})]
        for done, taken, skip in cases:
            with self.subTest(done=done, taken=taken, skip=skip):
                before = [{"id": d, "file": "a.c", "hit": [], "outcome": "hit"} for d in sorted(done)]
                ref, ref_inc = reference_next_unit(self.tmp, items, before, taken, skip=skip)
                part = Partition()
                self.assertEqual(part.next_unit(items, done, taken, skip), ref)
                self.assertEqual(part.incidental, ref_inc)
        u = Partition().next_unit(items, {"a.c__f1"}, set(), set())
        self.assertEqual([m["id"] for m in u["members"]], ["a.c__f2", "a.c__f4", "a.c__f6", "a.c__f3"])  # nearest first
        self.assertEqual(u["id"], "a.c__f2_and3")

    def test_defaults_matter(self):
        """F-57: other bundling values (10 arms, no proximity) pick another unit; the defaults are the paper's."""
        items = [self.item(1, 50, 10), self.item(2, 5, 300), self.item(3, 6, 100), self.item(4, 7, 200),
                 self.item(5, 3, 900, "b.c"), self.item(6, 2, 120)]
        part = Partition()
        self.assertEqual((part.unit_min, part.proximity, part.max_members), (40, True, 12))
        default = part.next_unit(items, {"a.c__f1"}, set(), set())
        other, _inc, _info = next_unit_block(items, {"a.c__f1"}, set(), set(), MIN=10, PROX=False)
        self.assertEqual([m["id"] for m in other["members"]], ["a.c__f2", "a.c__f3"])
        self.assertNotEqual([m["id"] for m in other["members"]], [m["id"] for m in default["members"]])

    def test_target_file_id_cuts_long_ids(self):
        """F-53: a unit id past the 255-byte name limit is cut and hashed; shorter ones unchanged."""
        stem = "gcc-vect.sol-tgt"
        self.assertEqual(target_file_id(stem, "short__id"), "short__id")
        long_id = "x" * 400
        fid = target_file_id(stem, long_id)
        self.assertLessEqual(len(f"{stem}.target.{fid}.20261116-000000.traj.jsonl.oom"), 255)
        self.assertRegex(fid, r"^x+_[0-9a-f]{12}$")
        self.assertNotEqual(target_file_id(stem, long_id + "y"), fid)


class Outcomes(TmpCase):
    """The record writer's rules (F-55)."""

    def unit(self):
        return {"id": "a.c__f1_and1", "file": "a.c", "function": "f1", "branches": [[1, 0], [2, 0], [3, 1]],
                "members": [{"id": "a.c__f1", "function": "f1", "branches": [[1, 0], [2, 0]]},
                            {"id": "a.c__f2", "function": "f2", "branches": [[3, 1]]}]}

    def outcomes(self, v, noted=(), **kw):
        args = dict(traj="t", summary=None, status=0, reached=True, limit_hit=False, provider=False, files="x.py")
        args.update(kw)
        return [r["outcome"] for r in unit_records(v, self.unit(), list(noted), **args)]

    def test_rules(self):
        self.assertEqual(self.outcomes({"hit": [[1, 0], [2, 0]], "miss": [[3, 1]]}), ["hit", "miss-no-reason"])
        self.assertEqual(self.outcomes({"hit": [[1, 0]]}, ["a.c:3#1 — unable: no input reaches it"]),
                         ["partial", "miss-gave-up"])
        self.assertEqual(self.outcomes({"hit": []}, ["a.c:3#1: dead code under NDEBUG"]),
                         ["miss-no-reason", "miss-with-reason"])
        self.assertEqual(self.outcomes({}, reached=False), ["not-run", "not-run"])
        self.assertEqual(self.outcomes({"hit": [[1, 0], [2, 0]]}, provider=True), ["hit", "provider"])
        # a usage-limit refusal of the first request stays not-run (F-55); a provider end before it is provider
        self.assertEqual(self.outcomes({}, reached=False, provider=True, limit_hit=True), ["not-run", "not-run"])
        self.assertEqual(self.outcomes({}, reached=False, provider=True), ["provider", "provider"])
