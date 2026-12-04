"""`coverage-gaps`: measure the suite on disk (incremental within a session) and list the missed branches per
function, largest first (the gap report the agent reads).

Run as `python -m swefuzz.feedback.gap_report`.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
from collections import defaultdict
from pathlib import Path

from ..coverage import gcov
from . import events
from .. import known
from ..coverage.metrics_util import format_cov, summarize_coverage_json
from ..suite.incremental import _counted, _merge_cov, _suite_files
from ..suite.items import _functions_for
from ..suite.runner import COUNTS, SuiteRun, c_cov_of, run_pytest, suite_fingerprint


MODULE_BUCKET = "<module>"
GAP_LINES_MIN = 400
GAP_LINES_MAX = 2500


def _compress_lines(nums: list[int]) -> str:
    if not nums:
        return ""
    nums = sorted(set(nums))
    parts: list[str] = []
    start = prev = nums[0]
    for n in nums[1:]:
        if n == prev + 1:
            prev = n
            continue
        parts.append(f"{start}-{prev}" if start != prev else str(start))
        start = prev = n
    parts.append(f"{start}-{prev}" if start != prev else str(start))
    return ", ".join(parts)


def _assign_line(n: int, funcs: list[tuple[str, int, int]]) -> str:
    hits = [(q, s, e) for q, s, e in funcs if s <= n <= e]
    if not hits:
        return MODULE_BUCKET
    return min(hits, key=lambda t: (t[2] - t[1], t[0]))[0]


def _arc_lines(info: dict, key: str) -> list[int]:
    return [b[0] for b in (info.get(key) or []) if isinstance(b, list) and b and isinstance(b[0], int) and b[0] > 0]


def _regions(funcs: list[tuple[str, int, int]], info: dict) -> list[dict]:
    """Group a file's gaps by function, branch-first.

    Per function: branches not taken (one per arc, on executed and unexecuted
    lines alike), branches taken, lines never executed, and executed lines that
    still have an untaken branch. Ranked by untaken branches, then missing lines.
    """
    missing = set(info.get("missing_lines") or [])
    miss_br: dict[str, int] = defaultdict(int)
    hit_br: dict[str, int] = defaultdict(int)
    miss_lines: dict[str, set[int]] = defaultdict(set)
    partial: dict[str, set[int]] = defaultdict(set)
    for n in _arc_lines(info, "missing_branches"):
        q = _assign_line(n, funcs)
        miss_br[q] += 1
        if n not in missing:
            partial[q].add(n)
    for n in _arc_lines(info, "executed_branches"):
        hit_br[_assign_line(n, funcs)] += 1
    for n in missing:
        miss_lines[_assign_line(n, funcs)].add(n)
    start = {q: s for q, s, _e in funcs}
    rows = []
    for name in set(miss_br) | set(miss_lines):
        rows.append({
            "name": name,
            "branches_missed": miss_br.get(name, 0),
            "branches_total": miss_br.get(name, 0) + hit_br.get(name, 0),
            "missing": sorted(miss_lines.get(name, ())),
            "partial": sorted(partial.get(name, ())),
            "start": start.get(name, min(miss_lines.get(name) or partial.get(name) or {0})),
        })
    rows.sort(key=lambda r: (-r["branches_missed"], -len(r["missing"]), r["start"], r["name"]))
    return rows


def _gap_cap(total_branches: int) -> int:
    """How many gap items (untaken branches + missing lines) the report lists:
    400 fits a ~500-branch program; a whole interpreter (lua: 6.6k branches)
    would show a handful of functions, so the cap scales with the denominator
    and stays within a few thousand tokens."""
    return max(GAP_LINES_MIN, min(GAP_LINES_MAX, int(0.3 * total_branches)))


def _format_gaps(file_rows: list[tuple[str, list[dict]]], total_branches: int) -> list[str]:
    ranked = [(fpath, row) for fpath, rows in file_rows for row in rows]
    ranked.sort(key=lambda t: (-t[1]["branches_missed"], -len(t[1]["missing"]), t[0], t[1]["start"]))
    lines = ["Gaps, most untaken branches first. Each entry: file  function - branches not taken / "
             "branches in the function; lines never executed; executed lines with an untaken branch."]
    shown = omitted = 0
    cap = _gap_cap(total_branches)
    for fpath, row in ranked:
        weight = row["branches_missed"] + len(row["missing"])
        if shown >= cap:
            omitted += 1
            continue
        parts = [f"branches {row['branches_missed']}/{row['branches_total']} untaken"]
        if row["missing"]:
            parts.append(f"unexecuted {_compress_lines(row['missing'])}")
        if row["partial"]:
            parts.append(f"untaken branch at {_compress_lines(row['partial'])}")
        lines.append(f"- {fpath}  {row['name']} - " + "; ".join(parts))
        shown += weight
    if omitted:
        lines.append(f"(plus {omitted} more functions with smaller gaps, not listed)")
    return lines


def gaps_report(
    repo: Path,
    tests_rel: str,
    python: Path,
    source: str,
    omit: str,
    *,
    subprocess_coverage: bool = False,
    c_build_dir: Path | None = None,
    c_binary: Path | None = None,
) -> str:
    """Measure the agent suite on disk and describe what it does not reach.

    Printed by `coverage-gaps`, the closed harness's tool on the agent's PATH.
    It runs only `tests_rel`; C coverage comes from the measurement copy.
    With SWEFUZZ_COV_CACHE (set for a round's session) a C suite is measured incrementally;
    """
    tests_dir = repo / tests_rel
    title = f"## Current coverage of {source} (harness measurement of {tests_rel})"
    if not tests_dir.is_dir() or not any(tests_dir.rglob("test_*.py")):
        return f"{title}\nNo tests on disk yet, so nothing is covered.\n"
    t0 = time.time()
    c_cov = c_cov_of(c_build_dir, c_binary, source, omit)
    cache = os.environ.get("SWEFUZZ_COV_CACHE", "").strip()
    note = ""
    record: dict = {}                       # the in-session record (feedback/events.py)
    with tempfile.TemporaryDirectory(prefix="coverage-gaps-") as tmp:
        if cache and c_cov is not None:
            run, note = measure_incremental(repo, tests_rel, python, Path(tmp), source=source, omit=omit,
                                            c_cov=c_cov, cache=Path(cache), record=record)
        else:
            run = run_pytest(repo, [tests_rel], python, Path(tmp), source=source, omit=omit,
                             c_cov=c_cov, subprocess_coverage=subprocess_coverage)
            if events.directory() is not None:
                record.update(mode="full", files=_suite_files(tests_dir)[0], taken=events.arms(run.raw))
        counts, raw_files = known.need(run.counts), run.raw   # a junit not read stops it (Held), as the coverage
        cov = summarize_coverage_json(run.cov_json) or {}
    lines = [
        title,
        f"pytest: {counts['passed']} passed, {counts['failed']} failed, {counts['errors']} errors, "
        f"{counts['skipped']} skipped",
        f"coverage: {format_cov(cov)}. Branch coverage is the score; line coverage is secondary.",
    ]
    if note:
        lines.append(f"({note})")
    keep: dict[str, set[str]] | None = None
    total = int((cov.get("branch") or {}).get("total") or 0)
    score = {k: (cov.get("branch") or {}).get(k) for k in ("covered", "total")}
    lines.append("")
    file_rows: list[tuple[str, list[dict]]] = []
    for fpath, info in raw_files.items():
        if not (info.get("missing_lines") or info.get("missing_branches")):
            continue
        rows = _regions(_functions_for(repo, fpath, info), info)
        if keep is not None:
            rows = [r for r in rows if r["name"] in keep.get(fpath, set())]
        if rows:
            file_rows.append((fpath, rows))
    if not file_rows:
        lines.append("No gaps reported: every measured branch and line is reached.")
    else:
        lines.extend(_format_gaps(file_rows, total))
    text = "\n".join(lines) + "\n"
    (tests_dir / "coverage_gaps.txt").write_text(text, encoding="utf-8")
    events.log("coverage", t0, **record, pytest=dict(counts), score=score)
    return text


def _binary_id(c_cov: dict) -> str:
    """The measured binary and the coverage backend (SWEFUZZ_COV_BACKEND): a batch counts only for both."""
    st = Path(c_cov["binary"]).stat()
    return f"{st.st_size}:{st.st_mtime_ns}:{gcov.backend()}"


def _cache_write(cache: Path, binary_id: str, batches: list[dict]) -> None:
    cache.mkdir(parents=True, exist_ok=True)
    keep = {b["cov"] for b in batches}
    for f in cache.glob("batch-*.json"):
        if f.name not in keep:
            f.unlink()
    (cache / "index.json").write_text(json.dumps({"binary": binary_id, "batches": batches}), encoding="utf-8")


def _cache_read(cache: Path, binary_id: str) -> list[dict]:
    try:
        d = json.loads((cache / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if d.get("binary") != binary_id:
        return []
    return [b for b in d.get("batches") or [] if (cache / b["cov"]).is_file()]


def measure_incremental(repo: Path, tests_rel: str, python: Path, tmp: Path, *, source: str, omit: str,
                        c_cov: dict, cache: Path, record: dict | None = None) -> tuple[SuiteRun, str]:
    """`record` (the in-session record) gets the files this call ran and the arms that run took."""
    record = {} if record is None else record
    tests_dir = repo / tests_rel
    tests, support = _suite_files(tests_dir)
    bid = _binary_id(c_cov)
    valid = [b for b in _cache_read(cache, bid) if _counted(b)
             and all(tests.get(f) == h for f, h in b["files"].items())
             and all(support.get(f) == h for f, h in b["support"].items())]
    held = {f for b in valid for f in b["files"]}
    todo = sorted(f for f in tests if f not in held)
    if todo:
        paths = [tests_rel] if not valid else [f"{tests_rel}/{f}" for f in todo]
        run = run_pytest(repo, paths, python, tmp, source=source, omit=omit, c_cov=c_cov, mount_tests=tests_dir)
        if not run.cov_json.is_file():           # a subset run's report alone would hide what the rest covers
            run = run_pytest(repo, [tests_rel], python, tmp, source=source, omit=omit, c_cov=c_cov)
            record.update(mode="full", files=dict(tests), taken=events.arms(run.raw))
            return run, "measured from scratch (no coverage from the incremental run)"
        record.update(mode="incremental", files={f: tests[f] for f in todo}, reused=len(held),
                      taken=events.arms(run.raw))
        n = 1 + max([int(b["cov"][6:-5]) for b in valid] or [0])
        cache.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(run.cov_json, cache / f"batch-{n}.json")
        valid.append({"files": {f: tests[f] for f in todo}, "support": dict(support), "cov": f"batch-{n}.json",
                      "counts": known.need(run.counts)})
    else:
        record.update(mode="incremental", files={}, reused=len(held))
    if not valid:                                 # test files only where the cache does not look (crashes/)
        run = run_pytest(repo, [tests_rel], python, tmp, source=source, omit=omit, c_cov=c_cov)
        record.update(mode="full", files=dict(tests), taken=events.arms(run.raw))
        return run, ""
    _cache_write(cache, bid, valid)
    merged = tmp / "merged.coverage.json"
    merged.write_text(json.dumps(_merge_cov([cache / b["cov"] for b in valid])), encoding="utf-8")
    counts = {k: sum(b["counts"][k] for b in valid) for k in COUNTS}
    raw = json.loads(merged.read_text(encoding="utf-8")).get("files") or {}
    note = (f"ran {len(todo)} new or changed test files; reused {len(held)} measured earlier this round"
            if held else f"ran all {len(todo)} test files")
    return SuiteRun(1 if counts.get("failed") or counts.get("errors") else 0, [], dict(counts), raw, merged), note


def seed_cov_cache(repo: Path, tests_rel: str, metrics: Path, cache: Path, c_cov: dict) -> int:
    """Start a round's cache from the last measurement when the suite is still what it measured."""
    try:
        m = json.loads(metrics.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print("cov-cache-seed: no previous measurement", flush=True)
        return 0
    tests_dir = repo / tests_rel
    cov = metrics.parent / (m.get("coverage_json") or "")
    if not m.get("suite_fingerprint") or m["suite_fingerprint"] != suite_fingerprint(tests_dir, c_cov) \
            or not cov.is_file():
        print("cov-cache-seed: suite changed since the last measurement; first coverage-gaps runs it all", flush=True)
        return 0
    tests, support = _suite_files(tests_dir)
    cache.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(cov, cache / "batch-1.json")
    counts = {k: v for k, v in (m.get("pytest") or {}).items() if k in COUNTS}
    _cache_write(cache, _binary_id(c_cov), [{"files": tests, "support": support, "cov": "batch-1.json",
                                             "counts": counts}])
    print(f"cov-cache-seed: {len(tests)} test files from {metrics.name}", flush=True)
    return 0
