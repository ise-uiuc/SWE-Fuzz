"""F-15: the developer suite measured twice from one run, whole and CLI entry (native/cli_gcov.c,
Scorer.measure_developer with cli_bins); F-18: whether the developer-test command's timeout fired is recorded. A toy
program: lib.c (scored, a branch per mode) linked into `cli` (the product CLI, with a hard link `cli2`) and `helper` (a
unit-test-like program); either can start the other. The tool container is a LocalExecutor (the host's glibc 2.35 is
the pinned image's), so no docker is needed, but gcc 11 and gcov 11 are."""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from swefuzz.coverage.scorer import MeasureBroken, Scorer
from swefuzz.executor import LocalExecutor
from swefuzz.target import Build, Target

ROOT = Path(__file__).resolve().parents[3]
GCC, GCOV = shutil.which("gcc-11"), shutil.which("gcov-11")

LIB = r"""
#include <stdio.h>
int lib(const char *m) {
  if (m[0] == 'A') return puts("a");
  if (m[0] == 'B') return puts("b");
  if (m[0] == 'C') return puts("c");
  return puts("other");
}
"""
# argv[1]: the lib mode; argv[2] (optional): a shell command run after it (its child)
MAIN = r"""
#include <stdlib.h>
int lib(const char *);
int main(int argc, char **argv) { lib(argc > 1 ? argv[1] : "x"); return argc > 2 ? system(argv[2]) != 0 : 0; }
"""
# spawner spawn|execve PROG ARG: PROG with a fresh environment that has neither LD_PRELOAD nor the shim's values
SPAWNER = r"""
#include <spawn.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>
int main(int argc, char **argv) {
  char *cargv[] = {argv[2], argv[3], 0}, *env[] = {"PATH=/usr/bin:/bin", 0};
  pid_t p;
  int st;
  if (!strcmp(argv[1], "spawn"))
    return posix_spawn(&p, argv[2], 0, 0, cargv, env) || waitpid(p, &st, 0) < 0;
  execve(argv[2], cargv, env);
  return 3;
}
"""


