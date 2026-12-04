"""Credentials: resolve (agent CLI, backend) to what a session container gets (README "Credentials").

Values come from the process environment, else from `.env` (mode 600; the shell overrides it); never from argv.
`resolve()` returns the variable *names* the session gets with `docker run -e NAME` (an allowlist per CLI and
backend; the values live only in the docker child's environment), the egress hosts the firewall opens, files to mount
read-only (`~/.aws` for a profile), the secret values to scan the session's files for afterwards, and a masked
description of the source for `doctor` and run.json.

The agent CLIs that cannot sign or that need the harness's call gate (Codex on Bedrock, Kimi Code, Grok Build) talk to
an in-session proxy (`agents/proxy.py`); the proxy alone gets the provider's credentials, the CLI a dummy key.
"""
from __future__ import annotations

import base64
import configparser
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from swefuzz.agents.registry import BEDROCK_SMALL_MODEL

# backends per agent CLI (registry.MODELS[*].ids keys are a subset)
BACKENDS = {
    "claude-code": ("anthropic", "subscription", "bedrock", "gateway", "zai", "minimax"),
    "codex": ("bedrock", "openai", "chatgpt"),
    "kimi": ("bedrock", "moonshot"),
    "grok": ("gateway", "xai"),
}
# the vendors' documented Anthropic-compatible endpoints (Claude Code with GLM / MiniMax)
PRESETS = {
    "zai": {"base_url": "https://api.z.ai/api/anthropic", "key": "ZAI_API_KEY", "extra": {"API_TIMEOUT_MS": "3000000"}},
    "minimax": {"base_url": "https://api.minimax.io/anthropic", "key": "MINIMAX_API_KEY", "extra": {}},
}
DEFAULT_BASE = {"moonshot": "https://api.moonshot.ai/v1", "xai": "https://api.x.ai/v1"}
# Claude Code: the models it would otherwise ask the provider for besides --model (titles, subagents, aliases); on a
# gateway they are the round's model itself (the GLM and MiniMax rounds did this)
CLAUDE_ALIAS_VARS = ("ANTHROPIC_SMALL_FAST_MODEL", "ANTHROPIC_DEFAULT_HAIKU_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL",
                     "ANTHROPIC_DEFAULT_OPUS_MODEL", "CLAUDE_CODE_SUBAGENT_MODEL")
# Claude Code reads these before an OAuth token (Claude Code's documented precedence): set with `subscription` they win
OUTRANK_OAUTH = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX",
                 "CLAUDE_CODE_USE_FOUNDRY")
AWS_KEYS = ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN")
GATEWAY_KEY_VAR = "SWEFUZZ_GATEWAY_KEY"     # the proxy's bearer key in a Kimi (moonshot) or Grok session
CHATGPT_AUTH_VAR = "CODEX_CHATGPT_AUTH"     # the ChatGPT sign-in as one JSON line (the Codex driver writes auth.json)
CHATGPT_MIN_LEFT_S = 3 * 3600               # a 2-hour session and a margin before the access token needs a refresh
CHATGPT_TOKENS = ("access_token", "refresh_token", "id_token")
MIN_KEY = 12


class AuthError(SystemExit):
    """A credential missing, unsafe or in conflict: the message names the variable."""


@dataclass
class Credentials:
    names: list[str]                       # forwarded with -e NAME; values in `env`
    env: dict[str, str]                    # NAME -> value, for the docker child's environment only
    files: list[tuple[Path, str]]          # (host path, container path), mounted read-only
    egress: list[str]                      # hosts the session may reach on 443
    secrets: list[str]                     # values scanned for and redacted after the session
    source: str                            # masked, for doctor and run.json
    agent: str = ""
    backend: str = ""
    proxy: dict = field(default_factory=dict)   # the in-session proxy: {"mode": "sigv4"|"bearer", "upstream": URL}


def mask(v: str) -> str:
    v = str(v)
    return f"{v[:10]}...{v[-4:]}" if len(v) > 16 else "*" * len(v)


def read_dotenv(path: Path | None) -> dict[str, str]:
    """KEY=VALUE lines of `.env` (comments, `export`, quotes); refused when others may read it."""
    if path is None or not Path(path).is_file():
        return {}
    p = Path(path)
    if p.stat().st_mode & 0o077:
        raise AuthError(f"{p} is readable by others: chmod 600 {p}")
    out = {}
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.removeprefix("export ").partition("=")
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        elif " #" in v:
            v = v.split(" #", 1)[0].strip()
        if v:
            out[k.strip()] = v
    return out


def default_dotenv() -> Path:
    return Path(os.environ.get("SWEFUZZ_DOTENV") or Path(__file__).resolve().parent.parent / ".env")


