"""The paper's title lives in one place (swefuzz.__title__); the README, CITATION.cff and pyproject.toml carry it."""
import unittest
from pathlib import Path

import swefuzz

ROOT = Path(__file__).resolve().parents[2]


class Title(unittest.TestCase):
    def test_readme_citation_and_pyproject_carry_the_title(self):
        t = swefuzz.__title__
        self.assertIn(t, (ROOT / "README.md").read_text())
        self.assertEqual((ROOT / "CITATION.cff").read_text().count(f'title: "{t}"'), 2)
        self.assertIn(f'description = "{t}"', (ROOT / "pyproject.toml").read_text())


if __name__ == "__main__":
    unittest.main()
