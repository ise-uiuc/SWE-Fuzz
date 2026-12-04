#!/usr/bin/env python3
"""`input-coverage`: the gcov harness's line-level coverage tool on the agent's PATH (C targets, every mode).

    input-coverage run <command ...>      run one command (an `llc ...` call, `pytest <file>`, a
                                      script) against the instrumented build, then print what
                                      it executed in the scored files, per function
    input-coverage show <file> <from>-<to> print those source lines from the last run, marked
                                      executed / not executed, with each branch's state

`run` resets the measurement copy's counters, puts its binary first on PATH (and
in SWEFUZZ_BINARY, so `run_cli` in a pytest run uses it too), runs the
command in the current directory with stdout/stderr passed through, then
collects (swefuzz/coverage/gcov.py) into the state directory. The
counters are cleared again afterwards, so nothing the agent runs here leaks
into the harness's own measurements (which reset first anyway). From the reset
to the collect it holds the build's measurement lock (gcov.measure_lock):
a coverage-gaps or another input-coverage run of the same build waits, and so
does this one for them.

gcov is the one the wrapper names in SWEFUZZ_GCOV, by absolute path (F-62: a session's PATH may put the target's own
gcov first, e.g. GCC's build dir, whose trunk gcov crashes on gcc-11 data). Run as `python -m swefuzz.feedback.gcov_probe`.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from ..coverage import gcov
from ..coverage.metrics_util import parse_list
from . import events

FUNCS_MAX = 60


def _load(state: Path) -> dict:
    p = state / "last.json"
    if not p.is_file():
        raise SystemExit("input-coverage: no run yet (input-coverage run <command>)")
    return json.loads(p.read_text(encoding="utf-8"))


def _file_key(report: dict, name: str) -> str:
    files = report.get("files", {})
    if name in files:
        return name
    cands = [k for k in files if k.endswith("/" + name) or Path(k).name == name]
    if len(cands) == 1:
        return cands[0]
    if not cands:
        raise SystemExit(f"input-coverage: {name} is not a scored file; scored: {', '.join(files) or '(none)'}")
    raise SystemExit(f"input-coverage: ambiguous {name}: {', '.join(cands)}")


def cmd_run(a: argparse.Namespace) -> int:
    if not a.command:
        raise SystemExit("input-coverage run: give the command to run, e.g. input-coverage run llc -O2 t.ll -o -")
    build_dir, binary = a.build_dir.resolve(), a.binary.resolve()
    a.state.mkdir(parents=True, exist_ok=True)
    t0, cwd = time.time(), os.getcwd()
    inputs = events.save_inputs(a.command, cwd)       # the in-session record (feedback/events.py), before the run
    env = dict(os.environ)
    env["PATH"] = str(binary.parent) + os.pathsep + env.get("PATH", "")
    env["SWEFUZZ_BINARY"] = str(binary)
    with gcov.measure_lock(build_dir, env):
        gcov.reset(build_dir, a.source)
        print(f"input-coverage: running against the instrumented {binary.name} ...", file=sys.stderr, flush=True)
        rc = subprocess.run(a.command, env=env).returncode
        print(f"input-coverage: command exit {rc}; collecting coverage of the scored files", file=sys.stderr, flush=True)
        with contextlib.redirect_stderr(io.StringIO()):          # the collector's log is noise here
            report = gcov.collect(build_dir, a.python, a.source, parse_list(a.omit), a.state / "last.json")
    events.log("gcov", t0, argv=a.command, cwd=cwd, rc=rc, stdin=events.stdin_kind(), inputs=inputs,
               taken=events.arms(report.get("files")))
    print(_summary(report))
    return 0


def _summary(report: dict) -> str:
    out: list[str] = []
    files = report.get("files", {})
    if not files:
        return "No scored file was executed by this command."
    for path, info in files.items():
        sm = info["summary"]
        out.append(f"## {path}: {sm['covered_lines']}/{sm['num_statements']} lines, "
                   f"{sm['covered_branches']}/{sm['num_branches']} branches executed by this run")
        ex = set(info["executed_lines"])
        taken: dict[int, set[int]] = {}
        untaken: dict[int, set[int]] = {}
        for ln, idx in info["executed_branches"]:
            taken.setdefault(ln, set()).add(idx)
        for ln, idx in info["missing_branches"]:
            untaken.setdefault(ln, set()).add(idx)
        rows = []
        for name, lo, hi in info.get("gcov_functions", []):
            span = range(lo, hi + 1)
            n_ex = sum(1 for n in span if n in ex)
            if n_ex == 0:
                continue
            n_lines = n_ex + sum(1 for n in span if n in set(info["missing_lines"]))
            b_t = sum(len(taken.get(n, ())) for n in span)
            b_u = sum(len(untaken.get(n, ())) for n in span)
            rows.append((lo, hi, name, n_ex, n_lines, b_t, b_t + b_u))
        rows.sort()
        out.append(f"functions entered: {len(rows)}" + (f" (first {FUNCS_MAX} by line)" if len(rows) > FUNCS_MAX else ""))
        for lo, hi, name, n_ex, n_lines, b_t, b_all in rows[:FUNCS_MAX]:
            out.append(f"  {lo}-{hi} {name}: {n_ex}/{n_lines} lines, {b_t}/{b_all} branches")
        out.append(f"detail: input-coverage show {Path(path).name} <from>-<to>")
    return "\n".join(out)


def cmd_show(a: argparse.Namespace) -> int:
    report = _load(a.state)
    key = _file_key(report, a.file)
    info = report["files"][key]
    try:
        lo, hi = (int(x) for x in a.range.split("-", 1))
    except ValueError:
        raise SystemExit("input-coverage show: range must be <from>-<to>, e.g. 4800-4860")
    src = (a.build_dir.resolve() / key)
    if not src.is_file():
        raise SystemExit(f"input-coverage: cannot read {src}")
    lines = src.read_text(encoding="utf-8", errors="replace").splitlines()
    hi = min(hi, len(lines))
    ex, mi = set(info["executed_lines"]), set(info["missing_lines"])
    taken: dict[int, list[int]] = {}
    untaken: dict[int, list[int]] = {}
    for ln, idx in info["executed_branches"]:
        taken.setdefault(ln, []).append(idx)
    for ln, idx in info["missing_branches"]:
        untaken.setdefault(ln, []).append(idx)
    print(f"# {key} {lo}-{hi} from the last input-coverage run  (+ executed, - not executed, blank = no code)")
    for n in range(max(lo, 1), hi + 1):
        mark = "+" if n in ex else ("-" if n in mi else " ")
        text = lines[n - 1].rstrip("\n")
        note = ""
        if n in taken or n in untaken:
            t = ",".join(map(str, sorted(taken.get(n, []))))
            u = ",".join(map(str, sorted(untaken.get(n, []))))
            note = "   // branches taken: " + (t or "-") + "  not taken: " + (u or "-")
        print(f"{n:6d} {mark} {text}{note}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(prog="input-coverage", usage="input-coverage run <command ...>  |  input-coverage show <file> <from>-<to>",
                                 description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--build-dir", type=Path, required=True)
    ap.add_argument("--binary", type=Path, required=True)
    ap.add_argument("--source", required=True)
    ap.add_argument("--omit", default="")
    ap.add_argument("--python", type=Path, required=True, help="venv python (has gcovr, for SWEFUZZ_COV_BACKEND=gcovr)")
    ap.add_argument("--state", type=Path, required=True, help="directory for last.json")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a command against the instrumented build and report")
    r.add_argument("command", nargs=argparse.REMAINDER)
    s = sub.add_parser("show", help="annotate source lines from the last run")
    s.add_argument("file")
    s.add_argument("range")
    a = ap.parse_args()
    if a.cmd == "run":
        if a.command[:1] == ["--"]:
            a.command = a.command[1:]
        return cmd_run(a)
    return cmd_show(a)


if __name__ == "__main__":
    sys.exit(main())
