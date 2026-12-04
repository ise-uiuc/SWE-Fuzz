"""`swefuzz doctor` without docker or network: one PASS/FAIL line per check, credentials shown masked,
a missing variable named (no traceback), a conflict and an unsafe .env refused, the image checked against the lock;
and the CLI's dispatch (`swefuzz <subcommand>` to its handler; a missing part fails only its own subcommand)."""
import io
import os
import subprocess
import tempfile
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.helpers import PY, ROOT, TmpCase
from swefuzz import auth, cli, doctor
from swefuzz.doctor import Doctor, online_request

KEY = "sk-ant-oat01-0123456789abcdefa1b2"


def fake_resolve(agent, backend, dotenv):
    return auth.resolve(agent, backend, dotenv, environ={})      # the test's .env only, never this machine's


class Credentials(TmpCase):
    def run_doctor(self, text, agents, backends=None, mode=0o600):
        env = self.tmp / ".env"
        env.write_text(text)
        env.chmod(mode)
        lines = []
        d = Doctor(out=lines.append, resolve_host=lambda h, p: [("ok",)])
        with mock.patch.object(doctor, "resolve", fake_resolve):
            d.credentials(agents, backends, env)
        return d, lines

    def test_found_masked_missing_named(self):
        d, lines = self.run_doctor(f"CLAUDE_CODE_OAUTH_TOKEN={KEY}\n", ["sonnet"])
        by = {line.split(" on ")[1].split(":")[0]: line for line in lines}
        self.assertTrue(by["subscription"].startswith("PASS sonnet (claude-code) on subscription: "
                                                      "CLAUDE_CODE_OAUTH_TOKEN=sk-ant-oat...a1b2 (.env)"))
        self.assertNotIn(KEY, "\n".join(lines))
        self.assertTrue(by["anthropic"].startswith("FAIL") and "ANTHROPIC_API_KEY is not set" in by["anthropic"])
        self.assertTrue(by["bedrock"].startswith("FAIL") and "AWS_REGION" in by["bedrock"])
        self.assertEqual(d.fails, 2)

    def test_conflict_and_unsafe_file(self):
        _, lines = self.run_doctor(f"CLAUDE_CODE_OAUTH_TOKEN={KEY}\nANTHROPIC_API_KEY={KEY}x\n", ["sonnet"],
                                   ["subscription"])
        self.assertEqual(len(lines), 1)
        self.assertIn("outranks the OAuth token", lines[0])
        _, lines = self.run_doctor(f"CLAUDE_CODE_OAUTH_TOKEN={KEY}\n", ["sonnet"], ["subscription"], mode=0o644)
        self.assertIn("chmod 600", lines[0])

    def test_unresolvable_egress_fails(self):
        env = self.tmp / ".env"
        env.write_text(f"ANTHROPIC_API_KEY={KEY}\n")
        env.chmod(0o600)
        lines = []

        def nores(h, p):
            raise OSError("no DNS")
        with mock.patch.object(doctor, "resolve", fake_resolve):
            Doctor(out=lines.append, resolve_host=nores).credentials(["opus"], ["anthropic"], env)
        self.assertIn("cannot resolve api.anthropic.com", lines[0])


