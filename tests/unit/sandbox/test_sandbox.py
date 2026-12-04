"""The sandbox's containers without docker (a fake runner records the argv): agent instruction files blanked (F-45),
the session's mounts and masks (F-46), the tests container's limits
(F-19) and refusals (a kill at the memory cap, F-23; a changed build, F-12), the build snapshot."""
import os
import subprocess
from pathlib import Path
from unittest import mock

from tests.helpers import TmpCase
from swefuzz import sandbox
from swefuzz.auth import Credentials
from swefuzz.sandbox import BuildChanged, MemoryCapHit, Sandbox, agent_docs, build_snapshot

CREDS = Credentials(names=[], env={}, files=[], egress=["api.anthropic.com"], secrets=[], source="")


class AgentDocs(TmpCase):
    def setUp(self):
        super().setUp()
        self.repo = self.tmp / "repo"
        for f in ("AGENTS.md", "po/AGENTS.md", "doc/CLAUDE.md", ".git/AGENTS.md", "agent_tests/r/AGENTS.md",
                  "README.md"):
            (self.repo / f).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / f).write_text("Read the project policy before any change.\n")

    def test_found_at_any_depth_outside_git_and_the_suite(self):
        self.assertEqual([str(p.relative_to(self.repo)) for p in agent_docs(self.repo)],
                         ["AGENTS.md", "doc/CLAUDE.md", "po/AGENTS.md"])

    def test_masked_paths_are_not_searched(self):
        self.assertEqual([str(p.relative_to(self.repo)) for p in agent_docs(self.repo, [self.repo / "po"])],
                         ["AGENTS.md", "doc/CLAUDE.md"])

    def test_a_linked_doc_inside_the_tree_is_found_one_outside_is_not(self):
        (self.repo / "docs").mkdir()
        (self.repo / "docs/ai-policy.md").write_text("policy\n")
        (self.repo / "docs/AGENTS.md").symlink_to("ai-policy.md")
        (self.repo / "x").mkdir()
        (self.repo / "x/CLAUDE.md").symlink_to("/etc/hostname")
        got = [str(p.relative_to(self.repo)) for p in agent_docs(self.repo)]
        self.assertIn("docs/AGENTS.md", got)
        self.assertNotIn("x/CLAUDE.md", got)

    def test_a_path_docker_cannot_carry_is_left_out(self):
        (self.repo / "a,b").mkdir()
        (self.repo / "a,b/AGENTS.md").write_text("x\n")
        self.assertNotIn("a,b/AGENTS.md", [str(p.relative_to(self.repo)) for p in agent_docs(self.repo)])


class Recorder:
    """A fake subprocess.run: records the argv; memory.events and the build changed as the test says."""

    def __init__(self, rc=0, oom_kill=0, touch: Path | None = None):
        self.argv, self.rc, self.oom_kill, self.touch = [], rc, oom_kill, touch

    def __call__(self, argv, **kw):
        self.argv.append(argv)
        if "-c" in argv and sandbox.OOM_WRAP in argv:
            ev = Path(argv[argv.index(sandbox.OOM_WRAP) + 1])
            ev.write_text(f"low 0\nhigh 0\nmax 0\noom 0\noom_kill {self.oom_kill}\n")
        if self.touch is not None:
            self.touch.write_text("changed\n")
        return subprocess.CompletedProcess(argv, self.rc, "", "")


