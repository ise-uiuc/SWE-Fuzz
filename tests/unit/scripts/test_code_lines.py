"""scripts/code_lines.py: Table 7's LOC counts the code lines of git-tracked C/C++ files outside test directories,
with comments removed and comment markers inside literals left alone."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
import code_lines as CL  # noqa: E402


class TextCodeLines(unittest.TestCase):
    def test_comments_and_literals(self):
        self.assertEqual(CL.text_code_lines("/* license\n * text\n */\n#include <a.h>\n\n// note\nint x; /* t */\n"
                                            "/* one */\n/* a */ int y;\n  /*\n  */ int z;\n"), 4)
        self.assertEqual(CL.text_code_lines('int a; /* start\n * body\n */\nchar *u = "http://x/*y*/";\n'
                                            "char c = '\"';\n// x /* y\nint b;\n"), 4)


class TrackedTree(unittest.TestCase):
    def test_counts_tracked_sources_outside_test_dirs(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d)
            (src / "lib").mkdir()
            (src / "Tests").mkdir()
            (src / "lib" / "a.c").write_text("int a;\n/* c */\nint b;\n")
            (src / "lib" / "b.hpp").write_text("struct S {};\n")
            (src / "lib" / "notes.txt").write_text("text\n")
            (src / "Tests" / "t.c").write_text("int t;\n")
            subprocess.run(["git", "init", "-q", str(src)], check=True)
            subprocess.run(["git", "-C", str(src), "add", "."], check=True)
            (src / "lib" / "build.c").write_text("int untracked;\n")           # a build output: not tracked
            self.assertEqual(CL.code_lines(src), 3)
            self.assertEqual(CL.code_lines(src / "lib"), 3)


if __name__ == "__main__":
    unittest.main()
