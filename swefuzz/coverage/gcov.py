#!/usr/bin/env python3
"""gcov adapter: report a C/C++ build's coverage in coverage.py's JSON shape.

The instrumented build lives in the measurement copy (work/<module>/build),
never in the clone the agent works in. Measuring a suite is: reset() the .gcda
counters there, run the suite against that copy's binary, collect() and
translate. Per file the output carries coverage.py's keys plus
`gcov_functions` ([name, first_line, last_line]) so the gap report can group C
lines by function. `executed_branches` / `missing_branches` list one
[line, index] entry per branch taken / not taken (index = the branch's position
on that line in gcov's order, so a branch is identified across suites; the
harness summary reads only the line numbers and the counts), on executed and
unexecuted lines alike.

One measurement per build (F-08, measure_lock): every caller that resets, runs and collects holds
<build>/.measure.lock (flock) from reset() to collect(): the in-session coverage-gaps and input-coverage, and the
host's round measurement, drop-fail and developer suite. reset() and collect() take no lock themselves.

The reader (F-03): `gcov --json-format --stdout` over the data files, read
in-process the way gcovr 8.6 reads gcc 11's text output (_gcov_raw); the report
is the one gcovr 8.6 would write, byte for byte. meta.source stays "gcovr": it
names the report's rules, not the tool.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import fnmatch
import gc
import gzip
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# the one Unknown type (swefuzz/known.py)
from .. import known
from ..known import Unknown

IGNORE_DIRS = {".git", ".venv", "agent_tests", "__pycache__"}


def gcov_bin() -> str:
    """The coverage reader: SWEFUZZ_GCOV (on the host, the pinned image's gcov copied to toolchain/bin by
    `swefuzz setup env`; F-04), else `gcov` on PATH (inside the image: the same binary)."""
    return os.environ.get("SWEFUZZ_GCOV") or shutil.which("gcov") or "gcov"


def backend() -> str:
    """The reader's name, part of the measurement caches' keys: always `gcov` (the paper's default)."""
    return "gcov"


# the build's measurement lock, in the build itself, which the session container and the host both see
LOCK_NAME = ".measure.lock"
HELD_ENV = "SWEFUZZ_MEASURE_LOCKED"    # the builds an ancestor holds (os.pathsep-separated real paths)
_held: dict[str, int] = {}


@contextlib.contextmanager
def measure_lock(build_dir: Path, env: dict | None = None):
    """Hold the build's measurement lock: flock on <build>/.measure.lock, waited for as long as another measurement
    takes (no timeout: a measurement is never skipped), released when the fd closes (a crash too; O_CLOEXEC: no
    command the run starts keeps it). Re-entered in this process, and skipped in a process whose ancestor holds it
    (HELD_ENV, set in os.environ and in `env`, the run's environment): a tool run inside a locked run waits for
    nothing. A build where the file cannot be opened is measured without the lock, with a line on stderr."""
    key = os.path.realpath(build_dir)
    if key in _held or key in os.environ.get(HELD_ENV, "").split(os.pathsep):
        _held[key] = _held.get(key, 0) + 1
        try:
            yield
        finally:
            _held[key] -= 1
            if not _held[key]:
                del _held[key]
        return
    path = os.path.join(key, LOCK_NAME)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_CREAT | os.O_CLOEXEC, 0o666)
    except OSError as e:
        print(f"gcov: no measurement lock ({path}: {e.strerror}); measuring without it", file=sys.stderr,
              flush=True)
        yield
        return
    before = os.environ.get(HELD_ENV)
    try:
        with contextlib.suppress(OSError):  # another user's (setgid build dirs, F-07) opens it read-only too
            os.fchmod(fd, 0o666)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"gcov: waiting for another measurement of {key} to end", file=sys.stderr, flush=True)
            fcntl.flock(fd, fcntl.LOCK_EX)
        _held[key] = 1
        held = os.pathsep.join(filter(None, (before, key)))
        os.environ[HELD_ENV] = held
        if env is not None:
            env[HELD_ENV] = held
        yield
    finally:
        _held.pop(key, None)
        if before is None:
            os.environ.pop(HELD_ENV, None)
        else:
            os.environ[HELD_ENV] = before
        os.close(fd)


def reset(build_dir: Path, source: str = "") -> int:
    """Delete the .gcda counters so the next run starts from zero: every one under the build, or with `source`
    only those in the scored files' object directories, the only ones collect() reads (gcovr searches just
    those directories, arm_kinds reads just the scored .gcno), so an input-coverage run does not walk a whole large
    build. A .gcda it cannot delete (another user's in a dir its
    group may not write) stops it, the paths named (F-07): its counters would carry into the next run, or gcov
    could not open it there."""
    n, failed = 0, []
    wanted = scored_sources(source)
    objdirs = sorted({str(g.parent) for g in scored_gcnos(build_dir, wanted)}) if wanted else []
    # gcovr searches the object dirs recursively, so clear them recursively too.
    tops = objdirs or [str(build_dir)]          # nothing scored found: collect() searches the whole build
    for root, dirs, files in (entry for top in tops if os.path.isdir(top) for entry in os.walk(top)):
        dirs[:] = [d for d in dirs if d not in IGNORE_DIRS]
        for f in files:
            if f.endswith(".gcda"):
                try:
                    os.unlink(os.path.join(root, f))
                    n += 1
                except FileNotFoundError:          # another run of the same build deleted it meanwhile
                    pass
                except OSError as e:
                    failed.append(f"{os.path.join(root, f)} ({e.strerror})")
    if failed:
        raise ResetFailed(f"cannot delete {len(failed)} .gcda file(s) of {build_dir}: " + "; ".join(failed[:5])
                          + (" ..." if len(failed) > 5 else ""))
    return n


class ResetFailed(RuntimeError):
    pass


def _glob_to_regex(pattern: str) -> str:
    """coverage.py omit globs ('*/src/scanners.c') -> gcovr exclude regex, matching the whole path as fnmatch does
    (not `ltests.cpp` for `*/ltests.c`)."""
    pat = pattern.strip()
    if pat.startswith("*/"):
        pat = pat[2:]
    return "(^|.*/)" + fnmatch.translate(pat).replace("(?s:", "(?:").removesuffix("\\Z") + "$"


def scored_sources(source: str) -> list[str]:
    """The scored paths from the config's space/comma list, relative to the build root."""
    return [src.strip("/") for src in (source or "").replace(",", " ").split() if src.strip("/") not in ("", ".")]


