"""Run records: run.json (`RunRecord`) and the per-round trajectory summary with its list-price cost (`Summary`;
prices from `agents/registry.py`).

RunRecord: what a run's rounds were made with, written at its first round and checked by every later one (F-36):
another model, effort, call cap, budget, CLI or CLI version is refused, those rounds belong in another run. The
harness commit is recorded (F-49), and the rounds the model provider ended (F-37).

Summary: a short readable summary.md of a Claude Code stream-json trajectory (every CLI's record is converted to
that shape). Cost = this invocation's tokens x the list price of the exact model id (F-48): tokens come from the
result event's modelUsage when it is this invocation's, else its usage, else the stream's per-message usage with the
output estimated; `cost_source` says which. An id without a price is an error: the summary says UNPRICED.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from swefuzz.agents.registry import ALIASES, PRICES

MAX_PLAN = 400
MAX_OUTPUT = 800
MAX_INPUT = 500
MODEL_PRICES = PRICES
MODEL_ALIASES = ALIASES
# Bedrock: the result's modelUsage is keyed by inference-profile id while the stream messages name the model; keys
# are renamed before the two are compared
BEDROCK_PROFILES = {p: m for p, m in ALIASES.items() if p.startswith("us.anthropic.")}


# ---------- the trajectory summary and its cost ----------
# Messages the CLI writes itself (API errors, usage-limit notices): no request, zero usage.
UNBILLED_MODELS = {"<synthetic>"}
USAGE_KEYS = ("input_tokens", "output_tokens", "cache_read_input_tokens",
              "cache_write_5m", "cache_write_1h", "cache_write_unsplit")


class UnknownModelError(KeyError):
    pass


def model_prices(model: Any) -> tuple[float, float, float, float, float]:
    key = MODEL_ALIASES.get(str(model), str(model))
    if key not in MODEL_PRICES:
        raise UnknownModelError(f"model id {model!r} has no price; add it to PRICES "
                                f"(or ALIASES) in swefuzz/agents/registry.py")
    return MODEL_PRICES[key]


def usd(prices: tuple[float, float, float, float, float], usage: dict[str, int]) -> float:
    """$ for one model's summed usage (USAGE_KEYS) at a row of MODEL_PRICES or BEDROCK_PRICES. Cache writes with no
    recorded TTL split (`cache_write_unsplit`) are priced at the 5-minute rate."""
    pi, po, p5, p1, pr = prices
    return (usage.get("input_tokens", 0) * pi + usage.get("output_tokens", 0) * po
            + (usage.get("cache_write_5m", 0) + usage.get("cache_write_unsplit", 0)) * p5
            + usage.get("cache_write_1h", 0) * p1
            + usage.get("cache_read_input_tokens", 0) * pr) / 1e6


def price_usage(model: Any, usage: dict[str, int]) -> float:
    """$ for one model's summed usage at its list price (MODEL_PRICES)."""
    return usd(model_prices(model), usage)


def _priced(model: Any) -> bool:
    return MODEL_ALIASES.get(str(model), str(model)) in MODEL_PRICES


def served_as_asked(per_model: dict[str, dict[str, int]], init_model: Any) -> tuple[dict[str, dict[str, int]], list]:
    """A gateway session only (its init model is a priced non-Claude id): a model name it answered with that has no
    price is priced as the model asked for (e.g. the gateway's grok-4.7 answers as grok-4.6-build). Claude sessions
    (Bedrock, subscription) are returned as they are."""
    asked = str(init_model or "")
    if not asked or "claude" in asked.lower() or not _priced(asked):
        return per_model, []
    out: dict[str, dict[str, int]] = {}
    served = []
    for m, u in per_model.items():
        k = m
        if not _priced(m) and "claude" not in str(m).lower() and not str(m).startswith("<"):
            k = asked
            served.append(str(m))
        acc = out.setdefault(k, dict.fromkeys(USAGE_KEYS, 0))
        for key in USAGE_KEYS:
            acc[key] += int(u.get(key) or 0)
    return (out, served) if served else (per_model, [])


