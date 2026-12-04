"""auth.resolve for every row of the credentials table: the variable names forwarded, the egress hosts, the proxy, masking, the
sources (environment over .env), file modes, conflicts (ANTHROPIC_API_KEY with the subscription backend), the ChatGPT
token's expiry, and that no value is ever in the session's docker argv. Fake values only."""
import base64
import json
import os
import time
from pathlib import Path

from tests.helpers import TmpCase
from swefuzz import auth
from swefuzz.agents import registry
from swefuzz.auth import AuthError, resolve

KEY = "sk-test-0123456789abcdef"
AK, SK = "AKIDEXAMPLE0000", "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY"


def jwt(exp: float) -> str:
    b = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")  # noqa
    return f"{b({'alg': 'none'})}.{b({'exp': exp})}.sig"


class Resolve(TmpCase):
    def r(self, agent, backend, env=None, dotenv=None, **kw):
        return resolve(agent, backend, dotenv or self.tmp / "none.env", environ=env or {}, **kw)

    def test_every_row(self):
        aws = {"AWS_REGION": "us-east-1", "AWS_ACCESS_KEY_ID": AK, "AWS_SECRET_ACCESS_KEY": SK}
        auth_json = self.tmp / "auth.json"
        auth_json.write_text(json.dumps({"auth_mode": "chatgpt", "tokens": {
            "access_token": jwt(time.time() + 6 * 3600), "refresh_token": "ref-token-0000-not-a-token"}}))
        auth_json.chmod(0o600)
        rows = [  # agent, backend, env, names, egress, proxy mode
            ("sonnet", "anthropic", {"ANTHROPIC_API_KEY": KEY}, ["ANTHROPIC_API_KEY"], ["api.anthropic.com"], None),
            ("sonnet", "subscription", {"CLAUDE_CODE_OAUTH_TOKEN": KEY}, ["CLAUDE_CODE_OAUTH_TOKEN"],
             ["api.anthropic.com"], None),
            ("opus", "bedrock", aws, ["ANTHROPIC_DEFAULT_HAIKU_MODEL", "ANTHROPIC_SMALL_FAST_MODEL",
                                      "AWS_ACCESS_KEY_ID", "AWS_REGION", "AWS_SECRET_ACCESS_KEY",
                                      "CLAUDE_CODE_USE_BEDROCK"], ["bedrock-runtime.us-east-1.amazonaws.com"], None),
            ("glm", "gateway", {"ANTHROPIC_BASE_URL": "https://gw.example/anthropic", "ANTHROPIC_AUTH_TOKEN": KEY},
             ["ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", *auth.CLAUDE_ALIAS_VARS], ["gw.example"], None),
            ("glm", "zai", {"ZAI_API_KEY": KEY}, ["ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "API_TIMEOUT_MS",
                                                  *auth.CLAUDE_ALIAS_VARS], ["api.z.ai"], None),
            ("minimax", "minimax", {"MINIMAX_API_KEY": KEY}, ["ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
                                                              *auth.CLAUDE_ALIAS_VARS], ["api.minimax.io"], None),
            ("sol", "bedrock", aws, ["AWS_ACCESS_KEY_ID", "AWS_REGION", "AWS_SECRET_ACCESS_KEY"],
             ["bedrock-runtime.us-east-1.amazonaws.com"], "sigv4"),
            ("sol", "openai", {"OPENAI_API_KEY": KEY}, ["OPENAI_API_KEY"], ["api.openai.com"], None),
            ("luna", "chatgpt", {"CODEX_AUTH_JSON": str(auth_json)}, ["CODEX_CHATGPT_AUTH"],
             ["chatgpt.com", "auth.openai.com"], None),
            ("kimi", "bedrock", aws, ["AWS_ACCESS_KEY_ID", "AWS_REGION", "AWS_SECRET_ACCESS_KEY"],
             ["bedrock-runtime.us-east-1.amazonaws.com"], "sigv4"),
            ("kimi", "moonshot", {"KIMI_MODEL_API_KEY": KEY}, ["SWEFUZZ_GATEWAY_KEY"], ["api.moonshot.ai"], "bearer"),
            ("grok", "gateway", {"GATEWAY_BASE_URL": "https://gw.example/v1", "GATEWAY_API_KEY": KEY},
             ["SWEFUZZ_GATEWAY_KEY"], ["gw.example"], "bearer"),
            ("grok", "xai", {"XAI_API_KEY": KEY}, ["SWEFUZZ_GATEWAY_KEY"], ["api.x.ai"], "bearer"),
        ]
        covered = set()
        for agent, backend, env, names, egress, proxy in rows:
            with self.subTest(agent=agent, backend=backend):
                c = self.r(agent, backend, env)
                covered.add((registry.get(agent).cli, backend))
                self.assertEqual(sorted(c.names), sorted(names))
                self.assertEqual(c.egress, egress)
                self.assertEqual(c.proxy.get("mode"), proxy)
                for s in c.secrets:
                    self.assertNotIn(s, c.source)               # masked
                self.assertTrue(c.secrets)
        self.assertEqual(covered, {(cli, b) for cli, bs in auth.BACKENDS.items() for b in bs})   # every row

    def test_gateway_points_claude_codes_alias_models_at_the_round_model(self):
        """The GLM/MiniMax rounds: Claude Code's background, subagent and alias models are the gateway model."""
        c = self.r("minimax", "gateway", {"ANTHROPIC_BASE_URL": "https://gw.example", "ANTHROPIC_API_KEY": KEY})
        self.assertEqual({c.env[n] for n in auth.CLAUDE_ALIAS_VARS}, {"minimax-m3"})
        self.assertIn("ANTHROPIC_API_KEY", c.names)                # the paper's gateway took an x-api-key

    def test_bearer_upstreams(self):
        self.assertEqual(self.r("grok", "gateway", {"GATEWAY_BASE_URL": "https://gw.example/v1",
                                                     "GATEWAY_API_KEY": KEY}).proxy["upstream"], "https://gw.example")
        self.assertEqual(self.r("kimi", "moonshot", {"KIMI_MODEL_API_KEY": KEY}).proxy["upstream"],
                         "https://api.moonshot.ai")

    def test_subscription_refuses_a_variable_that_outranks_the_token(self):
        for bad in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK"):
            with self.subTest(bad), self.assertRaises(AuthError) as cm:
                self.r("sonnet", "subscription", {"CLAUDE_CODE_OAUTH_TOKEN": KEY, bad: KEY})
            self.assertIn("outranks the OAuth token", str(cm.exception))

    def test_missing_short_or_spaced_keys_name_the_variable(self):
        with self.assertRaises(AuthError) as cm:
            self.r("sonnet", "subscription", {})
        self.assertIn("CLAUDE_CODE_OAUTH_TOKEN is not set", str(cm.exception))
        for v in ("short", "has space 0123456789"):
            with self.subTest(v), self.assertRaises(AuthError):
                self.r("sonnet", "anthropic", {"ANTHROPIC_API_KEY": v})
        with self.assertRaises(AuthError) as cm:
            self.r("opus", "bedrock", {"AWS_ACCESS_KEY_ID": AK, "AWS_SECRET_ACCESS_KEY": SK})
        self.assertIn("AWS_REGION", str(cm.exception))

    def test_codex_on_openai_names_the_documented_key(self):
        """Neither key set: the error names OPENAI_API_KEY (the README's); CODEX_API_KEY alone is still read."""
        with self.assertRaises(AuthError) as cm:
            self.r("sol", "openai", {})
        self.assertIn("OPENAI_API_KEY is not set", str(cm.exception))
        self.assertEqual(self.r("sol", "openai", {"CODEX_API_KEY": KEY}).env, {"OPENAI_API_KEY": KEY})
        self.assertIn("OPENAI_API_KEY=", self.r("sol", "openai", {"OPENAI_API_KEY": KEY, "CODEX_API_KEY": KEY}).source)

    def test_dotenv_mode_and_precedence(self):
        f = self.tmp / ".env"
        f.write_text(f"# comment\nexport ANTHROPIC_API_KEY='{KEY}'\nOPENAI_API_KEY=\n")
        f.chmod(0o644)
        with self.assertRaises(AuthError) as cm:
            self.r("sonnet", "anthropic", dotenv=f)
        self.assertIn("chmod 600", str(cm.exception))
        f.chmod(0o600)
        c = self.r("sonnet", "anthropic", dotenv=f)
        self.assertEqual(c.env["ANTHROPIC_API_KEY"], KEY)
        self.assertTrue(c.source.endswith("(.env)"))
        other = "sk-shell-0123456789abcdef"
        c = self.r("sonnet", "anthropic", {"ANTHROPIC_API_KEY": other}, dotenv=f)     # the shell overrides .env
        self.assertEqual((c.env["ANTHROPIC_API_KEY"], c.source.endswith("(environment)")), (other, True))
        self.assertEqual(auth.mask(KEY), "sk-test-01...cdef")

    def test_chatgpt_auth_json_checks(self):
        f = self.tmp / "auth.json"
        f.write_text(json.dumps({"tokens": {"access_token": jwt(time.time() + 3600), "refresh_token": "r" * 20}}))
        f.chmod(0o644)
        with self.assertRaises(AuthError) as cm:
            self.r("sol", "chatgpt", {"CODEX_AUTH_JSON": str(f)})
        self.assertIn("readable by others", str(cm.exception))
        f.chmod(0o600)
        with self.assertRaises(AuthError) as cm:                  # F-47: expiring within 3 h: refused at launch
            self.r("sol", "chatgpt", {"CODEX_AUTH_JSON": str(f)})
        self.assertIn("under 3 h", str(cm.exception))
        c = self.r("sol", "chatgpt", {"CODEX_AUTH_JSON": str(f)}, check_exp=False)   # redaction after: no check
        self.assertIn("r" * 20, c.secrets)
        f.write_text(json.dumps({"auth_mode": "apikey", "tokens": {"access_token": jwt(time.time() + 9e4),
                                                                   "refresh_token": "r" * 20}}))
        with self.assertRaises(AuthError):
            self.r("sol", "chatgpt", {"CODEX_AUTH_JSON": str(f)})

    def test_aws_profile(self):
        aws = self.tmp / "aws"
        aws.mkdir()
        (aws / "credentials").write_text(f"[lab]\naws_access_key_id = {AK}\naws_secret_access_key = {SK}\n")
        env = {"AWS_REGION": "us-east-1", "AWS_PROFILE": "lab", "AWS_CONFIG_DIR": str(aws)}
        c = self.r("opus", "bedrock", env)                          # Claude Code: ~/.aws mounted read-only
        self.assertEqual(c.files, [(aws, "~/.aws")])
        self.assertIn("AWS_PROFILE", c.names)
        self.assertNotIn("AWS_SECRET_ACCESS_KEY", c.names)
        c = self.r("sol", "bedrock", env)                           # the proxy signs: the profile's static keys
        self.assertEqual((c.env["AWS_ACCESS_KEY_ID"], c.files), (AK, []))
        with self.assertRaises(AuthError):
            self.r("sol", "bedrock", {**env, "AWS_PROFILE": "sso-only"})

    def test_wrong_pairs_are_refused(self):
        for agent, backend in (("sol", "subscription"), ("sonnet", "chatgpt"), ("grok", "bedrock"), ("x", "y")):
            with self.subTest(agent=agent, backend=backend), self.assertRaises(AuthError):
                self.r(agent, backend, {"ANTHROPIC_API_KEY": KEY})