def _gcno_matches(rel: Path, wanted: list[str]) -> bool:
    """Is this .gcno (path relative to the build root) a scored file's, or under a scored directory?
    Build systems name it differently: cmake `DAGCombiner.cpp.gcno`, plain make `diff.gcno`,
    libtool `libfoo_la-foo_match.gcno`. A wrong extra match only widens gcovr's search;
    --filter still decides what is scored."""
    stem = rel.name[:-5]
    for w in wanted:
        wp = Path(w)
        if stem in (wp.name, wp.stem) or stem.endswith("-" + wp.stem):
            return True
        if rel.parts[:len(wp.parts)] == wp.parts:        # in-tree objects of a scored directory
            return True
    return False


def _cache_file(kind: str, *key) -> Path:
    """A per-machine cache file under $TMPDIR (a session's own /tmp inside a container)."""
    h = hashlib.sha1(json.dumps([str(k) for k in key]).encode()).hexdigest()[:20]
    return Path(tempfile.gettempdir()) / "swefuzz-cov-cache" / f"{kind}-{h}.json"


def _cache_write(path: Path, data) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, path)                       # concurrent coverage-gaps / input-coverage calls
    except OSError:
        pass


def _matching_gcnos(build_dir: Path, d: str, wanted: list[str]) -> list[str]:
    return sorted(f for f in os.listdir(d) if f.endswith(".gcno") and _gcno_matches((Path(d) / f).relative_to(build_dir), wanted))


def scored_gcnos(build_dir: Path, wanted: list[str]) -> list[Path]:
    """The .gcno files of the scored sources (see _gcno_matches). The walk over the build is cached:
    the cached list is used while every .gcno in it keeps its size and mtime and its directories hold no other
    scored .gcno (a rebuild changes them; only a rebuild that adds a new object directory would go unseen, and
    a rebuilt measurement copy is checked by its baseline anyway). SWEFUZZ_GCNO_INDEX=0: always walk.
    Paths are absolute (one index for callers that pass a relative or an absolute build dir)."""
    build_dir = Path(build_dir).resolve()
    if not wanted:
        return []
    index = _cache_file("gcno", build_dir.resolve(), wanted) if os.environ.get("SWEFUZZ_GCNO_INDEX", "1") != "0" else None
    if index is not None:
        try:
            got = json.loads(index.read_text(encoding="utf-8"))
            ok = bool(got["gcnos"])
            for path, (size, mtime) in got["stat"].items() if ok else ():
                st = os.stat(path)
                ok = ok and st.st_size == size and st.st_mtime_ns == mtime
            for d, names in got["dirs"].items() if ok else ():
                ok = ok and _matching_gcnos(build_dir, d, wanted) == names
            if ok:
                return [Path(p) for p in got["gcnos"]]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    found: list[Path] = []
    for root, dirs, files in os.walk(build_dir):
        dirs[:] = [d for d in dirs if d not in IGNORE_DIRS]
        for f in files:
            if f.endswith(".gcno") and _gcno_matches((Path(root) / f).relative_to(build_dir), wanted):
                found.append(Path(root) / f)
    if index is not None and found:
        try:
            stat = {str(g): [os.stat(g).st_size, os.stat(g).st_mtime_ns] for g in found}
            dirs = {d: _matching_gcnos(build_dir, d, wanted) for d in sorted({str(g.parent) for g in found})}
            _cache_write(index, {"gcnos": [str(g) for g in found], "stat": stat, "dirs": dirs})
        except OSError:
            pass
    return found


def _filter_regexes(wanted: list[str], omit: list[str]) -> tuple[list[str], list[str]]:
    """gcovr's --filter and --exclude regexes: the scored paths; the omit globs, the agent's tests, the venv."""
    inc = [f"^{re.escape(src)}(/|$)" for src in wanted]
    exc = [_glob_to_regex(pat) for pat in omit if pat.strip()] + \
        [f"(^|.*/){re.escape(d)}/.*" for d in ("agent_tests", ".venv")]
    return inc, exc


def _search_paths(build_dir: Path, wanted: list[str]) -> list[str]:
    """Where the data files are looked for. Only the object directories that hold the scored files' .gcno.
    Without this gcov would run on every .gcno under the build (1700+ for LLVM), including test fixtures such
    as llvm/test/tools/llvm-cov/gcov/Inputs/*.gcno, and gcovr, when one of those fails, climbs the parent
    directories retrying and strews `x.c##<hash>.gcov` files wherever it stands. A scored file whose .gcno is
    missing still reports as 0 %: the filter keeps the name, the search just finds nothing. None found (or the whole
    program scored): the build root."""
    objdirs = sorted({str(g.parent) for g in scored_gcnos(build_dir, wanted)}) if wanted else []
    return objdirs or [str(build_dir)]


def collect(build_dir: Path, python: Path, source: str, omit: list[str], out_json: Path) -> dict:
    """Read the counters of the build copy, write coverage.py-shaped JSON, clear them."""
    build_dir = build_dir.resolve()
    python = Path(python).absolute()   # not resolve(): that would follow the venv symlink out
    wanted = scored_sources(source)
    # The cyclic garbage collector is paused: its passes over the parsed reports (millions of small objects,
    # no cycles) take longer than the work itself.
    enabled = gc.isenabled()
    gc.disable()
    try:
        data = _gcov_raw(build_dir, wanted, omit)
        arms = arm_kinds(build_dir, source)
        reset(build_dir, source)
        report = _translate(data, arms)
        del data
        for path, kinds in arms.items():
            if path in report["files"]:
                report["files"][path]["arm_kinds"] = kinds
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(report, indent=1), encoding="utf-8")
    finally:
        if enabled:
            gc.enable()
    return report