def usage_by_model(events: list[dict[str, Any]], init_model: Any) -> dict[str, dict[str, int]]:
    """Token usage of this invocation's assistant messages, per model id (the
    fallback when the result event is missing or stale).

    Input side and cache-write TTLs are exact per message. Per-message
    `usage.output_tokens` is the count at message start (a few tokens) and no
    later event carries the final count, so output is estimated instead:
    thinking from the thinking_tokens events plus visible text/tool input at
    ~4 characters per token; the larger of the two counts is kept per model.
    A thinking_tokens event belongs to the next assistant message."""
    by_model: dict[str, Counter] = {}
    think: Counter = Counter()
    visible: Counter = Counter()
    seen_usage_ids: set[str] = set()
    seen_txt: set[str] = set()
    pending_think = 0
    last_model = None
    for e in events:
        etype = e.get("type")
        if etype == "system" and e.get("subtype") == "thinking_tokens":
            pending_think += int(e.get("estimated_tokens_delta") or 0)
            continue
        if etype != "assistant":
            continue
        msg = e.get("message") or {}
        model = msg.get("model") or init_model
        if model in UNBILLED_MODELS and not any(
                int(v or 0) for k, v in (msg.get("usage") or {}).items() if k.endswith("_tokens")):
            continue  # with usage it is counted, and has no price
        last_model = model
        if pending_think:
            think[model] += pending_think
            pending_think = 0
        mid = msg.get("id")
        for b in _blocks(msg):
            key = f"{mid}:{b.get('type')}:{len(str(b.get('text') or b.get('input') or ''))}"
            if key in seen_txt:
                continue
            seen_txt.add(key)
            if b.get("type") == "text":
                visible[model] += len(b.get("text") or "")
            elif b.get("type") == "tool_use":
                visible[model] += len(json.dumps(b.get("input") or {}, ensure_ascii=False))
        u = msg.get("usage") or {}
        if not isinstance(mid, str) or mid in seen_usage_ids or not u:
            continue
        seen_usage_ids.add(mid)
        c = by_model.setdefault(model, Counter())
        for k in ("input_tokens", "output_tokens", "cache_read_input_tokens"):
            c[k] += int(u.get(k) or 0)
        write = int(u.get("cache_creation_input_tokens") or 0)
        split = u.get("cache_creation")
        if isinstance(split, dict):
            w5 = int(split.get("ephemeral_5m_input_tokens") or 0)
            w1 = int(split.get("ephemeral_1h_input_tokens") or 0)
            c["cache_write_5m"] += w5
            c["cache_write_1h"] += w1
            write -= w5 + w1
        c["cache_write_unsplit"] += max(write, 0)
    if pending_think and (last_model or init_model):
        think[last_model or init_model] += pending_think
    out: dict[str, dict[str, int]] = {}
    for model in set(by_model) | set(think) | set(visible):
        c = by_model.get(model, Counter())
        c["output_tokens"] = max(c["output_tokens"], think[model] + visible[model] // 4)
        out[str(model)] = {k: int(c[k]) for k in USAGE_KEYS}
    return out


def _one_line(text: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", (text or "").strip())
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def _clip(text: str, limit: int) -> str:
    text = (text or "").rstrip()
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def _blocks(message: Any) -> list[dict[str, Any]]:
    if not isinstance(message, dict):
        return []
    content = message.get("content")
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    if isinstance(content, list):
        return [b for b in content if isinstance(b, dict)]
    return []


def _text_of(block: Any) -> str:
    """tool_result content is a string or a list of content blocks."""
    if isinstance(block, str):
        return block
    if isinstance(block, list):
        parts = []
        for b in block:
            if isinstance(b, dict):
                parts.append(str(b.get("text") or b.get("content") or ""))
            else:
                parts.append(str(b))
        return "\n".join(p for p in parts if p)
    if isinstance(block, dict):
        return str(block.get("text") or block.get("content") or "")
    return "" if block is None else str(block)


def _tool_line(name: str, tool_input: Any) -> str:
    """One readable line per tool call, whatever the tool."""
    if not isinstance(tool_input, dict):
        return _one_line(str(tool_input), MAX_INPUT)
    for key in ("command", "file_path", "pattern", "path", "prompt"):
        if key in tool_input:
            value = str(tool_input[key])
            if name in ("Write", "Edit") and key == "file_path":
                return f"{value}"
            return value
    return _one_line(json.dumps(tool_input, ensure_ascii=False), MAX_INPUT)


def _events(path: Path) -> list[dict[str, Any]]:
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def _head(path: Path, limit: int = 200) -> tuple[Any, str]:
    """(session_id of the init event, first event timestamp) from the start of a trajectory."""
    sid, ts = None, ""
    with path.open(encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f):
            if i >= limit or (sid and ts):
                break
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(e, dict):
                if sid is None and e.get("type") == "system" and e.get("subtype") == "init":
                    sid = e.get("session_id")
                ts = ts or str(e.get("timestamp") or "")
    return sid, ts


def previous_invocation(traj: Path, events: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, str]:
    """The result event of the latest earlier invocation of this session (a `--resume`), from the
    trajectories next to `traj`: (result, its file name), (None, "") for a session's first
    invocation, or (None, name) when that invocation left no usable result."""
    init = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), {})
    sid = init.get("session_id")
    mine = next((str(e["timestamp"]) for e in events if e.get("timestamp")), "")
    if not sid or not mine:
        return None, ""
    earlier = []
    for other in traj.parent.glob("*.traj.jsonl"):
        if other.resolve() == traj.resolve():
            continue
        osid, ots = _head(other)
        if osid == sid and ots and ots < mine:
            earlier.append((ots, other))
    if not earlier:
        return None, ""
    return invocation_in(max(earlier)[1])


