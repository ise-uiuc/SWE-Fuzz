"""The six whole-program confs: they source in bash with only the keys the artifact reads, and GCC's developer-test command
fails unless every listed test file ran (F-17). Runs bash on a toy tree; no build, no docker."""
from __future__ import annotations

import os
import stat
import subprocess
import shutil
import tempfile
import unittest
from pathlib import Path

from swefuzz import whole

CONFS = Path(whole.__file__).resolve().parent.parent / "targets" / "whole"
KEYS = ("url commit cli binary build cov_source cov_omit upstream_tests upstream_cmd cli_bins cli_env slice "
        "oracle_build oracle_bin oracle_env oracle_args oracle_args_at oracle_desc session_memory test_memory "
        "submodules shallow bugs_in_suite").split()


def assigned(conf: Path) -> set[str]:
    """Variables the conf sets (bash's view: compare the environment before and after sourcing)."""
    script = 'a=$(compgen -v); source "$1" >/dev/null 2>&1; b=$(compgen -v); comm -13 <(echo "$a" | sort) <(echo "$b" | sort)'
    out = subprocess.run(["bash", "-c", script, "_", str(conf)], capture_output=True, text=True, check=True).stdout
    return {k for k in out.split() if k.islower()} - {"a", "_"}     # conf keys are lower case; bash's own are not


class WholeConfs(unittest.TestCase):
    def test_six_confs_known_keys(self):
        self.assertEqual(sorted(p.stem for p in CONFS.glob("*.conf")), sorted(whole.PROGRAMS))
        for conf in CONFS.glob("*.conf"):
            keys = assigned(conf)
            self.assertLessEqual(keys, set(KEYS), conf.name)
            self.assertLessEqual({"url", "commit", "cli", "build", "binary", "cov_source", "upstream_cmd", "slice"}, keys,
                                 conf.name)


class GccDeveloperCompletion(unittest.TestCase):
    """F-17: the GCC developer-test command exits 3 unless xargs returned 0 and every listed file ran."""

    def setUp(self):
        self.tree = Path(tempfile.mkdtemp(prefix="gcc-toy-"))
        self.addCleanup(shutil.rmtree, self.tree, True)
        for d in ("gcc.dg", "gcc.c-torture", "gcc.target/i386", "c-c++-common", "gcc.misc-tests", "g++.dg",
                  "g++.old-deja", "g++.target/i386"):
            (self.tree / "gcc/testsuite" / d).mkdir(parents=True)
        (self.tree / "gcc/testsuite/gcc.dg/a.c").write_text('int a; /* { dg-options "-O3" } */\n')
        (self.tree / "gcc/testsuite/gcc.c-torture/b.c").write_text("int b;\n")
        (self.tree / "gcc/testsuite/g++.dg/c.C").write_text("int c;\n")
        (self.tree / "_build/gcc").mkdir(parents=True)

    def compiler(self, body: str) -> None:
        p = self.tree / "_build/gcc/xgcc"
        p.write_text(f"#!/bin/sh\n{body}\n")
        p.chmod(p.stat().st_mode | stat.S_IEXEC)

    def developer(self, timeout: str = "43200") -> subprocess.CompletedProcess:
        script = ('set -a; source "$1"; cmd=${upstream_cmd/timeout 43200/timeout ' + timeout + '}; bash -c "$cmd"')
        return subprocess.run(["bash", "-c", script, "_", str(CONFS / "gcc.conf")], cwd=self.tree, capture_output=True,
                              text=True, env=dict(os.environ, SWEFUZZ_LIT_JOBS="2"))

    def test_all_files_ran(self):
        self.compiler(f'echo "$@" >> {self.tree}/calls; exit 0')
        p = self.developer()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("developer suite: processed 3 of 3 test files, xargs rc=0", p.stderr)
        calls = (self.tree / "calls").read_text().splitlines()
        self.assertEqual(len(calls), 7)                              # 3 x default, 3 x -O2, 1 x the dg-options
        self.assertTrue(any("-O3" in c and c.endswith("gcc.dg/a.c") for c in calls))

    def test_timeout_fails_the_run(self):
        self.compiler("sleep 3; exit 0")
        p = self.developer(timeout="1")
        self.assertEqual(p.returncode, 3, p.stderr)
        self.assertIn("of 3 test files, xargs rc=124", p.stderr)


if __name__ == "__main__":
    unittest.main()
