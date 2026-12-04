"""F-24 (swefuzz/suite/runner.py fsize_files, run_pytest; swefuzz/coverage/gcda.py gcda_problem, merge_into;
swefuzz/suite/plugin/harness_entry.py): an instrumented run of an agent suite with a test file that sets RLIMIT_FSIZE.
Under a small file-size limit the program cuts a shared .gcda it is the first to write, every later process writing it
prints libgcov's "Merge mismatch" on its stderr, and tests asserting an empty stderr fail (drop-fail would remove
them). So such a file runs alone, a GCOV_PREFIX per test, and its profiles are summed into the build as libgcov would,
a cut one refused.

With gcc-11/gcov-11 and a python with pytest and xdist (sys.executable), on a real --coverage program: without the
isolation the stderr-asserting tests fail with "Merge mismatch"; with it every test passes, the cut profile is refused
and named, and the arms and counts equal the sum of running each file alone. Without them: the scan, the whole-file
check, the merge and its refusals, the joined junit, a suite without the limit run unchanged.

    python3.12 -m unittest tests.unit.coverage.test_gcda_iso      (no docker: the runs are SWEFUZZ_IN_SANDBOX)
"""
import contextlib
import fcntl
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
from swefuzz.suite import runner
from swefuzz import envvars
from swefuzz.coverage import gcov
from swefuzz.coverage import gcda
from swefuzz.suite import containers

GCC, GCOV = shutil.which("gcc-11"), shutil.which("gcov-11")
HAS_PYTEST = subprocess.run([sys.executable, "-c", "import pytest, xdist"], capture_output=True).returncode == 0