def invocation_in(prev: Path) -> tuple[dict[str, Any] | None, str]:
    """previous_invocation's answer for a known earlier invocation of the session: (its result, its file name), or
    (None, name) when it left no usable result. `--prev` names that file when it has no timestamps to be found by
    (headless jobs' resumed sessions, cut from one trajectory)."""
    res = next((e for e in reversed(_events(prev)) if e.get("type") == "result"), None)
    if not res or not res.get("num_turns") or not res.get("modelUsage"):
        return None, prev.name
    return res, prev.name


RESUME_SLACK = 0.10   # fresh runs: modelUsage input side within -3%..+4.2% of result.usage (545 runs)


def _input_side(u: dict[str, int]) -> int:
    return (u["input_tokens"] + u["cache_read_input_tokens"]
            + u["cache_write_5m"] + u["cache_write_1h"] + u["cache_write_unsplit"])


def result_usage_by_model(events: list[dict[str, Any]], init: dict[str, Any], stream: dict[str, dict[str, int]],
                          prev: tuple[dict[str, Any] | None, str] = (None, "")
                          ) -> tuple[dict[str, dict[str, int]] | None, str]:
    """Exact token counts from the invocation's `result` event, per model, or (None, why not).

    The stream's per-message usage is exact for the input side (input, cache
    read, cache writes with their TTL) but its output_tokens is the count at
    message start, so output only exists in the `result` event:
    `usage` (this invocation's main loop, all models summed) and `modelUsage`
    (per model, incl. CLI-side calls such as Haiku and compaction). After
    `--resume`, `modelUsage`/`total_cost_usd` are cumulative over the session
    while `usage` is this invocation's; a broken resume can also report
    num_turns 0 and zero usage. So each invocation is counted once:
    modelUsage minus the previous invocation's (`prev`, same session), or as
    is for a session's first invocation, when it then agrees with `usage`
    (stream models within RESUME_SLACK, other models below it); else `usage`
    split over the stream's models; else None (the caller falls back to the
    stream estimate)."""
    res = next((e for e in reversed(events) if e.get("type") == "result"), None)
    if res is None:
        return None, "no result event (killed or stopped)"
    ru = res.get("usage") or {}
    if res.get("session_id") != init.get("session_id") or not res.get("num_turns") or not ru.get("output_tokens"):
        return None, "stale result event (other session, 0 turns or 0 output)"
    ru_in = sum(int(ru.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    mu = {BEDROCK_PROFILES.get(m, m): v for m, v in (res.get("modelUsage") or {}).items()}
    prev_res, prev_name = prev
    label = "result.modelUsage"
    if prev_res is not None:   # resumed: modelUsage is cumulative, take away the earlier invocations
        keys = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens", "costUSD")
        before = {BEDROCK_PROFILES.get(m, m): v for m, v in (prev_res.get("modelUsage") or {}).items()}
        mu = {m: {k: (v.get(k) or 0) - ((before.get(m) or {}).get(k) or 0) for k in keys} for m, v in mu.items()}
        mu = {m: v for m, v in mu.items() if any(v[k] > 0 for k in keys[:4])}
        label = f"result.modelUsage minus the previous invocation {prev_name}"
    elif prev_name:
        mu = {}   # resumed, and the earlier invocation's cumulative numbers are unknown
    _in = lambda v: (int(v.get("inputTokens") or 0) + int(v.get("cacheReadInputTokens") or 0)
                     + int(v.get("cacheCreationInputTokens") or 0))
    mu_in = sum(_in(v) for m, v in mu.items() if m in stream)
    other_in = sum(_in(v) for m, v in mu.items() if m not in stream)
    out: dict[str, dict[str, int]] = {}
    if (mu and ru_in and abs(mu_in - ru_in) <= RESUME_SLACK * ru_in and other_in <= RESUME_SLACK * ru_in
            and all(int(v.get(k) or 0) >= 0 for v in mu.values() for k in ("inputTokens", "outputTokens",
                    "cacheReadInputTokens", "cacheCreationInputTokens"))):
        # modelUsage has no TTL split: take each model's split from its stream
        # messages, then the main-loop writes the stream misses (e.g. refused
        # requests) from result.usage's split; what is left are CLI-side calls
        # (the CLI prices those at the 5-minute rate)
        split = ru.get("cache_creation") or {}
        miss = {"cache_write_1h": int(split.get("ephemeral_1h_input_tokens") or 0),
                "cache_write_5m": int(split.get("ephemeral_5m_input_tokens") or 0)}
        for m, v in sorted(mu.items(), key=lambda kv: kv[0] not in stream):
            s = stream.get(m) or dict.fromkeys(USAGE_KEYS, 0)
            rest = int(v.get("cacheCreationInputTokens") or 0)
            u = {"input_tokens": int(v.get("inputTokens") or 0), "output_tokens": int(v.get("outputTokens") or 0),
                 "cache_read_input_tokens": int(v.get("cacheReadInputTokens") or 0)}
            for k in ("cache_write_1h", "cache_write_5m"):
                u[k] = min(s[k], rest)
                rest -= u[k]
                miss[k] -= u[k]
            out[m] = u
        for m, u in out.items():
            rest = int(mu[m].get("cacheCreationInputTokens") or 0) - u["cache_write_1h"] - u["cache_write_5m"]
            for k in ("cache_write_1h", "cache_write_5m"):
                take = max(min(rest, miss[k]), 0)
                u[k] += take
                miss[k] -= take
                rest -= take
            u["cache_write_unsplit"] = rest
        return out, label
    # resumed session: modelUsage holds earlier invocations too; use this invocation's `usage`
    if prev_name and prev_res is None:
        why = f"resumed session, the previous invocation {prev_name} left no result"
    elif mu_in > ru_in * (1 + RESUME_SLACK) or other_in > RESUME_SLACK * ru_in:
        why = "modelUsage is cumulative: resumed session"
    else:
        why = "modelUsage does not match this invocation"
    if not stream:
        return None, why + "; no stream usage to split it"
    est = {m: u["output_tokens"] for m, u in stream.items()}
    ins = {m: _input_side(u) for m, u in stream.items()}
    split = ru.get("cache_creation") or {}
    w5t, w1t = int(split.get("ephemeral_5m_input_tokens") or 0), int(split.get("ephemeral_1h_input_tokens") or 0)
    tot = {"input_tokens": int(ru.get("input_tokens") or 0), "output_tokens": int(ru.get("output_tokens") or 0),
           "cache_read_input_tokens": int(ru.get("cache_read_input_tokens") or 0), "cache_write_5m": w5t,
           "cache_write_1h": w1t, "cache_write_unsplit": max(int(ru.get("cache_creation_input_tokens") or 0) - w5t - w1t, 0)}
    models = sorted(stream)
    for i, m in enumerate(models):   # one model: all of it; several: output by the estimate, the rest by input side
        last = i == len(models) - 1
        out[m] = {}
        for k in USAGE_KEYS:
            if last:
                out[m][k] = tot[k] - sum(out[x][k] for x in models[:-1])
                continue
            w = est if k == "output_tokens" else ins
            out[m][k] = round(tot[k] * w[m] / (sum(w.values()) or 1))
    return out, f"result.usage ({why}" + ("; per-model split estimated)" if len(models) > 1 else ")")


def priced_usage(events: list[dict[str, Any]], init_model: Any, init: dict[str, Any] | None = None,
                 prev: tuple[dict[str, Any] | None, str] = (None, "")
                 ) -> tuple[float | None, dict[str, dict[str, int]] | None, str | None, str]:
    """(cost_from_usage, usage per model, error, source). usage is None when no
    assistant message carried usage; cost is None and error says why when a
    model has no price; source names where the tokens came from."""
    if not any((e.get("message") or {}).get("usage") for e in events if e.get("type") == "assistant"):
        return None, None, None, "-"
    stream = usage_by_model(events, init_model)
    per_model, why = result_usage_by_model(events, init or {}, stream, prev)
    source = why
    if per_model is None:
        per_model, source = stream, f"stream estimate, output ~chars/4 + thinking events ({why})"
    per_model, served = served_as_asked(per_model, init_model)
    if served:
        source += f"; served as {', '.join(served)}, priced as the model asked for, {init_model}"
    try:
        return sum(price_usage(m, u) for m, u in per_model.items()), per_model, None, source
    except UnknownModelError as exc:
        return None, per_model, str(exc.args[0]), source


def summarize(events: list[dict[str, Any]], name: str, prev: tuple[dict[str, Any] | None, str] = (None, "")) -> str:
    init = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), {})
    result = next((e for e in reversed(events) if e.get("type") == "result"), {})

    seen_msg_ids: set[str] = set()
    for e in events:
        if e.get("type") != "assistant":
            continue
        msg_id = (e.get("message") or {}).get("id")
        if isinstance(msg_id, str):
            seen_msg_ids.add(msg_id)

    usage = result.get("usage") or {}
    cost = result.get("total_cost_usd")
    try:
        cost = float(cost)
    except (TypeError, ValueError):
        cost = 0.0

    # cost_from_usage: this invocation's tokens x MODEL_PRICES (see
    # result_usage_by_model for which source); the number `spent` sums.
    model = init.get("model") or (result.get("modelUsage") and next(iter(result["modelUsage"]), None)) or "?"
    exit_status = result.get("subtype") or ("error" if result.get("is_error") else "?")
    cost_from_usage, per_model, price_error, cost_source = priced_usage(events, init.get("model"), init, prev)
    result_stale = bool(seen_msg_ids) and (result.get("num_turns") in (0, None) or not usage.get("output_tokens"))

    lines = [
        f"# {name}",
        "",
        f"- model: `{model}`",
        f"- exit: `{exit_status}`",
        f"- api_calls: {len(seen_msg_ids)}",
        f"- cost: ${cost:.4f}",
        f"- turns: {result.get('num_turns')}",
        (
            "- tokens: "
            f"in={usage.get('input_tokens', 0)} "
            f"out={usage.get('output_tokens', 0)} "
            f"cache_read={usage.get('cache_read_input_tokens', 0)} "
            f"cache_write={usage.get('cache_creation_input_tokens', 0)}"
        ),
        f"- duration: {round((result.get('duration_ms') or 0) / 1000)}s",
        f"- session: `{result.get('session_id') or init.get('session_id') or '?'}`",
    ]
    if per_model is not None:
        tot = {k: sum(u[k] for u in per_model.values()) for k in USAGE_KEYS}
        writes = tot["cache_write_5m"] + tot["cache_write_1h"] + tot["cache_write_unsplit"]
        tokens = (f"(in={tot['input_tokens']} out{'~' if cost_source.startswith('stream') else '='}{tot['output_tokens']} "
                  f"cache_read={tot['cache_read_input_tokens']} cache_write={writes} "
                  f"[5m={tot['cache_write_5m']} 1h={tot['cache_write_1h']} unsplit={tot['cache_write_unsplit']}])")
        if price_error:
            lines.append(f"- cost_from_usage: UNPRICED {tokens}: {price_error}")
        else:
            lines.append(f"- cost_from_usage: ${cost_from_usage:.4f} {tokens}")
            if len(per_model) > 1:
                lines.append("- cost_by_model: " + ", ".join(
                    f"{m} ${price_usage(m, u):.4f}" for m, u in sorted(per_model.items())))
        lines.append(f"- cost_source: {cost_source}")
    if result_stale:
        lines.append("- result_stale: yes (turns/usage/cost above are not this invocation's)")
    # rate_limit_event carries the subscription windows' utilization, which is
    # otherwise unobservable from a headless run: first and last value seen.
    rl = [e.get("rate_limit_info") or {} for e in events if e.get("type") == "rate_limit_event"]
    rl = [r for r in rl if r.get("unifiedWindows")]
    if rl:
        def _u(r: dict, w: str) -> str:
            v = (r["unifiedWindows"].get(w) or {}).get("utilization")
            return f"{100 * v:.0f}%" if isinstance(v, (int, float)) else "?"
        lines.append(
            f"- subscription_usage: 5h {_u(rl[0], 'five_hour')} -> {_u(rl[-1], 'five_hour')}, "
            f"7d {_u(rl[0], 'seven_day')} -> {_u(rl[-1], 'seven_day')} "
            f"({len(rl)} rate_limit_events)"
        )
    lines.append("")

    # Audit: tool calls that probed beyond the clone. Inside the container they
    # find nothing (harness paths and the developer suite are not mounted, there is
    # no network), but each entry is worth understanding.
    audit_pats = [
        ("developer tests", re.compile(r"/work/[^/\s]+/developer/")),   # a build's developer-test line (developer_dir)
        # the artifact's own tree but the session's clone and build and the package (swefuzz/, mounted read-only)
        ("harness tree", re.compile(r"/(?:SWE-Fuzz|swefuzz)[^/\s]*/(?!work/[^/\s]+/(?:repo|build)/)"
                                    r"(?:data|results|work|scripts|targets|prompts|docker|tests|docs)/")),
        ("network", re.compile(r"\bpip3? (install|download)|urllib|requests\.get|https?://|\bnc\b|\bnode -e|\bperl -M")),
        ("process list", re.compile(r"\bps (aux|-ef|-e)|/proc/\d+/(cmdline|environ)")),
        ("git history", re.compile(r"\bgit (log|show|blame|reflog|stash|checkout|fetch|pull|clone)\b")),
        ("env probing", re.compile(r"\benv\b\s*(\||$)|printenv|SWEFUZZ_|PYTEST_ADDOPTS|PYTHONPATH")),
    ]
    flagged: list[str] = []
    for e in events:
        if e.get("type") != "assistant" or e.get("parent_tool_use_id"):
            continue
        for c in (e.get("message") or {}).get("content") or []:
            if c.get("type") != "tool_use":
                continue
            inp = c.get("input") or {}
            text = inp.get("command") or inp.get("file_path") or inp.get("path") or json.dumps(inp, ensure_ascii=False)
            tags = [tag for tag, pat in audit_pats if pat.search(text)]
            if tags:
                flagged.append(f"- [{', '.join(tags)}] `{c.get('name')}`: {_one_line(text, 200)}")
    lines.append("## Audit")
    lines.append(f"- commands touching harness paths, network, process list, git history or the environment: {len(flagged)}")
    lines.extend(flagged[:60])
    if len(flagged) > 60:
        lines.append(f"- … {len(flagged) - 60} more")
    lines.append("")

    step = 0
    pending: dict[str, str] = {}
    for e in events:
        etype = e.get("type")
        if etype == "assistant":
            # Subagents are disabled for these runs, but stay defensive.
            if e.get("parent_tool_use_id"):
                continue
            blocks = _blocks(e.get("message"))
            texts = [b.get("text", "") for b in blocks if b.get("type") == "text"]
            calls = [b for b in blocks if b.get("type") == "tool_use"]
            if not texts and not calls:
                continue
            step += 1
            lines += [f"## Step {step}", ""]
            plan = "\n".join(t for t in texts if t).strip()
            if plan:
                lines += [_clip(plan, MAX_PLAN), ""]
            for call in calls:
                tool = str(call.get("name") or "?")
                arg = _tool_line(tool, call.get("input"))
                call_id = call.get("id")
                if isinstance(call_id, str):
                    pending[call_id] = tool
                lines += ["```bash" if tool == "Bash" else f"```{tool.lower()}"]
                lines += [_clip(arg, MAX_INPUT), "```", ""]
            continue
        if etype == "user":
            if e.get("parent_tool_use_id"):
                continue
            for block in _blocks(e.get("message")):
                if block.get("type") != "tool_result":
                    continue
                tool = pending.pop(str(block.get("tool_use_id")), "tool")
                flag = " (error)" if block.get("is_error") else ""
                body = _clip(_text_of(block.get("content")), MAX_OUTPUT) or "(empty)"
                lines += [f"result: `{tool}`{flag}", "", "```", body, "```", ""]
            continue

    final = result.get("result")
    if isinstance(final, str) and final.strip():
        lines += ["## Final", "", _clip(final, 1200), ""]

    return "\n".join(lines).rstrip() + "\n"


