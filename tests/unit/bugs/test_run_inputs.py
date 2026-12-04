"""`swefuzz bugs --run-id <rounds> --run-id <targeted>`: both runs' transcripts, the last run's (final) suite."""
import tempfile
import unittest
from pathlib import Path

from swefuzz.bugs.finder import run_inputs


class RunInputs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        r = Path(self.tmp.name)
        self.repo = r / "work" / "m" / "repo"
        self.rounds, self.tgt = r / "results" / "m" / "sol-high", r / "results" / "m" / "sol-high-tgt"
        for p in (self.rounds / "rounds" / "r01", self.rounds / "rounds" / "r02", self.rounds / "suite",
                  self.tgt / "targeted" / "u001", self.repo / "agent_tests" / "sol-high-tgt" / "gcov" / "system"):
            p.mkdir(parents=True)
        for p in (self.rounds / "rounds" / "r01", self.rounds / "rounds" / "r02", self.tgt / "targeted" / "u001"):
            (p / "traj.jsonl").write_text("{}\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_rounds_then_targeted(self):
        suites, transcripts = run_inputs([self.rounds, self.tgt], self.repo)
        self.assertEqual(suites, [self.repo / "agent_tests" / "sol-high-tgt" / "gcov" / "system"])
        self.assertEqual(len(transcripts), 3)
        self.assertIn(self.tgt / "targeted" / "u001" / "traj.jsonl", transcripts)

    def test_one_rounds_run_as_before(self):
        suites, transcripts = run_inputs([self.rounds], self.repo)
        self.assertEqual(suites, [self.rounds / "suite"])
        self.assertEqual(len(transcripts), 2)

    def test_no_run(self):
        self.assertEqual(run_inputs([], self.repo), ([], []))


if __name__ == "__main__":
    unittest.main()
