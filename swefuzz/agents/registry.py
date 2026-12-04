"""The model registry: the only place model ids, agent CLIs, efforts and list prices live.

One row per agent of the paper (`--agent` takes its key). `ids` maps each backend the agent runs on (`auth.BACKENDS`) to the id the CLI is given there; an agent/backend pair not in the table stops the run, as does an id
the price table does not know (F-48: the cost of every round is its tokens times the list price of the exact id).

Prices are USD per million tokens: input, output, cache write (5-minute TTL), cache write (1-hour TTL), cache read:
the list prices the paper's costs use (Anthropic, OpenAI, xAI, Z.ai, MiniMax; Kimi K3 at its AWS Price List rows).
Every cost is at list price, whatever the backend bills.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# agent CLIs and their pins (docker/env.lock keys; versions as the paper ran them)
CLIS = {
    "claude-code": {"version": "2.1.286", "lock": "CLAUDE"},
    "codex": {"version": "0.162.1", "lock": "CODEX"},
    "kimi": {"version": "2.2.0", "lock": "KIMI_CODE"},
    "grok": {"version": "1.0.70", "lock": "GROK_BUILD"},
}

PRICES: dict[str, tuple[float, float, float, float, float]] = {
    "claude-opus-5-5": (4.0, 20.0, 5.00, 8.0, 0.20),
    "claude-sonnet-5-5": (2.0, 10.0, 2.50, 4.0, 0.20),
    # Claude Code sends its background requests (titles, summaries) to Haiku (on Bedrock: BEDROCK_SMALL_MODEL); their
    # tokens are in the session's modelUsage, so a round's cost includes them at this price (records.py)
    "claude-haiku-4-5": (1.0, 5.0, 1.25, 2.0, 0.10),
    "gpt-6.1-sol": (2.00, 10.00, 2.50, 2.50, 0.10),
    "gpt-6-luna": (0.10, 0.50, 0.10, 0.10, 0.01),
    "glm-5.3": (1.4, 4.4, 1.4, 1.4, 0.26),
    "minimax-m3": (0.30, 1.20, 0.30, 0.30, 0.06),
    "kimi-k3": (3.00, 15.00, 3.75, 3.75, 0.30),
    "grok-4.7": (2.0, 6.0, 2.0, 2.0, 0.50),
}
# ids as trajectories spell them -> price row. Explicit: no prefix or suffix guessing.
ALIASES: dict[str, str] = {
    "claude-haiku-4-5-20251001": "claude-haiku-4-5",
    "us.anthropic.claude-opus-5-5": "claude-opus-5-5",
    "us.anthropic.claude-sonnet-5-5": "claude-sonnet-5-5",
    "us.anthropic.claude-haiku-4-5-20251001-v1:0": "claude-haiku-4-5",
    "us.openai.gpt-6.1-sol": "gpt-6.1-sol",
    "us.openai.gpt-6-luna": "gpt-6-luna",
    "us.moonshotai.kimi-k3": "kimi-k3",
    "MiniMax-M3": "minimax-m3",
}
# Claude Code's background model (titles, summaries) on Bedrock
BEDROCK_SMALL_MODEL = "us.anthropic.claude-haiku-4-5-20251001-v1:0"


@dataclass(frozen=True)
class ModelSpec:
    key: str
    cli: str
    ids: dict[str, str]
    effort: str
    price: tuple[float, ...]
    model: str = ""                      # the canonical id run.json records (the price row)

    def id_for(self, backend: str) -> str:
        """The id the CLI gets on this backend; SystemExit for a backend the agent does not run on."""
        if backend not in self.ids:
            raise SystemExit(f"agent {self.key!r} has no model id on backend {backend!r} (it runs on "
                             f"{', '.join(self.ids)}; swefuzz/agents/registry.py)")
        return self.ids[backend]


def _spec(key, cli, model, ids, effort="high") -> ModelSpec:
    return ModelSpec(key=key, cli=cli, ids=ids, effort=effort, price=PRICES[model], model=model)


MODELS: dict[str, ModelSpec] = {s.key: s for s in (
    _spec("sol", "codex", "gpt-6.1-sol",
          {"bedrock": "us.openai.gpt-6.1-sol", "chatgpt": "gpt-6.1-sol", "openai": "gpt-6.1-sol"}),
    _spec("luna", "codex", "gpt-6-luna",
          {"chatgpt": "gpt-6-luna", "bedrock": "us.openai.gpt-6-luna", "openai": "gpt-6-luna"}),
    _spec("opus", "claude-code", "claude-opus-5-5",
          {"bedrock": "us.anthropic.claude-opus-5-5", "anthropic": "claude-opus-5-5",
           "subscription": "claude-opus-5-5"}),
    _spec("sonnet", "claude-code", "claude-sonnet-5-5",
          {"subscription": "claude-sonnet-5-5", "anthropic": "claude-sonnet-5-5",
           "bedrock": "us.anthropic.claude-sonnet-5-5"}),
    _spec("glm", "claude-code", "glm-5.3", {"gateway": "glm-5.3", "zai": "glm-5.3"}),
    _spec("minimax", "claude-code", "minimax-m3", {"gateway": "minimax-m3", "minimax": "MiniMax-M3"}),
    # effort max: Kimi Code 2.2.0 has no effort flag and runs K3 at its maximum, as the paper states
    _spec("kimi", "kimi", "kimi-k3", {"bedrock": "us.moonshotai.kimi-k3", "moonshot": "kimi-k3"}, effort="max"),
    _spec("grok", "grok", "grok-4.7", {"gateway": "grok-4.7", "xai": "grok-4.7"}),
)}


class UnknownModelError(KeyError):
    pass


def get(key: str) -> ModelSpec:
    try:
        return MODELS[key]
    except KeyError:
        raise SystemExit(f"--agent {key!r}: use one of {', '.join(MODELS)}") from None


def price_key(model_id: str) -> str:
    """The price row of an id as a trajectory spells it; UnknownModelError for an unpriced one."""
    key = ALIASES.get(str(model_id), str(model_id))
    if key not in PRICES:
        raise UnknownModelError(f"model id {model_id!r} has no price; add it to PRICES (or ALIASES) in "
                                f"swefuzz/agents/registry.py")
    return key


def prices(model_id: str) -> tuple[float, float, float, float, float]:
    return PRICES[price_key(model_id)]


def is_priced(model_id: str) -> bool:
    return ALIASES.get(str(model_id), str(model_id)) in PRICES


def runner_id(spec: ModelSpec) -> str:
    """A default run id: <key>-<effort> (path-safe)."""
    return re.sub(r"[^A-Za-z0-9._-]", "", f"{spec.key}-{spec.effort}")
