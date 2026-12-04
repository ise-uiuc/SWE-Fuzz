"""HeadlessJob: a sandboxed `claude -p` whose only writable path is out/ (and its private /tmp), credentials passed
by name only and redacted after, one resume after a model API error. The session runs in FakeSandbox (no docker, no
model): its script plays the agent."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.unit.bugs import agent, fakes
from swefuzz.bugs import jobs
from swefuzz.bugs.jobs import HeadlessJob, cut_values, job_end

SECRET = "sk-ant-oat01-TESTTOKEN-abcdefghijklmnopqrstuvwxyz0123456789"


class Base(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp(dir=os.environ.get("TMPDIR")))
        self.addCleanup(shutil.rmtree, self.t, True)
        self.prompt = self.t / "p.md"
        self.prompt.write_text("Mine {{TRAJ}} for {{CLI}}; write {{OUT}}/findings.json.\n")
        p = mock.patch.object(jobs, "RESUME_WAIT", 0)
        p.start()
        self.addCleanup(p.stop)

    def job(self, script, backend="subscription", **kw):
        self.sb = fakes.FakeSandbox(script)
        return HeadlessJob(self.t / "job", self.prompt, {"TRAJ": "/in/s.jsonl", "CLI": "tool"}, sandbox=self.sb,
                           backend=backend, kind="traj", creds=fakes.creds(SECRET), ro=["/in/s.jsonl"],
                           path=["/chk/bin"], **kw)

    @staticmethod
    def agent(files=None, **traj):
        """An agent that writes `files` (relative path -> text) under out/ and a trajectory."""
        def run(call):
            for rel, text in (files or {}).items():
                p = call["suite"] / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text)
            call["out"].write_text(agent.trajectory(**traj))
            return 0
        return run


class Isolation(Base):
    def test_argv_env_and_mounts(self):
        meta = self.job(self.agent({"findings.json": "[]"})).run()
        self.assertTrue(meta["ok"], meta)
        [call] = self.sb.calls
        cmd = call["cmd"]
        self.assertEqual(cmd[:2], ["/usr/local/bin/claude", "-p"])
        task = (self.t / "job" / "task.txt").read_text()
        self.assertEqual(cmd[2], task)
        self.assertTrue(task.startswith(f"Mine /in/s.jsonl for tool; write {self.t / 'job' / 'out'}/findings.json.\n\n"
                                        f"Files: put only the deliverables under {self.t / 'job' / 'out'}"), task)
        i = cmd.index
        self.assertEqual((cmd[i("--model") + 1], cmd[i("--effort") + 1], cmd[i("--max-turns") + 1]),
                         ("claude-sonnet-5-5", "high", "150"))                 # the paper's jobs: Sonnet 5.5, high
        self.assertIn("--dangerously-skip-permissions", cmd)
        self.assertEqual(cmd[i("--disallowed-tools") + 1], "WebFetch,WebSearch,Task,Agent")
        self.assertEqual(call["suite"], self.t / "job" / "out")               # the one writable mount
        self.assertEqual((call["repo"], call["build"]), (str(self.t / "job" / "work"), None))
        self.assertEqual(call["ro"], ["/in/s.jsonl"])
        self.assertEqual(call["names"], ["CLAUDE_CODE_OAUTH_TOKEN"])           # credentials by name
        self.assertTrue(call["vars"]["PATH"].startswith("/chk/bin:"))
        self.assertEqual(call["memory"], "8g")
        self.assertEqual((meta["model"], meta["effort"], meta["backend"], meta["auth_source"]),
                         ("claude-sonnet-5-5", "high", "subscription", "anthropic"))

    def test_argv_holds_no_secret(self):
        self.prompt.write_text("Task {{TRAJ}}\n")
        self.job(self.agent()).run()
        for call in self.sb.calls:
            flat = json.dumps({k: v for k, v in call.items() if k not in ("out", "suite", "run_dir", "tmp")})
            self.assertNotIn(SECRET, flat)
            self.assertNotIn(SECRET[:16], flat)
        self.assertNotIn(SECRET, (self.t / "job" / "meta.json").read_text())
        self.assertNotIn(SECRET, (self.t / "job" / "task.txt").read_text())

    def test_bedrock_model_id(self):
        def bedrock(call):
            call["out"].write_text(agent.trajectory(ids=("msg_bdrk_01",)))
            return 0
        meta = self.job(bedrock, backend="bedrock").run()
        cmd = self.sb.calls[0]["cmd"]
        self.assertEqual(cmd[cmd.index("--model") + 1], "us.anthropic.claude-sonnet-5-5")
        self.assertEqual((meta["auth_source"], meta["auth_ok"], meta["ok"]), ("bedrock", True, True))

    def test_an_endpoint_other_than_the_backend_fails_the_job(self):
        # ANTHROPIC_API_KEY outranking the subscription, say: the message ids name another endpoint
        meta = self.job(self.agent(ids=("msg_bdrk_01",))).run()
        self.assertEqual((meta["auth_source"], meta["auth_ok"], meta["ok"]), ("bedrock", False, False))

    def test_links_and_special_files_in_out_are_removed_and_fail_the_job(self):
        def bad(call):
            out = call["suite"]
            (out / "d").mkdir()
            (out / "d" / "ok.txt").write_text("kept\n")
            os.symlink("/etc/passwd", out / "link")
            os.symlink(self.t, out / "d" / "dirlink")
            os.mkfifo(out / "fifo")
            call["out"].write_text(agent.trajectory())
            return 0
        meta = self.job(bad).run()
        self.assertEqual(sorted(meta["bad_outputs"]), ["d/dirlink", "fifo", "link"])
        self.assertFalse(meta["ok"])
        out = self.t / "job" / "out"
        self.assertEqual(sorted(str(p.relative_to(out)) for p in out.rglob("*")), ["d", "d/ok.txt"])
        self.assertEqual(job_end(self.t / "job"), (None, []))                   # an ordinary failure, rerun

    def test_a_planted_secret_is_redacted_and_fails_the_job(self):
        files = {"findings.json": "[]", "notes/env.txt": f"TOKEN={SECRET}\ncut: {SECRET[:30]}\n"}
        meta = self.job(self.agent(files, result=f"printed {SECRET[-20:]}")).run()
        self.assertFalse(meta["ok"])
        self.assertEqual(sorted(Path(p).name for p in meta["secret_leak"]), ["env.txt", "traj.jsonl"])
        env = (self.t / "job" / "out" / "notes" / "env.txt").read_text()
        self.assertEqual(env, "TOKEN=[REDACTED]\ncut: [REDACTED]\n")
        for f in ("traj.jsonl", "meta.json"):
            text = (self.t / "job" / f).read_text()
            self.assertNotIn(SECRET[:16], text, f)
            self.assertNotIn(SECRET[-16:], text, f)
        self.assertFalse((self.t / "job" / "tmp").exists())                     # the scratch is emptied

    def test_cut_values(self):
        v = [SECRET.encode()]
        self.assertEqual(cut_values(f"a{SECRET}b".encode(), v), b"a[REDACTED]b")
        self.assertEqual(cut_values(f"a{SECRET[:20]} {SECRET[-17:]}b".encode(), v), b"a[REDACTED] [REDACTED]b")
        self.assertEqual(cut_values(f"{SECRET[:15]}".encode(), v), SECRET[:15].encode())   # under 16: not a piece
        self.assertEqual(cut_values(b"nothing", v), b"nothing")

    def test_a_job_dir_runs_once(self):
        self.job(self.agent()).run()
        with self.assertRaises(RuntimeError):
            self.job(self.agent()).run()

    def test_a_missing_var_stops_before_the_session(self):
        self.prompt.write_text("{{NOPE}}\n")
        with self.assertRaises(ValueError):
            self.job(self.agent()).run()
        self.assertEqual(self.sb.calls, [])

    def test_a_model_outside_the_registry_stops(self):
        with self.assertRaises(ValueError):
            self.job(self.agent(), model="claude-unknown-9").run()


class Resume(Base):
    def test_one_resume_after_an_api_error(self):
        def flaky(call):
            n = len(self.sb.calls)
            if n == 1:
                call["out"].write_text(agent.trajectory(subtype="success", is_error=True, turns=40,
                                                        result="API Error: 529 Overloaded"))
            else:
                call["out"].write_text(agent.trajectory(session="sess-1", turns=20, cost=0.25))
            return 0
        meta = self.job(flaky).run()
        self.assertTrue(meta["ok"], meta)
        first, second = (c["cmd"] for c in self.sb.calls)
        i = second.index
        self.assertEqual(second[second.index("-p") + 1], jobs.RESUME_MSG)
        self.assertEqual((second[i("--resume") + 1], second[i("--max-turns") + 1]), ("sess-1", "110"))
        self.assertEqual((meta["turns"], meta["cost_usd"], len(meta["resumes"])), (60, 0.75, 1))
        self.assertEqual(len((self.t / "job" / "traj.jsonl").read_text().splitlines()), 2 * 3)   # init, a message, the result, twice

    def test_only_one_resume(self):
        def down(call):
            call["out"].write_text(agent.trajectory(subtype=None, synthetic="API Error: 500 Internal server error"))
            return 1
        meta = self.job(down).run()
        self.assertEqual(len(self.sb.calls), 2)
        self.assertFalse(meta["ok"])
        self.assertIn("API Error: 500", meta["api_error"])

    def test_no_resume_after_a_refusal_or_a_client_error(self):
        for text, status in (("API Error: 400 Usage Policy violation", "REFUSED"),
                             ("API Error: 400 bad request", None)):
            shutil.rmtree(self.t / "job", ignore_errors=True)
            meta = self.job(self.agent(subtype="success", is_error=True, result=text)).run()
            self.assertEqual((len(self.sb.calls), meta.get("status")), (1, status), text)
        self.assertEqual(job_end(self.t / "job"), (None, []))

    def test_a_filtered_end_is_given_up_and_with_a_leak_held(self):
        meta = self.job(self.agent(subtype="success", is_error=True,
                                   result="Claude Code can't respond to your last message")).run()
        self.assertEqual((meta["status"], len(self.sb.calls)), ("FILTERED", 1))
        self.assertEqual(job_end(self.t / "job"), ("FILTERED", []))
        shutil.rmtree(self.t / "job")
        self.job(self.agent({"x.txt": SECRET}, subtype="success", is_error=True,
                            result="content_filtered")).run()
        self.assertEqual(job_end(self.t / "job"), ("FILTERED", ["secret_leak"]))

    def test_max_turns_is_the_jobs_stop(self):
        meta = self.job(self.agent(subtype="error_max_turns", is_error=True, result=""), max_turns=7).run()
        self.assertEqual((meta["stop"], meta["max_turns"], meta["ok"], len(self.sb.calls)),
                         ("error_max_turns", 7, False, 1))


if __name__ == "__main__":
    unittest.main()
