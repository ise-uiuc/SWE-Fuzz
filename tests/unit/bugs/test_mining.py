"""Miner: one mining job per session not yet mined, the sessions with no failure trace in at
most 20 tool results given none (F-70), FILTERED/REFUSED sessions given up, a SKIP keeps the others' findings, one
finding per signature and failure site. The jobs run in FakeSandbox; its agent writes findings."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.unit.bugs import agent, fakes
from swefuzz.bugs import jobs
from swefuzz.bugs.mining import Miner, one_per_signature, reproduced, unmatched

STEM = "trajtest-sol.p1a.gcov.sys.tests"


def session(*results: str, command: str = "tool in.x") -> str:
    """A stream-json transcript: one shell call per result, its output the result."""
    out = []
    for i, r in enumerate(results):
        out.append({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"t{i}", "name": "Bash",
                                                                  "input": {"command": command}}]}})
        out.append({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": f"t{i}",
                                                             "content": r}]}})
    return "".join(json.dumps(x) + "\n" for x in out)


SESSION = session("Segmentation fault (core dumped)")


class Mining(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(dir=os.environ.get("TMPDIR")))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        p = mock.patch.object(jobs, "RESUME_WAIT", 0)
        p.start()
        self.addCleanup(p.stop)
        self.runs = self.tmp / "runs"
        self.runs.mkdir()
        self.sessions = [self.write(ts, SESSION) for ts in ("20261008-0001", "20261008-0002")]
        self.findings, self.ends = {}, {}         # job dir name -> findings; -> how its session ends
        self.T = self.tmp / "bugs" / "traj"

    def write(self, ts, text):
        f = self.runs / f"{STEM}.{ts}.traj.jsonl"
        f.write_text(text)
        return f

    def agent(self, call):
        jd = agent.job_dir(call)
        end = self.ends.get(jd.name, "ok")
        if end == "ok":
            for f in self.findings.get(jd.name, []):
                d = call["suite"] / f"{f['id']}-x"
                d.mkdir(parents=True, exist_ok=True)
                (d / "repro_oracle.txt").write_text(f.get("_oracle_out", ""))
            (call["suite"] / "findings.json").write_text(json.dumps(
                [{k: v for k, v in f.items() if not k.startswith("_")} for f in self.findings.get(jd.name, [])]))
            call["out"].write_text(agent.trajectory())
        elif end == "fail":
            call["out"].write_text(agent.trajectory(subtype="error_during_execution", is_error=True, result="x"))
        elif end == "leak":
            (call["suite"] / "x.txt").write_text(fakes.creds().secrets[0])
            call["out"].write_text(agent.trajectory(subtype="success", is_error=True, result="content_filtered"))
        else:                                       # FILTERED or REFUSED
            call["out"].write_text(agent.trajectory(subtype="success", is_error=True, result={
                "FILTERED": "Claude Code can't respond to your last message",
                "REFUSED": "API Error: 400 Usage Policy"}[end]))
        return 0

    def miner(self):
        self.sb = fakes.FakeSandbox(self.agent)
        return Miner(self.T, cli="tool", url="https://example.org/acme/tool.git",
                     checking={"tree": str(self.tmp / "chk"), "bin": str(self.tmp / "chk" / "bin" / "tool"),
                               "env": "ASAN_OPTIONS=detect_leaks=0", "args": "", "args_at": "end"},
                     release=self.tmp / "repo" / "tool", release_tree=self.tmp / "repo", sandbox=self.sb,
                     parallel=2, creds=fakes.creds())

    def ran(self):
        return sorted(agent.job_dir(c).name for c in self.sb.calls)

    def finding(self, fid, sig, session):
        return {"id": fid, "signature": sig, "kind": "assert", "valid": True, "oracle": "Assertion failed",
                "sessions": [session]}

    def test_one_job_per_session_and_only_missing_ones(self):
        m = self.miner()
        self.ends["s-20261008-0002"] = "fail"
        st = m.run(self.sessions)
        self.assertEqual(self.ran(), ["s-20261008-0001", "s-20261008-0002"])
        self.assertEqual((st["jobs"], st["mined"], st["failed"]), (2, 1, [str(self.T / "s-20261008-0002")]))
        self.ends.clear()
        m = self.miner()
        st = m.run(self.sessions)
        self.assertEqual(self.ran(), ["s-20261008-0002"])                # the mined one is not run again
        self.assertEqual((st["mined"], st["failed"]), (2, []))
        self.assertEqual(len(list(self.T.glob("s-20261008-0002.failed-*"))), 1)    # the failed attempt moved aside
        m = self.miner()
        m.run(self.sessions + [self.write("20261008-0003", SESSION)])     # a later session: mined next
        self.assertEqual(self.ran(), ["s-20261008-0003"])

    def test_the_jobs_inputs(self):
        self.miner().run(self.sessions[:1])
        [call] = self.sb.calls
        copy = self.T / "in" / "s-20261008-0001.jsonl"
        self.assertEqual(copy.read_text(), SESSION)
        self.assertEqual(call["ro"], [str(copy), str(self.tmp / "chk"), str(self.tmp / "repo")])
        self.assertTrue(call["vars"]["PATH"].startswith(f"{self.tmp / 'chk' / 'bin'}:"))
        task = agent.prompt_of(call)
        self.assertIn(f"Session transcripts (Claude Code stream-json, one JSON event per line): {copy} (1 session)",
                      task)
        self.assertIn("Checking binary (assertions/verifiers/sanitizers on): env ASAN_OPTIONS=detect_leaks=0 "
                      f"{self.tmp / 'chk' / 'bin' / 'tool'} (`<args>`: the call's own arguments).", task)
        self.assertIn("unintended tool failure", task)
        self.assertIn("while testing\nacme/tool.", task)
        self.assertIn(f"write only under {self.T / 's-20261008-0001' / 'out'}.", task)
        meta = json.loads((self.T / "s-20261008-0001" / "meta.json").read_text())
        self.assertEqual((meta["kind"], meta["model"], meta["effort"], meta["no_filter_chain"]),
                         ("traj", "claude-sonnet-5-5", "high", True))

    def test_given_up_sessions_are_not_rerun_and_a_leak_is_held(self):
        self.ends.update({"s-20261008-0001": "FILTERED", "s-20261008-0002": "REFUSED"})
        st = self.miner().run(self.sessions)
        self.assertEqual(sorted(Path(x).name for x in st["given_up"]), ["s-20261008-0001", "s-20261008-0002"])
        self.assertEqual(st["failed"], [])
        st = self.miner().run(self.sessions)
        self.assertEqual((self.ran(), st["jobs"]), ([], 0))
        self.ends["s-20261008-0003"] = "leak"
        st = self.miner().run(self.sessions + [self.write("20261008-0003", SESSION)])
        self.assertEqual(st["held"], [str(self.T / "s-20261008-0003")])

    def test_one_skipped_session_keeps_the_others(self):
        self.findings["s-20261008-0001"] = [self.finding("01", "x != y in foo", "s1")]
        self.ends["s-20261008-0002"] = "fail"
        m = self.miner()
        m.run(self.sessions)
        (self.T / "s-20261008-0002" / "SKIP").write_text("wall clock\n")
        st = self.miner().run(self.sessions)
        self.assertEqual((self.ran(), st["failed"]), ([], []))
        self.assertEqual([f["id"] for f in m.findings()], ["01"])
        self.assertFalse(list(self.T.glob("s-20261008-0002.failed-*")))

    def test_findings_one_per_signature(self):
        self.findings["s-20261008-0001"] = [self.finding("01", "Assertion `x != 0x1f` failed in foo", "s1")]
        self.findings["s-20261008-0002"] = [self.finding("01", "assertion `x != 0x2a` failed in foo", "s2"),
                                            self.finding("02", "other check", "s2")]
        m = self.miner()
        m.run(self.sessions)
        found = m.findings()
        self.assertEqual(sorted(f["_qname"] for f in found),
                         ["traj-s-20261008-0001-01-x", "traj-s-20261008-0002-01-x", "traj-s-20261008-0002-02-x"])
        one = one_per_signature(found)
        self.assertEqual(len(one), 2)
        self.assertIn("traj-s-20261008-0002-01-x", one[0]["sessions"])

    def test_two_failure_sites_stay_two(self):
        a = self.finding("01", "runtime error: shift exponent 64", "s1")
        b = self.finding("01", "runtime error: shift exponent 64", "s2")
        a["_oracle_out"] = "/src/a.c:3:1: runtime error: shift exponent 64\n"
        b["_oracle_out"] = "/src/b.c:9:1: runtime error: shift exponent 64\n"
        self.findings.update({"s-20261008-0001": [a], "s-20261008-0002": [b]})
        m = self.miner()
        m.run(self.sessions)
        self.assertEqual(len(one_per_signature(m.findings())), 2)

    # F-70: a session with no failure trace in at most 20 tool results gets no job (trace_detect); the others are
    # mined, a tiny one with a trace and a trace-free one with 21 results alike
    def skipped(self):
        return [json.loads(x) for x in (self.T / "skipped.jsonl").read_text().splitlines()]

    def test_tiny_session_without_a_trace_gets_no_job(self):
        self.write("20261008-0001", session("ok", "3 passed in 0.1s", command="pytest -q"))
        st = self.miner().run(self.sessions)
        self.assertEqual(self.ran(), ["s-20261008-0002"])
        self.assertEqual(self.skipped(), [{"session": str(self.sessions[0]), "job_dir": "s-20261008-0001",
                                           "results": 2, "cues": []}])
        self.assertEqual(st["skipped"], 1)
        self.miner().run(self.sessions)
        self.assertEqual(self.ran(), [])                                     # never launched
        self.assertFalse((self.T / "s-20261008-0001").exists())
        self.assertEqual(len(self.skipped()), 1)                             # re-written each pass

    def test_tiny_session_with_a_trace_is_mined(self):
        # a source-file view saying "Segmentation fault" is no trace; a run's output with one is
        self.write("20261008-0001", session('if (sig) puts("Segmentation fault");', command="cat src/x.c"))
        self.write("20261008-0002", session("ok", "AddressSanitizer: heap-use-after-free on address 0x6020"))
        self.miner().run(self.sessions)
        self.assertEqual(self.ran(), ["s-20261008-0002"])
        self.assertEqual([x["job_dir"] for x in self.skipped()], ["s-20261008-0001"])

    def test_no_trace_session_over_20_results_is_mined(self):
        self.write("20261008-0001", session(*["ok"] * 20))
        self.write("20261008-0002", session(*["ok"] * 21))
        self.miner().run(self.sessions)
        self.assertEqual(self.ran(), ["s-20261008-0002"])
        self.assertEqual([(x["job_dir"], x["results"]) for x in self.skipped()], [("s-20261008-0001", 20)])

    def test_round_transcripts_of_the_artifacts_layout(self):
        r = self.tmp / "results" / "m" / "run1" / "rounds"
        fs = []
        for n in ("r01", "r02"):
            (r / n).mkdir(parents=True)
            (r / n / "traj.jsonl").write_text(SESSION)
            fs.append(r / n / "traj.jsonl")
        self.miner().run(fs)
        self.assertEqual(self.ran(), ["s-run1-r01", "s-run1-r02"])


class Unmatched(unittest.TestCase):
    """The findings that become a triage batch: reproduced on the checking build, matching no replay cluster."""

    def test_reproduced(self):
        for oracle, want in (("Assertion failed", True), ("does not reproduce", False), ("no failure, exit 0", False),
                             ("NOT TESTABLE under RLIMIT_AS", False),
                             ("reproduces with the shim; the RLIMIT_AS variant not applicable", True),
                             ("exit 0, wrong result", True)):
            self.assertEqual(reproduced({"valid": True, "oracle": oracle}), want, oracle)
        self.assertFalse(reproduced({"valid": False, "oracle": "Assertion failed"}))
        self.assertTrue(reproduced({"valid": None, "oracle": "Assertion failed"}))

    def test_a_cluster_core_matches_unless_the_sites_differ(self):
        cl = [{"sig": "UBSAN: left shift of N by N places cannot be represented @ ir.c", "orig_sigs": [], "msg": ""}]
        f = {"valid": True, "signature": "UBSAN left shift of 1 by 31 places cannot be represented", "oracle": "yes"}
        self.assertEqual(unmatched([f], cl), [])
        self.assertEqual(unmatched([dict(f, signature="something else entirely")], cl), [dict(f, signature="something else entirely")])


if __name__ == "__main__":
    unittest.main()
