#!/usr/bin/env python3
"""Render a prompt template: fill {{placeholders}} from TASK_* environment variables.

The sentences that depend on the target ({{how_to_run}}, {{entry_rule}}) and the options (the budget, the feedback
tools) live here. A bullet whose placeholder renders empty is dropped.

    TASK_CLI=git ... python3 -m swefuzz.prompts prompts/round.txt
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

GCOV_TOOL = (
    "`input-coverage run <command>` runs one command against the instrumented build — a single `{{cli}}` "
    "invocation on an input you wrote, or `pytest <file>` — and prints, per function of the scored files, "
    "how many lines and branches it executed; `input-coverage show <file> <from>-<to>` then prints those source "
    "lines marked executed or not, with each branch's taken / not-taken state. Use it to see where an input "
    "turns away before the branch you are aiming at; the plain `{{cli}}` on PATH stays the one your tests run."
)
ROUNDS_RULE = (
    " It is round {{counted_round}} of at most {{max_rounds}}; the rounds stop early once the score gains less than "
    "{{flat_pp}} points in {{flat_rounds}} rounds in a row."
)
# F-39: the round's budget is tool calls and time, the same for every scaffold; one rule per line, each its own
# bullet
CALLS_RULES = (
    "This round ends after {{max_turns}} tool calls or {{round_hours}} hours, whichever comes first: tests on disk "
    "at that point count, a summary not yet written is lost.",
    "You are told when 15 and 5 tool calls are left.",
    "A command is stopped after {{cmd_minutes}} minutes.",
)
# F-09: the harness removes an agent-written conftest.py after each round (suite/accept.py purge_conftest) and the
# tests that needed it are dropped; the round after one that lost it is told so, in the line after the file rule
# (TASK_CONFTEST_ROUND: that round, as its task counted it)
CONFTEST_RULE = (
    "After round {{conftest_round}} the harness removed your `conftest.py` (only `test_*.py` files are kept), so the "
    "tests that needed it failed and were dropped; put fixtures and helpers in your `test_*.py` files."
)
C = {
    "how_to_run": (
        "`run_cli(*args, stdin=\"\", cwd=None, env=None, timeout=30)` spawns the program "
        "(`run_cli.binary`, also `{{cli}}` on PATH) with those arguments and returns "
        "`CliResult(exit_code, stdout, stderr)`; a timeout comes back as exit_code -1."
    ),
    "entry_rule": "",
}


def _arm_kinds(file: str) -> dict[str, list[str]]:
    """{line: [kind per arm]} for one scored file, from the coverage JSON named by
    TASK_ARMS_JSON (a measurement of the same build; the gcov reader stores gcov's per-arm
    fallthrough / jump / throw under "arm_kinds"). Empty when absent: the list then
    shows bare branch#N."""
    path = os.environ.get("TASK_ARMS_JSON", "").strip()
    if not path or not Path(path).is_file():
        return {}
    try:
        files = json.loads(Path(path).read_text(encoding="utf-8")).get("files") or {}
    except (OSError, ValueError):
        return {}
    for key, info in files.items():
        if key == file or key.endswith("/" + file):
            return info.get("arm_kinds") or {}
    return {}