class _Vars:
    """Variables from the environment over `.env`, each remembered with where it came from."""

    def __init__(self, dotenv: Path | None, environ: dict[str, str] | None = None):
        self.environ = dict(os.environ if environ is None else environ)
        self.file = read_dotenv(dotenv)
        self.dotenv = dotenv

    def get(self, name: str) -> str | None:
        return self.environ.get(name) or self.file.get(name) or None

    def where(self, name: str) -> str:
        return "environment" if self.environ.get(name) else ".env"

    def key(self, name: str) -> str:
        v = self.get(name)
        if not v:
            raise AuthError(f"{name} is not set (in the environment or {self.dotenv or '.env'})")
        if len(v) < MIN_KEY or any(c.isspace() for c in v):
            raise AuthError(f"{name}: want the key alone, at least {MIN_KEY} characters, no whitespace")
        return v

    def shown(self, name: str) -> str:
        return f"{name}={mask(self.get(name) or '')} ({self.where(name)})"


def _host(url: str) -> str:
    h = urlsplit(url).hostname
    if not h or urlsplit(url).scheme != "https":
        raise AuthError(f"{url!r}: want an https:// URL")
    return h


def jwt_exp(token: str) -> float | None:
    """A JWT's exp (its payload read, the signature not checked), or None when it is no JWT with one."""
    try:
        body = token.split(".")[1]
        v = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))).get("exp")
        return float(v) if isinstance(v, (int, float)) else None
    except (IndexError, ValueError, AttributeError, TypeError):
        return None


def chatgpt_auth(path: Path, check_exp: bool = True) -> str:
    """A `codex login` auth.json as one compact JSON line: refused when others can read it, when it is no ChatGPT
    sign-in, or (at a launch) when its access token expires within CHATGPT_MIN_LEFT_S: a session must not refresh it
    (parallel refreshes can revoke the sign-in, F-47)."""
    f = Path(path).expanduser()
    try:
        if f.stat().st_mode & 0o077:
            raise AuthError(f"{f} is readable by others: chmod 600 it")
        d = json.loads(f.read_text())
    except OSError:
        raise AuthError(f"CODEX_AUTH_JSON: no ChatGPT sign-in at {f}: run `codex login --device-auth`") from None
    except ValueError as e:
        raise AuthError(f"{f}: not JSON ({e})") from None
    t = d.get("tokens") if isinstance(d, dict) else None
    if not isinstance(t, dict) or not all(isinstance(t.get(k), str) and t[k] for k in ("access_token", "refresh_token")):
        raise AuthError(f"{f}: no ChatGPT tokens (tokens.access_token, refresh_token): `codex login` with ChatGPT")
    if d.get("auth_mode") not in (None, "chatgpt"):
        raise AuthError(f"{f}: auth_mode {d.get('auth_mode')!r}: the chatgpt backend runs on a ChatGPT sign-in only")
    exp = jwt_exp(t["access_token"])
    if check_exp and (exp is None or exp - time.time() < CHATGPT_MIN_LEFT_S):
        when = "unknown" if exp is None else time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(exp))
        raise AuthError(f"{f}: the ChatGPT access token expires {when}, under {CHATGPT_MIN_LEFT_S // 3600} h from "
                        "now: refresh the sign-in on the host (`codex login`), then rerun")
    return json.dumps(dict(d, OPENAI_API_KEY=None), separators=(",", ":"))