PROG = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static int f1(int x) { return x > 3 ? x * 2 : x + 1; }
static int f2(int x) { return x % 2 ? f1(x) : x / 2; }
static int f3(int x) { int s = 0; for (int i = 0; i < x; i++) s += f2(i); return s; }
int main(int argc, char **argv) {
    if (argc < 3) { fprintf(stderr, "usage: prog N OUT\n"); return 2; }
    int n = atoi(argv[1]);
    FILE *f = fopen(argv[2], "wb");
    if (!f) { fprintf(stderr, "cannot open\n"); return 1; }
    char buf[1000]; memset(buf, 'x', sizeof buf);
    size_t w = fwrite(buf, 1, (size_t)n, f);
    if (fclose(f) != 0 || w != (size_t)n) { fprintf(stderr, "write failed\n"); return 1; }
    printf("%d\n", f3(n % 50));
    return 0;
}
"""

# the tv round-12 test's shape: SIGXFSZ ignored, the limit set in preexec_fn, the program writes past it; then, in the
# same file, a run without the limit that asserts an empty stderr, and one given its own environment
LIMITED = '''import os
import resource
import signal
import subprocess


def cap_output_file_size():
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (64, 64))


def test_limited(run_cli, tmp_path):
    r = subprocess.run([run_cli.binary, "500", str(tmp_path / "o")], preexec_fn=cap_output_file_size,
                       env=dict(os.environ), capture_output=True, text=True)
    assert r.returncode == 1 and r.stderr.startswith("write failed")
    assert (tmp_path / "o").stat().st_size == 64


def test_after_limit(run_cli, tmp_path):
    r = run_cli("7", tmp_path / "o")
    assert (r.exit_code, r.stderr) == (0, "")


def test_own_environment(run_cli, tmp_path):
    r = subprocess.run([run_cli.binary, "9", str(tmp_path / "o")], env={"PATH": "/usr/bin:/bin"},
                       capture_output=True, text=True)
    assert (r.returncode, r.stderr) == (0, "")
'''

STDERR = '''def test_clean(run_cli, tmp_path):
    r = run_cli("5", tmp_path / "o")
    assert (r.exit_code, r.stderr) == (0, "")


def test_clean_short(run_cli, tmp_path):
    r = run_cli("2", tmp_path / "o")
    assert (r.exit_code, r.stderr) == (0, "")
'''


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gcda-iso-test-", dir=os.environ.get("TMPDIR")))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def mkdir(self, rel):
        p = self.tmp / rel
        p.mkdir(parents=True, exist_ok=True)
        return p


@unittest.skipUnless(GCC and GCOV and HAS_PYTEST, "needs gcc-11, gcov-11 and pytest + xdist in sys.executable")
class RealRuns(Base):
    def setUp(self):
        super().setUp()
        self.build = self.mkdir("build")
        (self.build / "prog.c").write_text(PROG)
        subprocess.run([GCC, "-O0", "--coverage", "-c", "prog.c", "-o", "prog.o"], cwd=self.build, check=True)
        subprocess.run([GCC, "--coverage", "-o", "prog", "prog.o"], cwd=self.build, check=True)
        self.repo = self.mkdir("repo")
        t = self.mkdir("repo/agent_tests")
        (t / "test_a_limit.py").write_text(LIMITED)
        (t / "test_b_stderr.py").write_text(STDERR)
        self.c_cov = {"build_dir": self.build, "binary": self.build / "prog", "source": "prog.c", "omit": []}
        self.n = 0

    def run_suite(self, paths, isolate=True):
        """run_pytest as drop-fail and the measurement call it, serially, in this process's sandbox (no docker)."""
        self.n += 1
        out = self.mkdir(f"run{self.n}")
        env = {k: v for k, v in os.environ.items() if k not in envvars.WIRING and not k.startswith("GCOV_")}
        env.update(SWEFUZZ_IN_SANDBOX="1", SWEFUZZ_LANG="c", SWEFUZZ_PYTEST_WORKERS="1",
                   SWEFUZZ_GCOV=GCOV, TMPDIR=str(self.tmp))
        log = out / "stderr.log"                               # pytest's stdout goes there too: a real file
        with open(log, "w") as err, mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stderr(err), \
                contextlib.ExitStack() as stack:
            if not isolate:                                    # without F-24's isolation
                stack.enter_context(mock.patch.object(runner, "fsize_files", lambda *a: {}))
            collect = gcov.collect

            def snapshot(build, *a):                           # the counters collect reads (it clears them)
                self.gcda = (build / "prog.gcda").read_bytes()
                return collect(build, *a)
            stack.enter_context(mock.patch.object(gcov, "collect", snapshot))
            run = runner.run_pytest(self.repo, paths, Path(sys.executable), out, source="prog.c",
                                         c_cov=self.c_cov, entry_log=True)
        return run, log.read_text(), out

    @staticmethod
    def arms(run):
        f = run.raw["prog.c"]
        return {tuple(a) for a in f["executed_branches"]}, set(f["executed_lines"])

    def test_without_isolation_the_shared_gcda_is_cut(self):
        run, err, _ = self.run_suite(["agent_tests"], isolate=False)
        failed = sorted(c["name"] for c in run.failed)
        self.assertEqual(failed, ["test_after_limit", "test_clean", "test_clean_short", "test_own_environment"], err)
        self.assertIn("Merge mismatch", err)

    def test_isolated_every_test_passes_and_the_cut_profile_is_refused(self):
        run, err, out = self.run_suite(["agent_tests"])
        self.assertEqual(run.failed, [], err)
        self.assertEqual((run.returncode, run.counts["tests"], run.counts["passed"]), (0, 5, 5))
        self.assertEqual(runner.run_problem(run, self.repo / "agent_tests",
                                                 ["test_a_limit.py", "test_b_stderr.py"]), "")
        iso = run.isolated
        self.assertEqual(list(iso["files"]), ["agent_tests/test_a_limit.py"])
        self.assertEqual(iso["files"]["agent_tests/test_a_limit.py"], ["test_a_limit.py:9: RLIMIT_FSIZE"])
        # three tests ran the program alone, each under its own prefix (the one given its own environment too)
        self.assertEqual((iso["profiles"], iso["merged_into"], iso["outside"]), (3, 1, 0))
        self.assertEqual([(r["test"], r["why"]) for r in iso["refused"]],
                         [("agent_tests/test_a_limit.py::test_limited", "cut at 64 bytes (inside a record)")])
        self.assertIn("gcda-iso: refused", err)
        self.assertNotIn("Merge mismatch", err)
        # the parts read as one run: every case, the count, every entry; the record beside them
        self.assertEqual(len(run.cases), 5)
        self.assertEqual(run.collected.get(), 5)
        self.assertEqual(len(runner._entry_lines(out)), 5)
        self.assertEqual(json.loads((out / "gcda-iso.json").read_text())["refused"], iso["refused"])
        self.assertEqual(list(self.build.glob("*.gcda")), [])   # collect cleared the build, as after any run

    def test_the_arms_are_the_union_of_each_file_alone(self):
        whole = self.run_suite(["agent_tests"])[0]
        a = self.run_suite(["agent_tests/test_a_limit.py"])[0]
        b = self.run_suite(["agent_tests/test_b_stderr.py"])[0]
        self.assertEqual(b.isolated, {})                       # no limit there: the run as before
        self.assertEqual([r.failed for r in (whole, a, b)], [[], [], []])
        (wb, wl), (ab, al), (bb, bl) = self.arms(whole), self.arms(a), self.arms(b)
        self.assertEqual((wb, wl), (ab | bb, al | bl))
        self.assertTrue(ab - bb)                                # f1's x > 3: only test_a_limit's runs take it


    def test_the_counters_are_the_sum_of_each_file_alone(self):
        got = []
        for paths in (["agent_tests"], ["agent_tests/test_a_limit.py"], ["agent_tests/test_b_stderr.py"]):
            self.assertEqual(self.run_suite(paths)[0].failed, [])
            got.append(gcda.read_gcda(self.gcda))
        (head, whole), (_, a), (_, b) = got
        self.assertEqual(gcda.gcda_problem(self.gcda, (self.build / "prog.gcno").read_bytes()[:12]), "")
        arcs = lambda recs: [v for t, v in recs if t == gcda.TAG_ARCS]  # noqa: E731
        self.assertEqual(arcs(whole), [list(map(sum, zip(x, y))) for x, y in zip(arcs(a), arcs(b))])
        self.assertEqual(whole[0], [gcda.TAG_SUMMARY, [4, whole[0][1][1]]])   # 2 + 2 runs: not the cut one

    def test_a_subset_of_files_and_nodeids(self):
        run, err, _ = self.run_suite(["agent_tests/test_b_stderr.py", "agent_tests/test_a_limit.py::test_after_limit",
                                      "agent_tests/test_a_limit.py::test_limited"])
        self.assertEqual((run.failed, run.counts["tests"]), ([], 4), err)
        self.assertEqual(len(run.isolated["refused"]), 1)


