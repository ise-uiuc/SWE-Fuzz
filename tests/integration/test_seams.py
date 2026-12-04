"""The four parts fit: every subcommand through `cli.main([...])`, as a user types it, with no container and no model.

Stand-ins, only at the edges the session would cross: `swefuzz.sandbox.Sandbox` (no docker: a session plays back a
recorded trajectory, a target container runs its command here), the Claude Code adapter's command (it still builds
the real argv, then plays back the record), and the two methods that would run pytest in a tests container
(`Scorer.measure_suite`, `Acceptor.accept`; their classes, constructors and result types are the real ones).
Everything between is the artifact's code: cli -> rounds (task_env, prompts.render, feedback tools, credentials from
.env, redaction, summary, run.json, curve) -> scorer types; cli -> targeted --plan-only -> Partition -> suite.items;
cli -> bugs.finder -> Replay -> Pretriage; cli -> whole union -> score union --from-tsv; cli -> doctor.
"""
from __future__ import annotations

import contextlib
import gzip
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from swefuzz import cli, env
from swefuzz.agents.claude_code import ClaudeCode
from swefuzz.auth import OUTRANK_OAUTH
from swefuzz.coverage.metrics_util import summarize_coverage_json
from swefuzz.coverage.scorer import CoverageReport, Scorer
from swefuzz.sandbox import SessionOutcome
from swefuzz.suite.accept import AcceptResult, Acceptor
from tests.unit.bugs.fakes import child_env
from tests.unit.whole import fixtures as fx

ROOT = Path(__file__).resolve().parents[2]
RECORDED = ROOT / "tests" / "fixtures" / "agents" / "filtered-round.traj.jsonl"   # a recorded Claude Code round
TOKEN = "sk-ant-oat01-" + "seamtest" * 6
TOY_CONF = """# a toy module: the keys a module conf has
url=https://example.org/toy.git
commit=0123456789abcdef0123456789abcdef01234567
cli=toy
binary=bin/toy
build='make'
lang=c
cov_source=src
upstream_tests=tests
upstream_cmd='true'
slice='the toy parser'
oracle_build='true'
oracle_bin=tool
oracle_env='ASAN_OPTIONS=detect_leaks=0'
"""
TOY_C = """#include <stdio.h>
int parse(int n)
{
    if (n > 3)
        return 1;
    if (n < 0)
        return 2;
    return 0;
}
"""
COVERAGE = {"meta": {}, "files": {"src/toy.c": {
    "executed_branches": [[4, 0]], "missing_branches": [[4, 1], [6, 0], [6, 1]], "executed_lines": [2, 3, 4, 8],
    "missing_lines": [5, 6, 7], "gcov_functions": [["parse", 2, 9]],
    "arm_kinds": {"4": ["fallthrough", "jump"], "6": ["fallthrough", "jump"]},
    "summary": {"num_branches": 4, "covered_branches": 1, "num_statements": 7, "covered_lines": 4,
                "missing_lines": 3, "missing_branches": 3, "excluded_lines": 0, "percent_covered": 45.45}}},
    "totals": {"num_branches": 4, "covered_branches": 1, "num_statements": 7, "covered_lines": 4,
               "missing_lines": 3, "missing_branches": 3, "excluded_lines": 0, "percent_covered": 45.45}}
CHECKING = f"""#!{sys.executable}
import os, sys
a = sys.argv[1:]
if "bad" in a:
    print("tool: src/parse.c:42: int parse(int): Assertion `n > 0' failed.", file=sys.stderr); sys.stderr.flush(); os.abort()
"""


