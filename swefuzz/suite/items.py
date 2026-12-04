"""Targeted items: missed arms grouped per function (gather_targets, F-50, F-54), the unit verdict, merge into
test_r0.py.

gather_items, target_check and merge_r0 at the end are the job-level wrappers.
"""

from __future__ import annotations

import ast
import contextlib
import io
import os
import tempfile
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from .. import known


def _collect_functions(tree: ast.AST) -> list[tuple[str, int, int]]:
    found: list[tuple[str, int, int]] = []

    def walk(nodes: list[ast.stmt], prefix: str) -> None:
        for node in nodes:
            if isinstance(node, ast.ClassDef):
                q = f"{prefix}.{node.name}" if prefix else node.name
                walk(node.body, q)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                q = f"{prefix}.{node.name}" if prefix else node.name
                end = getattr(node, "end_lineno", node.lineno) or node.lineno
                found.append((q, node.lineno, end))
                walk(node.body, q)

    walk(list(getattr(tree, "body", [])), "")
    return found


def _resolve_source_file(repo: Path, cov_path: str) -> Path | None:
    rel = cov_path.replace("\\", "/")
    for cand in (repo / rel, repo / "src" / rel, Path(rel)):
        if cand.is_file():
            return cand.resolve()
    name = Path(rel).name
    hits = [p for p in repo.rglob(name) if ".venv" not in p.parts and "agent_tests" not in p.parts]
    if len(hits) == 1:
        return hits[0].resolve()
    return None


def _functions_for(repo: Path, cov_path: str, info: dict) -> list[tuple[str, int, int]]:
    """Function spans: from gcov for C, from the AST for Python."""
    spans = info.get("gcov_functions")
    if spans:
        return [(str(q), int(s), int(e)) for q, s, e in spans]
    src_path = _resolve_source_file(repo, cov_path)
    if src_path is None:
        return []
    try:
        return _collect_functions(ast.parse(src_path.read_text(encoding="utf-8")))
    except (SyntaxError, UnicodeDecodeError):
        return []


def _target_id(fpath: str, func: str, line: int) -> str:
    base = Path(fpath).stem
    q = re.sub(r"[^A-Za-z0-9_]+", "_", func).strip("_") or f"L{line}"
    return f"{base}__{q}"


UNIT_MAX = 100   # arms per targeted item: a function with more is split in line order 
_NOT_A_NAME = {"if", "for", "while", "switch", "return", "sizeof", "defined", "alignof", "_Alignof", "__attribute__",
               "decltype", "noexcept", "static_assert", "_Static_assert"}


def _code_lines(src: list[str], a: int, e: int) -> list[tuple[int, str]]:
    """(line, code) for lines a..e of a C file: comments removed, preprocessor lines and macro bodies blank."""
    out, block = [], False
    for n in range(a, min(e, len(src)) + 1):
        t = src[n - 1]
        if not block and (t.lstrip().startswith("#") or (n > 1 and src[n - 2].rstrip().endswith("\\"))):
            out.append((n, ""))
            continue
        code, i = "", 0
        while i < len(t):
            if block:
                j = t.find("*/", i)
                block, i = (True, len(t)) if j < 0 else (False, j + 2)
            elif t.startswith("/*", i):
                block, i = True, i + 2
            elif t.startswith("//", i):
                break
            else:
                code, i = code + t[i], i + 1
        out.append((n, code))
    return out


def _definition(code: list[tuple[int, str]]) -> tuple[str, int] | None:
    """The first function definition in (line, code) pairs: (name, line of the name), or None. A name counts when
    `name(` at the top level is followed by `{` before any `;` (a prototype, a statement or a table is no definition)."""
    name, depth = None, 0
    for n, t in code:
        for m in re.finditer(r"[{};]|([A-Za-z_][\w:~]*)\s*\(", t):
            if m.group(1):
                if depth == 0 and name is None and m.group(1) not in _NOT_A_NAME:
                    name = (m.group(1), n)
            elif m.group(0) == "{":
                if depth == 0 and name:
                    return name
                depth += 1
            elif m.group(0) == "}":
                depth = max(depth - 1, 0)
            elif depth == 0:
                name = None
    return None


def _source_spans(src: list[str], q: str, s: int, e: int) -> list[tuple[str, int, int]]:
    """Split a gcov function span at the function ends in the source. gcov keeps no record of a function inlined
    everywhere (av_always_inline, zend_always_inline), so its lines join the span of the function before it. A `}` in column 0 ends a function when a
    definition follows within the span; that piece is named after it."""
    code = _code_lines(src, s, e)
    spans, name, start = [], q, s
    for k, (n, t) in enumerate(code):
        if n < e and t.startswith("}") and not t.startswith("};"):
            nxt = _definition(code[k + 1:])
            if nxt:
                spans.append((name, start, n))
                name, start = nxt
    spans.append((name, start, e))
    return spans