class Scan(Base):
    def test_hits(self):
        t = self.mkdir("r/s")
        (t / "test_plain.py").write_text("def test_x():\n    assert 1\n")
        (t / "test_own.py").write_text("import resource\n\nresource.setrlimit(resource.RLIMIT_FSIZE, (1, 1))\n")
        (t / "limits.py").write_text("import resource\n\ndef cap():\n    resource.setrlimit(1, (0, 0))\n")
        (t / "test_helper.py").write_text("from limits import cap\n")
        (t / "test_shell.py").write_text("CMD = 'ulimit -S -f 1; prog x'\n")
        (t / "test_prlimit.py").write_text("ARGV = ['prlimit', '--fsize=1', 'prog']\n")
        got = runner.fsize_files(self.tmp / "r", ["s"], t)
        self.assertEqual(got, {"s/test_own.py": ["test_own.py:3: RLIMIT_FSIZE"],
                               "s/test_helper.py": ["limits.py:4: setrlimit of resource 1 (RLIMIT_FSIZE)"],
                               "s/test_shell.py": ["test_shell.py:1: ulimit -f"],
                               "s/test_prlimit.py": ["test_prlimit.py:1: prlimit --fsize"]})
        # files, nodeids: only those of the run
        self.assertEqual(list(runner.fsize_files(self.tmp / "r", ["s/test_plain.py", "s/test_own.py::test_y"], t)),
                         ["s/test_own.py"])

    def test_a_conftest_counts_for_the_files_below_it(self):
        t = self.mkdir("r/s")
        self.mkdir("r/s/sub")
        (t / "test_top.py").write_text("def test_x():\n    pass\n")
        (t / "sub" / "conftest.py").write_text("import resource\nLIM = resource.RLIMIT_FSIZE\n")
        (t / "sub" / "test_low.py").write_text("def test_y():\n    pass\n")
        self.assertEqual(runner.fsize_files(self.tmp / "r", ["s"], t),
                         {"s/sub/test_low.py": ["sub/conftest.py:2: RLIMIT_FSIZE"]})

    def test_none(self):
        t = self.mkdir("r/s")
        (t / "test_plain.py").write_text("import resource\nresource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))\n")
        self.assertEqual(runner.fsize_files(self.tmp / "r", ["s"], t), {})