# ---- the gcov backend -------------------------------------------------------------------------------
# gcovr 8.6 runs `gcov --branch-counts --branch-probabilities --all-blocks --demangled-names` per data file
# and parses the text (.gcov) output; gcc 11's JSON format is too old for its JSON reader. This backend runs gcov
# with --json-format --stdout and rebuilds, in-process, the records gcovr would have read from the text output of
# the same gcov run (gcov 11.4's output_lines and gcovr's text parser, followed step by step; F-03):
#   * Functions that share a first line (template instances, C1/C2 constructors: a gcov "group"): the text
#     lists their summed lines in the main listing, without arms, then one section per instance; gcovr drops
#     the summed lines once the first section starts and keeps each instance's lines under its demangled name
#     (instances with one name merge). The JSON lists only the per-instance lines. What gcov counts as a group
#     (and much else below) comes from the .gcno (_gcno_layout).
#   * Function names: a line belongs to the last function whose header the text printed before it; lines
#     before any are "<unknown function N>"; gcovr removes the lines of `__*` and `_GLOBAL__sub_I_*`.
#   * Arms: gcovr keys an arm by (gcov's branch number on the line, which counts calls too; the block it
#     follows) and merges records of one (line, function) by that key; it labels an arm `throw` only when its
#     block ran (taken as: an arm of that block has a count; a block left only through a call that never
#     returned, e.g. exit(), reads as not run). Both come from the .gcno's blocks and arcs.
#   * Paths: a relative source name resolves against the first directory gcovr would have run gcov in that
#     opens every source of the data file (the root, then the object directory and its parents).
#   * Filters; exclusion markers ([GL]COVR?_EXCL_LINE, _START/_STOP; branch markers leave the report as is);
#     lines past the end of the source dropped; gcov's no-data mode sticks for the rest of one gcov call, so
#     data files with and without .gcda never share a call.
# One difference, on purpose: gcovr reads a count of 2**32 or more as 0 ("suspicious hits", for an old gcov
# bug), so a line run 4.3 billion times scored as missed; here every count is kept. A .gcno gcov cannot read
# (another gcc) fails the collect; gcovr skips such files silently.
_UNKNOWN_FUNCTION = "<unknown function {}>"
_EXCL_LINE_RE = re.compile(r"(.*?)(([GL]COVR?)_EXCL_(LINE|START|STOP|FUNCTION))")
_GCOV_VERSION_MISMATCH = re.compile(r":version '[^']+', prefer.*'[^']+'")
_LAYOUT_VERSION = 3                     # part of _gcno_layout's cache key
LAYOUT_MISSES = [0]                     # lines read without a .gcno layout (approximated; 0 in every check)


def _gcov_raw(build_dir: Path, wanted: list[str], omit: list[str]) -> dict:
    """The gcov backend: the report gcovr would write for the build, as {"files": [...]} in gcovr's JSON shape
    (only the fields _translate reads)."""
    root = str(build_dir)
    real_root = os.path.realpath(root)
    inc, exc = _filter_regexes(wanted, omit)
    inc_re, exc_re = [re.compile(p) for p in inc], [re.compile(p) for p in exc]
    datafiles = _find_datafiles(_search_paths(build_dir, wanted))
    files: dict[str, dict[int, dict]] = {}
    sources: dict[str, tuple[int, set[int]] | None] = {}
    misses = LAYOUT_MISSES[0]
    for data_file, doc in _run_gcov(datafiles):
        entries = [e for e in doc.get("files") or [] if e.get("lines")]
        if not entries:
            continue
        wd = _gcov_workdir(root, data_file, [e["file"] for e in entries])
        if wd is None:                        # gcovr: no working directory found (ignored); the file is skipped
            continue
        layout = None
        for e in entries:
            key = os.path.normpath(os.path.join(wd, e["file"]))
            rel = os.path.relpath(os.path.realpath(key), real_root)
            if not (any(r.match(rel) for r in inc_re) if inc_re else key.startswith(root + os.sep)):
                continue
            if any(r.match(rel) for r in exc_re):
                continue
            if key not in sources:
                sources[key] = _source_info(key)
            if sources[key] is None:
                continue
            n_src, excluded = sources[key]
            if layout is None:
                layout = _gcno_layout(data_file[:-5] + ".gcno", data_file.endswith(".gcda")) or {}
            for ln, by_fn in _text_view(e, n_src, layout).items():
                ex = ln in excluded
                into = files.setdefault(key, {}).setdefault(ln, {})
                for fn, (count, arms) in by_fn.items():
                    _merge_line(into, fn, count, arms, ex)
    if LAYOUT_MISSES[0] > misses:
        print(f"gcov: {LAYOUT_MISSES[0] - misses} lines read without the .gcno layout (approximate arms)",
              file=sys.stderr, flush=True)
    out = []
    for key in sorted(files):
        name = key[len(root) + 1:] if key.startswith(root + os.sep) else key
        lines = []
        for ln in sorted(files[key]):
            for fn in sorted(files[key][ln], key=lambda f: f or ""):
                count, arms, ex = files[key][ln][fn]
                d = {"line_number": ln}
                if fn is not None:
                    d["function_name"] = fn
                d["count"] = count
                d["branches"] = [{"count": arms[k][0], "throw": arms[k][1]} for k in sorted(arms)]
                if ex:
                    d["gcovr/excluded"] = True
                lines.append(d)
        out.append({"file": name, "lines": lines})
    return {"files": out}


def _merge_line(into: dict, fn: str | None, count: int, arms: dict, excluded: bool) -> None:
    """gcovr's insert_line_coverage: one record per (line, function); counts add, arms merge by their key."""
    rec = into.get(fn)
    if rec is None:
        into[fn] = [count, {k: list(v) for k, v in arms.items()}, excluded]
        return
    rec[0] += count
    rec[2] = rec[2] or excluded
    for k, (c, t) in arms.items():
        if k in rec[1]:
            rec[1][k][0] += c
            rec[1][k][1] = rec[1][k][1] or t
        else:
            rec[1][k] = [c, t]


def _find_datafiles(paths: list[str]) -> list[str]:
    """gcovr's search: every .gcda under the paths (symlinks followed) and each .gcno without one."""
    found: set[str] = set()
    for p in paths:
        if os.path.isfile(p):
            found.add(os.path.abspath(p))
            continue
        seen: set[str] = set()
        for r, dirs, names in os.walk(os.path.abspath(p), followlinks=True):
            real = os.path.realpath(r)
            if real in seen:
                dirs[:] = []
                continue
            seen.add(real)
            found.update(os.path.join(r, n) for n in names if n.endswith((".gcda", ".gcno")))
    gcda = {f for f in found if f.endswith(".gcda")}
    stems = {f[:-5] for f in gcda}
    return sorted(gcda | {f for f in found if f.endswith(".gcno") and f[:-5] not in stems})


def _gcov_jobs() -> int:
    """Parallel gcov processes: this container's CPU quota (cgroup v2), else the CPUs this process may use."""
    try:
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()[:2]
        if quota != "max":
            return max(1, round(int(quota) / int(period)))
    except (OSError, ValueError):
        pass
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except (AttributeError, OSError):
        return os.cpu_count() or 1