class Containers(TmpCase):
    def setUp(self):
        super().setUp()
        self.repo, self.suite, self.build = self.tmp / "repo", self.tmp / "repo/agent_tests/r/gcov/system", self.tmp / "build"
        for d in (self.repo / ".git", self.repo / "tests", self.suite, self.build / "tests", self.build / "obj"):
            d.mkdir(parents=True)
        (self.repo / "AGENTS.md").write_text("policy\n")
        (self.build / "obj" / "a.gcno").write_text("x")
        self.run_dir, self.stmp = self.tmp / "run", self.tmp / "stmp"
        self.run_dir.mkdir()
        self.stmp.mkdir()

    def mounts(self, argv):
        return [argv[i + 1] for i, a in enumerate(argv) if a == "--mount"]

    def test_session_mounts_and_masks(self):
        sb = Sandbox(hide=["tests"])
        argv = sb.session_argv(["agent"], repo=self.repo, suite=self.suite, build=self.build, run_dir=self.run_dir,
                               tmp=self.stmp, env={}, creds=CREDS, cpus=16, memory=None, name="n",
                               binds=[("/opt/x", "/opt/codex", True)])
        m = self.mounts(argv)
        self.assertIn(f"type=bind,src={self.repo},dst={self.repo},readonly", m)          # the clone read-only
        self.assertIn(f"type=bind,src={self.suite},dst={self.suite}", m)                 # the suite writable
        self.assertIn(f"type=bind,src={self.build},dst={self.build}", m)                 # the build writable
        for masked in (self.repo / ".git", self.repo / "tests", self.repo / "agent_tests", self.build / "tests"):
            self.assertIn(f"type=tmpfs,dst={masked},tmpfs-size=65536,tmpfs-mode=0555", m)
        self.assertTrue(any(x.endswith(f"dst={self.repo / 'AGENTS.md'},readonly") for x in m))   # F-45
        self.assertIn(f"type=bind,src={self.stmp},dst=/tmp", m)
        self.assertIn("type=bind,src=/opt/x,dst=/opt/codex,readonly", m)
        self.assertIn(f"type=bind,src={sandbox.PACKAGE},dst={sandbox.PACKAGE},readonly", m)
        i = argv.index("--memory")
        self.assertEqual((argv[i + 1], argv[argv.index("--memory-swap") + 1]), ("8g", "8g"))
        self.assertEqual(argv[argv.index("--pids-limit") + 1], "65536")
        self.assertIn("core=1", argv)
        self.assertIn("--cap-drop", argv)
        self.assertEqual(argv[-1], "agent")

    def test_a_model_job_session_has_no_build_and_its_inputs_read_only(self):
        """Job C's HeadlessJob: build=None, `ro` binds as "SRC" or "SRC:DST"."""
        ins = self.tmp / "inputs"
        ins.mkdir()
        argv = Sandbox().session_argv(["claude"], repo=self.repo, suite=self.suite, build=None, run_dir=self.run_dir,
                                      tmp=self.stmp, env={}, creds=CREDS, cpus=4, memory="8g", name="job",
                                      ro=[str(ins), f"{ins}:/inputs"])
        m = self.mounts(argv)
        self.assertIn(f"type=bind,src={ins},dst={ins},readonly", m)
        self.assertIn(f"type=bind,src={ins},dst=/inputs,readonly", m)
        self.assertFalse(any(str(self.build) in x for x in m))
        rec = Recorder()
        out = self.tmp / "job.traj.jsonl"
        r = Sandbox(runner=rec).session(["claude"], out=out, repo=self.repo, suite=self.suite, build=None,
                                        run_dir=self.run_dir, tmp=self.stmp, env={}, creds=CREDS, cpus=4,
                                        memory="8g", name="job", ro=[str(ins)])
        self.assertEqual((r.rc, r.build_changed, r.oom), (0, [], False))

    def test_tool_and_target_blank_the_artifacts_dotenv(self):
        """Tool and target containers see the artifact root read-only; its .env (credentials) is an empty file."""
        root = self.tmp / "artifact"
        root.mkdir()
        (root / ".env").write_text("CLAUDE_CODE_OAUTH_TOKEN=sk-ant-oat01-secret-secret-secret\n")
        old, sandbox.ROOT = sandbox.ROOT, root
        self.addCleanup(setattr, sandbox, "ROOT", old)
        for kind in ("tool", "target"):
            rec = Recorder()
            sb = Sandbox(runner=rec, work=self.tmp / "work")
            if kind == "tool":
                sb.tool(["true"], cwd=self.tmp, rw=[self.repo])
            else:
                sb.target(["true"], cwd=self.tmp)
            m = self.mounts(rec.argv[0])
            self.assertIn(f"type=bind,src={root},dst={root},readonly", m, kind)
            [dotenv] = [x for x in m if x.endswith(f"dst={root / '.env'},readonly")]
            self.assertEqual(Path(dotenv.split(",")[1][4:]).read_text(), "", kind)

    def test_tool_mounts_rw_writable(self):
        """Job A's Build passes rw=[clone] (build lines pip-install into the clone's venv)."""
        rec, tmpdir = Recorder(), self.tmp / "tmpdir"
        tmpdir.mkdir()
        with mock.patch.dict(os.environ, {"TMPDIR": str(tmpdir)}):     # not a parent of the clone (that covers it)
            Sandbox(runner=rec).tool(["true"], cwd=self.run_dir, rw=[self.repo])
        self.assertIn(f"type=bind,src={self.repo},dst={self.repo}", self.mounts(rec.argv[0]))

    def test_session_records_a_changed_build_and_a_kill(self):
        out = self.tmp / "traj.jsonl"
        sb = Sandbox(runner=Recorder(rc=137, touch=self.build / "obj" / "new.o"))
        o = sb.session(["agent"], out=out, repo=self.repo, suite=self.suite, build=self.build, run_dir=self.run_dir,
                       tmp=self.stmp, env={}, creds=CREDS, cpus=4, memory="8g", name="n")
        self.assertEqual(len(o.build_changed), 1)
        self.assertTrue(o.build_changed[0].startswith("obj/new.o 8 "))
        self.assertTrue(o.oom)
        self.assertEqual(sb.oom_log[0]["kind"], "session")

    def _tests_run(self, sb):
        return sb.tests(["pytest", "-q"], cwd=self.repo, env={"PATH": "/usr/bin", "HOME": "/x", "SECRET_THING": "v",
                                                              "SWEFUZZ_LANG": "c"},
                        repo=self.repo, tests_dir=self.suite, rw=[], build=self.build, cpus=8)

    def test_tests_container_limits(self):
        rec = Recorder()
        self._tests_run(Sandbox(runner=rec))
        argv = rec.argv[0]
        self.assertEqual(argv[argv.index("--network") + 1], "none")
        self.assertEqual(argv[argv.index("--memory") + 1], "24g")
        self.assertIn("SWEFUZZ_LANG=c", argv)
        self.assertNotIn("SECRET_THING=v", argv)                      # only the allowed caller variables
        self.assertIn("--cap-drop", argv)
        self.assertEqual(argv[-2:], ["pytest", "-q"])

    def test_a_kill_at_the_cap_voids_the_run(self):
        sb = Sandbox(runner=Recorder(oom_kill=1))
        with self.assertRaises(MemoryCapHit):
            self._tests_run(sb)
        with self.assertRaises(MemoryCapHit):
            self._tests_run(Sandbox(runner=Recorder(rc=137)))

    def test_a_changed_build_voids_the_run(self):
        with self.assertRaises(BuildChanged):
            self._tests_run(Sandbox(runner=Recorder(touch=self.build / "obj" / "x.o")))

    def test_inside_a_container_tests_run_directly(self):
        os.environ["SWEFUZZ_IN_SANDBOX"] = "1"
        self.addCleanup(os.environ.pop, "SWEFUZZ_IN_SANDBOX", None)
        r = Sandbox(runner=None).tests(["true"], cwd=self.tmp, env=dict(os.environ), repo=self.repo,
                                       tests_dir=self.suite, rw=[], build=None)
        self.assertEqual(r.returncode, 0)


class Snapshot(TmpCase):
    def test_gcda_gcov_and_the_lock_are_no_change(self):
        (self.tmp / "o").mkdir()
        (self.tmp / "o" / "a.o").write_text("x")
        before = build_snapshot(self.tmp)
        (self.tmp / "o" / "a.gcda").write_text("counters")
        (self.tmp / "o" / "a.c.gcov").write_text("report")
        (self.tmp / ".measure.lock").write_text("")
        self.assertEqual(build_snapshot(self.tmp), before)
        (self.tmp / "o" / "b.o").write_text("y")
        self.assertNotEqual(build_snapshot(self.tmp), before)

    def test_memory_values(self):
        self.assertEqual((sandbox.double("8g"), sandbox.double("24g"), sandbox.gb("512m")), ("16g", "48g", 0.5))