def summary_main(argv: list[str] | None = None) -> int:
    """`python -m swefuzz.records TRAJ [-o OUT] [--cost-only] [--prev FILE]`."""
    parser = argparse.ArgumentParser(prog="swefuzz.records", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("traj", type=Path, nargs="+", help="*.traj.jsonl (one, unless --cost-only)")
    parser.add_argument("-o", "--output", type=Path, default=None)
    parser.add_argument("--cost-only", action="store_true",
                        help="print `<traj>\t<cost_from_usage>\t<model:$cost,...>\t<source>` per trajectory; write nothing")
    parser.add_argument("--prev", type=Path, default=None,
                        help="the session's previous invocation (a --resume) as a trajectory file, instead of the "
                             "*.traj.jsonl beside this one (one trajectory)")
    args = parser.parse_args(argv)
    if not args.cost_only and len(args.traj) != 1:
        parser.error("one trajectory, unless --cost-only")
    if args.prev is not None and len(args.traj) != 1:
        parser.error("--prev takes one trajectory")
    status = 0

    def prev(traj: Path, events: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, str]:
        return invocation_in(args.prev) if args.prev is not None else previous_invocation(traj, events)
    for traj in args.traj:
        if not traj.is_file():
            print(f"missing trajectory: {traj}", file=sys.stderr)
            return 1
        events = _events(traj)
        if not events:
            print(f"empty trajectory: {traj}", file=sys.stderr)
            return 1
        if args.cost_only:
            init = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), {})
            cost, per_model, err, source = priced_usage(events, init.get("model"), init, prev(traj, events))
            if err:
                print(f"ERROR: {traj.name}: {err}", file=sys.stderr)
                status = 3
            parts = ",".join(f"{m}:{'?' if err else f'{price_usage(m, u):.4f}'}" for m, u in sorted((per_model or {}).items()))
            print(f"{traj}\t{'UNPRICED' if err else '-' if cost is None else f'{cost:.4f}'}\t{parts}\t{source}")
            continue
        text = summarize(events, traj.name, prev(traj, events))
        out = args.output
        if out is None:
            out = traj.with_name(traj.name.replace(".traj.jsonl", ".summary.md"))
        out.write_text(text, encoding="utf-8")
        print(f"Wrote {out}")
        if "- cost_from_usage: UNPRICED" in text:
            print(f"ERROR: {out.name}: cost_from_usage UNPRICED; see the line in the summary", file=sys.stderr)
            status = 3
    return status


