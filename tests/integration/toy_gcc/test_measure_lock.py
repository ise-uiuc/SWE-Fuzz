#!/usr/bin/env python3
"""F-08: one coverage measurement of a build at a time (gcov.measure_lock): in-session calls of coverage-gaps and
input-coverage would otherwise overlap and reset each other's .gcda. Two callers on one toy gcov build (gcc 11), each
reset -> run -> collect, made to overlap: the second starts while the first runs.
Without the lock one report shows the other's counts and the other loses its own; with it both equal the report of
the same run alone. A caller alone reports what a plain reset, run and collect does. Also: a waiter waits, a killed
holder releases, a run inside a locked run does not wait for it, the sandbox's build listing ignores the lock file,
and the developer suite holds the lock around its container.
"""
import contextlib
import fcntl
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
HARNESS = ROOT                                     # sys.argv[1] of the snippets below: the package's parent

from swefuzz.coverage import gcov
from swefuzz import target

PY = sys.executable
GCC = shutil.which("gcc-11")
GCOV = shutil.which("gcov-11")
TOY = r"""#include <stdio.h>
#include <stdlib.h>
#include <string.h>
int main(int argc, char **argv) {
    const char *who = argc > 1 ? argv[1] : "";
    int n = argc > 2 ? atoi(argv[2]) : 0;
    if (strcmp(who, "a") == 0) {
        printf("a\n");
    } else if (strcmp(who, "b") == 0) {
        printf("b\n");
    } else {
        printf("other\n");
    }
    for (int i = 0; i < n; i++) {
        if (i % 2) printf("odd\n");
    }
    return 0;
}
"""
# wait up to 3 s for a file (the other caller's step); with the lock the other caller cannot get there meanwhile
WAIT = 'i=0; while [ ! -e "{f}" ] && [ $i -lt 30 ]; do sleep 0.1; i=$((i+1)); done'
# run_pytest's `python -m pytest ...` in the test: the command in $FAKE_PYTEST_CMD
FAKE_PYTHON = "#!/bin/sh\nexec sh -c \"$FAKE_PYTEST_CMD\"\n"
# runner.run_pytest on the host (agent=False), as a measurement or drop-fail calls it: its coverage.json's file
RUN_PYTEST = r"""
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from swefuzz.suite import runner as a
build, out = Path(sys.argv[2]), Path(sys.argv[3])
r = a.run_pytest(out.parent, ["t"], Path(sys.argv[4]), out.parent, source="toy.c",
                 c_cov=a.c_cov_of(build, build / "toy", "toy.c", ""), agent=False)
out.write_text(json.dumps(r.raw))
"""


