"""`target-check`: run a targeted unit's own test file(s) and mark each target arm taken / not yet.

Run as `python -m swefuzz.feedback.target_check`.
"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import time
from pathlib import Path

from . import events
from .. import known
from ..suite.runner import audit_tests, c_cov_of, run_pytest


def target_check(repo: Path, tests_rel: str, files: list[str], item_path: Path, python: Path, source: str, omit: str, *,
                 subprocess_coverage: bool, c_build_dir: Path | None, c_binary: Path | None, out: Path | None,
                 taken_out: Path | None = None) -> int:
    """Run the item's own test file(s) alone and report which target branches they take.

    With taken_out, also write every branch those files took, in every scored
    file, so the loop can credit other pending items reached on the way. The
    verdict JSON (out) also carries the files' audit lines."""
    t0 = time.time()
    item = json.loads(item_path.read_text(encoding="utf-8"))
    tests_dir = repo / tests_rel
    paths = [f"{tests_rel}/{f}" for f in files if (tests_dir / f).is_file()]
    targets = [(int(l), int(i)) for l, i in item["branches"]]
    if not paths:
        counts, raw = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0}, {}
    else:
        with tempfile.TemporaryDirectory(prefix="target-check-") as tmp:
            run = run_pytest(repo, paths, python, Path(tmp), source=source, omit=omit,
                             c_cov=c_cov_of(c_build_dir, c_binary, source, omit), subprocess_coverage=subprocess_coverage)
        counts, raw = known.need(run.counts), run.raw   # a junit not read stops it (Held), as the coverage
    audit = audit_tests(tests_dir, files) if paths else []
    info = raw.get(item["file"]) or {}
    taken = {(int(b[0]), int(b[1])) for b in (info.get("executed_branches") or []) if isinstance(b, list) and len(b) >= 2}
    if taken_out is not None:
        all_taken = [[f, int(b[0]), int(b[1])] for f, i in raw.items()
                     for b in (i.get("executed_branches") or []) if isinstance(b, list) and len(b) >= 2]
        taken_out.write_text(json.dumps(all_taken), encoding="utf-8")
    hit = [t for t in targets if t in taken]
    miss = [t for t in targets if t not in taken]
    if events.directory() is not None:
        events.log("target-check", t0, item=item["id"], hit=len(hit), targets=len(targets), pytest=dict(counts),
                   files={f: hashlib.sha256((tests_dir / f).read_bytes()).hexdigest()[:20]
                          for f in files if (tests_dir / f).is_file()},
                   taken=events.arms(raw))
    lines = [f"## Target {item['id']}: {item['file']} {item['function']}() lines {item['start']}-{item['end']}",
             f"tests run: {' '.join(files) if paths else '(none on disk yet)'} -> {counts['passed']} passed, "
             f"{counts['failed']} failed, {counts['errors']} errors",
             f"target branches taken: {len(hit)}/{len(targets)}"]
    for l, i in targets:
        mark = "TAKEN   " if (l, i) in hit else "not yet "
        lines.append(f"  {mark} {item['file']}:{l} branch#{i}  {item['line_text'].get(str(l), '')}")
    text = "\n".join(lines) + "\n"
    sys.stdout.write(text)
    if audit:
        print(f"target-check: AUDIT {len(audit)} line(s) name coverage internals or harness paths", file=sys.stderr)
    if out is not None:
        out.write_text(json.dumps({"id": item["id"], "hit": hit, "miss": miss, "pytest": counts, "files": files,
                                   "audit": audit}, ensure_ascii=False), encoding="utf-8")
    return 0