def _aws(v: _Vars, *, sigv4_only: bool) -> tuple[dict[str, str], list[tuple[Path, str]], str]:
    """AWS credentials for Bedrock: keys from the environment / .env, else a profile (Claude Code reads ~/.aws itself;
    for a proxy the profile's static keys are read on the host), else AWS_BEARER_TOKEN_BEDROCK (Claude Code only).
    Returns (env, files, shown)."""
    region = v.get("AWS_REGION") or v.get("AWS_DEFAULT_REGION")
    if not region:
        raise AuthError("AWS_REGION is not set (the Bedrock region, e.g. us-east-1)")
    env = {"AWS_REGION": region}
    if v.get("AWS_ACCESS_KEY_ID") or v.get("AWS_SECRET_ACCESS_KEY"):
        for k in AWS_KEYS[:2]:
            env[k] = v.key(k)
        if v.get("AWS_SESSION_TOKEN"):
            env["AWS_SESSION_TOKEN"] = v.get("AWS_SESSION_TOKEN")
        return env, [], v.shown("AWS_ACCESS_KEY_ID")
    if v.get("AWS_PROFILE"):
        prof = v.get("AWS_PROFILE")
        aws = Path(v.get("AWS_CONFIG_DIR") or "~/.aws").expanduser()
        if sigv4_only:                      # the proxy signs: the profile's static keys, read here
            c = configparser.ConfigParser()
            c.read(aws / "credentials")
            if prof not in c or not c[prof].get("aws_access_key_id"):
                raise AuthError(f"AWS_PROFILE={prof}: no static keys in {aws}/credentials (an SSO or role profile "
                                "works for Claude Code only; export AWS_ACCESS_KEY_ID/SECRET/SESSION_TOKEN instead)")
            env.update(AWS_ACCESS_KEY_ID=c[prof]["aws_access_key_id"],
                       AWS_SECRET_ACCESS_KEY=c[prof]["aws_secret_access_key"])
            if c[prof].get("aws_session_token"):
                env["AWS_SESSION_TOKEN"] = c[prof]["aws_session_token"]
            return env, [], f"AWS_PROFILE={prof} ({v.where('AWS_PROFILE')}, keys from {aws}/credentials)"
        if not aws.is_dir():
            raise AuthError(f"AWS_PROFILE={prof} but no {aws}")
        env["AWS_PROFILE"] = prof
        return env, [(aws, "~/.aws")], f"AWS_PROFILE={prof} ({v.where('AWS_PROFILE')}, {aws} read-only)"
    if v.get("AWS_BEARER_TOKEN_BEDROCK") and not sigv4_only:
        env["AWS_BEARER_TOKEN_BEDROCK"] = v.key("AWS_BEARER_TOKEN_BEDROCK")
        return env, [], v.shown("AWS_BEARER_TOKEN_BEDROCK")
    raise AuthError("no AWS credentials: set AWS_ACCESS_KEY_ID + AWS_SECRET_ACCESS_KEY (+ AWS_SESSION_TOKEN), or "
                    "AWS_PROFILE" + ("" if sigv4_only else ", or AWS_BEARER_TOKEN_BEDROCK"))


def _done(agent, backend, env: dict, egress: list[str], secrets: list[str], shown: str, files=(), proxy=None,
          settings: dict | None = None) -> Credentials:
    """settings: non-secret variables the session needs too; they are forwarded by name as well."""
    full = {**env, **(settings or {})}
    return Credentials(names=sorted(full), env=full, files=list(files), egress=egress,
                       secrets=[s for s in secrets if s and len(s) >= MIN_KEY], source=shown, agent=agent,
                       backend=backend, proxy=proxy or {})