def _run_gcov(datafiles: list[str]) -> list[tuple[str, dict]]:
    """[(data file, gcov's JSON document)] in the order given: `gcov --json-format --stdout
    --branch-probabilities` over chunks of the data files (balanced by .gcno size), in parallel. A chunk holds
    only .gcda files or only .gcno files: one missing .gcda puts the rest of a gcov call in no-data mode."""
    if not datafiles:
        return []
    jobs = max(1, min(len(datafiles), _gcov_jobs(), 4))      # the largest file sets the time anyway
    size = {f: (os.path.getsize(f[:-5] + ".gcno") if os.path.exists(f[:-5] + ".gcno") else 0) for f in datafiles}
    chunks: list[list[str]] = []
    for kind in (".gcda", ".gcno"):
        part: list[list[str]] = [[] for _ in range(jobs)]
        load = [0] * jobs
        for f in sorted((f for f in datafiles if f.endswith(kind)), key=lambda f: -size[f]):
            i = load.index(min(load))
            part[i].append(f)
            load[i] += size[f] + 4096
        chunks += [c for c in part if c]
    env = dict(os.environ, LC_ALL="C", LANGUAGE="en_US")

    def run(chunk: list[str]) -> list[tuple[str, dict]]:
        with tempfile.TemporaryDirectory(prefix="gcov-json-") as tmp:
            proc = subprocess.run([gcov_bin(), "--json-format", "--stdout", "--branch-probabilities", *chunk],
                                  cwd=tmp, env=env, capture_output=True)
        err = proc.stderr.decode("utf-8", "replace")
        if proc.returncode not in (0, 6) or _GCOV_VERSION_MISMATCH.search(err):
            print(err[-4000:], file=sys.stderr)
            raise SystemExit(f"gcov failed (exit {proc.returncode}) on {len(chunk)} data files, e.g. {chunk[0]}")
        docs = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
        if len(docs) != len(chunk):
            print(err[-4000:], file=sys.stderr)
            raise SystemExit(f"gcov wrote {len(docs)} JSON documents for {len(chunk)} data files")
        return list(zip(chunk, docs))

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        parts = list(pool.map(run, chunks))
    order = {f: i for i, f in enumerate(datafiles)}
    return sorted((pair for part in parts for pair in part), key=lambda p: order[p[0]])


def _gcov_workdir(root: str, data_file: str, names: list[str]) -> str | None:
    """The directory gcovr would have run gcov in for this data file: the root, then the data file's directory
    and its parents, the first from which every source with lines opens (gcov's text output reads them)."""
    cands = [root]
    wd = os.path.dirname(data_file)
    while wd != cands[-1]:
        cands.append(wd)
        wd = os.path.dirname(wd)
    for wd in cands:
        if all(os.access(os.path.join(wd, n), os.R_OK) for n in names):
            return wd
    return None


def _source_info(path: str) -> tuple[int, set[int]] | None:
    """(the number of lines gcov reads from the source, the lines gcovr's exclusion markers exclude); None when
    it cannot be read. Markers: [GL]COVR?_EXCL_LINE, _START ... _STOP (the STOP line is not excluded; a START
    without STOP excludes nothing; a LINE inside a region is ignored). gcovr sees each source line as gcov
    printed it, cut at the first line break Python knows (\\r, \\f, \\v, ...)."""
    try:
        raw = Path(path).read_bytes()
    except OSError:
        return None
    parts = raw.split(b"\n")
    if parts and parts[-1] == b"":
        parts.pop()
    excluded: set[int] = set()
    stack: list[tuple[str, int]] = []
    for ln, b in enumerate(parts, 1):
        if b"_EXCL_" not in b:
            continue
        code = b.decode("utf-8", "replace")
        code = code.splitlines()[0] if code else ""
        for _prefix, _match, header, flag in _EXCL_LINE_RE.findall(code):
            if flag == "LINE":
                if not stack:
                    excluded.add(ln)
            elif flag == "START":
                stack.append((header, ln))
            elif flag == "STOP" and stack:
                excluded.update(range(stack.pop()[1], ln))
    return len(parts), excluded


def _text_view(entry: dict, n_src: int, layout: dict) -> dict[int, dict[str | None, tuple[int, dict]]]:
    """One source of one gcov JSON document as gcovr reads gcov's text output of the same run:
    {line: {function name: (count, {arm key: [count, throw label]})}}."""
    funcs = entry.get("functions") or []
    by_start: dict[int, list[dict]] = {}
    for f in funcs:
        by_start.setdefault(f["start_line"], []).append(f)
    for fs in by_start.values():
        fs.sort(key=lambda f: f.get("start_column") or 0)
    groups = layout.get("groups") or ()
    gnames = {f["name"] for fs in by_start.values() if len(fs) > 1 for f in fs} | \
             {f["name"] for f in funcs if f["name"] in groups}
    src: dict[int, dict] = {}
    fn_lines: dict[str, dict[int, dict]] = {n: {} for n in gnames}
    for e in entry.get("lines") or []:
        n = e.get("function_name")
        (fn_lines[n] if n in fn_lines else src)[e["line_number"]] = e
    size = 1 + max([ln for ln in src] + [ln for fl in fn_lines.values() for ln in fl] or [0])
    summed: dict[int, int] = {}                  # text mode adds each group member's lines to the main listing
    for fl in fn_lines.values():
        for ln, e in fl.items():
            summed[ln] = summed.get(ln, 0) + e["count"]
    blocks_of = layout.get("lines") or {}
    fname = entry.get("file") or ""

    view: dict[int, dict[str | None, tuple[int, dict]]] = {}
    printed: set[str] = set()                    # function headers gcovr saw (internal ones are removed below)
    st = {"fn": _UNKNOWN_FUNCTION, "spec": False, "saved": None, "block": None}
    listed: list[tuple[int, str | None]] = []    # gcovr's linecov_list: main-listing lines since the last cut

    def arms(lkey: str, e: dict | None) -> dict:
        """The arms gcovr reads for this printed line, keyed like gcovr; moves the current block number."""
        brs = (e or {}).get("branches") or []
        blocks = blocks_of.get(lkey)
        if blocks is None and not brs:
            return {}
        out: dict = {}
        if blocks is not None and [ch == "t" for _, kinds in blocks for ch in kinds if ch in "bt"] \
                == [bool(b.get("throw")) for b in brs]:
            jx = i = k = 0
            for call_return, kinds in blocks:
                if not call_return:              # "-block k" (gcov prints none for a call's return block)
                    st["block"] = k
                    k += 1
                n = sum(1 for ch in kinds if ch in "bt")
                ran = any(brs[i + j].get("count") for j in range(n))
                for ch in kinds:
                    if ch == "c":                # "call N ..." takes a number too
                        jx += 1
                    elif ch in "bt":
                        out[(jx, -1 if st["block"] is None else st["block"])] = [_hits(brs[i].get("count")),
                                                                                  ch == "t" and ran]
                        i += 1
                        jx += 1
            return out
        LAYOUT_MISSES[0] += 1                    # no layout: gcov's order, the line's count for "ran"
        ran = bool((e or {}).get("count"))
        return {(i, -1): [_hits(b.get("count")), bool(b.get("throw")) and ran] for i, b in enumerate(brs)}

    def line(ln: int, exists: bool, count: int, arm_map: dict) -> None:
        if st["spec"] and listed and listed[0][0] <= ln <= listed[-1][0]:
            for l2, f2 in [x for x in listed if x[0] >= ln]:
                by_fn = view.get(l2)
                if by_fn is not None:
                    by_fn.pop(f2, None)
                    if not by_fn:
                        del view[l2]
            listed.clear()
        if not exists:
            return
        if st["fn"] == _UNKNOWN_FUNCTION:
            st["fn"] = _UNKNOWN_FUNCTION.format(ln)
        fn = st["fn"]
        by_fn = view.setdefault(ln, {})
        if fn in by_fn:
            old_count, old_arms = by_fn[fn]
            for key, (c, t) in arm_map.items():
                if key in old_arms:
                    old_arms[key] = [old_arms[key][0] + c, old_arms[key][1] or t]
                else:
                    old_arms[key] = [c, t]
            by_fn[fn] = (old_count + _hits(count), old_arms)
        else:
            by_fn[fn] = (_hits(count), arm_map)
        if not st["spec"]:
            listed.append((ln, fn))

    def header(name: str) -> None:
        st["fn"] = name
        printed.add(name)

    def separator() -> None:                     # "------------------": leave a section
        if st["spec"]:
            st["fn"], st["block"] = st["saved"]
            st["spec"] = False

    group_end = 0
    fns: list[dict] = []
    for ln in range(1, n_src + 1):
        if ln >= size:
            line(ln, False, 0, {})
            continue
        if group_end == 0:
            fns = by_start.get(ln) or []
            if len(fns) > 1:
                group_end = max(f["end_line"] for f in fns)
            elif fns:
                header(fns[0].get("demangled_name") or fns[0]["name"])
        e = src.get(ln)
        a = arms(f"s\0{fname}\0{ln}", e)
        line(ln, e is not None or ln in summed, (e["count"] if e else 0) + summed.get(ln, 0), a)
        if group_end == ln:
            for f in fns:
                separator()
                st["saved"], st["spec"], st["fn"], st["block"] = (st["fn"], st["block"]), True, None, None
                header(f.get("demangled_name") or f["name"])
                fl = fn_lines.get(f["name"]) or {}
                for l2 in range(f["start_line"], f["end_line"] + 1):
                    e2 = fl.get(l2)
                    a2 = arms(f"f\0{f['name']}\0{l2}", e2)
                    line(l2, e2 is not None, e2["count"] if e2 else 0, a2)
            separator()
            group_end = 0
    for name in printed:                         # gcovr: exclude_internal_functions (on by default)
        if name.startswith("__") or name.startswith("_GLOBAL__sub_I_"):
            for ln in [ln for ln, by_fn in view.items() if name in by_fn]:
                del view[ln][name]
                if not view[ln]:
                    del view[ln]
    return view