@unittest.skipUnless(GCC and GCOV, "needs gcc-11 and gcov-11 (the measurement builds' compiler)")
class CliSplit(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="cli-developer-"))
        self.addCleanup(shutil.rmtree, self.d, True)
        self.b = self.d / "build"
        self.b.mkdir()
        (self.b / "lib.c").write_text(LIB)
        (self.b / "main.c").write_text(MAIN)
        (self.b / "spawner.c").write_text(SPAWNER)
        run = lambda *a: subprocess.run(a, cwd=self.b, check=True, capture_output=True)
        run(GCC, "--coverage", "-O0", "-c", "lib.c", "-o", "lib.o")
        run(GCC, "-O0", "-c", "main.c", "-o", "main.o")
        run(GCC, "--coverage", "-o", "cli", "main.o", "lib.o")
        run(GCC, "--coverage", "-o", "helper", "main.o", "lib.o")
        run(GCC, "-O0", "-o", "spawner", "spawner.c")
        os.link(self.b / "cli", self.b / "cli2")
        self.so = self.d / "cli_gcov.so"
        run(GCC, "-O2", "-fPIC", "-shared", "-o", str(self.so), str(ROOT / "native" / "cli_gcov.c"), "-ldl")
        self.tree, self.log = self.d / "cli-gcda", self.d / "cli.log"
        self.env = {**os.environ, "LD_PRELOAD": str(self.so), "SWEFUZZ_CLI_BINS": str(self.b / "cli"),
                    "SWEFUZZ_CLI_GCOV": str(self.tree), "SWEFUZZ_CLI_LOG": str(self.log)}
        for k in ("GCOV_PREFIX", "GCOV_PREFIX_STRIP", "SWEFUZZ_CLI_DESC"):
            self.env.pop(k, None)
        p = mock.patch.dict(os.environ, {"SWEFUZZ_GCOV": GCOV, "SWEFUZZ_GCNO_INDEX": "0"})
        p.start()
        self.addCleanup(p.stop)

    def sh(self, cmd: str, env: dict | None = None):
        subprocess.run(["bash", "-c", cmd], cwd=self.b, env=env or self.env, check=True, capture_output=True)

    def where(self) -> tuple[bool, bool]:
        """(the build's lib.gcda exists, the CLI tree's lib.gcda exists); then both are cleared."""
        build, tree = self.b / "lib.gcda", self.tree / str(self.b / "lib.gcda").lstrip("/")
        got = (build.is_file(), tree.is_file())
        build.unlink(missing_ok=True)
        shutil.rmtree(self.tree, ignore_errors=True)
        return got

    def test_each_process_writes_where_its_entry_says(self):
        cases = [("./helper A", (True, False)),              # a unit-test-like program alone: the build
                 ("./cli A", (False, True)),                 # the CLI: its own tree
                 ("./cli2 A", (False, True)),                # a hard link of the CLI (git's dashed builtins)
                 ("./cli A './helper B'", (False, True)),    # what the CLI starts counts as the CLI
                 ("./helper A './cli B'", (True, True)),     # the CLI started by another program
                 # the shim puts itself and its values back when a harness drops them (exec and spawn wrappers)
                 ("./helper A 'env -i ./cli B'", (True, True)),
                 ("LD_PRELOAD=libc_malloc_debug.so.0 ./cli A", (False, True)),   # git's test-lib.sh does this
                 ("./spawner spawn ./cli B", (False, True)),
                 ("./spawner execve ./cli B", (False, True))]
        for cmd, want in cases:
            with self.subTest(cmd=cmd):
                self.sh(cmd)
                self.assertEqual(self.where(), want)
        kinds = [ln.split()[0] for ln in self.log.read_text().splitlines()]
        self.assertIn("desc", kinds)
        self.assertGreaterEqual(kinds.count("cli"), 4)

    def test_no_shim_env_changes_nothing(self):
        env = {k: v for k, v in self.env.items() if not k.startswith("SWEFUZZ_CLI")}
        self.sh("./cli A", env)
        self.assertEqual(self.where(), (True, False))

    def measure(self, cmd: str, cli_bins: str = "cli") -> tuple[int, str, dict | None, Path]:
        """Scorer.measure_developer of a target whose instrumented copy is the toy build: (0, or 3 when the measurement
        is broken; stderr; the metrics; the metrics file)."""
        out = self.d / "developer" / "upstream.metrics.json"
        t = Target(name="t", conf=Path("t.conf"), url="", commit="", cli="cli", binary="cli", build="", cov_source="lib.c",
                   cov_omit="", upstream_tests="", upstream_cmd=cmd, cli_bins=cli_bins, cli_env="", slice="",
                   oracle=None, session_memory="", test_memory="", submodules="", shallow="", bugs_in_suite=False)
        b = Build.at(t, self.b, self.b, LocalExecutor())
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            try:
                res = Scorer(b, LocalExecutor()).measure_developer(out_dir=out.parent, jobs=1)
            except MeasureBroken as e:
                return 3, err.getvalue() + str(e), None, out
        self.result = res
        return 0, err.getvalue(), res.metrics, out

    @staticmethod
    def taken(path: Path) -> set:
        f = json.loads(path.read_text())["files"]["lib.c"]
        return {tuple(x) for x in f["executed_branches"]}

    def test_whole_is_the_unsplit_run_and_cli_is_its_cli_part(self):
        cmd = "./helper A && ./cli B && ./cli2 x './helper C'"
        rc, err, ref, out = self.measure(cmd, cli_bins="")
        self.assertEqual(rc, 0, err)
        self.assertNotIn("cli", ref["upstream"])                      # no cli_bins: the whole-suite measurement only
        whole_ref = self.taken(out.with_name("upstream.coverage.json"))
        rc, err, m, out = self.measure(cmd)
        self.assertEqual(rc, 0, err)
        whole = self.taken(out.with_name("upstream.coverage.json"))
        cli = self.taken(out.with_name("upstream.cli.coverage.json"))
        other = self.taken(out.with_name("upstream.other.coverage.json"))
        self.assertEqual(whole, whole_ref)                            # the union is the merged run
        self.assertEqual(whole, cli | other)
        self.assertLess(cli, whole)                                   # helper A's arm is not the CLI's
        self.assertEqual(m["upstream"]["coverage"], ref["upstream"]["coverage"])
        c = m["upstream"]["cli"]
        self.assertEqual((c["processes"]["cli"], c["processes"]["desc"]), (2, 2))   # cli, cli2; helper C and its sh
        self.assertEqual(c["coverage_json"], "upstream.cli.coverage.json")
        self.assertLess(c["coverage"]["branch"]["covered"], m["upstream"]["coverage"]["branch"]["covered"])

    def test_no_cli_process_is_no_measurement(self):
        rc, err, _, _ = self.measure("./helper A")
        self.assertEqual(rc, 3)
        self.assertIn("no process of the developer suite ran", err)

    def test_whether_the_timeout_fired_is_recorded(self):   # F-18
        for cmd, fired in (("timeout 5 ./cli A; timeout 1 sleep 3; true", True), ("timeout 5 ./cli A; true", False),
                           ("./cli A", None)):
            with self.subTest(cmd):
                rc, err, m, _ = self.measure(cmd)
                self.assertEqual(rc, 0, err)
                self.assertEqual((m["upstream"]["pytest"]["timed_out"], self.result.timed_out), (fired, fired))
                self.assertEqual(m["upstream"]["pytest"]["exit_code"], 0)     # the command's own status, unchanged
                if fired:
                    self.assertEqual([r["rc"] for r in m["upstream"]["pytest"]["timeouts"]], [0, 124])
                    self.assertIn("TIMEOUT FIRED", err)

    def test_a_wrong_cli_path_is_no_measurement(self):
        rc, err, _, _ = self.measure("./cli A", cli_bins="no-such-cli")
        self.assertEqual(rc, 3)
        self.assertIn("cli_bins: not an executable", err)


if __name__ == "__main__":
    unittest.main()