class WithoutTheLimit(Base):
    """A suite no file of which sets RLIMIT_FSIZE: one pytest run, the call and its environment unchanged by F-24."""

    def test_one_run_as_before(self):
        repo, build = self.mkdir("repo"), self.mkdir("build")
        (self.mkdir("repo/tests") / "test_x.py").write_text("def test_x():\n    pass\n")
        c_cov = {"build_dir": build, "binary": build / "prog", "source": "src", "omit": []}
        calls, seen = [], []
        with mock.patch.dict(os.environ, {"PATH": os.environ.get("PATH", "")}, clear=True), \
                mock.patch.object(gcov, "reset", lambda *a: seen.append("reset") or 0), \
                mock.patch.object(gcov, "collect", lambda *a: seen.append("collect")), \
                mock.patch.object(runner, "_xdist_version", lambda p: None), \
                mock.patch.object(containers, "test_cpus", lambda: 1), \
                mock.patch.object(containers, "run_tests", lambda cmd, **k: calls.append((cmd, k)) or seen.append("run")
                                  or mock.Mock(returncode=0)), \
                contextlib.redirect_stderr(io.StringIO()):
            run = runner.run_pytest(repo, ["tests"], Path(sys.executable), self.mkdir("t"), source="src",
                                         c_cov=c_cov)
        self.assertEqual(seen, ["reset", "run", "collect"])
        (cmd, kw), = calls
        self.assertEqual(sorted(kw), ["build_dir", "cpus", "cwd", "env", "repo", "rw_dirs", "stdout", "tests_dir"])
        self.assertNotIn("SWEFUZZ_GCOV_TREE", kw["env"])
        self.assertEqual(cmd[3:5], ["tests", f"--junitxml={self.tmp / 't' / 'junit.xml'}"])
        self.assertEqual(run.isolated, {})

    def test_a_container_without_gcda_tree_runs_them_with_the_others(self):
        """A session container that cannot import swefuzz.coverage.gcda: one run with the others, and a warning."""
        repo, build = self.mkdir("repo"), self.mkdir("build")
        (self.mkdir("repo/tests") / "test_x.py").write_text("import resource\nL = resource.RLIMIT_FSIZE\n")
        c_cov = {"build_dir": build, "binary": build / "prog", "source": "src", "omit": []}
        calls = []
        with mock.patch.dict(os.environ, {"PATH": os.environ.get("PATH", "")}, clear=True), \
                mock.patch.object(runner, "gcda", None), \
                mock.patch.object(gcov, "reset", lambda *a: 0), \
                mock.patch.object(gcov, "collect", lambda *a: None), \
                mock.patch.object(runner, "_xdist_version", lambda p: None), \
                mock.patch.object(containers, "test_cpus", lambda: 1), \
                mock.patch.object(containers, "run_tests", lambda cmd, **k: calls.append(k) or mock.Mock(returncode=0)), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            runner.run_pytest(repo, ["tests"], Path(sys.executable), self.mkdir("t"), source="src", c_cov=c_cov)
        self.assertEqual(len(calls), 1)
        self.assertNotIn("build_ro", calls[0])
        self.assertIn("no swefuzz.coverage.gcda", err.getvalue())


