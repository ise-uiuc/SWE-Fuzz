"""BugFinder end to end on fixtures: a recorded corpus replayed on a fake checking build and release, pretriage, a
mining job and a triage job played by FakeSandbox's agent, then bugs.csv. Also the in-suite path (F-71)."""
import csv
import json
import os
import shutil
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from tests.unit.bugs import agent, fakes
from tests.unit.bugs.test_mining import SESSION
from tests.unit.bugs.test_replay import script
from swefuzz.bugs import jobs
from swefuzz.bugs.finder import BugFinder, write_csv
from swefuzz.bugs.oracle import GivenChecking, oracle_run

CHECKING = f"""#!{sys.executable}
import os, sys
a = sys.argv[1:]
if "bad" in a:
    print("tool: src/parse.c:42: int parse(int): Assertion `n > 0' failed.", file=sys.stderr); sys.stderr.flush(); os.abort()
if "diag" in a:
    print("tool: unknown option --diag", file=sys.stderr); sys.exit(2)
"""


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp(dir=os.environ.get("TMPDIR")))
        self.addCleanup(shutil.rmtree, self.t, True)
        for p in (mock.patch.object(jobs, "RESUME_WAIT", 0),
                  mock.patch("swefuzz.env.require_python", return_value=Path(sys.executable))):   # the pinned CPython
            p.start()
            self.addCleanup(p.stop)
        self.chk = script(self.t / "chk" / "tool", CHECKING)
        self.rel = script(self.t / "repo" / "tool", "#!/bin/sh\nexit 0\n")
        self.out = self.t / "results" / "m" / "run1" / "bugs"
        self.corpus = self.out / "capture" / "corpus"
        for d, args in (("suite__gcov", ["ok"]), ("suite__gcov", ["bad", "x"]), ("suite__gcov", ["diag"]),
                        ("suite__gcov__system", ["bad", "y"])):
            rec = self.corpus / d / uuid.uuid4().hex
            rec.mkdir(parents=True)
            (rec / "argv.json").write_text(json.dumps({"argv": args, "inputs": [], "cwd": "/",
                                                       "test": f"suite/{d}/test_a.py::test_{args[0]}"}))
        (self.corpus / "capture.status").write_text("DONE v2 00:00:00\n")
        self.session = self.t / "results" / "m" / "run1" / "rounds" / "r01" / "traj.jsonl"
        self.session.parent.mkdir(parents=True)
        self.session.write_text(SESSION)

    def agent(self, call):
        jd, out = agent.job_dir(call), call["suite"]
        if jd.parent.name == "traj":
            d = out / "01-hang"
            d.mkdir()
            (d / "cmd.txt").write_text("tool --loop INPUT\n")
            (d / "repro_oracle.txt").write_text("timeout after 60 s\n")
            (out / "findings.json").write_text(json.dumps([{"id": "01", "signature": "hang in the loop parser",
                                                            "kind": "hang", "valid": True, "oracle": "hangs: timed out",
                                                            "release": "hangs", "sessions": ["r01"]}]))
        else:
            ids = agent.batch_rows(agent.prompt_of(call))
            for i in ids:
                (out / i).mkdir()
                (out / i / "cmd.txt").write_text(f"# reduced\n/chk/tool {i}\n")
            (out / "verdicts.json").write_text(json.dumps([{"id": i, "verdict": "REAL BUG" if "assert" in i or "traj" in i
                                                            else "NOT A BUG", "cause": f"{i}.c:f - x"} for i in ids]))
        call["out"].write_text(agent.trajectory())
        return 0

    def finder(self, target=None, **kw):
        self.sb = fakes.FakeSandbox(self.agent)
        return BugFinder(target or fakes.FakeTarget(), fakes.FakeBuild(repo=self.t / "repo", plain_binary=self.rel),
                         GivenChecking(self.chk, env="ASAN_OPTIONS=detect_leaks=0", tree=self.t / "chk"), self.sb,
                         self.out, jobs=2, parallel=2, creds=fakes.creds(), **kw)

    def test_replay_to_bugs_csv(self):
        f = self.finder()
        path = f.run(("replay", "pretriage", "mine", "triage"), transcripts=[self.session])
        report = (self.out / "replay" / "report.txt").read_text().splitlines()
        self.assertEqual(report[0], "4 runs, 3 failures, 2 signatures")
        clusters = [json.loads(x) for x in (self.out / "pretriage" / "queue" / "clusters.jsonl").read_text().splitlines()]
        self.assertEqual(sorted((c["sig"], c["n"], c["class"]) for c in clusters),
                         [("ASSERT: n > N @ parse.c", 2, "valid"),
                          ("DIAG(rc=N): tool: unknown option --diag", 1, "unsure")])
        self.assertTrue(all("origins" in c for c in clusters))              # --origins, every family queued
        self.assertEqual([c["n"] for c in clusters if c["class"] == "valid"][0], 2)
        with open(path) as fh:
            rows = list(csv.DictReader(fh))
        got = sorted((r["cluster"], r["verdict"], r["class"], r["signature"]) for r in rows)
        self.assertEqual(got, [("001-assert-n-n-parse-c", "REAL BUG", "valid", "ASSERT: n > N @ parse.c"),
                               ("002-diag-tool-unknown-option-diag", "NOT A BUG", "unsure",
                                "DIAG(rc=N): tool: unknown option --diag"),
                               ("traj-s-run1-r01-01-hang", "REAL BUG", "traj", "hang in the loop parser")])
        self.assertEqual(rows[0]["verdict"], "REAL BUG")                     # REAL BUG first
        repro = {r["cluster"]: r["reproducer"] for r in rows}
        self.assertEqual(repro["001-assert-n-n-parse-c"], "/chk/tool 001-assert-n-n-parse-c")
        # the batch the triage job read: placeholders filled, the checking build as replayed
        batch = (self.out / "pretriage" / "queue" / "batch-01.md").read_text()
        self.assertIn(f"Checking build, as replayed: {oracle_run(f.spec())}", batch)
        self.assertIn("for acme/tool were recorded", batch)
        # the replay ran in target containers, the jobs in session containers
        self.assertEqual([c["kind"] for c in self.sb.calls][:2], ["target", "target"])
        self.assertEqual(sorted(agent.job_dir(c).parent.name for c in self.sb.calls if c["kind"] == "session"),
                         ["traj", "triage", "triage"])                        # the replay batch, the traj batch
        self.assertIn("triage: done, 3 items", (self.out / "bugs.log").read_text())

    def test_pretriage_again_moves_triage_aside(self):
        f = self.finder()
        f.run(("replay", "pretriage", "triage"))
        f.run(("pretriage",))
        self.assertEqual(len(list(self.out.glob("triage.old-*"))), 1)
        self.assertFalse((self.out / "pretriage" / "batches.done").exists())

    def test_unknown_step_and_missing_inputs(self):
        f = self.finder()
        with self.assertRaises(ValueError):
            f.run(("replay", "dupcheck"))
        with self.assertRaises(ValueError):
            f.run(("capture",))                                          # no suite
        with self.assertRaises(RuntimeError):
            f.run(("triage",))                                           # no pretriage yet

    def test_in_suite_records_on_the_build_they_were_made_on(self):
        target = fakes.FakeTarget(bugs_in_suite=True)
        shutil.rmtree(self.corpus)
        for corpus, real in ((self.corpus, self.chk), (self.corpus.with_name("corpus-release"), self.rel)):
            w = __import__("swefuzz.bugs.capture", fromlist=["make_wrapper"]).make_wrapper(
                "tool", real, self.t / f"w-{corpus.name}", in_suite=True)
            for k, arg in enumerate(("ok", "bad")):
                d = corpus / "suite__gcov"
                d.mkdir(parents=True, exist_ok=True)
                __import__("subprocess").run([str(w), arg], capture_output=True, env=fakes.child_env(
                    {"SWEFUZZ_CORPUS": str(d), "PYTEST_CURRENT_TEST": f"t.py::test_{k} (call)"}))
        (self.corpus / "oracle.build").write_text("another build\n")
        f = self.finder(target)
        with self.assertRaisesRegex(RuntimeError, "capture again"):
            f.run(("replay",))
        (self.corpus / "oracle.build").write_text(f.spec()["build"] + "\n")
        f.run(("replay",))
        rows = [json.loads(x) for x in (self.out / "replay" / "results.jsonl").read_text().splitlines()]
        bad = [r for r in rows if r["rc"]]
        self.assertEqual([(r["sig"], r["rc_rel"]) for r in bad], [("ASSERT: n > N @ parse.c", 0)])
        self.assertEqual([c["kind"] for c in self.sb.calls], [])            # records and pair run nothing

    def test_write_csv_of_a_persons_verdicts(self):
        Q = self.out / "pretriage" / "queue"
        (Q / "001-x").mkdir(parents=True)
        (Q / "clusters.jsonl").write_text(json.dumps({"dir": "001-x", "sig": "ASAN x: f @ a.c", "class": "valid",
                                                      "n": 2, "fam_n": 3}) + "\n")
        (Q / "001-x" / "cmd.txt").write_text("# oracle\n/o/tool -x repro.in\n")
        (self.out / "triage").mkdir(parents=True)
        (self.out / "triage" / "verdicts.json").write_text(json.dumps([{"id": "001-x", "verdict": "REAL BUG",
                                                                        "model": "person", "impact": "real"}]))
        with open(write_csv(self.out)) as fh:
            [row] = list(csv.DictReader(fh))
        self.assertEqual((row["failures"], row["reproducer"], row["model"], row["impact"]),
                         ("3", "/o/tool -x repro.in", "person", "real"))


if __name__ == "__main__":
    unittest.main()