@unittest.skipUnless(GCC and GCOV, "no gcc 11 (gcc-11 and gcov-11)")
class MeasureLock(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="measure-lock-", dir=os.environ.get("TMPDIR")))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.build = self.tmp / "build"
        self.build.mkdir()
        (self.build / "toy.c").write_text(TOY)
        subprocess.run([GCC, "--coverage", "-O0", "-o", "toy", "toy.c"], cwd=self.build, check=True)
        self.env = {k: v for k, v in os.environ.items() if k != "SWEFUZZ_MEASURE_LOCKED"}   # HELD_ENV
        self.env.update(SWEFUZZ_GCOV=GCOV, PYTHONPATH=str(ROOT))
        p = mock.patch.dict(os.environ, {"SWEFUZZ_GCOV": GCOV})
        p.start()
        self.addCleanup(p.stop)

    def input_coverage(self, state: str, script: str) -> subprocess.Popen:
        """input-coverage run sh -c SCRIPT, its report in <tmp>/<state>/last.json."""
        return subprocess.Popen([PY, "-m", "swefuzz.feedback.gcov_probe", "--build-dir", str(self.build), "--binary",
                                 str(self.build / "toy"), "--source", "toy.c", "--omit", "", "--python", PY,
                                 "--state", str(self.tmp / state), "run", "sh", "-c", script],
                                env=self.env, cwd=self.tmp, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)

    def coverage(self, out: str, script: str) -> subprocess.Popen:
        """runner.run_pytest (the measurement and drop-fail; coverage-gaps's in a session) running SCRIPT."""
        py = self.tmp / "fake-python"
        py.write_text(FAKE_PYTHON)
        py.chmod(0o755)
        (self.tmp / "t").mkdir(exist_ok=True)
        (self.tmp / out).mkdir(exist_ok=True)
        return subprocess.Popen([PY, "-c", RUN_PYTEST, str(HARNESS), str(self.build), str(self.tmp / out / "raw.json"),
                                 str(py)], env=dict(self.env, FAKE_PYTEST_CMD=script), cwd=self.tmp,
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)

    def report(self, path: str) -> tuple | None:
        p = self.tmp / path
        files = json.loads(p.read_text()) if p.is_file() else {}
        files = files.get("files", files)
        f = files.get("toy.c")
        return None if f is None else (f["executed_lines"], f["executed_branches"])

    def done(self, *procs: subprocess.Popen) -> list[str]:
        errs = []
        for p in procs:
            _, err = p.communicate(timeout=120)
            self.assertEqual(p.returncode, 0, err[-2000:])
            errs.append(err)
        return errs

    def wait_for(self, f: Path) -> None:
        for _ in range(200):
            if f.exists():
                return
            time.sleep(0.05)
        self.fail(f"{f} never came")

    def overlap(self, first, second) -> str:
        """first (B) runs `toy b 0` once second (A) ran `toy a 3` or 3 s passed; A starts when B is in its run and
        waits up to 3 s for B to be done before it collects. A's stderr."""
        t = self.tmp
        b = first("b", f'touch {t}/B_in; {WAIT.format(f=t / "A_ran")}; {self.build}/toy b 0; touch {t}/B_done')
        self.wait_for(t / "B_in")
        a = second("a", f'{self.build}/toy a 3; touch {t}/A_ran; {WAIT.format(f=t / "B_done")}')
        return self.done(b, a)[1]

    def test_two_agent_gcov_runs_at_once_each_report_their_own(self):
        self.done(self.input_coverage("soloA", f"{self.build}/toy a 3"))
        self.done(self.input_coverage("soloB", f"{self.build}/toy b 0"))
        err = self.overlap(self.input_coverage, self.input_coverage)
        self.assertIsNotNone(self.report("soloA/last.json"))
        self.assertEqual(self.report("b/last.json"), self.report("soloB/last.json"))     # not A's counts too
        self.assertEqual(self.report("a/last.json"), self.report("soloA/last.json"))     # not lost to B's reset
        self.assertIn("waiting for another measurement", err)

    def test_agent_coverage_and_agent_gcov_at_once_each_report_their_own(self):
        self.done(self.input_coverage("soloA", f"{self.build}/toy a 3"))
        self.done(self.coverage("soloB", f"{self.build}/toy b 0"))
        self.overlap(self.coverage, self.input_coverage)
        self.assertEqual(self.report("b/raw.json"), self.report("soloB/raw.json"))
        self.assertEqual(self.report("a/last.json"), self.report("soloA/last.json"))

    def test_alone_a_run_reports_what_a_plain_reset_run_and_collect_does(self):
        self.done(self.input_coverage("tool", f"{self.build}/toy a 3"))
        gcov.reset(self.build, "toy.c")
        subprocess.run([str(self.build / "toy"), "a", "3"], check=True, capture_output=True)
        with contextlib.redirect_stderr(io.StringIO()):
            gcov.collect(self.build, Path(PY), "toy.c", [], self.tmp / "plain.json")
        tool, plain = (json.loads((self.tmp / p).read_text())["files"] for p in ("tool/last.json", "plain.json"))
        self.assertEqual(tool, plain)
        self.assertTrue(tool["toy.c"]["executed_branches"])

    def holder(self, flag: Path) -> subprocess.Popen:
        return subprocess.Popen([PY, "-c", "import sys, time; sys.path.insert(0, sys.argv[1]); from swefuzz.coverage import gcov\n"
                                 "with gcov.measure_lock(sys.argv[2]):\n"
                                 "    open(sys.argv[3], 'w').close(); time.sleep(120)",
                                 str(HARNESS), str(self.build), str(flag)], env=self.env)

    def test_a_waiter_waits_and_a_killed_holder_releases(self):
        x = self.holder(self.tmp / "held")
        self.addCleanup(x.kill)
        self.wait_for(self.tmp / "held")
        y = subprocess.Popen([PY, "-c", "import sys; sys.path.insert(0, sys.argv[1]); from swefuzz.coverage import gcov\n"
                              "with gcov.measure_lock(sys.argv[2]): print('got it')", str(HARNESS),
                              str(self.build)], env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(2)
        self.assertIsNone(y.poll())                             # no timeout: it waits
        x.send_signal(signal.SIGKILL)
        out, err = y.communicate(timeout=30)
        self.assertEqual(out, "got it\n")
        self.assertIn("waiting for another measurement", err)

    def test_a_run_inside_a_locked_run_does_not_wait_for_it(self):
        with gcov.measure_lock(self.build):
            with gcov.measure_lock(self.build):           # the same process: re-entered
                pass
            r = subprocess.run([PY, "-c", "import sys; sys.path.insert(0, sys.argv[1]); from swefuzz.coverage import gcov\n"
                                "with gcov.measure_lock(sys.argv[2]): print('in')", str(HARNESS),
                                str(self.build)], env=dict(os.environ), capture_output=True, text=True, timeout=30)
            self.assertEqual(r.stdout, "in\n")
            fh = open(self.build / gcov.LOCK_NAME)
            with self.assertRaises(BlockingIOError):            # still held here
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fh.close()
        self.assertNotIn(gcov.HELD_ENV, os.environ)
        fh = open(self.build / gcov.LOCK_NAME)
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)          # released
        fh.close()

    def test_the_build_listing_ignores_the_lock_file(self):
        """sandbox's listing (a change voids the run) and the incremental measurement's fingerprint of the files
        beside the binary (incremental._dir_id)."""
        from swefuzz.suite import incremental
        before, ids = target.build_snapshot(self.build), incremental._dir_id(self.build / "toy")
        with gcov.measure_lock(self.build):
            pass
        self.assertTrue((self.build / gcov.LOCK_NAME).is_file())
        self.assertEqual(target.build_snapshot(self.build), before)
        self.assertEqual(incremental._dir_id(self.build / "toy"), ids)
        (self.build / "sub").mkdir()
        (self.build / "sub" / gcov.LOCK_NAME).write_text("")
        self.assertNotEqual(target.build_snapshot(self.build), before)   # only the build's own

    def test_the_developer_suite_holds_the_lock_around_its_container(self):
        from swefuzz.coverage.scorer import Scorer
        from swefuzz.target import Build, Target
        held = []

        class Tool:
            def tool(_, *a, **k):
                with open(self.build / gcov.LOCK_NAME) as fh:
                    try:
                        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        held.append(False)
                    except BlockingIOError:
                        held.append(True)
                return mock.Mock(returncode=0, stdout="", stderr="")
        t = Target(name="t", conf=Path("t.conf"), url="", commit="", cli="toy", binary="toy", build="", cov_source="toy.c",
                   cov_omit="", upstream_tests="", upstream_cmd="true", cli_bins="", cli_env="", slice="", oracle=None,
                   session_memory="", test_memory="", submodules="", shallow="", bugs_in_suite=False)
        b = Build.at(t, self.build, self.build, Tool())
        with contextlib.redirect_stderr(io.StringIO()):
            Scorer(b, Tool()).measure_developer(out_dir=self.tmp / "developer", jobs=1)
        self.assertEqual(held, [True])


if __name__ == "__main__":
    unittest.main()