class LockSpan(Base):
    """F-24 (the port onto F-08's gcov.measure_lock): an isolating run holds the build's lock once, from the
    reset through the shared run, each file run alone and the merge to the one collect. A second measurement of the
    same build (another process) started during an isolated file's run waits until that collect has ended."""

    def test_a_second_measurement_waits_for_the_collect(self):
        repo, build = self.mkdir("repo"), self.mkdir("build")
        t = self.mkdir("repo/tests")
        (t / "test_a_limit.py").write_text("import resource\nL = resource.RLIMIT_FSIZE\n")
        (t / "test_b.py").write_text("def test_b():\n    pass\n")
        c_cov = {"build_dir": build, "binary": build / "prog", "source": "src", "omit": []}
        key, got, err = os.path.realpath(build), self.tmp / "got", self.tmp / "second.err"
        events, second = [], []

        def held():                                    # this process's hold: taken once (no nesting), the file locked
            with open(build / gcov.LOCK_NAME) as fh:
                try:
                    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    return "free"
                except BlockingIOError:
                    return gcov._held.get(key)

        def run_tests(cmd, **k):
            events.append(("run", "tree" if "SWEFUZZ_GCOV_TREE" in k["env"] else "shared", held(),
                           k["env"].get(gcov.HELD_ENV)))
            if "SWEFUZZ_GCOV_TREE" in k["env"] and not second:   # another measurement of the build starts now
                env = {x: v for x, v in os.environ.items() if x != gcov.HELD_ENV}
                second.append(subprocess.Popen(
                    [sys.executable, "-c", "import sys, time; from swefuzz.coverage import gcov\n"
                     "with gcov.measure_lock(sys.argv[2]):\n    open(sys.argv[3], 'w').write(repr(time.time()))",
                     str(ROOT / "harness"), str(build), str(got)], env=env, stderr=open(err, "w")))
                for _ in range(300):                   # until it is waiting for the lock
                    if "waiting for another measurement" in err.read_text():
                        break
                    time.sleep(0.05)
            d = k["rw_dirs"][0]
            (d / "junit.xml").write_text('<testsuites><testsuite tests="1" failures="0" errors="0" skipped="0">'
                                         '<testcase classname="t" name="x" file="t.py"/></testsuite></testsuites>')
            (d / "collected").write_text("1\n")
            return mock.Mock(returncode=0)

        def merge(*a):
            events.append(("merge", held(), got.exists()))
            return {"profiles": 0, "refused": [], "merged_into": 0, "outside": 0}

        def collect(*a):
            events.append(("collect", held(), got.exists()))
            time.sleep(0.5)                            # a waiter that got the lock before the collect ended would show
            events.append(("collected", time.time()))

        with mock.patch.dict(os.environ, {"PATH": os.environ.get("PATH", "")}, clear=True), \
                mock.patch.object(gcov, "reset", lambda *a: events.append(("reset", held())) or 0), \
                mock.patch.object(gcov, "collect", collect), \
                mock.patch.object(gcda, "merge_into", merge), \
                mock.patch.object(runner, "_xdist_version", lambda p: None), \
                mock.patch.object(containers, "test_cpus", lambda: 1), \
                mock.patch.object(containers, "run_tests", run_tests), \
                contextlib.redirect_stderr(io.StringIO()):
            run = runner.run_pytest(repo, ["tests"], Path(sys.executable), self.mkdir("t"), source="src",
                                         c_cov=c_cov)
            self.assertNotIn(key, gcov._held)    # this process released its hold at the end (the waiter
            self.assertIsNone(os.environ.get(gcov.HELD_ENV))   # may take the file lock at once)
        self.assertTrue(second, events)
        self.addCleanup(second[0].kill)
        self.assertEqual(second[0].wait(timeout=60), 0)
        self.assertEqual(held(), "free")               # nobody holds the build once the waiter is done
        self.assertIn("waiting for another measurement", err.read_text())
        self.assertEqual([e[:3] for e in events[:-1]],
                         [("reset", 1), ("run", "shared", 1), ("run", "tree", 1), ("merge", 1, False),
                          ("collect", 1, False)])
        self.assertEqual({e[3] for e in events if e[0] == "run"}, {key})   # a tool inside the run does not wait
        self.assertGreaterEqual(float(got.read_text()), events[-1][1])      # the second got it after the collect
        self.assertEqual(list(run.isolated["files"]), ["tests/test_a_limit.py"])


# (class Container: the tests container's mounts, swefuzz.sandbox.Sandbox and its tests)

def gcda_bytes(counters=(5, 0), stamp=b"STMP", fn=(1, 2, 3)) -> bytes:
    return gcda.write_gcda(b"adcg*41B" + stamp, [[gcda.TAG_SUMMARY, [1, max(counters)]],
                                                      [gcda.TAG_FUNCTION, list(fn)],
                                                      [gcda.TAG_ARCS, list(counters)]])