class FakeSandbox:
    """swefuzz.sandbox.Sandbox without docker. session: runs what the adapter's argv names (PlaybackAdapter: copy the
    recorded trajectory to `out`) and writes a test file as the agent would (holding the token, to see it redacted);
    target: the command here; tests/tool: refused (nothing here may run agent code or a build on the host)."""
    made: list = []

    def __init__(self, image=None, *, hide=(), work=None, session_memory="8g", test_memory="24g", **kw):
        self.hide, self.work, self.session_memory, self.test_memory = list(hide), work, session_memory, test_memory
        self.sessions = []
        FakeSandbox.made.append(self)

    @classmethod
    def for_target(cls, target, work=None, **kw):
        return cls(hide=(target.upstream_tests or "").split(), work=work,
                   session_memory=target.session_memory or "8g", test_memory=target.test_memory or "24g")

    def session(self, cmd, *, out, repo, suite, build, run_dir, tmp, env, creds, cpus, memory, name, binds=(), ro=(),
                probe=None):
        self.sessions.append({"cmd": list(cmd), "env": dict(env), "names": list(creds.names), "build": build,
                              "tools": sorted(os.listdir(Path(run_dir) / "bin")), "memory": memory,
                              "task": (Path(run_dir) / "task.txt").read_text()})
        assert cmd[0] == "playback", cmd
        shutil.copyfile(cmd[1], out)
        (Path(suite) / "test_r1_toy.py").write_text(f"# {TOKEN}\ndef test_toy(run_cli):\n"
                                                    "    assert run_cli('5').exit_code == 1\n")
        return SessionOutcome(rc=0, build_changed=[], oom=False, tmp_limit=False)

    def target(self, cmd, *, cwd, rw=(), ro=(), venv=None, env=None, cpus=2, memory="8g", tmpfs=(), **kw):
        return subprocess.run(list(cmd), cwd=cwd, env=child_env(env), **kw)

    def tests(self, *a, **kw):
        raise AssertionError("a tests container in the seam test")

    def tool(self, *a, **kw):
        raise AssertionError("a tool container in the seam test")


class PlaybackAdapter(ClaudeCode):
    """Claude Code as the rounds run it (settings, real argv), then the recorded trajectory instead of the CLI."""
    argv: list = []

    def __init__(self, python, creds, record: Path):
        super().__init__(python, creds)
        self.record = record

    def session_argv(self, task, spec, backend, budget):
        PlaybackAdapter.argv = super().session_argv(task, spec, backend, budget)
        return ["playback", str(self.record)]


class MeasuredScorer(Scorer):
    """The real Scorer but for its pytest run: the suite's report is the fixture, its metrics A's own summary."""

    def measure_suite(self, suite, *, cache, prepass, round_id, empty_ok=None, full=False, out=None):
        assert Path(suite).is_relative_to(self.build.repo), suite        # the suite the task names, in the clone
        path = Path(self.build.hold) / "suite.coverage.json"
        path.write_text(json.dumps(COVERAGE))
        metrics = {"pytest": {"tests": 1, "passed": 1, "failed": 0, "skipped": 0}, "agent_tests": str(suite),
                   "coverage": summarize_coverage_json(path), "asserts": {"flagged_tests": 0, "test_functions": 1}}
        return CoverageReport.load(path), metrics


class PassingAcceptor(Acceptor):
    """The real Acceptor (its snapshot copies the suite) but drop-fail and drop-unit, which run pytest, find nothing."""
    seen: list = []

    def accept(self, suite, prior, round_id, *, prepass, cache, session, targeted=False):
        PassingAcceptor.seen.append((round_id, targeted, session["agent"], session["backend"]))
        shutil.rmtree(prior, ignore_errors=True)
        return AcceptResult("ok", 0, 0)