def _hits(count) -> int:
    """A gcov count as gcovr reads it from the text output: a negative one (a gcov bug) reads as 0."""
    c = int(count or 0)
    return c if c > 0 else 0


_LAYOUT_MEMO: dict[tuple, dict | None] = {}


class GcnoVersionError(ValueError):
    """A .gcno whose record layout _read_gcno does not know (gcc >= 12 stores an extra header word and string
    lengths in bytes): reading it anyway would give wrong arm keys with one stderr line."""


def _gcno_layout(gcno: str, with_data: bool) -> dict | None:
    """What gcov's text output shows of a .gcno beyond its JSON: {"groups": [mangled names gcov puts in a
    group], "lines": {"s\\0<source>\\0<line>" or "f\\0<group function>\\0<line>": [[call-return block?,
    arc kinds], ...] per block on that line}}. Arc kinds in gcov's order: c = call (may not return), b = arm,
    t = throw arm, u = not printed (unconditional), n = never printed. `with_data`: the gcov run read a .gcda
    (functions without counters are then not solved). Cached per .gcno (size, mtime). None: unreadable."""
    try:
        st = os.stat(gcno)
    except OSError:
        return None
    key = (gcno, st.st_size, st.st_mtime_ns, bool(with_data), _LAYOUT_VERSION)
    if key in _LAYOUT_MEMO:
        return _LAYOUT_MEMO[key]
    cache = _cache_file("layout", *key)          # a large .gcno (X86ISelLowering's) takes seconds to lay out
    try:
        layout = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        try:
            layout = _build_layout(_read_gcno(Path(gcno).read_bytes()), with_data)
        except GcnoVersionError as e:
            raise SystemExit(f"{gcno}: {e}") from None
        except (OSError, ValueError, IndexError, struct.error):
            layout = None
        if layout is not None:
            _cache_write(cache, layout)
    _LAYOUT_MEMO[key] = layout
    return layout


