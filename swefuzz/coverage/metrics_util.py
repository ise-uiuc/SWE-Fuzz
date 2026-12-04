"""Coverage JSON helpers shared by measurement, closed-loop gaps and checkpoints.

Both languages produce coverage.py-shaped JSON (coverage.py itself for Python,
swefuzz/coverage/gcov.py for gcov). summarize_coverage_json() turns that into the
harness's own summary:

    {"branch": {"covered": n, "total": n, "pct": x},      # primary score
     "line":   {"covered": n, "total": n, "pct": x},      # secondary
     "files":  {path: {"branch": {...}, "line": {...},
                       "missing_lines": [...], "partial_lines": [...]}}}

partial_lines are executed lines with at least one branch never taken.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

DEFAULT_OMIT = ("*/agent_tests/*", "*/.venv/*", "*/__pycache__/*", "*/.pytest_cache/*")


def parse_list(raw: str) -> list[str]:
    return [part for part in (raw or "").replace(",", " ").split() if part]


def write_coveragerc(path: Path, source: str, extra_omit: list[str], *, parallel: bool = False) -> None:
    omit = list(DEFAULT_OMIT)
    for item in extra_omit:
        item = item.strip()
        if item and item not in omit:
            omit.append(item)
    lines = ["[run]", "source ="]
    lines.extend(f"    {item}" for item in parse_list(source) or [source])
    lines.append("branch = True")
    if parallel:
        # Needed when the suite spawns the program: each process writes its own
        # data file instead of clobbering the parent's, and they are combined.
        lines.append("parallel = True")
    lines.append("omit =")
    lines.extend(f"    {pat}" for pat in omit)
    lines.extend(["", "[report]", "skip_empty = True", "ignore_errors = True", ""])
    path.write_text("\n".join(lines), encoding="utf-8")


def _pct(covered: Any, total: Any) -> float | None:
    if not isinstance(covered, (int, float)) or not isinstance(total, (int, float)) or total <= 0:
        return None
    return round(100.0 * covered / total, 2)


def _block(summary: dict, cov_key: str, tot_key: str) -> dict[str, Any]:
    covered, total = summary.get(cov_key) or 0, summary.get(tot_key) or 0
    return {"covered": covered, "total": total, "pct": _pct(covered, total)}


def summarize_coverage_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    files: dict[str, Any] = {}
    for fpath, info in (data.get("files") or {}).items():
        summary = info.get("summary") or {}
        missing_lines = set(info.get("missing_lines") or [])
        partial = sorted({b[0] for b in (info.get("missing_branches") or [])
                          if isinstance(b, list) and b and isinstance(b[0], int) and b[0] > 0
                          and b[0] not in missing_lines})
        files[fpath] = {
            "branch": _block(summary, "covered_branches", "num_branches"),
            "line": _block(summary, "covered_lines", "num_statements"),
            "missing_lines": info.get("missing_lines") or [],
            "partial_lines": partial,
        }
    totals = data.get("totals") or {}
    return {
        "branch": _block(totals, "covered_branches", "num_branches"),
        "line": _block(totals, "covered_lines", "num_statements"),
        "files": files,
    }


def format_cov(summary: dict[str, Any] | None) -> str:
    if not summary:
        return "no coverage data"
    b, ln = summary.get("branch") or {}, summary.get("line") or {}
    return (f"branch {b.get('pct')}% ({b.get('covered')}/{b.get('total')}), "
            f"line {ln.get('pct')}% ({ln.get('covered')}/{ln.get('total')})")
