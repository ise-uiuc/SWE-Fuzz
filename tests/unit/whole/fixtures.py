"""Tiny coverage JSONs, metrics and partitions for the whole-program tests (the shapes the measurement writes)."""
from __future__ import annotations

import json
from pathlib import Path


def cov(files: dict[str, tuple[list, list]]) -> dict:
    """files: name -> (taken [[line, arm], ...], missed [[line, arm], ...])."""
    out = {}
    for f, (taken, missed) in files.items():
        out[f] = {"executed_branches": [list(a) for a in taken], "missing_branches": [list(a) for a in missed],
                  "summary": {"num_branches": len(taken) + len(missed), "covered_branches": len(taken),
                              "num_statements": 10, "covered_lines": 5, "missing_lines": 5, "missing_branches": len(missed),
                              "excluded_lines": 0}}
    return {"meta": {}, "files": out, "totals": {}}


def metrics(doc: dict, cli: dict | None = None) -> dict:
    def block(d):
        files = {f: {"branch": {"covered": e["summary"]["covered_branches"], "total": e["summary"]["num_branches"]},
                     "line": {"covered": 5, "total": 10}} for f, e in d["files"].items()}
        return {"files": files}
    up = {"coverage": block(doc)}
    if cli is not None:
        up["cli"] = {"coverage": block(cli), "other_coverage_json": "x"}
    return {"target": "whole", "upstream": up}


def arms_of(n_lines: int) -> list[list[int]]:
    return [[l, a] for l in range(1, n_lines + 1) for a in (0, 1)]


# The program: a.c and b.c (module m1), c.c (module m2); 10 lines x 2 arms each = 60 arms.
DEVELOPER = cov({"a.c": (arms_of(3), [x for x in arms_of(10) if x not in arms_of(3)]),
             "b.c": ([], arms_of(10)),
             "c.c": (arms_of(5), [x for x in arms_of(10) if x not in arms_of(5)])})
DEVELOPER_CLI = cov({"a.c": (arms_of(1), [x for x in arms_of(10) if x not in arms_of(1)]),
                 "b.c": ([], arms_of(10)),
                 "c.c": (arms_of(2), [x for x in arms_of(10) if x not in arms_of(2)])})
PARTITION = {"built_from": "fixture", "rule": "fixture", "total_arms": 60, "modules": [
    {"id": "m1", "name": "a and b", "files": ["a.c", "b.c"], "n_files": 2, "arms": 40, "developer_cov": 6, "slice": "a and b"},
    {"id": "m2", "name": "c", "files": ["c.c"], "n_files": 1, "arms": 20, "developer_cov": 10, "slice": "c"}]}


def measured(taken: dict[str, list], extra: dict | None = None, drop: tuple[str, ...] = ()) -> dict:
    """A module suite measured on the whole program: every file of DEVELOPER with the given taken arms; extra adds files
    only the worker build has; drop removes files the worker build lacks."""
    files = {}
    for f in ("a.c", "b.c", "c.c"):
        if f in drop:
            continue
        t = [list(a) for a in taken.get(f, [])]
        files[f] = (t, [a for a in arms_of(10) if a not in t])
    for f, (t, m) in (extra or {}).items():
        files[f] = (t, m)
    return cov(files)


def write(p: Path, doc) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc) if not isinstance(doc, str) else doc, encoding="utf-8")
    return p


CURVE_HEAD = "round\tpassed\tfailed\tskipped\tbranch_pct\tbranches\tline_pct\tlines\tweak_asserts\tspent\n"


def curve(spent: dict[int, float]) -> str:
    return CURVE_HEAD + "".join(f"{r}\t1\t0\t0\t1.00\t1/1\t1.00\t1/1\t0/0\t{s}\n" for r, s in sorted(spent.items()))