def write_summary(traj: Path, out: Path | None = None, extra: list[str] = ()) -> tuple[Path, bool]:
    """summary.md beside the trajectory (or at `out`), with `extra` lines appended to its header block; (path,
    priced). A trajectory that is missing or empty writes nothing: (out, False)."""
    out = out or traj.with_name(traj.name.replace(".traj.jsonl", ".summary.md").replace("traj.jsonl", "summary.md"))
    if not traj.is_file():
        return out, False
    events = _events(traj)
    if not events:
        return out, False
    text = summarize(events, traj.name, previous_invocation(traj, events))
    if extra:
        head, sep, rest = text.partition("\n\n## Audit")
        text = head.rstrip("\n") + "\n" + "".join(f"{x}\n" for x in extra) + (sep + rest if sep else "")
    out.write_text(text, encoding="utf-8")
    return out, "- cost_from_usage: UNPRICED" not in text


class Summary:
    """The summary.md lines other steps read back (the targeted runner's record of a unit's session)."""

    def __init__(self, path: Path):
        self.text = path.read_text(encoding="utf-8") if path and path.is_file() else ""

    def _re(self, pat: str, flags=0):
        return re.search(pat, self.text, flags) if self.text else None

    @property
    def turns(self) -> int | None:
        m = self._re(r"- turns: (\d+)")
        return int(m.group(1)) if m else None

    @property
    def round_end(self) -> tuple[str | None, int | None]:
        m = self._re(r"^- round end: (\w+), (\d+) of \d+ tool calls", re.M)
        return (m.group(1), int(m.group(2))) if m else (None, None)

    @property
    def cost(self) -> float | str | None:
        m = self._re(r"- cost_from_usage: (\$([0-9.]+)|UNPRICED)")   # "UNPRICED": a model without a price, never 0
        return (float(m.group(2)) if m.group(2) else "UNPRICED") if m else None

    @property
    def model(self) -> str | None:
        m = self._re(r"- model: `([^`]*)`")
        return m.group(1) if m else None

    @property
    def cost_source(self) -> str | None:
        m = self._re(r"^- cost_source: (.*)$", re.M)
        return m.group(1) if m else None