def _read_gcno(data: bytes) -> list[dict]:
    """The function records of a .gcno as gcov 11's read_graph_file reads them: name, artificial, source,
    first and last line, blocks, arcs per source block (destination, flags) in file order, and per block its
    locations [[source, [lines]], ...]."""
    import array
    if data[:4] == b"oncg":
        big = False
    elif data[:4] == b"gcno":
        big = True
    else:
        raise ValueError("not a .gcno file")
    if len(data) % 4:                            # a whole number of words: a cut file, not a shorter one
        raise ValueError("truncated .gcno")
    words = array.array("I")
    words.frombytes(data[:len(data) // 4 * 4])
    if big != (sys.byteorder == "big"):
        words.byteswap()
    ver = data[4:8] if big else data[4:8][::-1]
    major = (ver[0] - ord("A")) * 10 + (ver[1] - ord("0"))
    if major >= 12:
        raise GcnoVersionError(f".gcno from gcc {major}: the layout reader knows gcc <= 11 only (the pinned "
                               "environment builds with gcc 11.4, docker/env.lock)")
    unit = 4                                     # record lengths in words (gcc <= 11)
    n = len(words)

    def string(i: int) -> tuple[str | None, int]:
        k = words[i]
        if not k:
            return None, i + 1
        raw = data[(i + 1) * 4:(i + 1 + k) * 4]
        return raw.split(b"\0", 1)[0].decode("utf-8", "surrogateescape"), i + 1 + k

    def subtag(tag: int, sub: int) -> bool:
        mt, ms = ((tag - 1) ^ tag), ((sub - 1) ^ sub)
        return (mt >> 8) == ms and not ((sub ^ tag) & ~mt & 0xFFFFFFFF)

    cwd, i = string(3)
    i += 1                                       # has_unexecuted_blocks
    fns: list[dict] = []
    fn = None
    cur = 0
    while i < n:
        tag = words[i]
        if not tag:
            break
        if i + 2 > n:                            # a record's tag without its length
            raise ValueError("truncated .gcno")
        length = words[i + 1]
        body = i + 2
        nxt = body + (length if unit == 4 else length // 4)
        if nxt > n:
            raise ValueError("truncated .gcno")
        if tag == 0x01000000:                    # FUNCTION
            name, p = string(body + 3)
            artificial = words[p]
            src, p = string(p + 1)
            fn = {"name": name or "", "artificial": artificial, "src": src or "", "cwd": cwd or "", "start": words[p],
                  "end": words[p + 2], "nblocks": 0, "arcs": {}, "locs": {}}
            fns.append(fn)
            cur = tag
        elif fn is not None and tag == 0x01410000:          # BLOCKS
            fn["nblocks"] = words[body]
        elif fn is not None and tag == 0x01430000:          # ARCS
            s = words[body]
            fn["arcs"][s] = [(words[body + 1 + 2 * k], words[body + 2 + 2 * k]) for k in range((nxt - body - 1) // 2)]
        elif fn is not None and tag == 0x01450000:          # LINES
            locs = fn["locs"].setdefault(words[body], [])
            p = body + 1
            while p < nxt:
                ln = words[p]
                p += 1
                if ln:
                    if locs:
                        locs[-1][1].append(ln)
                else:
                    name, p = string(p)
                    if name is None:
                        break
                    locs.append([name, []])
        elif cur and not subtag(cur, tag):
            fn, cur = None, 0
        i = nxt
    return fns


def _gcov_canonical(name: str) -> str:
    """gcov 11's canonicalize_name as _run_gcov runs it (from an empty directory): drop `.` components and
    fold `dir/..` when the path so far exists (only an absolute one can); `..` that cannot fold stays."""
    res, dd_base, slash = "", 0, False
    i, n = 0, len(name)
    while i < n:
        j = name.find("/", i)
        j = n if j < 0 else j
        comp = name[i:j]
        if comp == "..":
            if dd_base == len(res) or not (res.startswith("/") and os.path.exists(res)):
                dd_base = len(res) + 2 + (1 if slash else 0)
                res, slash = res + ("/" if slash else "") + "..", True
            else:
                p = len(res)
                while p != dd_base and (p == len(res) or res[p] != "/"):
                    p -= 1
                res, slash = res[:p], p != 0
        elif comp != ".":
            res, slash = res + ("/" if slash else "") + comp, True
        while j < n and name[j] == "/":
            j += 1
        i = j
    return res


def _build_layout(fns: list[dict], with_data: bool) -> dict:
    """gcov 11's process_all_functions, solve_flow_graph (arc order and kinds) and add_line_counts (which
    line a block's arcs print on), on the parsed records."""
    fns = [f for f in fns if not f["artificial"]]
    canon: dict[str, str] = {}

    def name_of(src: str) -> str:               # gcov keys sources by their canonical name
        if src not in canon:
            canon[src] = _gcov_canonical(src)
        return canon[src]

    for f in fns:
        f["src"] = name_of(f["src"])
        for locs in f["locs"].values():
            for loc in locs:
                loc[0] = name_of(loc[0])
    starts: dict[tuple[str, int], int] = {}
    for f in fns:
        starts[(f["src"], f["start"])] = starts.get((f["src"], f["start"]), 0) + 1
    lines: dict[str, list] = {}
    for f in fns:
        group = starts[(f["src"], f["start"])] > 1
        arcs = f["arcs"]
        # solved: gcov added the function (it has counters, or the run had no data file)
        solved = not with_data or any(not fl & 1 for a in arcs.values() for _d, fl in a)
        preds: dict[int, int] = {}
        for a in arcs.values():
            for d, _fl in a:
                preds[d] = preds.get(d, 0) + 1
        kinds: dict[int, str] = {}
        call_return: set[int] = set()
        for s, a in arcs.items():
            order = sorted(a, key=lambda x: x[0]) if solved else list(reversed(a))
            fake_out = s != 0 and any(fl & 2 for _d, fl in a)          # a call that may not return
            non_fake = sum(1 for _d, fl in a if not fl & 2)
            ks = []
            for d, fl in order:
                if fl & 2:
                    ks.append("c" if s != 0 else "n")
                elif solved and non_fake == 1:
                    ks.append("u")
                    if fake_out and fl & 4 and preds.get(d) == 1:
                        call_return.add(d)
                else:
                    ks.append("t" if fake_out and not fl & 4 else "b")
            kinds[s] = "".join(ks)
        nb = f["nblocks"]
        for ix in range(1, nb - 1):
            where = None                         # add_line_counts: after each location of the block, its arcs
            for src, lns in f["locs"].get(ix, []):   # go to the last line seen so far (a header's line too)
                for ln in (sorted(lns) if solved else lns):
                    if group and solved and src == f["src"] and f["start"] <= ln <= f["end"]:
                        where = f"f\0{f['name']}\0{ln}"
                    else:
                        where = f"s\0{src}\0{ln}"
                if where is not None:
                    lines.setdefault(where, []).append([ix in call_return, kinds.get(ix, "")])
    return {"groups": sorted({f["name"] for f in fns if starts[(f["src"], f["start"])] > 1}), "lines": lines}


def union(base_json: Path, extra_json: Path) -> int:
    """Add the branches/lines taken in extra_json (same line/index numbering,
    e.g. an in-process developer suite remapped onto the CLI build) to base_json in
    place. Only branches base_json knows are counted. Returns branches gained."""
    base = json.loads(base_json.read_text(encoding="utf-8"))
    extra = json.loads(extra_json.read_text(encoding="utf-8"))
    gained = 0
    tot = {"covered_lines": 0, "num_statements": 0, "covered_branches": 0, "num_branches": 0}
    for path, info in base.get("files", {}).items():
        more = extra.get("files", {}).get(path) or {}
        known = {tuple(b) for b in info["executed_branches"] + info["missing_branches"]}
        taken = {tuple(b) for b in info["executed_branches"]} | ({tuple(b) for b in more.get("executed_branches", [])} & known)
        gained += len(taken) - len(info["executed_branches"])
        lines = set(info["executed_lines"]) | set(info["missing_lines"])
        ex = set(info["executed_lines"]) | (set(more.get("executed_lines", [])) & lines)
        info["executed_branches"] = sorted(map(list, taken))
        info["missing_branches"] = sorted(map(list, known - taken))
        info["executed_lines"], info["missing_lines"] = sorted(ex), sorted(lines - ex)
        sm = info["summary"]
        sm.update(covered_lines=len(ex), missing_lines=len(lines) - len(ex), covered_branches=len(taken),
                  missing_branches=len(known) - len(taken),
                  percent_covered=(100.0 * len(ex) / len(lines)) if lines else 0.0)
        tot["covered_lines"] += len(ex)
        tot["num_statements"] += len(lines)
        tot["covered_branches"] += len(taken)
        tot["num_branches"] += len(known)
    st = tot["num_statements"]
    base["totals"] = {**tot, "missing_lines": st - tot["covered_lines"],
                      "missing_branches": tot["num_branches"] - tot["covered_branches"], "excluded_lines": 0,
                      "percent_covered": (100.0 * tot["covered_lines"] / st) if st else 0.0}
    base.setdefault("meta", {})["union"] = str(extra_json)
    base_json.write_text(json.dumps(base), encoding="utf-8")
    return gained


def arm_kinds(build_dir: Path, source: str) -> dict[str, dict[str, list[str]]]:
    """Per scored file: {line: [kind per branch arm]} with kind 'fallthrough' (the condition
    held: execution continues into the next statement / loop body), 'jump' (it did not) or
    'throw'. The index order is gcov's, the same gcovr uses, so [line, idx] in the coverage
    JSON names the same arm. Read from `gcov --json-format` on the file's .gcno (with the .gcda
    if there is one, so call this before reset(); the kinds come from the .gcno alone). A line in
    several function instances: an arm is 'throw' only if it is one in every instance (the
    unique-arm basis keeps it otherwise). Empty when nothing matched."""
    build_dir = build_dir.resolve()
    out: dict[str, dict[str, list[str]]] = {}
    wanted = scored_sources(source)
    if not wanted:
        return out
    per_instance: dict[str, dict[str, list[list[str]]]] = {}
    for gcno in scored_gcnos(build_dir, wanted):
        # The kinds depend on the .gcno alone: cached per .gcno (size, mtime) and gcov (gcov --json-format on a
        # large .gcno such as X86ISelLowering's takes seconds, at every coverage-gaps and input-coverage call).
        st, gcov = os.stat(gcno), gcov_bin()
        gst = os.stat(gcov) if os.path.exists(gcov) else None
        cache = _cache_file("arms", gcno, st.st_size, st.st_mtime_ns, gcov, gst and gst.st_mtime_ns, build_dir, wanted)
        try:
            part = json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            part = None
        if part is None:
            part = _gcno_arm_kinds(build_dir, gcno, wanted)
            if part:                                # gcov failed or found nothing: try again next time
                _cache_write(cache, part)
        for fpath, lines in part.items():
            inst = per_instance.setdefault(fpath, {})
            for n, lists in lines.items():
                inst.setdefault(n, []).extend(lists)
    for rel, lines in per_instance.items():
        kinds = out.setdefault(rel, {})
        for n, lists in lines.items():
            kinds[n] = [next((k[i] for k in lists if i < len(k) and k[i] != "throw"), "throw")
                        for i in range(max(len(k) for k in lists))]
    return out


def _gcno_arm_kinds(build_dir: Path, gcno: Path, wanted: list[str]) -> dict[str, dict[str, list[list[str]]]]:
    """arm_kinds' part for one .gcno: {path under the build or scored path: {line: [[kind per arm], ...]}}."""
    per_instance: dict[str, dict[str, list[list[str]]]] = {}
    with tempfile.TemporaryDirectory(prefix="gcov-arms-") as tmp:
        proc = subprocess.run([gcov_bin(), "--json-format", "--branch-probabilities", str(gcno)], cwd=tmp, capture_output=True, text=True)
        for gz in Path(tmp).glob("*.gcov.json.gz"):
            try:
                data = json.loads(gzip.open(gz).read().decode("utf-8"))
            except (OSError, ValueError):
                continue
            cwd = data.get("current_working_directory") or str(gcno.parent)
            for entry in data.get("files") or []:
                fpath = entry.get("file") or ""
                # make-style builds name the source relative to the object directory ("../V3Assert.cpp"
                # from src/obj_opt for Verilator): match it as a path under the build root.
                full = os.path.normpath(os.path.join(cwd, fpath))
                inside = full.startswith(str(build_dir) + os.sep)
                if inside:
                    fpath = os.path.relpath(full, build_dir)
                rel = next((w for w in wanted if fpath == w or fpath.endswith("/" + w)
                            or (inside and fpath.startswith(w + "/"))), None)      # a scored directory
                if rel is None:
                    continue
                inst = per_instance.setdefault(fpath if inside else rel, {})   # gcovr's key: the path under the build
                for line in entry.get("lines") or []:
                    brs = line.get("branches") or []
                    if not brs:
                        continue
                    inst.setdefault(str(line["line_number"]), []).append(
                        ["throw" if b.get("throw") else ("fallthrough" if b.get("fallthrough") else "jump") for b in brs])
    return per_instance


def _demangle(names: set[str]) -> dict[str, str]:
    """C++ (Itanium) symbol names -> readable names via c++filt, when present."""
    todo = sorted(n for n in names if n.startswith("_Z"))
    if not todo:
        return {}
    try:
        out = subprocess.run(["c++filt"], input="\n".join(todo) + "\n", capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return {}
    got = out.splitlines()
    return dict(zip(todo, got)) if len(got) == len(todo) else {}


def _translate(gcovr: dict, kinds: dict[str, dict[str, list[str]]] | None = None) -> dict:
    """gcovr's JSON -> coverage.py-shaped report on the unique-arm basis, C++ exception edges left out.
    gcovr knows an arm is a throw edge only on a line that ran (gcov's text output labels arms only
    there), so on a C++ target with exceptions (slang) the denominator grew and shrank with coverage;
    `kinds` (arm_kinds, from the .gcno) marks them everywhere."""
    files: dict[str, dict] = {}
    names: set[str] = set()
    for entry in gcovr.get("files") or []:
        for line in entry.get("lines") or []:
            if line.get("function_name"):
                names.add(line["function_name"])
    demangled = _demangle(names)
    tot = {"covered_lines": 0, "num_statements": 0, "covered_branches": 0, "num_branches": 0}
    for entry in gcovr.get("files") or []:
        path = entry.get("file") or ""
        executed: set[int] = set()
        missing: set[int] = set()
        spans: dict[str, list[int]] = {}          # function -> [first line, last line]
        arms: dict[tuple[int, int], bool] = {}     # [line, index] -> taken by any instance
        instances = 0
        for line in entry.get("lines") or []:
            if line.get("gcovr/excluded") or line.get("gcovr/noncode"):
                continue
            n = line.get("line_number")
            if not isinstance(n, int):
                continue
            hit = (line.get("count") or 0) > 0
            (executed if hit else missing).add(n)
            for idx, br in enumerate(line.get("branches") or []):
                lk = (kinds or {}).get(path, {}).get(str(n)) or []
                if br.get("throw") or (idx < len(lk) and lk[idx] == "throw"):
                    continue                     # C++ exception edges are not branches of the program logic
                # [line, index-within-line]: the index identifies the branch, so
                # reports from different suites can be unioned/differenced per
                # branch (consumers that only want the line read element 0).
                # Unique-arm basis: a line in several function instances
                # (templates, a file compiled into two objects) lists its branches once
                # per instance; an arm counts once, taken if any instance took it.
                instances += 1
                arms[(n, idx)] = arms.get((n, idx), False) or (br.get("count") or 0) > 0
            fn = line.get("function_name")
            fn = demangled.get(fn, fn) if fn else fn
            if fn:
                sp = spans.setdefault(fn, [n, n])
                sp[0], sp[1] = min(sp[0], n), max(sp[1], n)
        missing -= executed
        taken = [list(k) for k in sorted(arms) if arms[k]]
        untaken = [list(k) for k in sorted(arms) if not arms[k]]
        br_total, br_hit = len(arms), len(taken)
        if not executed and not missing:
            continue
        ex, mi = sorted(executed), sorted(missing)
        files[path] = {
            "executed_lines": ex,
            "missing_lines": mi,
            "excluded_lines": [],
            "executed_branches": taken,
            "missing_branches": untaken,
            "gcov_functions": sorted([[name, sp[0], sp[1]] for name, sp in spans.items()], key=lambda t: t[1]),
            "summary": {
                "covered_lines": len(ex),
                "num_statements": len(ex) + len(mi),
                "missing_lines": len(mi),
                "excluded_lines": 0,
                "covered_branches": br_hit,
                "num_branches": br_total,
                "missing_branches": br_total - br_hit,
                "branch_instances": instances,
                "percent_covered": (100.0 * len(ex) / (len(ex) + len(mi))) if (ex or mi) else 0.0,
            },
        }
        tot["covered_lines"] += len(ex)
        tot["num_statements"] += len(ex) + len(mi)
        tot["covered_branches"] += br_hit
        tot["num_branches"] += br_total
    stmts = tot["num_statements"]
    return {
        "meta": {"format": "coverage.py-compatible", "source": "gcovr"},
        "files": dict(sorted(files.items())),
        "totals": {**tot, "missing_lines": stmts - tot["covered_lines"],
                   "missing_branches": tot["num_branches"] - tot["covered_branches"],
                   "excluded_lines": 0,
                   "percent_covered": (100.0 * tot["covered_lines"] / stmts) if stmts else 0.0},
    }


def _gcno_functions(g: Path) -> list[dict]:
    try:
        return _read_gcno(g.read_bytes())
    except struct.error as e:                    # a record cut short
        raise ValueError(f"struct.error: {e}") from None


def instrumented(build_dir: Path, source: str) -> tuple[int, int, list[Unknown]]:
    """(.gcno files that record functions, of them the scored files' (every one with cov_source "."), the .gcno files
    and dirs it could not read, as Unknown: a gcc >= 12 or clang build reads as unreadable, not as uninstrumented,
    and so does a dir it cannot list or a build dir that is not there). A file that -fprofile-filter-files leaves
    out still gets a header-only .gcno, which records no function and does not count. One that does not parse is
    unread, not uninstrumented (LLVM's llvm-cov test inputs, one from gcc 12, may be among cov_source's). A function
    is cov_source's by its own source, as gcovr's --filter reads it (the .gcno's stem would match deps/x/server.gcno
    for src/server.c)."""
    build_dir, n, scored, unread = Path(build_dir).resolve(), 0, 0, []
    inc = [re.compile(r) for r in _filter_regexes(scored_sources(source), [])[0]]
    for root, dirs, files in os.walk(build_dir, onerror=lambda e: unread.append(
            Unknown("gcno", e.filename, f"{type(e).__name__}: {e.strerror}"))):
        dirs[:] = [d for d in dirs if d not in IGNORE_DIRS]
        for g in (Path(root) / f for f in files if f.endswith(".gcno")):
            if isinstance(fns := known.read("gcno", g, _gcno_functions, g), Unknown):
                unread.append(fns)
                continue
            srcs = {os.path.relpath(os.path.realpath(os.path.join(f["cwd"], f["src"])), build_dir) for f in fns.get()}
            n += bool(fns.get())
            scored += bool(fns.get()) and (not inc or any(r.match(s) for r in inc for s in srcs))
    return n, scored, unread


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("reset")
    r.add_argument("--build-dir", type=Path, required=True)
    c = sub.add_parser("collect")
    c.add_argument("--build-dir", type=Path, required=True)
    c.add_argument("--python", type=Path, required=True, help="the target's venv python (unused by the gcov reader)")
    c.add_argument("--source", required=True)
    c.add_argument("--omit", default="")
    c.add_argument("--out", type=Path, required=True)
    i = sub.add_parser("instrumented", help="count the .gcno that record functions; exit 3 if no scored file's does")
    i.add_argument("--build-dir", type=Path, required=True)
    i.add_argument("--source", required=True)
    args = ap.parse_args()
    if args.cmd == "reset":
        with measure_lock(args.build_dir):
            print(f"reset {reset(args.build_dir.resolve())} .gcda files")
        return 0
    if args.cmd == "instrumented":
        n, scored, unread = instrumented(args.build_dir, args.source)
        print(f"{n} instrumented objects, {scored} of cov_source" + (f", {len(unread)} unreadable" if unread else ""))
        if not scored and unread:   # cov_source's may be among them: not a verdict (exit 4)
            for u in unread[:3]:
                print(u.line(), file=sys.stderr)
            print(f"cannot read {len(unread)} .gcno files (gcc 11's format only)", file=sys.stderr)
        # not 1 or 2, a crash's and argparse's
        return 0 if scored else 4 if unread else 3
    with measure_lock(args.build_dir):
        rep = collect(args.build_dir, args.python, args.source, args.omit.replace(",", " ").split(), args.out)
    t = rep["totals"]
    print(f"branch {100.0 * t['covered_branches'] / max(t['num_branches'], 1):.2f}% "
          f"({t['covered_branches']}/{t['num_branches']})  line {t['percent_covered']:.2f}% "
          f"({t['covered_lines']}/{t['num_statements']}) over {len(rep['files'])} files -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
