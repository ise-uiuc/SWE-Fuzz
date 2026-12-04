#!/usr/bin/env python3
"""Keep the agent's clone free of harness by-products.

`baseline` records every file in the clone right after setup (the pristine
checkout plus the build and the editable install). `sweep` deletes any file
that is not in that list: coverage data, pytest caches, logs the developer suite
wrote during measurement, files an agent left outside its own directory. The
agent's own suite (agent_tests/), the venv and .git are never touched, and
bytecode caches are ignored both ways.

    workspace.py baseline --repo work/<m>/repo --out work/<m>/baseline.lst
    workspace.py sweep    --repo work/<m>/repo --baseline work/<m>/baseline.lst
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

SKIP_DIRS = {".git", ".venv", "agent_tests", "__pycache__"}


def _files(repo: Path) -> set[str]:
    out: set[str] = set()
    for root, dirs, files in os.walk(repo):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            if f.endswith(".pyc"):
                continue
            out.add(os.path.relpath(os.path.join(root, f), repo))
    return out


def baseline(repo: Path, out: Path) -> int:
    files = sorted(_files(repo))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(files) + "\n", encoding="utf-8")
    print(f"baseline: {len(files)} files -> {out}")
    return 0


def sweep(repo: Path, baseline_file: Path) -> int:
    if not baseline_file.is_file():
        print(f"sweep: no baseline at {baseline_file} (run `swefuzz setup <module>`); nothing swept")
        return 0
    keep = set(baseline_file.read_text(encoding="utf-8").split("\n"))
    keep_dirs = {""}
    for rel in keep:
        p = Path(rel)
        for parent in p.parents:
            keep_dirs.add(str(parent) if str(parent) != "." else "")
    extra = sorted(_files(repo) - keep)
    parents: set[str] = set()
    for rel in extra:
        try:
            (repo / rel).unlink()
            print(f"sweep: removed {rel}")
        except OSError as e:
            print(f"sweep: could not remove {rel}: {e}")
        parents.add(str(Path(rel).parent))
    # Directories that only existed to hold removed files go too (deepest first).
    for d in sorted(parents, key=lambda s: -len(s)):
        while d and d not in keep_dirs:
            path = repo / d
            try:
                if path.is_dir() and not any(path.iterdir()):
                    path.rmdir()
                    print(f"sweep: removed empty dir {d}/")
                else:
                    break
            except OSError:
                break
            d = str(Path(d).parent) if str(Path(d).parent) != "." else ""
    if not extra:
        print("sweep: clean")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("baseline")
    b.add_argument("--repo", type=Path, required=True)
    b.add_argument("--out", type=Path, required=True)
    s = sub.add_parser("sweep")
    s.add_argument("--repo", type=Path, required=True)
    s.add_argument("--baseline", type=Path, required=True)
    args = ap.parse_args()
    if args.cmd == "baseline":
        return baseline(args.repo.resolve(), args.out)
    return sweep(args.repo.resolve(), args.baseline)


if __name__ == "__main__":
    raise SystemExit(main())