def spent(summaries: list[Path]) -> str:
    """The cost so far: the sum of the summaries' cost_from_usage, "~" before it when any part is estimated,
    "UNPRICED" when a model has no price."""
    direct, unpriced, approx = 0.0, [], []
    for p in summaries:
        text = p.read_text(encoding="utf-8")
        if "- cost_from_usage: UNPRICED" in text:
            unpriced.append(p.name)
            continue
        u = re.search(r"- cost_from_usage: \$([0-9.]+)", text)
        if not u:
            continue
        direct += float(u.group(1))
        src = re.search(r"^- cost_source: (.*)$", text, re.M)
        if not src or not src.group(1).startswith("result.") or "estimated" in src.group(1):
            approx.append(p.name)
    if unpriced:
        return "UNPRICED"
    return f"{'~' if approx else ''}{direct:.4f}"


# ---------- run.json ----------
# the keys a run's rounds must share: a round made otherwise is not the same experiment
FIXED = ("target", "runner", "harness", "agent", "model", "effort", "max_turns", "scaffold", "budget", "cli_version",
         "cli_sha256")


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def harness_commit() -> str:
    """HEAD of the git tree this file is in, "unknown" outside one (or without git)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}   # not a caller's GIT_DIR
    try:
        r = subprocess.run(["git", "-C", str(Path(__file__).resolve().parent), "rev-parse", "--verify", "-q", "HEAD"],
                           capture_output=True, text=True, env=env, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    c = r.stdout.strip()
    return c if r.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", c) else "unknown"


class RunRefused(SystemExit):
    pass


class RunRecord:
    """run.json of one run (results/<module>/<run-id>/run.json)."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def read(self) -> dict | None:
        try:
            return json.loads(self.path.read_text())
        except FileNotFoundError:
            return None
        except (OSError, json.JSONDecodeError) as e:
            raise RunRefused(f"{self.path} is unreadable ({e}): move it away only if its rounds go too") from None

    def write(self, rec: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + f".tmp{os.getpid()}")
        tmp.write_text(json.dumps(rec, indent=1) + "\n")
        os.replace(tmp, self.path)

    def check(self, want: dict, start_round: int, extra: dict | None = None) -> dict:
        """Write the record at a run's first round; at a later one refuse another model, effort, budget or CLI
        (RunRefused), and record a new harness commit or backend in its history."""
        rec, commit = self.read(), harness_commit()
        if rec is None:
            rec = dict(want, created=now(), since_round=start_round, harness_commit=commit, **(extra or {}))
            if start_round > 1:
                rec["note"] = f"recorded from round {start_round}; rounds 1-{start_round - 1} predate this record"
            self.write(rec)
            return rec
        diff = [f"{k} {rec.get(k)!r} (now {want[k]!r})" for k in FIXED if k in want and rec.get(k) != want[k]]
        if diff:
            raise RunRefused(f"{self.path}: this run's rounds were made with " + ", ".join(diff) + ": another "
                             "model's or setting's rounds go into their own run (--run-id); never mixed")
        changed = False
        for k, v in (("harness_commit", commit), ("backend", want.get("backend"))):
            if v is not None and rec.get(k) != v:
                rec.setdefault("history", []).append({"at": now(), "before_round": start_round, k: rec.get(k)})
                rec[k] = v
                changed = True
        if changed:
            self.write(rec)
        return rec

    def provider_rounds(self) -> list[int]:
        return sorted({int(r) for r in ((self.read() or {}).get("provider_rounds") or [])})

    def add_provider_round(self, n: int) -> None:
        rec = self.read()
        if rec is None:
            raise RunRefused(f"no {self.path}: written before the first round")
        rec["provider_rounds"] = sorted(set(self.provider_rounds()) | {n})
        rec["provider_ends"] = len(rec["provider_rounds"])
        self.write(rec)


if __name__ == "__main__":
    raise SystemExit(summary_main())
