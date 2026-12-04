#!/usr/bin/env python3
"""Table 7's size column: the C/C++ code lines of a program's source tree.

    scripts/code_lines.py SRC_DIR

SRC_DIR is a git checkout (or a directory inside one). A code line is a line of a C/C++ file (EXTS) that git tracks
there and that still holds text once comments are removed; files under a test directory (TEST_DIRS, any depth, any
case) are left out. Table 7 counts each program at the commit in data/bug-programs.csv, LLVM in its llvm/ directory
and GCC in its gcc/ directory (pass that directory as SRC_DIR), and prints round(code_lines / 1000) with a k (LOC).
"""
import re
import subprocess
import sys
from pathlib import Path

EXTS = (".c", ".h", ".cc", ".cpp", ".cxx", ".hh", ".hpp")
TEST_DIRS = {"test", "tests", "testsuite", "unittests", "unittest", "testdata", "testing"}
# Comments and the literals that may contain comment markers, matched left to right.
TOKEN = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', re.S)


def _drop_comment(m: re.Match) -> str:
    s = m.group(0)
    return s if s[0] in "\"'" else "\n" * s.count("\n")


def text_code_lines(text: str) -> int:
    """Lines of a C/C++ text that hold anything but whitespace once comments are removed."""
    return sum(1 for line in TOKEN.sub(_drop_comment, text).splitlines() if line.strip())


def tracked_sources(src: Path) -> list:
    """The C/C++ files git tracks under src, outside test directories."""
    out = subprocess.run(["git", "-C", str(src), "ls-files", "-z"], capture_output=True, text=True, check=True).stdout
    rels = [Path(p) for p in out.split("\0") if p]
    return [src / r for r in rels
            if r.suffix in EXTS and not TEST_DIRS & {p.lower() for p in r.parts[:-1]} and (src / r).is_file()]


def code_lines(src: Path) -> int:
    return sum(text_code_lines(f.read_text(errors="replace")) for f in tracked_sources(src))


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__.strip())
        sys.exit(0 if len(sys.argv) == 2 else 2)
    print(code_lines(Path(sys.argv[1])))