class Seams(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp(prefix="seams-"))
        self.addCleanup(shutil.rmtree, self.t, True)
        self.conf = self.t / "toy.conf"
        self.conf.write_text(TOY_CONF)
        self.work, self.results = self.t / "work", self.t / "results"
        self.dotenv = self.t / ".env"
        self.dotenv.write_text(f"CLAUDE_CODE_OAUTH_TOKEN={TOKEN}\n")
        self.dotenv.chmod(0o600)
        clean = {k: v for k, v in os.environ.items() if k not in (*OUTRANK_OAUTH, "CLAUDE_CODE_OAUTH_TOKEN")}
        clean["HOME"] = str(self.t / "home")                     # the session's run dirs go under ~/.cache/swefuzz
        for p in (mock.patch.dict(os.environ, clean, clear=True), mock.patch("swefuzz.sandbox.Sandbox", FakeSandbox)):
            p.start()
            self.addCleanup(p.stop)
        FakeSandbox.made = []

    def common(self):
        return ["--conf", str(self.conf), "--work", str(self.work), "--results", str(self.results),
                "--dotenv", str(self.dotenv)]

    def main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def built_module(self) -> Path:
        """work/toy/ as `swefuzz setup` and `swefuzz developer` leave it: clone, build, stamp, developer-test ceiling."""
        hold = self.work / "toy"
        (hold / "repo" / "src").mkdir(parents=True)
        (hold / "repo" / "src" / "toy.c").write_text(TOY_C)
        (hold / "build").mkdir()
        env.write_stamp(hold / "env.stamp", {"pkg_sha256": env.read_lock().get("PKG_SHA256")})
        (hold / "developer").mkdir()
        (hold / "developer" / "upstream.coverage.json").write_text(json.dumps(COVERAGE))
        (hold / "developer" / "upstream.metrics.json").write_text(json.dumps({"upstream": {"coverage": {}}}))
        return hold

    def recorded_round(self) -> Path:
        """The recorded round with its content-filter end (the CLI's synthetic API-error message and an api_error
        result, which would make it a provider round, not counted) turned into the agent's own end."""
        lines = RECORDED.read_text().splitlines()
        assert json.loads(lines[-2])["message"]["model"] == "<synthetic>"
        last = json.loads(lines[-1])
        last.update(terminal_reason="completed", is_error=False, result="done")
        p = self.t / "round.traj.jsonl"
        p.write_text("\n".join(lines[:-2] + [json.dumps(last)]) + "\n")
        return p

    # ---- rounds ----------------------------------------------------------------------------------------------
    def test_rounds_one_round(self):
        hold = self.built_module()
        record = self.recorded_round()
        with mock.patch("swefuzz.rounds.adapter_for", lambda cli_, python, creds: PlaybackAdapter(python, creds, record)), \
                mock.patch("swefuzz.coverage.scorer.Scorer", MeasuredScorer), \
                mock.patch("swefuzz.suite.accept.Acceptor", PassingAcceptor):
            rc, out, err = self.main(["rounds", *self.common(), "--agent", "sonnet", "--backend", "subscription",
                                      "--stop-after", "1", "--run-id", "seam", "--cpus", "4"])
        self.assertEqual(rc, 0, err)
        self.assertIn("rounds 1..1: stop_after", out)
        run = self.results / "toy" / "seam"
        r01 = run / "rounds" / "r01"
        for f in ("task.txt", "traj.jsonl", "summary.md", "metrics.json", "coverage.json", "accept.log", "secret_leak"):
            self.assertTrue((r01 / f).is_file(), f)
        # the task: A's template rendered with the TASK_* values B's Round sets
        task = (r01 / "task.txt").read_text()
        self.assertIn("This is round 1: new tests go in `test_r1_*.py`", task)
        self.assertIn("It is round 1 of at most 20; the rounds stop early once the score gains less than 0.5 points "
                      "in 2 rounds in a row.", task)
        self.assertIn("Write only under `agent_tests/seam/gcov/system/`", task)
        sb = FakeSandbox.made[0]
        self.assertEqual(sb.hide, ["tests"])                                    # the conf's developer tests masked
        [s] = sb.sessions
        self.assertEqual(s["task"] + "\n", task)
        self.assertEqual(s["tools"], ["coverage-gaps", "input-coverage"])          # A's wrappers on the session's PATH
        self.assertEqual(s["names"], ["CLAUDE_CODE_OAUTH_TOKEN"])               # by name only
        self.assertEqual(s["env"]["SWEFUZZ_COV_CACHE"], "/tmp/coverage-gaps-cache")
        self.assertNotIn(TOKEN, json.dumps(s["env"]) + " ".join(PlaybackAdapter.argv))
        self.assertIn("--model", PlaybackAdapter.argv)
        self.assertEqual(PlaybackAdapter.argv[PlaybackAdapter.argv.index("--model") + 1], "claude-sonnet-5-5")
        wrapper = (Path(sb.sessions[0]["env"]["PATH"].split(":")[0]) / "input-coverage")
        self.assertFalse(wrapper.exists())                                       # the run dir is gone after the round
        # Accept, measure, curve, run.json, summary
        self.assertEqual(PassingAcceptor.seen[-1], ("r1", False, "sonnet", "subscription"))
        curve = (run / "curve.tsv").read_text().splitlines()
        self.assertEqual(curve[0].split("\t")[:5], ["round", "passed", "failed", "skipped", "branch_pct"])
        self.assertEqual(curve[1].split("\t")[:6], ["1", "1", "0", "0", "25.0", "1/4"])
        rec = json.loads((run / "run.json").read_text())
        self.assertEqual((rec["model"], rec["effort"], rec["budget"], rec["backend"]),
                         ("claude-sonnet-5-5", "high", "calls cmd=600s round=7200s", "subscription"))
        self.assertIn("- round end: agent", (r01 / "summary.md").read_text())
        self.assertEqual(json.loads((r01 / "metrics.json").read_text())["coverage_json"], "coverage.json")
        self.assertEqual(CoverageReport.load(r01 / "coverage.json").taken(), {("src/toy.c", 4, 0)})
        # the suite: ROUND in the clone, the copy in results, the token redacted (B's redaction)
        suite = hold / "repo" / "agent_tests" / "seam" / "gcov" / "system"
        self.assertEqual((suite / "ROUND").read_text(), "1\n")
        self.assertTrue((run / "suite" / "test_r1_toy.py").is_file())
        self.assertNotIn(TOKEN, (suite / "test_r1_toy.py").read_text())
        self.assertIn("test_r1_toy.py", (r01 / "secret_leak").read_text())

    def test_rounds_refuse_without_the_builds_developer_ceiling(self):
        hold = self.built_module()
        (hold / "developer" / "upstream.metrics.json").unlink()
        with mock.patch("swefuzz.coverage.scorer.Scorer", MeasuredScorer), \
                mock.patch("swefuzz.suite.accept.Acceptor", PassingAcceptor):
            rc, out, err = self.main(["rounds", *self.common(), "--agent", "sonnet", "--backend", "subscription",
                                      "--stop-after", "1"])
        self.assertEqual(rc, 2)
        self.assertIn(str(hold / "developer" / "upstream.metrics.json"), err)        # F-13 on the build's ceiling
        self.assertEqual(FakeSandbox.made[0].sessions, [])

    # ---- targeted --plan-only --------------------------------------------------------------------------------
    def test_targeted_plan_only(self):
        hold = self.built_module()
        cov = self.t / "rounds.coverage.json"
        cov.write_text(json.dumps(COVERAGE))
        items = self.t / "items.json"
        rc, out, err = self.main(["targeted", *self.common(), "--plan-only", "--coverage-json", str(cov),
                                  "--out", str(items)])
        self.assertEqual(rc, 0, err)
        got = json.loads(items.read_text())
        [it] = got["items"]
        self.assertEqual((it["file"], it["function"], it["branches"]), ("src/toy.c", "parse", [[4, 1], [6, 0], [6, 1]]))
        self.assertEqual(it["line_text"]["6"], "if (n < 0)")
        self.assertEqual(it["id"], "toy__parse")
        self.assertIn("1 items ->", out)
        self.assertTrue((hold / "repo").is_dir())

    # ---- bugs --steps replay,pretriage ------------------------------------------------------------------------
    def test_bugs_replay_pretriage(self):
        p = mock.patch("swefuzz.env.require_python", return_value=Path(sys.executable))   # the pinned CPython's stand-in
        p.start()
        self.addCleanup(p.stop)
        chk = self.t / "chk" / "tool"
        chk.parent.mkdir()
        chk.write_text(CHECKING)
        chk.chmod(0o755)
        rel = self.t / "rel" / "tool"
        rel.parent.mkdir()
        rel.write_text("#!/bin/sh\nexit 0\n")
        rel.chmod(0o755)
        corpus = self.t / "corpus"
        for d, args in (("suite__gcov", ["ok"]), ("suite__gcov", ["bad", "x"]), ("suite__gcov__system", ["bad", "y"])):
            rec = corpus / d / uuid.uuid4().hex
            rec.mkdir(parents=True)
            (rec / "argv.json").write_text(json.dumps({"argv": args, "inputs": [], "cwd": "/",
                                                       "test": f"suite/{d}/test_a.py::test_{args[0]}"}))
        (corpus / "capture.status").write_text("DONE v2 00:00:00\n")
        out = self.t / "bugs"
        rc, so, err = self.main(["bugs", *self.common(), "--steps", "replay,pretriage", "--corpus", str(corpus),
                                 "--checking", str(chk), "--release", str(rel), "--out", str(out), "--jobs", "2"])
        self.assertEqual(rc, 0, err + so)
        rows = [json.loads(x) for x in (out / "replay" / "results.jsonl").read_text().splitlines()]
        self.assertEqual(len(rows), 3)
        self.assertEqual(sorted(r["rc"] for r in rows), [-6, -6, 0])            # two aborts on the checking build
        self.assertIn("3 runs", (out / "replay" / "report.txt").read_text().splitlines()[0])
        clusters = [json.loads(x) for x in (out / "pretriage" / "queue" / "clusters.jsonl").read_text().splitlines()]
        self.assertEqual([(c["sig"], c["n"], c["class"]) for c in clusters], [("ASSERT: n > N @ parse.c", 2, "valid")])
        self.assertTrue(list((out / "pretriage").rglob("batch-*.md")))
        sb = FakeSandbox.made[0]
        self.assertEqual(sb.hide, ["tests"])

    # ---- whole union, score union --from-tsv -----------------------------------------------------------------
    def test_whole_union_and_table(self):
        part = fx.write(self.t / "toy-functional.json", fx.PARTITION)
        developer = fx.write(self.t / "developer" / "upstream.coverage.json", fx.DEVELOPER)
        fx.write(self.t / "developer" / "upstream.cli.coverage.json", fx.DEVELOPER_CLI)
        ops = self.t / "ops"
        fx.write(ops / "whole" / "r3" / "m1.coverage.json", fx.measured({"a.c": [[5, 0]], "b.c": [[1, 1]]}))
        fx.write(ops / "whole" / "r3" / "m2.coverage.json", fx.measured({"c.c": [[9, 0]]}))
        rc, keys, err = self.main(["whole", "union", "--partition", str(part), "--developer", str(developer), "--ops", str(ops),
                                   "--rounds", "3", "--keys"])
        self.assertEqual(rc, 0, err)
        head = keys.splitlines()[0].split("\t")
        self.assertEqual(head[:2], ["#P", "toy"])
        self.assertIn("U=60", head)
        tags = {line.split("\t")[0] for line in keys.splitlines()[1:]}
        self.assertEqual(tags, {"U", "A", "H"})
        tsv = self.t / "union-r3.keys.tsv.gz"
        with gzip.open(tsv, "wt") as f:
            f.write(keys)
        rc, table, err = self.main(["score", "union", "--from-tsv", str(tsv)])
        self.assertEqual(rc, 0, err)
        self.assertIn("| toy |", table)
        rc, md, err = self.main(["whole", "union", "--partition", str(part), "--developer", str(developer), "--ops", str(ops)])
        self.assertEqual(rc, 0, err)
        self.assertIn("| developer tests through the CLI |", md)

    # ---- doctor, offline ---------------------------------------------------------------------------------------
    def test_doctor_offline(self):
        no_docker = self.t / "docker"
        no_docker.write_text("#!/bin/sh\necho 'no docker here' >&2\nexit 1\n")
        no_docker.chmod(0o755)
        with mock.patch("swefuzz.doctor.shutil.which", return_value=str(no_docker)), \
                mock.patch("swefuzz.doctor.Doctor._resolves", return_value=True):
            rc, out, err = self.main(["doctor", "--agent", "sonnet", "--backend", "subscription", "--dotenv",
                                      str(self.dotenv), "--work", str(self.work)])
        lines = out.splitlines()
        self.assertEqual(rc, 1)                                                  # no docker: FAIL lines
        self.assertTrue(all(l.split(" ")[0] in ("PASS", "FAIL", "SKIP") for l in lines[:-1]), lines)
        self.assertRegex(lines[-1], r"^doctor: \d+ failed$")
        cred = [l for l in lines if l.startswith("PASS sonnet (claude-code) on subscription")]
        self.assertEqual(len(cred), 1, lines)
        self.assertIn("CLAUDE_CODE_OAUTH_TOKEN=", cred[0])
        self.assertNotIn(TOKEN, out + err)                                       # masked
        self.assertTrue(any(l.startswith("FAIL docker reachable") for l in lines))
        self.assertTrue(any(l.startswith("PASS target curl-http: loads") for l in lines))


if __name__ == "__main__":
    unittest.main()
