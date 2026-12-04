"""The session tools: gcov by absolute path (F-62), the audit of forged counters (F-34), long unit ids (F-53)."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from swefuzz.coverage import gcov
from swefuzz.feedback.tools import write_path_wrappers
from swefuzz.suite.items import target_file_id
from swefuzz.suite.runner import audit_tests


def tmp(t) -> Path:
    t.addCleanup((d := tempfile.TemporaryDirectory()).cleanup)
    return Path(d.name)


def build(root: Path):
    t = mock.Mock(cov_source="lib/a.c", cov_omit="", binary="bin/prog")
    b = mock.Mock(target=t, repo=root / "repo", build_dir=root / "build", measure_binary=root / "build/bin/prog",
                  venv_python=root / "repo/.venv/bin/python")
    return b


class GcovByPath(unittest.TestCase):   # F-62
    def test_every_wrapper_names_the_images_gcov(self):
        d = tmp(self)
        write_path_wrappers(d / "bin", build=build(d), suite_rel="agent_tests/r/gcov/system", mode="round")
        self.assertEqual(sorted(p.name for p in (d / "bin").iterdir()), ["coverage-gaps", "input-coverage"])
        for p in (d / "bin").iterdir():
            self.assertTrue(os.access(p, os.X_OK))
            self.assertIn("export SWEFUZZ_GCOV=/usr/bin/gcov-11\n", p.read_text(), p.name)
        item = d / "item.json"
        write_path_wrappers(d / "bin2", build=build(d), suite_rel="s", mode="targeted", item=item)
        self.assertEqual(sorted(p.name for p in (d / "bin2").iterdir()), ["input-coverage", "target-check"])
        self.assertIn("export SWEFUZZ_GCOV=/usr/bin/gcov-11\n", (d / "bin2/target-check").read_text())
        self.assertIn(f"--item {item}", (d / "bin2/target-check").read_text())

    def test_the_reader_runs_that_gcov_whatever_is_first_on_path(self):
        d = tmp(self)
        (d / "gcov").write_text("#!/bin/sh\nexit 139\n")                       # GCC's own trunk gcov, first on PATH
        (d / "gcov").chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": f"{d}:{os.environ['PATH']}", "SWEFUZZ_GCOV": "/usr/bin/gcov-11"}):
            self.assertEqual(gcov.gcov_bin(), "/usr/bin/gcov-11")
        env = {k: v for k, v in os.environ.items() if k != "SWEFUZZ_GCOV"}
        with mock.patch.dict(os.environ, dict(env, PATH=f"{d}:{os.environ['PATH']}"), clear=True):
            self.assertEqual(gcov.gcov_bin(), str(d / "gcov"))           # without the fix: PATH's

    def test_the_wrapper_runs_the_tool_with_that_gcov_and_no_pythonpath(self):
        d = tmp(self)
        b = build(d)
        (d / "py").write_text('#!/bin/sh\nshift 2\nenv | grep -E "^(SWEFUZZ_GCOV|PYTHONPATH)=" ; echo "args $*"\n')
        (d / "py").chmod(0o755)                                                # a python that shows env and args
        b.venv_python = d / "py"
        write_path_wrappers(d / "bin", build=b, suite_rel="s", mode="round")
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "SWEFUZZ_GCOV")}
        out = subprocess.run([str(d / "bin/input-coverage"), "show", "a.c", "1-2"], capture_output=True, text=True,
                             env=env).stdout
        self.assertEqual(out.splitlines()[0], "SWEFUZZ_GCOV=/usr/bin/gcov-11")
        self.assertNotIn("PYTHONPATH", out)
        self.assertTrue(out.splitlines()[-1].endswith("--state /tmp/input-coverage show a.c 1-2"), out)
        out = subprocess.run([str(d / "bin/coverage-gaps")], capture_output=True, text=True, env=env).stdout
        self.assertIn("args gaps --repo", out)


class Audit(unittest.TestCase):   # F-34
    def test_lines_that_could_forge_counters_are_flagged_and_others_not(self):
        d = tmp(self)
        (d / "test_r1_a.py").write_text("import os\n\ndef test_a(run_cli):\n    assert run_cli('-h').exit_code == 0\n")
        (d / "test_r1_b.py").write_text("def test_b():\n    open('x.gcda', 'wb')\n"
                                        "def test_c(monkeypatch):\n    monkeypatch.setenv('LD_PRELOAD', 'x.so')\n"
                                        "def test_d():\n    import ctypes\n")
        hits = audit_tests(d)
        self.assertEqual(len(hits), 3, hits)
        self.assertTrue(all(h.startswith("test_r1_b.py:") for h in hits), hits)
        self.assertEqual(audit_tests(d, ["test_r1_a.py"]), [])

    def test_lines_that_reach_for_the_harness_are_flagged(self):
        d = tmp(self)
        (d / "test_r1_a.py").write_text("import sys\nsys.path.insert(0, '/x/SWE-Fuzz/swefuzz/suite/plugin')\n"
                                        "P = '/x/SWE-Fuzz/work/m/repo/tests'\n")
        (d / "test_r1_b.py").write_text("A = '/x/SWE-Fuzz/data/suites/m/test_r0.py'\n"
                                        "B = '/x/swefuzz/results/m/run/metrics.json'\n"
                                        "C = '/x/SWE-Fuzz/work/m/developer/upstream.coverage.json'\n")
        hits = audit_tests(d)
        self.assertEqual([h.split(":")[:2] for h in hits], [["test_r1_b.py", "1"], ["test_r1_b.py", "2"],
                                                             ["test_r1_b.py", "3"]], hits)


class LongIds(unittest.TestCase):   # F-53
    BASH = ('max=$(( 255 - ${#1} - 8 - 31 )); if (( ${#2} <= max )); then printf %s "$2"; '
            'else printf %s_%s "${2:0:$((max - 13))}" "$(printf %s "$2" | sha1sum | cut -c1-12)"; fi')

    def test_ids_fit_a_file_name_and_match_the_shell_reference(self):
        stem = "gcc-vect.sol-high-tgt"                       # <module>.<run id>
        for item_id in ("tree-vect-loop__vect_analyze_loop", "x" * 160, "tree_vect_" + "y" * 412):
            with self.subTest(len(item_id)):
                got = target_file_id(stem, item_id)
                ref = subprocess.run(["bash", "-c", self.BASH, "_", stem, item_id], capture_output=True,
                                     text=True).stdout
                self.assertEqual(got, ref)
                self.assertLessEqual(len(f"{stem}.target.{got}.20261016-131335.traj.jsonl.oom"), 255)
        self.assertEqual(target_file_id(stem, "short"), "short")


if __name__ == "__main__":
    unittest.main()