class Merge(Base):
    def setUp(self):
        super().setUp()
        self.build = self.mkdir("build")
        (self.build / "x.gcno").write_bytes(b"oncg*41BSTMP" + b"\0" * 8)
        self.tree = self.mkdir("tree")

    def profile(self, key, data, nodeid=None, name="x.gcda"):
        d = self.tree / key / Path(os.path.realpath(self.build)).relative_to("/")
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_bytes(data)
        if nodeid:
            (self.tree / f"{key}.nodeid").write_text(nodeid + "\n")

    def merge(self):
        return gcda.merge_into(self.build, [self.tree], ["x.c"])

    def test_whole(self):
        head = b"oncg*41BSTMP"
        self.assertEqual(gcda.gcda_problem(gcda_bytes(), head), "")
        self.assertEqual(gcda.gcda_problem(gcda_bytes()[:30], head), "cut at 30 bytes (inside a record)")
        whole = gcda_bytes()
        self.assertEqual(gcda.gcda_problem(whole[:-4], head),          # cut at a record's end
                         f"cut at {len(whole) - 4} bytes (no end marker after its last whole record)")
        self.assertIn("another build's", gcda.gcda_problem(gcda_bytes(stamp=b"OTHR"), head))
        self.assertIn("not a .gcda", gcda.gcda_problem(b"", head))

    def test_sums_into_the_build_and_refuses_the_cut(self):
        (self.build / "x.gcda").write_bytes(gcda_bytes((5, 0)))              # the shared run's
        self.profile("k1", gcda_bytes((2, 1)), "t.py::test_a")
        self.profile("k2", gcda_bytes((2, 1))[:40], "t.py::test_limited")
        self.profile("k3", gcda_bytes((1, 0), fn=(9, 9, 9)), "t.py::test_other")
        self.profile("shared", gcda_bytes((1, 1)))
        self.profile("k4", gcda_bytes((1, 1)), "t.py::test_y", name="gone.gcda")   # no gone.gcno in the build
        rec = self.merge()
        self.assertEqual(gcda.read_gcda((self.build / "x.gcda").read_bytes())[1][2], [gcda.TAG_ARCS, [8, 2]])
        self.assertEqual((rec["profiles"], rec["objects"], rec["merged_into"], rec["outside"]), (5, 2, 1, 0))
        self.assertEqual([(r["test"], r["why"].split(" (")[0]) for r in rec["refused"]],
                         [("t.py::test_y", "no gone.gcno in the build"), ("t.py::test_limited", "cut at 40 bytes"),
                          ("t.py::test_other", "does not merge with the object's other profiles")])
        self.assertEqual(sorted(p.name for p in self.build.iterdir()), ["x.gcda", "x.gcno"])

    def test_a_new_gcda_and_one_outside(self):
        self.profile("k1", gcda_bytes((3, 0)), "t.py::test_a")
        d = self.tree / "k1" / "elsewhere"
        d.mkdir(parents=True)
        (d / "y.gcda").write_bytes(gcda_bytes())
        rec = self.merge()
        self.assertEqual((self.build / "x.gcda").read_bytes(), gcda_bytes((3, 0)))
        self.assertEqual((rec["merged_into"], rec["outside"], rec["refused"]), (1, 1, []))

    def test_the_build_s_own_cut_gcda_stops_the_run(self):
        (self.build / "x.gcda").write_bytes(gcda_bytes()[:40])
        self.profile("k1", gcda_bytes(), "t.py::test_a")
        with self.assertRaisesRegex(gcda.TreeProblem, "the shared run's: cut at 40 bytes"):
            self.merge()


class Join(Base):
    def part(self, d, cases, collected=True):
        d.mkdir(parents=True, exist_ok=True)
        body = "".join(f'<testcase classname="t" name="{c}" file="t.py"/>' for c in cases)
        (d / "junit.xml").write_text(f'<testsuites><testsuite tests="{len(cases)}" failures="0" errors="0" '
                                     f'skipped="0">{body}</testsuite></testsuites>')
        if collected:
            (d / "collected").write_text(f"{len(cases)}\n")
        (d / "entry.log").write_text("".join(f"t.py::{c}\n" for c in cases))

    def test_joined(self):
        self.part(self.tmp, ["a", "b"])
        self.part(self.tmp / "gcda-iso" / "0", ["c"])
        runner._join_parts(self.tmp, [self.tmp, self.tmp / "gcda-iso" / "0"], True)
        cases, counts = runner._read_junit(self.tmp / "junit.xml")
        self.assertEqual((len(cases), counts["tests"], counts["passed"]), (3, 3, 3))
        self.assertEqual((self.tmp / "collected").read_text(), "3\n")
        self.assertEqual(runner._entry_lines(self.tmp), ["t.py::a", "t.py::b", "t.py::c"])

    def test_a_part_without_its_count_leaves_none(self):
        self.part(self.tmp, ["a"])
        self.part(self.tmp / "gcda-iso" / "0", ["c"], collected=False)
        with contextlib.redirect_stderr(io.StringIO()) as err:
            runner._join_parts(self.tmp, [self.tmp, self.tmp / "gcda-iso" / "0"], False)
        self.assertFalse((self.tmp / "junit.xml").exists() or (self.tmp / "collected").exists())
        self.assertIn("left no result", err.getvalue())


if __name__ == "__main__":
    unittest.main()