def _parts(brs: list[tuple[int, int]], cap: int) -> list[list[tuple[int, int]]]:
    """An item's arms in ceil(n/cap) parts of near-equal size, in line order. A cut moves to the nearest line
    boundary while every part stays within the cap, so one line's arms stay together where they can."""
    if cap <= 0 or len(brs) <= cap:
        return [brs]
    k = -(-len(brs) // cap)
    cuts = [round(j * len(brs) / k) for j in range(1, k)]
    for j, c in enumerate(cuts):
        lo, hi = (cuts[j - 1] if j else 0), (cuts[j + 1] if j + 1 < len(cuts) else len(brs))
        for c2 in sorted(range(lo + 1, hi), key=lambda x: abs(x - c)):
            if brs[c2][0] != brs[c2 - 1][0] and c2 - lo <= cap and hi - c2 <= cap:
                cuts[j] = c2
                break
    bounds = [0] + cuts + [len(brs)]
    return [brs[a:b] for a, b in zip(bounds, bounds[1:])]


def gather_targets(repo: Path, coverage_json: Path, out: Path, *, per_branch: bool = False,
                   only_files: list[str] | None = None, max_arms: int = 0, arms: Path | None = None) -> int:
    """From a saved *.coverage.json, list the branches the suite does not take,
    grouped into items (one function each, or one branch each with --per-branch),
    largest first. A C function's gcov span is split at the function ends in the
    source; with max_arms, a function with more arms becomes parts of at most that
    many (`<id>_p<j>of<k>`, lines of the part). Each item carries the source text
    of its lines so the task prompt can quote them. With arms (a JSON list of
    [file, line, index], F-54), the targets are exactly those arms instead of the
    missing ones; each must be an arm of the coverage JSON, or nothing is written.
    Written as JSON: {"source": ..., "items": [...]}."""
    data = json.loads(coverage_json.read_text(encoding="utf-8"))
    files = data.get("files") or {}
    listed: dict[str, list[tuple[int, int]]] | None = None
    if arms is not None:
        want = {(str(f), int(l), int(i)) for f, l, i in json.loads(arms.read_text(encoding="utf-8"))}
        known = {(f, int(b[0]), int(b[1])) for f, info in files.items() for k in ("executed_branches", "missing_branches")
                 for b in info.get(k) or [] if isinstance(b, list) and len(b) >= 2}
        if want - known:
            first = sorted(want - known)[0]
            print(f"targets-gather: {len(want - known)} listed arm(s) are not arms of {coverage_json} (first: {first}); "
                  "nothing written", file=sys.stderr)
            return 2
        listed = {}
        for f, l, i in want:
            listed.setdefault(f, []).append((l, i))
    items: list[dict] = []
    for fpath, info in files.items():
        if only_files and fpath not in only_files:
            continue
        if listed is not None:
            missing = sorted(listed.get(fpath, []))
        else:
            missing = [(int(b[0]), int(b[1])) for b in (info.get("missing_branches") or []) if isinstance(b, list) and len(b) >= 2]
        if not missing:
            continue
        funcs = _functions_for(repo, fpath, info)
        src_path = _resolve_source_file(repo, fpath)
        src = src_path.read_text(encoding="utf-8", errors="replace").split("\n") if src_path else []
        if info.get("gcov_functions") and src:
            funcs = [p for q, s, e in funcs for p in _source_spans(src, q, s, e)]
        executed = set(info.get("executed_lines") or [])

        def span_of(line: int) -> tuple[str, int, int]:
            for q, s, e in funcs:
                if s <= line <= e:
                    return q, s, e
            return "?", line, line

        groups: dict[tuple, list[tuple[int, int]]] = {}
        for line, idx in missing:
            q, s, e = span_of(line)
            key = (q, s, e, line) if per_branch else (q, s, e)
            groups.setdefault(key, []).append((line, idx))
        for key, brs in groups.items():
            q, s, e = key[0], key[1], key[2]
            brs.sort()
            parts = [brs] if per_branch else _parts(brs, max_arms)
            for j, part in enumerate(parts, 1):
                item = {
                    "id": _target_id(fpath, q, brs[0][0]) + (f"_L{brs[0][0]}" if per_branch else "")
                          + (f"_p{j}of{len(parts)}" if len(parts) > 1 else ""),
                    "file": fpath, "function": q, "start": s, "end": e,
                    "branches": [[l, i] for l, i in part],
                    "line_text": {str(l): (src[l - 1].strip() if 0 < l <= len(src) else "") for l, _ in part},
                    "line_executed": {str(l): (l in executed) for l, _ in part},
                }
                if len(parts) > 1:
                    item.update(start=part[0][0], end=part[-1][0])
                items.append(item)
    items.sort(key=lambda it: (-len(it["branches"]), it["file"], it["start"]))
    head = {"source": str(coverage_json)} | ({"arms": str(arms)} if arms is not None else {})
    out.write_text(json.dumps(head | {"items": items}, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"targets-gather: {sum(len(i['branches']) for i in items)} {'listed' if arms is not None else 'untaken'} "
          f"branches in {len(items)} items -> {out}")
    return 0


# ---- job-level wrappers ----------------------------------------------------------------------------------------------

def target_file_id(stem: str, item_id: str) -> str:
    """F-53: a unit's id as it goes into file names (`<stem>.target.<id>.<time>.traj.jsonl.oom`): kept when it fits in
    255 bytes, else its head and the 12-hex sha1 of the whole id (GCC and LLVM ids can be longer)."""
    import hashlib
    limit = 255 - len(stem) - 8 - 31     # ".target." and ".<15-char time>.traj.jsonl.oom", the longest suffix
    if len(item_id) <= limit:
        return item_id
    return f"{item_id[:limit - 13]}_{hashlib.sha1(item_id.encode()).hexdigest()[:12]}"


def gather_items(repo: Path, coverage_json: Path, *, arms: list[tuple[str, int, int]] | None = None,
                 max_arms: int = UNIT_MAX) -> dict:
    """gather_targets on a coverage JSON: {"source", ["arms"], "items"}; arms: target exactly these (F-54)."""
    with tempfile.TemporaryDirectory(prefix="gather-") as tmp:
        out, arms_file = Path(tmp) / "items.json", None
        if arms is not None:
            arms_file = Path(tmp) / "arms.json"
            arms_file.write_text(json.dumps([list(a) for a in arms]), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            rc = gather_targets(Path(repo).resolve(), Path(coverage_json), out, max_arms=max_arms, arms=arms_file)
        if rc != 0:
            raise ValueError(f"targets-gather: some listed arms are not arms of {coverage_json}")
        return json.loads(out.read_text(encoding="utf-8"))


@dataclass
class Verdict:
    hit: list[list[int]]          # target arms the unit's files took
    miss: list[list[int]]
    taken_all: list[list]         # [file, line, index] of every arm the files took (credit, F-52)
    pytest: dict
    audit: list[str]              # lines naming coverage internals or harness paths (F-34)


def target_check(build, executor, suite: Path, files: list[str], item: dict) -> Verdict:
    """target-check on the host: run the unit's own test file(s) alone on the instrumented copy."""
    from ..coverage.scorer import Scorer
    from ..feedback.target_check import target_check as check
    repo, suite = build.repo.resolve(), Path(suite).resolve()
    scorer = Scorer(build, executor)
    with tempfile.TemporaryDirectory(prefix="target-check-") as tmp, scorer._env():
        item_path, out, taken = Path(tmp) / "item.json", Path(tmp) / "verdict.json", Path(tmp) / "taken.json"
        item_path.write_text(json.dumps(item), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            check(repo, os.path.relpath(suite, repo), list(files), item_path, build.venv_python,
                  build.target.cov_source, build.target.cov_omit, subprocess_coverage=False,
                  c_build_dir=build.build_dir.resolve(), c_binary=build.measure_binary.resolve(), out=out,
                  taken_out=taken)
        v = json.loads(out.read_text(encoding="utf-8"))
        all_taken = json.loads(taken.read_text(encoding="utf-8")) if taken.is_file() else []
    return Verdict([list(h) for h in v["hit"]], [list(m) for m in v["miss"]], all_taken, v["pytest"], v["audit"])


def merge_r0(suite: Path, src: str, dst: str, label: str, *, build, executor) -> bool:
    """Append a unit's tests (src) to dst (test_r0.py); the merged file is run and rolled back if it fails (the unit
    file is then kept as test_r0_<label>.py). True when merged."""
    from ..coverage.scorer import Scorer
    from .merge import merge_r0 as merge
    repo, suite = build.repo.resolve(), Path(suite).resolve()
    out = io.StringIO()
    with Scorer(build, executor)._env(), contextlib.redirect_stdout(out):
        merge(suite, src, dst, label, python=build.venv_python, repo=repo, tests_rel=os.path.relpath(suite, repo))
    text = out.getvalue()
    sys.stderr.write(text)
    return "merge-r0: appended" in text