def _targeted(item: dict) -> dict[str, str]:
    """Placeholders for one unit (targeted.next_unit_block) of the items `suite.items.gather_items` makes.
    A session may carry several small functions of one file; the branch list is
    then grouped under each. "line executed" comes from the suite on disk; an item without it gets no note."""
    members = item.get("members") or [{"function": item["function"], "start": item["start"],
                                       "end": item["end"], "branches": item["branches"]}]
    executed = item.get("line_executed")
    arms = _arm_kinds(item["file"])
    blocks = []
    for mem in members:
        rows = []
        for line, idx in mem["branches"]:
            ltext = (item.get("line_text") or {}).get(str(line), "")
            ex = "" if executed is None else (" (line executed)" if executed.get(str(line)) else " (line never executed)")
            kinds = arms.get(str(line)) or []
            arm = f" ({kinds[idx]} arm, {idx + 1} of {len(kinds)})" if idx < len(kinds) else ""
            rows.append(f"- `{item['file']}:{line}` branch#{idx}{arm}{ex}: `{ltext}`")
        head = f"`{mem['function']}()` (lines {mem['start']}-{mem['end']}):\n" if len(members) > 1 else ""
        blocks.append(head + "\n".join(rows))
    where = (f"function `{members[0]['function']}()` (lines {members[0]['start']}-{members[0]['end']})"
             if len(members) == 1 else f"{len(members)} functions: " + ", ".join(f"`{m['function']}()`" for m in members))
    # Checked with g++ 11 -O0 --coverage on if (a), a && b, a || b || c, (a && b) || c, f(a) && f(b),
    # f(a) || f(b) || c, while, for.
    legend = ("Arm kinds are gcc's edges at -O0, one pair per test in source order. The fallthrough arm goes on to "
              "the next test (after the last test: into the `if` body) and the jump arm short-circuits: in `a && b` "
              "fallthrough means the operand held, in `a || b` that it did not, except for the last operand. A "
              "condition with a call and several operands ends with one more pair that tests the whole condition "
              "(fallthrough = true). For a loop condition (`for`/`while`), jump = another iteration, fallthrough = exit."
              if arms else "")
    return {"target_file": item["file"], "target_where": where, "target_list": "\n\n".join(blocks),
            "arm_legend": legend,
            "target_test_file": os.environ.get("TASK_TARGET_TEST_FILE", "test_r0_temp.py"),
            "reason_file": os.environ.get("TASK_REASON_FILE", "unreachable.md")}


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    text = Path(sys.argv[1]).read_text(encoding="utf-8")
    # this file's sentences, which may hold placeholders, kept apart from the data: the dict is the only list of
    # snippet names
    snippets = dict(C)
    values = {}
    for key in ("cli", "package", "agent_tests", "round", "entry"):
        values[key] = os.environ.get(f"TASK_{key.upper()}", "")
    # the round as the task counts it, provider rounds before it left out (F-37); files keep {{round}}
    values["counted_round"] = os.environ.get("TASK_COUNTED_ROUND") or values["round"]
    snippets["gcov_tool"] = GCOV_TOOL if os.environ.get("TASK_GCOV_TOOL") else ""   # gcov harness, C targets
    values["conftest_round"] = os.environ.get("TASK_CONFTEST_ROUND", "").strip()
    snippets["conftest_rule"] = CONFTEST_RULE if values["conftest_round"] else ""
    max_turns, max_rounds = os.environ.get("TASK_MAX_TURNS", ""), os.environ.get("TASK_MAX_ROUNDS", "")
    flat_rounds = os.environ.get("TASK_FLAT_ROUNDS", "0")
    snippets["budget_rule"] = ""                                       # empty without a call budget
    snippets["rounds_rule"] = ROUNDS_RULE if max_rounds and flat_rounds not in ("", "0") else (
        " It is round {{counted_round}} of at most {{max_rounds}}." if max_rounds else "")
    if max_turns:
        snippets["budget_rule"] = "\n- ".join(CALLS_RULES + (("{{rounds_line}}",) if max_rounds else ()))
        if os.environ.get("TASK_TARGET_JSON", "").strip():     # a targeted item is one session, not a round (F-52)
            snippets["budget_rule"] = snippets["budget_rule"].replace("This round ends", "This session ends")
        snippets["rounds_line"] = snippets["rounds_rule"].strip()
    values.update(max_turns=max_turns, max_rounds=max_rounds, flat_rounds=flat_rounds,
                  flat_pp=os.environ.get("TASK_FLAT_PP", ""),
                  round_hours=f"{float(os.environ.get('TASK_ROUND_WALL_S') or 7200) / 3600:g}",
                  cmd_minutes=f"{float(os.environ.get('TASK_CMD_TIMEOUT_S') or 600) / 60:g}")
    item_path = os.environ.get("TASK_TARGET_JSON", "").strip()
    if item_path:
        values.update(_targeted(json.loads(Path(item_path).read_text(encoding="utf-8"))))
    # A scored slice: the feature's files are the denominator, the whole program is the thing under test.
    slice_desc = os.environ.get("TASK_SLICE", "").strip()
    slice_files = " ".join(os.environ.get("TASK_SLICE_FILES", "").replace(",", " ").split())
    values["slice_block"] = ""
    if slice_desc:
        values["slice_block"] = (f"Scope: only these files are scored: `{slice_files}` — {slice_desc}. "
                                 "Any command, option or input of the program that reaches them counts.")
        values["package"] = slice_files
    # One pass: this file's snippets may hold placeholders, the data (source lines, hints) goes in as is
    placeholder = re.compile(r"\{\{(\w+)\}\}")
    unknown = ["{{"] if "{{" in placeholder.sub("", text) else []

    def fill(m: re.Match) -> str:
        if m[1] in snippets:
            return placeholder.sub(fill, snippets[m[1]])
        if m[1] not in values:
            unknown.append(m[0])
            return m[0]
        return values[m[1]]
    text = placeholder.sub(fill, text)
    if unknown:
        print(f"prompts: unfilled placeholder in {sys.argv[1]}", file=sys.stderr)
        return 1
    out, blank = [], False
    for line in text.splitlines():          # drop empty bullets, collapse blank runs
        if line.strip() == "-":
            continue
        if line.strip() == "":
            if blank:
                continue
            blank = True
        else:
            blank = False
        out.append(line)
    sys.stdout.write("\n".join(out) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


# ---- the artifact's entry: render a template with a round's or a targeted unit's TASK_* values ---------------------

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
ROUND = PROMPTS_DIR / "round.txt"            # the round prompt (Figure 2)
TARGETED = PROMPTS_DIR / "targeted.txt"      # the targeted prompt (Figure 4)


def render(template: Path, env: dict[str, str]) -> str:
    """The prompt: main() above run on the template with exactly these TASK_* variables (no others)."""
    import contextlib
    import io
    saved = {k: v for k, v in os.environ.items() if k.startswith("TASK_")}
    argv = sys.argv
    out, err = io.StringIO(), io.StringIO()
    try:
        for k in saved:
            del os.environ[k]
        os.environ.update({k: str(v) for k, v in env.items()})
        sys.argv = ["swefuzz.prompts", str(template)]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = main()
    finally:
        sys.argv = argv
        for k in [k for k in os.environ if k.startswith("TASK_")]:
            del os.environ[k]
        os.environ.update(saved)
    if rc != 0:
        raise ValueError(f"render: {err.getvalue().strip() or f'exit {rc}'}")
    return out.getvalue()


def task_env(target, *, agent_tests: str, round_no: int, counted_round: int | None = None, max_turns: int = 100,
             max_rounds: int | None = 20, flat_pp: float | str = 0.5, flat_rounds: int = 2, cmd_timeout_s: int = 600,
             round_wall_s: int = 7200, gcov_tool: bool = True, conftest_round: int | None = None,
             item: Path | None = None, arms_json: Path | None = None) -> dict[str, str]:
    """The TASK_* variables for a round (item=None) or a targeted unit."""
    env = {"TASK_CLI": target.cli, "TASK_PACKAGE": target.cov_source, "TASK_AGENT_TESTS": agent_tests,
           "TASK_ROUND": str(round_no), "TASK_COUNTED_ROUND": str(counted_round or round_no),
           "TASK_ENTRY": target.binary, "TASK_SLICE": target.slice, "TASK_SLICE_FILES": target.cov_source,
           "TASK_MAX_TURNS": str(max_turns), "TASK_MAX_ROUNDS": "" if max_rounds is None else str(max_rounds),
           "TASK_FLAT_PP": f"{flat_pp:g}" if isinstance(flat_pp, float) else str(flat_pp),
           "TASK_FLAT_ROUNDS": str(flat_rounds), "TASK_CMD_TIMEOUT_S": str(cmd_timeout_s),
           "TASK_ROUND_WALL_S": str(round_wall_s)}
    if gcov_tool:
        env["TASK_GCOV_TOOL"] = "1"
    if conftest_round is not None:
        env["TASK_CONFTEST_ROUND"] = str(conftest_round)
    if item is not None:
        env.update(TASK_ROUND="0", TASK_COUNTED_ROUND="0", TASK_TARGET_JSON=str(item), TASK_REASON_FILE="unreachable.md",
                   TASK_TARGET_TEST_FILE="test_r0_temp.py", TASK_MAX_ROUNDS="", TASK_FLAT_PP="", TASK_FLAT_ROUNDS="0")
        if arms_json is not None:
            env["TASK_ARMS_JSON"] = str(arms_json)
    return env