class Host(TmpCase):
    def test_image_against_the_lock(self):
        calls = []

        def runner(argv, **kw):
            calls.append(argv)
            if argv[1:3] == ["image", "inspect"]:
                return subprocess.CompletedProcess(argv, 0, "not-this-recipe\n", "")
            return subprocess.CompletedProcess(argv, 0, "gcc_version=11.4.0\npkg_sha256=x\n", "")
        lines = []
        with mock.patch.object(doctor, "lock", return_value={"GCC_VERSION": "11.4.0", "PKG_SHA256": "y"}), \
                mock.patch.object(Path, "read_bytes", return_value=b"recipe"):
            Doctor(out=lines.append, runner=runner).image("swefuzz-sandbox:e1")
        self.assertTrue(lines[0].startswith("FAIL image swefuzz-sandbox:e1: built from"))
        self.assertTrue(any(x.startswith("PASS image fingerprint gcc_version") for x in lines))
        self.assertTrue(any(x.startswith("FAIL image fingerprint pkg_sha256") for x in lines))

    def test_missing_image(self):
        lines = []
        Doctor(out=lines.append, runner=lambda a, **k: subprocess.CompletedProcess(a, 1, "", "")).image("x:1")
        self.assertEqual(lines, ["FAIL image x:1: not present (swefuzz setup env)"])

    def test_online_requests_are_free_calls(self):
        c = auth.resolve("sonnet", "anthropic", self.tmp / "none", environ={"ANTHROPIC_API_KEY": KEY})
        self.assertEqual(online_request("anthropic", c).full_url, "https://api.anthropic.com/v1/models")
        c = auth.resolve("grok", "xai", self.tmp / "none", environ={"XAI_API_KEY": KEY})
        self.assertEqual(online_request("xai", c).full_url, "https://api.x.ai/v1/models")
        c = auth.resolve("opus", "bedrock", self.tmp / "none", environ={
            "AWS_REGION": "us-east-1", "AWS_ACCESS_KEY_ID": "AKIDEXAMPLE0000", "AWS_SECRET_ACCESS_KEY": "s" * 40})
        r = online_request("bedrock", c)
        self.assertTrue(r.full_url.startswith("https://sts.amazonaws.com/?Action=GetCallerIdentity"))
        self.assertIn("/us-east-1/sts/aws4_request", r.get_header("Authorization"))


class FakeSandbox:
    """A session container as docker makes it: the container's /tmp is the session's tmp dir, and a bind whose path
    lies under the host's /tmp (here tempfile.gettempdir()) gets its mountpoint made there, so it shows in /tmp."""
    seen: list = []

    def __init__(self, hide=()):
        pass

    def session(self, cmd, *, out, run_dir, tmp, **kw):
        host_tmp = Path(tempfile.gettempdir())
        shown = sorted(p.name for p in Path(tmp).iterdir())
        if Path(run_dir).is_relative_to(host_tmp):
            shown.append(Path(run_dir).relative_to(host_tmp).parts[0])
        FakeSandbox.seen.append((run_dir, out))
        line = f"FAIL /tmp has {' '.join(shown)}" if shown else "PASS /tmp empty"
        Path(out).write_text(f"{line}\nprobe: {int(bool(shown))} failed\n")
        return SimpleNamespace(rc=0)


class Probe(TmpCase):
    def test_the_session_tmp_holds_none_of_the_harness_files(self):
        """The probe's run dir is not made in the host's /tmp, so the session's /tmp holds no harness file."""
        host_tmp, home, work = self.tmp / "hosttmp", self.tmp / "home", self.tmp / "work"
        host_tmp.mkdir()
        (work / "sqlite-planner" / "repo").mkdir(parents=True)
        (work / "sqlite-planner" / "build").mkdir()
        creds = auth.resolve("sonnet", "subscription", self.tmp / "none", environ={"CLAUDE_CODE_OAUTH_TOKEN": KEY})
        lines = []
        FakeSandbox.seen = []
        with mock.patch.object(tempfile, "tempdir", str(host_tmp)), mock.patch.dict(os.environ, {"HOME": str(home)}), \
                mock.patch("swefuzz.sandbox.Sandbox", FakeSandbox):
            Doctor(out=lines.append).probe([("sonnet", "subscription", creds)], "sqlite-planner", work)
        self.assertEqual(lines, ["PASS probe subscription on sqlite-planner: probe: 0 failed"])
        (run_dir, out), = FakeSandbox.seen
        self.assertFalse(Path(run_dir).is_relative_to(host_tmp))
        self.assertFalse(out.exists() or run_dir.exists(), "the probe's run dir and output are removed")
        self.assertEqual(list(host_tmp.iterdir()), [])


