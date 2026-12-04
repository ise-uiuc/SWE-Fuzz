"""The suite's command line (drop-fail, drop-unit, keep-prior, gaps, targets-gather, target-check,
merge-r0, cov-cache-seed, events-close): `python -m swefuzz.suite.cli <command> ...`.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from ..feedback import events
from ..coverage.metrics_util import parse_list
from ..feedback.gap_report import gaps_report, seed_cov_cache
from ..feedback.target_check import target_check
from .accept import drop_failing_tests, drop_unit_tests, keep_prior_tests, snapshot_agent_tests
from .incremental import _suite_files
from .items import UNIT_MAX, gather_targets
from .merge import merge_r0
from .runner import audit_tests, c_cov_of, venv_python


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    drop = sub.add_parser("drop-fail", help="delete failing tests only")
    drop.add_argument("--repo", type=Path, required=True)
    drop.add_argument("--python", type=Path, required=True)
    drop.add_argument("--tests", required=True)
    drop.add_argument("--entry-log", type=Path, default=None, help="write the nodeids that started the program here")
    drop.add_argument("--prepass", type=Path, default=None,
                      help="also measure coverage and keep junit + coverage.json here for the round's measurement")
    drop.add_argument("--source", default="")
    drop.add_argument("--omit", default="")
    drop.add_argument("--c-build-dir", type=Path, default=None)
    drop.add_argument("--c-binary", type=Path, default=None)
    drop.add_argument("--plain-binary", type=Path, default=None, help="the plain build's binary (fingerprint only)")
    drop.add_argument("--subprocess-coverage", action="store_true")
    drop.add_argument("--cache", type=Path, default=None,
                      help="rounds: the incremental measurement cache (the run's measure-cache dir); with --prepass "
                           "only the test files no valid earlier batch holds run")
    drop.add_argument("--round", default="", help="round number recorded with the batch")
    drop.add_argument("--session-cpus", default="", help="the round's session CPUs (recorded in metrics.json)")
    drop.add_argument("--session-mode", default="", help="auto or pinned (recorded with --session-cpus)")
    gaps = sub.add_parser("gaps", help="measure the agent suite and print its coverage gaps")
    gaps.add_argument("--repo", type=Path, required=True)
    gaps.add_argument("--python", type=Path, required=True)
    gaps.add_argument("--tests", required=True)
    gaps.add_argument("--source", required=True)
    gaps.add_argument("--omit", default="")
    gaps.add_argument("--subprocess-coverage", action="store_true",
                      help="follow child processes (Python targets whose tests spawn the CLI)")
    gaps.add_argument("--c-build-dir", type=Path, default=None,
                      help="compiled target: the instrumented measurement copy")
    gaps.add_argument("--c-binary", type=Path, default=None,
                      help="compiled target: the instrumented executable run_cli should use")
    snap = sub.add_parser("snapshot", help="copy test_*.py before a round")
    snap.add_argument("--src", type=Path, required=True)
    snap.add_argument("--dst", type=Path, required=True)
    unit = sub.add_parser("drop-unit", help="delete tests that bypass the program entry point")
    unit.add_argument("--repo", type=Path, required=True)
    unit.add_argument("--tests", required=True)
    unit.add_argument("--packages", required=True)
    unit.add_argument("--entries", default="")
    unit.add_argument("--entry-log", type=Path, default=None, help="nodeids seen starting the program (written by drop-fail)")
    au = sub.add_parser("audit", help="print test lines that name coverage internals or harness paths (exit 1 if any)")
    au.add_argument("--tests", type=Path, required=True, help="the agent suite directory")
    keep = sub.add_parser("keep-prior", help="keep earlier tests; extras in test_rN_*.py")
    keep.add_argument("--prior", type=Path, required=True)
    keep.add_argument("--current", type=Path, required=True)
    keep.add_argument("--round", default="0")
    tg = sub.add_parser("targets-gather", help="list untaken branches of a saved coverage.json as targeted items")
    tg.add_argument("--repo", type=Path, required=True)
    tg.add_argument("--coverage-json", type=Path, required=True)
    tg.add_argument("--out", type=Path, required=True)
    tg.add_argument("--per-branch", action="store_true", help="one item per branch instead of per function")
    tg.add_argument("--files", default="", help="only these source files (comma/space separated)")
    tg.add_argument("--max-arms", type=int, default=UNIT_MAX,
                    help=f"split a function with more untaken arms into parts of at most this many (default {UNIT_MAX}; 0 = never)")
    tg.add_argument("--arms", type=Path, default=None,
                    help="target exactly these arms (JSON list of [file, line, index]) instead of the missing ones")
    tc = sub.add_parser("target-check", help="run an item's own test file(s) and report which target branches they take")
    tc.add_argument("--repo", type=Path, required=True)
    tc.add_argument("--python", type=Path, required=True)
    tc.add_argument("--tests", required=True)
    tc.add_argument("--files", required=True, help="test file names inside --tests, comma separated")
    tc.add_argument("--item", type=Path, required=True)
    tc.add_argument("--source", required=True)
    tc.add_argument("--omit", default="")
    tc.add_argument("--subprocess-coverage", action="store_true")
    tc.add_argument("--c-build-dir", type=Path, default=None)
    tc.add_argument("--c-binary", type=Path, default=None)
    tc.add_argument("--out", type=Path, default=None, help="write {hit, miss} JSON here")
    tc.add_argument("--taken-out", type=Path, default=None, help="write every branch the files took (all scored files)")
    sd = sub.add_parser("cov-cache-seed", help="seed coverage-gaps's incremental cache from the last measurement")
    sd.add_argument("--repo", type=Path, required=True)
    sd.add_argument("--tests", required=True)
    sd.add_argument("--metrics", type=Path, required=True, help="runs/<stem>.tests.metrics.json")
    sd.add_argument("--cache", type=Path, required=True)
    sd.add_argument("--source", default="")
    sd.add_argument("--omit", default="")
    sd.add_argument("--c-build-dir", type=Path, required=True)
    sd.add_argument("--c-binary", type=Path, required=True)
    mg = sub.add_parser("merge-r0", help="append the tests of test_r0_temp.py to test_r0.py (renaming clashes) and delete the temp file")
    mg.add_argument("--tests", type=Path, required=True, help="the agent suite directory")
    mg.add_argument("--src", default="test_r0_temp.py")
    mg.add_argument("--dst", default="test_r0.py")
    mg.add_argument("--label", default="", help="comment header for this block (the target id)")
    mg.add_argument("--python", type=Path, default=None, help="if given, run the merged file and roll back on failure")
    mg.add_argument("--repo", type=Path, default=None)
    mg.add_argument("--tests-rel", default="")
    ec = sub.add_parser("events-close", help="end a session's in-session record: meta data, the measured suite, gzip")
    ec.add_argument("--dir", type=Path, required=True, help="the record directory next to the trajectory (<stem>.events)")
    ec.add_argument("--tests", type=Path, required=True, help="the agent suite directory, after drop-fail and drop-unit")
    ec.add_argument("--meta", action="append", default=[], help="key=value for the meta record (round, runner, ...)")
    args = parser.parse_args()
    if getattr(args, "python", None) is not None:
        args.python = venv_python(args.python)   # pytest runs with cwd=repo
    if args.cmd == "drop-fail":
        c_cov = c_cov_of(args.c_build_dir.resolve() if args.c_build_dir else None,
                         args.c_binary.resolve() if args.c_binary else None, args.source, args.omit,
                         plain=args.plain_binary.resolve() if args.plain_binary else None)
        session = {"cpus": int(args.session_cpus), "mode": args.session_mode or "?"} \
            if args.session_cpus.isdigit() else None
        return drop_failing_tests(args.repo.resolve(), args.tests, args.python, entry_log=args.entry_log,
                                  prepass=args.prepass, c_cov=c_cov, subprocess_coverage=args.subprocess_coverage,
                                  source=args.source, omit=args.omit, cache=args.cache, round_id=str(args.round),
                                  session=session)
    if args.cmd == "drop-unit":
        return drop_unit_tests(args.repo.resolve(), args.tests, args.packages, args.entries, entry_log=args.entry_log)
    if args.cmd == "snapshot":
        return snapshot_agent_tests(args.src.resolve(), args.dst.resolve())
    if args.cmd == "audit":
        hits = audit_tests(args.tests.resolve())
        print("\n".join(hits))
        return 1 if hits else 0
    if args.cmd == "keep-prior":
        return keep_prior_tests(args.prior.resolve(), args.current.resolve(), str(args.round))
    if args.cmd == "targets-gather":
        return gather_targets(args.repo.resolve(), args.coverage_json, args.out, per_branch=args.per_branch,
                              only_files=parse_list(args.files) or None, max_arms=args.max_arms, arms=args.arms)
    if args.cmd == "target-check":
        return target_check(args.repo.resolve(), args.tests, parse_list(args.files), args.item, args.python,
                            args.source, args.omit, subprocess_coverage=args.subprocess_coverage,
                            c_build_dir=args.c_build_dir.resolve() if args.c_build_dir else None,
                            c_binary=args.c_binary.resolve() if args.c_binary else None, out=args.out,
                            taken_out=args.taken_out)
    if args.cmd == "cov-cache-seed":
        return seed_cov_cache(args.repo.resolve(), args.tests, args.metrics, args.cache,
                              c_cov_of(args.c_build_dir.resolve(), args.c_binary.resolve(), args.source, args.omit))
    if args.cmd == "events-close":
        tests, support = _suite_files(args.tests) if args.tests.is_dir() else ({}, {})
        meta = dict(kv.split("=", 1) for kv in args.meta if "=" in kv)
        now = time.time()
        events.close(args.dir, [{"kind": "meta", "t0": round(now, 3), **meta},
                                {"kind": "round-end", "t0": round(now, 3), "tests": tests, "support": support}])
        return 0
    if args.cmd == "merge-r0":
        return merge_r0(args.tests.resolve(), args.src, args.dst, args.label,
                        python=args.python, repo=args.repo.resolve() if args.repo else None, tests_rel=args.tests_rel)
    text = gaps_report(
        args.repo.resolve(), args.tests, args.python, args.source, args.omit,
        subprocess_coverage=args.subprocess_coverage,
        c_build_dir=args.c_build_dir.resolve() if args.c_build_dir else None,
        c_binary=args.c_binary.resolve() if args.c_binary else None,
    )
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
