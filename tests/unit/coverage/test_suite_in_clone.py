"""`swefuzz score suite` measures a shipped suite (data/suites/<m>/...) by copying it under the clone for the run."""
import tempfile
import unittest
from pathlib import Path

from swefuzz.coverage.scorer import suite_in_clone


class SuiteInClone(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.repo = self.root / "work" / "m" / "repo"
        self.repo.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_an_outside_suite_is_copied_under_the_clone_and_removed(self):
        outside = self.root / "data" / "suites" / "m" / "rounds"
        outside.mkdir(parents=True)
        (outside / "test_a.py").write_text("def test_a():\n    pass\n")
        (outside / "ROUND").write_text("r9\n")
        with suite_in_clone(outside, self.repo) as s:
            self.assertEqual(s, (self.repo / "agent_tests" / "ext-rounds" / "gcov" / "system").resolve())
            self.assertEqual(s.parents[3], self.repo.resolve())     # the depth an agent's test uses to find the clone
            self.assertEqual((s / "test_a.py").read_text(), "def test_a():\n    pass\n")
            self.assertEqual((s / "ROUND").read_text(), "r9\n")
        self.assertFalse((self.repo / "agent_tests" / "ext-rounds").exists())
        self.assertTrue((outside / "test_a.py").is_file())          # the shipped copy is left as it was

    def test_a_suite_under_the_clone_is_used_in_place(self):
        inside = self.repo / "agent_tests" / "r1"
        inside.mkdir(parents=True)
        with suite_in_clone(inside, self.repo) as s:
            self.assertEqual(s, inside.resolve())
        self.assertTrue(inside.is_dir())


if __name__ == "__main__":
    unittest.main()