class NoSecretInArgv(TmpCase):
    """The session's docker argv carries names only (F-47); a value in it is refused."""

    def test_names_only(self):
        from swefuzz.sandbox import Sandbox
        repo, suite, build, run_dir, tmp = (self.tmp / d for d in ("repo", "suite", "build", "run", "tmp"))
        for d in (repo, suite, build, run_dir, tmp):
            d.mkdir()
        c = resolve("sonnet", "subscription", self.tmp / "none", environ={"CLAUDE_CODE_OAUTH_TOKEN": KEY})
        argv = Sandbox().session_argv(["claude", "-p", "task"], repo=repo, suite=suite, build=build, run_dir=run_dir,
                                      tmp=tmp, env={"PATH": "/usr/bin"}, creds=c, cpus=4, memory="8g", name="s")
        self.assertNotIn(KEY, " ".join(argv))
        i = argv.index("CLAUDE_CODE_OAUTH_TOKEN")
        self.assertEqual(argv[i - 1], "-e")
        self.assertIn("SANDBOX_ALLOW_DOMAINS=api.anthropic.com", argv)
        with self.assertRaises(RuntimeError):                       # a value on the command line: refused
            Sandbox().session_argv(["claude", "-p", KEY], repo=repo, suite=suite, build=build, run_dir=run_dir,
                                   tmp=tmp, env={}, creds=c, cpus=4, memory="8g", name="s")
