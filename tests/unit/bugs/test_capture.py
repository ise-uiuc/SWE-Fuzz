"""swefuzz.bugs.capture: the recording wrapper (make_wrapper.py's templates) and Capture (capture.sh). Ports of
test_capturewrap.py (F-67), the wrapper and call-index parts of test_suiteoracle.py (F-71) and the capture part of
test_hostiso.py (F-65), on a fake Sandbox that records the container's mounts and runs the command here."""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tests.unit.bugs import fakes
from tests.unit.bugs.test_replay import REPORT, InSuite, script
from swefuzz.bugs import replay as rg
from swefuzz.bugs.capture import DONE, Capture, captured, make_wrapper
from swefuzz.bugs.oracle import GivenChecking


class CaptureCopy(unittest.TestCase):
    """F-67: the recording wrapper keeps holes and caps what it copies (sparse 10 GB disk images were copied
    densely, and a suite of many 1-2 MB inputs filled the work disk)."""

    def wrap(self, d: Path, *files: Path, max_mb: int = 1024, min_free_gb: int = 0) -> list[Path]:
        make_wrapper("tool", "/bin/true", d / "w")
        corpus = d / "corpus"
        corpus.mkdir()
        subprocess.run([str(d / "w" / "tool"), *map(str, files)], check=True, stdin=subprocess.DEVNULL,
                       env=fakes.child_env({"SWEFUZZ_CORPUS": str(corpus), "SWEFUZZ_CAPTURE_MAX_MB": str(max_mb),
                                            "SWEFUZZ_CAPTURE_MIN_FREE_GB": str(min_free_gb)}))
        return list(corpus.iterdir())

    def test_holes_and_zero_blocks_stay_holes(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            sparse, zeros = d / "disk.raw", d / "zeros.img"
            with open(sparse, "wb") as f:
                f.seek(512 << 20)
                f.write(b"header")
                f.truncate(1 << 30)
            zeros.write_bytes(bytes(8 << 20))                       # dense zeros: kept as a hole too
            [rec] = self.wrap(d, sparse, zeros)
            a = json.loads((rec / "argv.json").read_text())
            self.assertEqual(len(a["inputs"]), 2)
            for src, (_, name) in zip((sparse, zeros), a["inputs"]):
                got = rec / name
                self.assertEqual(got.stat().st_size, src.stat().st_size)
                self.assertLess(got.stat().st_blocks * 512, 1 << 20, name)          # not the 1 GB or 8 MB of zeros
            with open(rec / a["inputs"][0][1], "rb") as f:
                f.seek(512 << 20)
                self.assertEqual(f.read(6), b"header")

    def test_an_input_over_the_cap_is_not_recorded(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            big = d / "big.bin"
            big.write_bytes(os.urandom(3 << 20))
            [rec] = self.wrap(d, big, max_mb=1)
            self.assertIn("not recorded", (rec / "ERR").read_text())                # replay skips an ERR record
            self.assertEqual([p.name for p in rec.iterdir() if p.name.startswith("in")], [])
            self.assertIsNone(rg.load_ex(str(rec))[0])

    def test_a_disk_under_the_floor_records_no_inputs(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            f = d / "small.img"
            f.write_bytes(os.urandom(4096))
            [rec] = self.wrap(d, f, min_free_gb=1 << 30)                  # more free space than any disk has
            self.assertIn("GB free on the corpus disk: not recorded", (rec / "ERR").read_text())
            self.assertEqual([p.name for p in rec.iterdir() if p.name.startswith("in")], [])

    def test_the_wrapper_bytes_are_make_wrappers(self):
        """The plain template, rendered: what the paper's captures ran (the record keys depend on it)."""
        with tempfile.TemporaryDirectory() as t:
            w = make_wrapper("tool", "/bin/true", Path(t) / "w")
            text = w.read_text()
            self.assertTrue(text.startswith("#!/usr/bin/python3\nimport os, sys, json, shutil, signal, subprocess, uuid\n"
                                            "REAL = os.environ.get(\"SWEFUZZ_REAL\", '/bin/true')\n"), text[:200])
            self.assertIn("os.execv(REAL, [REAL] + args)", text)
            self.assertTrue(os.access(w, os.X_OK))
            self.assertTrue((Path(t) / "w" / "false").is_symlink())      # a sibling of the real binary, by name


class Wrapper(InSuite):
    """F-71: the in-suite wrapper runs the real binary in the suite and keeps rc, err, the sanitizer logs and the
    call's index among its test's calls."""

    def test_rc_err_and_sanitizer_logs_kept(self):
        w = self.wrapper(self.fake, self.t / "w", env=["ASAN_OPTIONS=detect_leaks=0:log_path=/nowhere/asan"])
        p = self.call(w, "asan")
        self.assertEqual(p.returncode, 1)
        self.assertEqual(p.stderr.decode(), "before the report\n")         # stderr passed through
        [rec] = self.recs()
        self.assertEqual((rec / "rc").read_text(), "1")
        self.assertEqual((rec / "err").read_text(), "before the report\n")
        [log] = (rec / "san").iterdir()                                   # log_path moved into the record
        self.assertTrue(log.name.startswith("asan."), log)
        self.assertEqual(log.read_text(), REPORT)
        self.assertEqual(json.loads((rec / "call.json").read_text()),
                         {"test": "t.py::test_a (call)", "node": "t.py::test_a", "call": 0})

    def test_stdin_streamed_and_status_passed_through(self):
        w = self.wrapper(self.fake, self.t / "w")
        p = self.call(w, "cat", stdin=b"abc\n" * 1000)
        self.assertEqual((p.returncode, p.stdout), (0, b"abc\n" * 1000))
        self.assertEqual(self.call(w, "7").returncode, 7)
        self.assertEqual(sorted((r / "rc").read_text() for r in self.recs()), ["0", "7"])

    def test_signal_passed_through(self):
        w = self.wrapper(self.fake, self.t / "w")
        p = self.call(w, "segv")
        self.assertEqual(p.returncode, -signal.SIGSEGV)                   # the wrapper dies of it too
        self.assertIn(b"about to crash", p.stderr)
        [rec] = self.recs()
        self.assertEqual((rec / "rc").read_text(), str(-signal.SIGSEGV))
        self.assertIn("about to crash", (rec / "err").read_text())

    def test_extra_args_where_the_replay_puts_them(self):
        echo = script(self.t / "echo" / "tool", f"#!{sys.executable}\nimport sys\nprint(' '.join(sys.argv[1:]), "
                                                "file=sys.stderr)\n")
        for at, args, want in (("end", ["args", "a"], "args a X"), ("front", ["args", "a"], "X args a"),
                               ("end", ["args", "--", "f"], "args X -- f")):
            w = self.wrapper(echo, self.t / f"w-{at}-{len(args)}", extra=["X"], extra_at=at)
            p = self.call(w, *args)
            self.assertEqual(p.stderr.decode().strip(), want, (at, args))
            self.assertEqual(rg.with_extra(args, ["X"], at), want.split())

    def test_err_keeps_the_last_mib(self):
        w = self.wrapper(self.fake, self.t / "w")
        p = self.call(w, "big")
        self.assertEqual(len(p.stderr), (3 << 20) + len("THE END\n"))     # all of it passed through
        [rec] = self.recs()
        err = (rec / "err").read_bytes()
        self.assertEqual(len(err), 1 << 20)
        self.assertTrue(err.endswith(b"THE END\n"))

    def test_a_kill_leaves_no_rc_and_reads_as_timeout(self):
        w = self.wrapper(self.fake, self.t / "w")
        p = subprocess.Popen([str(w), "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, env=fakes.child_env({"SWEFUZZ_CORPUS": str(self.corpus)}))
        p.stdout.readline()
        p.kill()                                                         # run_cli's timeout
        p.wait(timeout=30)
        p.stdout.close()
        [rec] = [x for x in self.corpus.iterdir() if x.is_dir()]
        self.assertFalse((rec / "rc").exists())
        row, _ = rg.record_row(str(rec))
        self.assertEqual((row["rc"], row["sig"]), ("timeout", "TIMEOUT"))


class CallIndex(InSuite):
    def test_indexes_per_test_under_two_workers(self):
        """-n 2: two workers share the corpus dir; each test's calls get 0, 1, 2, ... (the lock keeps them apart)."""
        w = self.wrapper(self.fake, self.t / "w")

        def worker(tests):
            for t in tests:
                self.call(w, "0", test=t)
        a, b = "t.py::test_a (call)", "t.py::test_b (call)"
        with ThreadPoolExecutor(2) as ex:
            list(ex.map(worker, [[a, b] * 12, [a, b] * 12]))
        got = {}
        for r in self.recs():
            c = json.loads((r / "call.json").read_text())
            got.setdefault(c["test"], []).append(c["call"])
        self.assertEqual(got, {a: list(range(24)), b: list(range(24))})
        self.assertEqual(len(rg.record_entries(str(self.corpus))), 48)   # the counter files are no records

    def test_setup_and_call_counted_apart(self):
        w = self.wrapper(self.fake, self.t / "w")
        for t in ("t.py::test_a (setup)", "t.py::test_a (call)", "t.py::test_a (call)"):
            self.call(w, "0", test=t)
        got = sorted((c["test"], c["node"], c["call"]) for c in
                     (json.loads((r / "call.json").read_text()) for r in self.recs()))
        self.assertEqual(got, [("t.py::test_a (call)", "t.py::test_a", 0), ("t.py::test_a (call)", "t.py::test_a", 1),
                               ("t.py::test_a (setup)", "t.py::test_a", 0)])


class CapturePass(unittest.TestCase):
    """F-65: Capture runs each suite dir's pytest in a target container: writable only the corpus dir and the suite
    dir; the wrapper's dir, the binary's, the clone and the package read-only; the target's venv; the harness plugin
    and the wrapper as the binary. The fake venv python stands in for pytest."""

    def setUp(self):
        self.t = Path(tempfile.mkdtemp(dir=os.environ.get("TMPDIR")))
        self.addCleanup(shutil.rmtree, self.t, True)
        self.suite = self.t / "run1" / "suite"
        for d in ("gcov", "gcov/system"):
            (self.suite / d).mkdir(parents=True, exist_ok=True)
            (self.suite / d / "test_a.py").write_text("")
        self.release = script(self.t / "repo" / "build" / "tool", "#!/bin/sh\nexit 0\n")

    def venv(self, body: str) -> Path:
        return script(self.t / "repo" / ".venv" / "bin" / "python", f"#!/bin/bash\n{body}\n")

    def finder(self, bugs_in_suite=False, rc_body='mkdir "$SWEFUZZ_CORPUS/rec1"; echo "3 passed in 0.1s"'):
        target = fakes.FakeTarget(cli="tool", cli_env="TOOLDIR={bindir}", bugs_in_suite=bugs_in_suite)
        build = fakes.FakeBuild(repo=self.t / "repo", plain_binary=self.release, venv_python=self.venv(rc_body))
        self.sb = fakes.FakeSandbox()
        return Capture(target, build, self.sb, self.t / "capture", jobs=5)

    def test_pytest_runs_in_a_target_container(self):
        corpus = self.finder().run([self.suite])
        st = (corpus / "capture.status").read_text()
        self.assertRegex(st, r"\[1/2\] \S+/suite/gcov  \d+s  recs=1  \| 3 passed in 0.1s\n"
                             r"[\d:]+ \[2/2\] \S+/suite/gcov/system  \d+s  recs=1  \| 3 passed in 0.1s\nDONE v2 ")
        self.assertTrue(captured(corpus))
        self.assertEqual(sorted(p.name for p in corpus.iterdir() if p.is_dir()), ["suite__gcov", "suite__gcov__system"])
        call = self.sb.calls[0]
        cmd = call["cmd"]
        self.assertEqual(cmd[4:], [str(self.t / "repo/.venv/bin/python"), "-m", "pytest", "-q", "-n", "5", "--dist",
                                   "worksteal", "-p", "no:cacheprovider", "suite/gcov"])
        self.assertEqual((call["cwd"], call["cpus"], call["venv"]), (str(self.t / "run1"), 5, str(self.t / "repo/.venv")))
        self.assertEqual(call["rw"], [str(corpus / "suite__gcov"), str(self.suite / "gcov")])   # nothing else writable
        wrapper = self.t / "capture" / "wrapper"
        self.assertEqual(call["ro"][:3], [str(wrapper), str(self.release.parent), str(self.t / "repo")])
        self.assertIn(str(self.t / "run1"), call["ro"])                  # the cwd, so the node ids resolve
        v = call["vars"]
        self.assertEqual((v["SWEFUZZ_BINARY"], v["SWEFUZZ_CORPUS"], v["PYTEST_ADDOPTS"], v["SWEFUZZ_LANG"]),
                         (str(wrapper / "tool"), str(corpus / "suite__gcov"), "-p harness_entry", "c"))
        self.assertTrue(v["PYTHONPATH"].endswith("swefuzz/suite/plugin"))
        self.assertEqual(v["SWEFUZZ_CLI_ENV"], f"TOOLDIR={self.release.parent}")   # the real binary's dir

    def test_a_timeout_inside_still_fails_the_pass(self):
        with self.assertRaises(RuntimeError):
            self.finder(rc_body="exit 124").run([self.suite])
        st = (self.t / "capture" / "corpus" / "capture.status").read_text()
        self.assertIn(f"FAIL {self.suite / 'gcov'} rc=124", st)
        self.assertNotIn(DONE, st)

    def test_in_suite_two_passes_and_the_build_id(self):
        """F-71: the checking build runs in the suite (its tree read-only) into corpus/, the release into
        corpus-release/; corpus/oracle.build names the checking build the records were made on."""
        oracle = script(self.t / "chk" / "tool", "#!/bin/sh\nexit 0\n")
        cap = self.finder(bugs_in_suite=True)
        chk = GivenChecking(oracle, env="ASAN_OPTIONS=detect_leaks=0", args="-v", args_at="front", tree=self.t / "chk")
        corpus = cap.run([self.suite], chk)
        self.assertEqual((corpus / "oracle.build").read_text().strip(), chk.spec()["build"])
        self.assertTrue(captured(corpus) and captured(self.t / "capture" / "corpus-release"))
        first, _, rel, _ = self.sb.calls
        self.assertIn(str(self.t / "chk"), first["ro"])
        self.assertNotIn(str(self.t / "chk"), rel["ro"])
        w = (self.t / "capture" / "wrapper-oracle" / "tool").read_text()
        self.assertIn(f"REAL = os.environ.get(\"SWEFUZZ_REAL\", '{oracle}')", w)
        self.assertIn("ENV, EXTRA, AT, SAN = {'ASAN_OPTIONS': 'detect_leaks=0'}, ['-v'], 'front', '@SWEFUZZ_SAN@'", w)
        self.assertIn(f"'{self.release}'", (self.t / "capture" / "wrapper-release" / "tool").read_text())


if __name__ == "__main__":
    unittest.main()
