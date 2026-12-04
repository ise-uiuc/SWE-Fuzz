#!/usr/bin/env python3
"""In-session measurement record: which test first took which arm, at which tool call. Every measurement the agent
triggers appends one JSON line to $SWEFUZZ_EVENTS/events.jsonl (in the session's /tmp):

    coverage      coverage-gaps: the test files that call ran (path -> content hash), how many it reused,
                  the score it printed, and the arms that run took (the new or changed files only, when the
                  measurement was incremental)
    gcov          input-coverage run: the command, its directory and exit code, the arms it took, and copies of
                  the small files it named (inputs/, taken before the command ran)
    target-check  target-check (targeted sessions): the item, its test files and the arms they took

Each line has wall-clock start and end times (t0, t1); the trajectory's message timestamps tie it to one tool
call. After the session the directory is moved next to the trajectory (<stem>.events/) and
`python -m swefuzz.suite.cli events-close` adds the round's meta data and the test files that were measured. Arms are
{scored file: [line, index, line, index, ...]}, the [line, index] keys of the coverage JSON.

Nothing here prints, and every failure is swallowed: the record never changes what the agent's tools do.
"""
from __future__ import annotations

import fcntl
import gzip
import hashlib
import json
import os
import stat
import time
from pathlib import Path

INPUT_MAX = 256 * 1024                 # an input-coverage input above this is named in the record, not copied
INPUTS_TOTAL = 64 * 1024 * 1024        # copies per session


def directory() -> Path | None:
    d = os.environ.get("SWEFUZZ_EVENTS", "").strip()
    return Path(d) if d else None


def arms(files: dict | None) -> dict[str, list[int]]:
    """The taken arms of a coverage.py-shaped per-file report, flattened per file."""
    out: dict[str, list[int]] = {}
    for path, info in (files or {}).items():
        flat: list[int] = []
        for b in info.get("executed_branches") or []:
            if isinstance(b, list) and len(b) >= 2:
                flat += [int(b[0]), int(b[1])]
        if flat:
            out[path] = flat
    return out


def log(kind: str, t0: float, **fields) -> None:
    d = directory()
    if d is None:
        return
    try:
        d.mkdir(parents=True, exist_ok=True)
        line = json.dumps({"kind": kind, "t0": round(t0, 3), "t1": round(time.time(), 3), **fields},
                          separators=(",", ":")) + "\n"
        with open(d / "events.jsonl", "a", encoding="utf-8") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)          # coverage-gaps and input-coverage can run at once
            fh.write(line)
    except Exception:
        pass


def stdin_kind() -> str:
    try:
        mode = os.fstat(0).st_mode
    except OSError:
        return "closed"
    if stat.S_ISFIFO(mode):
        return "pipe"
    if stat.S_ISREG(mode):
        return "file"
    return "tty" if os.isatty(0) else "none"            # /dev/null (a character device) or nothing readable


def save_inputs(argv: list[str], cwd: str) -> dict[str, str]:
    """Copy the regular files a command names, before it runs (what the program read): argument -> copy name
    under inputs/ (content hash), or a note when it was too large. The program itself and outputs (-o) are
    skipped; stdin is not captured (stdin_kind says whether there was one)."""
    d = directory()
    if d is None:
        return {}
    out: dict[str, str] = {}
    try:
        inp = d / "inputs"
        used: int | None = None
        skip = False
        for i, tok in enumerate(argv):
            if skip:
                skip = False
                continue
            if tok in ("-o", "--output"):
                skip = True
                continue
            cand = tok.split("=", 1)[1] if tok.startswith("-") and "=" in tok else tok
            if not cand or cand.startswith("-"):
                continue
            p = Path(cand) if os.path.isabs(cand) else Path(cwd) / cand
            if not p.is_file():
                continue
            size = p.stat().st_size
            if size > INPUT_MAX:
                if i > 0:                               # argv[0] is the program: a large binary is no input
                    out[tok] = f"(not copied: {size} bytes)"
                continue
            if used is None:
                used = sum(f.stat().st_size for f in inp.iterdir()) if inp.is_dir() else 0
            if used + size > INPUTS_TOTAL:
                out[tok] = "(not copied: the session's input budget is used up)"
                continue
            data = p.read_bytes()
            name = hashlib.sha1(data).hexdigest()[:16] + "".join(p.suffixes)[-12:]
            inp.mkdir(parents=True, exist_ok=True)
            if not (inp / name).exists():
                (inp / name).write_bytes(data)
                used += size
            out[tok] = name
    except Exception:
        pass
    return out


def read(path: Path) -> list[dict]:
    """The records of an events directory (events.jsonl, or events.jsonl.gz once closed), in file order."""
    path = Path(path)
    for name, opener in (("events.jsonl.gz", gzip.open), ("events.jsonl", open)):
        f = path / name
        if f.is_file():
            out = []
            with opener(f, "rt", encoding="utf-8") as fh:
                for line in fh:
                    try:
                        out.append(json.loads(line))
                    except ValueError:                  # a line cut off by a killed session
                        continue
            return out
    return []


def close(path: Path, records: list[dict]) -> None:
    """Append the closing records and compress (after drop-fail and drop-unit)."""
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    raw, gz = path / "events.jsonl", path / "events.jsonl.gz"
    lines = raw.read_bytes() if raw.is_file() else b""
    if gz.is_file():                                    # closed before (a rerun of the step): keep what is there
        with gzip.open(gz, "rb") as fh:
            lines = fh.read() + lines
    lines += b"".join(json.dumps(r, separators=(",", ":")).encode() + b"\n" for r in records)
    with gzip.open(gz, "wb") as fh:
        fh.write(lines)
    raw.unlink(missing_ok=True)