def resolve(agent: str, backend: str, dotenv: Path | None = None, *, model_id: str | None = None,
            check_exp: bool = True, environ: dict[str, str] | None = None) -> Credentials:
    """agent: a registry key (sol, opus, ...) or a CLI name (claude-code, codex, kimi, grok). model_id: the id the
    CLI runs (gateway backends point Claude Code's alias models at it). check_exp: the ChatGPT expiry check (at a
    launch, not when redacting after the session)."""
    from swefuzz.agents import registry
    cli = registry.MODELS[agent].cli if agent in registry.MODELS else agent
    if cli not in BACKENDS:
        raise AuthError(f"unknown agent {agent!r}")
    if backend not in BACKENDS[cli]:
        raise AuthError(f"{cli} runs on {', '.join(BACKENDS[cli])}, not {backend!r}")
    if model_id is None and agent in registry.MODELS:
        model_id = registry.MODELS[agent].ids.get(backend)
    v = _Vars(default_dotenv() if dotenv is None else dotenv, environ)

    if cli == "claude-code":
        if backend == "anthropic":
            k = v.key("ANTHROPIC_API_KEY")
            return _done(cli, backend, {"ANTHROPIC_API_KEY": k}, ["api.anthropic.com"], [k],
                         v.shown("ANTHROPIC_API_KEY"))
        if backend == "subscription":
            bad = [n for n in OUTRANK_OAUTH if v.get(n)]
            if bad:
                raise AuthError(f"{', '.join(bad)} set ({v.where(bad[0])}) while --backend subscription: it outranks "
                                "the OAuth token in Claude Code; unset it")
            k = v.key("CLAUDE_CODE_OAUTH_TOKEN")
            return _done(cli, backend, {"CLAUDE_CODE_OAUTH_TOKEN": k}, ["api.anthropic.com"], [k],
                         v.shown("CLAUDE_CODE_OAUTH_TOKEN"))
        if backend == "bedrock":
            env, files, shown = _aws(v, sigv4_only=False)
            settings = {"CLAUDE_CODE_USE_BEDROCK": "1", "ANTHROPIC_SMALL_FAST_MODEL": BEDROCK_SMALL_MODEL,
                        "ANTHROPIC_DEFAULT_HAIKU_MODEL": BEDROCK_SMALL_MODEL}
            return _done(cli, backend, env, [f"bedrock-runtime.{env['AWS_REGION']}.amazonaws.com"],
                         [env.get(k, "") for k in (*AWS_KEYS, "AWS_BEARER_TOKEN_BEDROCK")], shown, files,
                         settings=settings)
        # gateway, zai, minimax: an Anthropic-compatible endpoint; the alias models are the round's model
        if backend == "gateway":
            base = v.get("ANTHROPIC_BASE_URL")
            if not base:
                raise AuthError("ANTHROPIC_BASE_URL is not set (the gateway's Anthropic-compatible URL)")
            name = "ANTHROPIC_AUTH_TOKEN" if v.get("ANTHROPIC_AUTH_TOKEN") else "ANTHROPIC_API_KEY"
            k = v.key(name)
            env, shown, extra = {name: k}, v.shown(name), {}
        else:
            p = PRESETS[backend]
            base, k = p["base_url"], v.key(p["key"])
            env, shown, extra = {"ANTHROPIC_AUTH_TOKEN": k}, v.shown(p["key"]), p["extra"]
        settings = {"ANTHROPIC_BASE_URL": base, **extra, **{n: model_id for n in CLAUDE_ALIAS_VARS if model_id}}
        return _done(cli, backend, env, [_host(base)], [k], shown, settings=settings)

    if cli == "codex":
        if backend == "bedrock":
            env, _files, shown = _aws(v, sigv4_only=True)
            return _done(cli, backend, env, [f"bedrock-runtime.{env['AWS_REGION']}.amazonaws.com"],
                         [env.get(k, "") for k in AWS_KEYS], shown,
                         proxy={"mode": "sigv4", "upstream": f"https://bedrock-runtime.{env['AWS_REGION']}.amazonaws.com"})
        if backend == "openai":
            name = "CODEX_API_KEY" if v.get("CODEX_API_KEY") and not v.get("OPENAI_API_KEY") else "OPENAI_API_KEY"
            k = v.key(name)
            return _done(cli, backend, {"OPENAI_API_KEY": k}, ["api.openai.com"], [k], v.shown(name))
        path = v.get("CODEX_AUTH_JSON")
        if not path:
            raise AuthError("CODEX_AUTH_JSON is not set (the path of a `codex login --device-auth` auth.json)")
        line = chatgpt_auth(Path(path), check_exp)
        t = json.loads(line).get("tokens") or {}
        secrets = [line, *(t[k] for k in CHATGPT_TOKENS if isinstance(t.get(k), str))]
        exp = jwt_exp(t.get("access_token", ""))
        left = f", access token {max(0, (exp or 0) - time.time()) / 3600:.1f} h left" if exp else ""
        return _done(cli, backend, {CHATGPT_AUTH_VAR: line}, ["chatgpt.com", "auth.openai.com"], secrets,
                     f"CODEX_AUTH_JSON={path} ({v.where('CODEX_AUTH_JSON')}{left})")

    # kimi and grok: always behind the proxy (the call gate and the usage record)
    if backend == "bedrock":
        env, _files, shown = _aws(v, sigv4_only=True)
        return _done(cli, backend, env, [f"bedrock-runtime.{env['AWS_REGION']}.amazonaws.com"],
                     [env.get(k, "") for k in AWS_KEYS], shown,
                     proxy={"mode": "sigv4", "upstream": f"https://bedrock-runtime.{env['AWS_REGION']}.amazonaws.com"})
    if backend == "moonshot":
        if v.get("KIMI_MODEL_NAME") and v.get("KIMI_MODEL_NAME") != model_id:
            raise AuthError(f"KIMI_MODEL_NAME={v.get('KIMI_MODEL_NAME')} is not the registry's {model_id}")
        if (v.get("KIMI_MODEL_PROVIDER_TYPE") or "openai") not in ("openai", "openai_legacy"):
            raise AuthError("KIMI_MODEL_PROVIDER_TYPE: the harness speaks OpenAI chat/completions only")
        key_name, base = "KIMI_MODEL_API_KEY", v.get("KIMI_MODEL_BASE_URL") or DEFAULT_BASE["moonshot"]
    elif backend == "gateway":
        key_name, base = "GATEWAY_API_KEY", v.get("GATEWAY_BASE_URL")
        if not base:
            raise AuthError("GATEWAY_BASE_URL is not set (the gateway's OpenAI-compatible base URL)")
    else:
        key_name, base = "XAI_API_KEY", v.get("GROK_XAI_API_BASE_URL") or DEFAULT_BASE["xai"]
    k = v.key(key_name)
    upstream = base.rstrip("/").removesuffix("/v1")      # the proxy maps /openai/v1/x to <upstream>/v1/x
    return _done(cli, backend, {GATEWAY_KEY_VAR: k}, [_host(base)], [k], v.shown(key_name),
                 proxy={"mode": "bearer", "upstream": upstream})
