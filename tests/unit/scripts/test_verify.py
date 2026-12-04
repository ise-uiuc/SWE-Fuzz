"""scripts/verify_coverage.py on small fixtures: equal, one item differs, an extra item, a gzipped shipped file.
The script runs in its own process, as a reader runs it."""
from __future__ import annotations

import gzip
import json
import subprocess
import sys
import shutil
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"


def run(script: str, *args) -> tuple[int, str]:
    p = subprocess.run([sys.executable, str(SCRIPTS / script), *map(str, args)], capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def cov(taken: dict[str, list], missed: dict[str, list]) -> dict:
    files = sorted(set(taken) | set(missed))
    return {"files": {f: {"executed_branches": taken.get(f, []), "missing_branches": missed.get(f, [])} for f in files},
            "totals": {}}


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="verify-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def write(self, name: str, data) -> Path:
        p = self.tmp / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(data if isinstance(data, str) else json.dumps(data, indent=1))
        return p


class VerifyCoverage(Tmp):
    A = cov({"a.c": [[1, 0]], "b.c": [[2, 1]]}, {"a.c": [[1, 1]], "b.c": [[2, 0]]})

    def test_equal(self):
        rc, out = run("verify_coverage.py", self.write("old1.json", self.A), self.write("new.json", self.A))
        self.assertEqual(rc, 0, out)
        self.assertIn("bytes equal; arm sets equal; taken 2/4 vs 2/4", out)

    def test_one_arm_differs(self):
        b = cov({"a.c": [[1, 0], [1, 1]], "b.c": [[2, 1]]}, {"b.c": [[2, 0]]})
        rc, out = run("verify_coverage.py", self.write("old1.json", self.A), self.write("new.json", b))
        self.assertEqual(rc, 1, out)
        self.assertIn("taken only in new.json: a.c:1:1", out)
        self.assertIn("new OUTSIDE the band", out)

    def test_extra_file(self):
        b = cov({"a.c": [[1, 0]], "b.c": [[2, 1]]}, {"a.c": [[1, 1]], "b.c": [[2, 0]], "c.c": [[3, 0]]})
        rc, out = run("verify_coverage.py", self.write("old1.json", self.A), self.write("new.json", b))
        self.assertEqual(rc, 1, out)
        self.assertIn("arm sets differ", out)
        self.assertIn("arms only in new.json: c.c:3:0", out)

    def test_nondeterministic_band(self):
        o2 = cov({"a.c": [[1, 0], [1, 1]], "b.c": [[2, 1]]}, {"b.c": [[2, 0]]})
        new = cov({"a.c": [[1, 0], [1, 1]], "b.c": [[2, 1]]}, {"b.c": [[2, 0]]})
        new_text = json.dumps(new) + "\n"                        # same arms, other bytes
        rc, out = run("verify_coverage.py", self.write("old1.json", self.A), self.write("old2.json", o2),
                      self.write("new.json", new_text), "--recorded", self.write("rec.json", self.A))
        self.assertEqual(rc, 0, out)
        self.assertIn("old runs differ: nondeterministic suite", out)
        self.assertIn("new inside the band", out)
        self.assertIn("old1.json: taken 2/4 (equal to the record)", out)
        out_of_band = cov({"b.c": [[2, 1]]}, {"a.c": [[1, 0], [1, 1]], "b.c": [[2, 0]]})
        rc, out = run("verify_coverage.py", self.write("old1.json", self.A), self.write("old2.json", o2),
                      self.write("new.json", out_of_band))
        self.assertEqual(rc, 1, out)
        self.assertIn("taken in every old run, not in new: a.c:1:0", out)

    def test_a_shipped_gzipped_file_as_the_record(self):
        rec = self.tmp / "rounds.coverage.json.gz"
        rec.write_bytes(gzip.compress(json.dumps(self.A).encode()))
        rc, out = run("verify_coverage.py", self.write("new.json", self.A), "--recorded", rec)
        self.assertEqual(rc, 0, out)
        self.assertIn("new.json: taken 2/4 (equal to the record)", out)
        b = cov({"a.c": [[1, 0], [1, 1]], "b.c": [[2, 1]]}, {"b.c": [[2, 0]]})
        rc, out = run("verify_coverage.py", self.write("new.json", b), "--recorded", rec)
        self.assertEqual(rc, 1, out)
        self.assertIn("new.json: taken 3/4 (1 more, 0 fewer taken)", out)


if __name__ == "__main__":
    unittest.main()