class Pins(TmpCase):
    def test_looked_for_under_swefuzz_toolchain_absent_told_from_wrong(self):
        """SWEFUZZ_TOOLCHAIN may point at an existing install; a CLI absent there is `not installed`, one that differs a FAIL."""
        tc = self.tmp / "tc"
        lk = doctor.lock()
        codex = tc / f"codex-{lk['CODEX_VERSION']}" / "bin"
        codex.mkdir(parents=True)
        (codex / "codex").write_text("not the pinned binary")
        env = {k: v for k, v in os.environ.items() if not k.startswith("SWEFUZZ_")}
        r = subprocess.run([PY, "-c", "from swefuzz.doctor import Doctor; Doctor().pins()"], cwd=ROOT,
                           env={**env, "SWEFUZZ_TOOLCHAIN": str(tc)}, capture_output=True, text=True)
        lines = r.stdout.splitlines()
        self.assertEqual(len(lines), 4, r.stdout + r.stderr)
        self.assertIn(f"FAIL pinned CPython {lk['PYTHON_VERSION']}: no {tc}/python/bin/python3.12", lines.pop(0))
        self.assertTrue(lines[0].startswith("FAIL pinned CLI codex: ") and "not installed" not in lines[0], lines[0])
        self.assertIn(f"{codex}/codex: sha256 ", lines[0])
        for line, d in ((lines[1], f"node-v{lk['NODE_VERSION']}"), (lines[2], f"grok-build-{lk['GROK_BUILD_VERSION']}")):
            self.assertTrue(line.startswith("FAIL pinned CLI ") and ": not installed: " in line, line)
            self.assertIn(f"no {tc / d}; install it", line)


class Cli(TmpCase):
    def test_every_subcommand_parses(self):
        p = cli.parser()
        for argv in (["doctor", "--agent", "sonnet", "--backend", "subscription", "--probe"],
                     ["setup", "env"], ["developer", "sqlite-planner"],
                     ["rounds", "sqlite-planner", "--agent", "sonnet", "--backend", "subscription", "--rounds", "1",
                      "--cpus", "16", "--run-id", "verify-sonnet"],
                     ["targeted", "--plan-only", "--conf", "t.conf", "--repo", "/r", "--coverage-json", "c.json",
                      "--arms", "a.json", "--out", "items.json"],
                     ["targeted", "curl-http", "--agent", "sol", "--backend", "chatgpt", "--credit-failing"],
                     ["bugs", "ffmpeg-h264", "--steps", "replay,pretriage", "--corpus", "c", "--checking", "o",
                      "--release", "r", "--out", "d"],
                     ["whole", "union", "sqlite", "--rounds", "3", "--ops", "o", "--keys"],
                     ["score", "suite", "--conf", "t.conf", "--suite", "s", "--full", "--out", "o.json"],
                     ["score", "union", "a.json", "b.json", "--from-tsv", "x.tsv.gz"]):
            with self.subTest(argv[0]):
                self.assertEqual(p.parse_args(argv).cmd, argv[0])

    def test_dispatch_and_a_missing_part(self):
        seen = []
        import tests.unit.doctor.test_doctor as me
        me.SEEN = seen
        with mock.patch.dict(cli.HANDLERS, {"rounds": "tests.unit.doctor.test_doctor:fake_handler"}):
            self.assertEqual(cli.main(["rounds", "sqlite-planner", "--agent", "sonnet", "--backend", "x"]), 7)
        with mock.patch.dict(cli.PASS_THROUGH, {"developer": "tests.unit.doctor.test_doctor:fake_handler"}):
            self.assertEqual(cli.main(["developer", "sqlite-planner", "--out-dir", "d"]), 7)   # its own parser: argv
        self.assertEqual(seen, ["sqlite-planner", ["sqlite-planner", "--out-dir", "d"]])
        err = io.StringIO()
        with mock.patch.dict(cli.HANDLERS, {"bugs": "swefuzz.no_such_module:main"}), redirect_stderr(err):
            self.assertEqual(cli.main(["bugs", "m"]), 2)
        self.assertIn("is not available", err.getvalue())
        with redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["rounds", "--agent", "sonnet", "--backend", "subscription"]), 2)

    def test_a_non_editable_install_fails_fast(self):
        """The package without its clone (pip install . copies swefuzz/ only): one line naming the fix."""
        err = io.StringIO()
        with mock.patch.object(cli, "ROOT", self.tmp / "site-packages"), redirect_stderr(err):
            self.assertEqual(cli.main(["doctor"]), 2)
        self.assertIn("install from a clone with `pip install -e .` (editable only", err.getvalue())

    def test_python_dash_m(self):
        r = subprocess.run([PY, "-m", "swefuzz", "--help"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        self.assertIn("swefuzz doctor", r.stdout)


SEEN: list = []


def fake_handler(args):
    SEEN.append(args if isinstance(args, list) else args.module)
    return 7
