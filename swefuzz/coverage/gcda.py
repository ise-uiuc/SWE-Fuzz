#!/usr/bin/env python3
"""A measurement whose counters never touch the measurement build (trials of one module replayed at once).

The runs write their .gcda under a private tree (GCOV_PREFIX=<tree>, GCOV_PREFIX_STRIP=0: <tree>/<the object's
absolute path>), the build mounted read-only. collect() then reads them as gcov.collect reads a build: on the
build itself (the same root, the same .gcno, so the same arm keys), its data-file search moved to the tree, where every
.gcno of the searched object dirs is a symlink to the build's (a shadow tree), and its reset moved to the tree too:
the build is only read. Each .gcda's magic, version and stamp must be its .gcno's, and none may lie outside the
searched dirs (collect would not read it).

F-24: the .gcda format and libgcov's sum (read_gcda, write_gcda, merge_gcda), and merge_into: the counters of
suite.runner.run_pytest's isolated runs (a test file that sets
RLIMIT_FSIZE runs alone, each of its tests under its own GCOV_PREFIX: harness_entry, the layout above SHARED) summed
into the build's .gcda as libgcov would have summed them, a cut or foreign profile refused (named, left out) first.

F-10: a whole program's tree (a directory or '.' in cov_source: the build filters nothing, every object is
instrumented, cov_filter.sh's cov_filter_flag) also holds the counters of the program's objects of no scored
directory (FFmpeg's libavdevice/, linked into ffmpeg): collect never reads them, on the build as here. split_unscored
names them (shadow's gcda_unscored) instead of refusing them; a file-list cov_source keeps every one refused.
GcdaSum: merge_gcda's sum one run at a time (for a caller that sums each process as it ends).
"""
from __future__ import annotations

import contextlib
import operator
import os
import shutil
import struct
import sys
from pathlib import Path

from . import gcov


def prefix_dir(tree: Path, build: Path) -> Path:
    """Where the build's .gcda land under the tree (GCOV_PREFIX_STRIP=0): <tree>/<build's real path>."""
    return Path(tree) / Path(os.path.realpath(build)).relative_to("/")


def in_tree(tree: Path, d: str | Path) -> Path:
    return Path(tree) / Path(d).relative_to("/")


def shadow(build: Path, tree: Path, wanted: list[str]) -> dict:
    """The tree made readable by gcov: a symlink to each .gcno of the object dirs collect searches; each .gcda checked
    against its .gcno (magic, version, stamp: gcov would read a stale one as another build's), and the .gcda outside
    those dirs listed."""
    build = Path(build).resolve()
    links = n = 0
    bad, orphans = [], []
    tops = [in_tree(tree, t) for t in gcov._search_paths(build, wanted)]
    outside = [str(g) for g in Path(tree).rglob("*.gcda") if not any(g.is_relative_to(s) for s in tops)]
    outside, unscored = split_unscored(build, tree, wanted, outside)
    for top in gcov._search_paths(build, wanted):
        for r, _dirs, names in os.walk(top, followlinks=True):
            dst = in_tree(tree, r)
            for f in names:
                if f.endswith(".gcno") and not (dst / f).exists():
                    dst.mkdir(parents=True, exist_ok=True)
                    (dst / f).symlink_to(Path(r) / f)
                    links += 1
        for g in in_tree(tree, top).rglob("*.gcda"):
            n += 1
            gcno = g.with_suffix(".gcno")
            if not gcno.exists():
                orphans.append(str(g))
                continue
            a, b = g.read_bytes()[:12], gcno.read_bytes()[:12]
            if a[:4] != b"adcg" or b[:4] != b"oncg" or a[4:12] != b[4:12]:
                bad.append(f"{g}: {a[4:12].hex()} vs .gcno {b[4:12].hex()}")
    return {"gcno_links": links, "gcda": n, "stamp_mismatch": bad, "gcda_without_gcno": orphans,
            "gcda_outside": outside, **({"gcda_unscored": unscored} if unscored else {})}


def split_unscored(build: Path, tree: Path, wanted: list[str], outside: list[str]) -> tuple[list[str], list[str]]:
    """The .gcda outside the searched object dirs as (refused, unscored), F-10. With a directory or '.' in cov_source
    every object of the build is instrumented (cov_filter_flag), so one of no scored directory writes counters that
    collect does not read: unscored when it lies under the build's prefix dir and its .gcno is the build's own (magic,
    version, stamp) and no scored one. Any other stays refused; with a file-list cov_source (a module), every one."""
    build = Path(os.path.realpath(build))
    if wanted and not any((build / w).is_dir() for w in wanted):
        return outside, []
    base = prefix_dir(tree, build)
    refused, unscored = [], []
    for s in outside:
        g, ok = Path(s), False
        if g.is_relative_to(base):
            rel = g.relative_to(base).with_suffix(".gcno")
            if (build / rel).is_file() and not gcov._gcno_matches(rel, wanted):
                a, b = g.read_bytes()[:12], (build / rel).read_bytes()[:12]
                ok = a[:4] == b"adcg" and b[:4] == b"oncg" and a[4:12] == b[4:12]
        (unscored if ok else refused).append(s)
    return refused, unscored


def reset_tree(tree: Path) -> int:
    """Every .gcda under the tree deleted (the .gcno links stay); how many."""
    n = 0
    for g in Path(tree).rglob("*.gcda"):
        g.unlink()
        n += 1
    return n


@contextlib.contextmanager
def redirected(tree: Path):
    """gcov's data-file search and reset moved from the build to the tree (the build is only read)."""
    search, reset = gcov._search_paths, gcov.reset
    gcov._search_paths = lambda b, w: [str(in_tree(tree, d)) for d in search(b, w)]
    gcov.reset = lambda build_dir, source="": reset_tree(tree)
    try:
        yield
    finally:
        gcov._search_paths, gcov.reset = search, reset


class TreeProblem(RuntimeError):
    pass


# gcc 11's gcov-io.h: records [tag, length in 4-byte words]; the arc counters are int64 (lo, hi words)
TAG_FUNCTION, TAG_ARCS, TAG_SUMMARY = 0x01000000, 0x01a10000, 0xa1000000


def read_gcda(data: bytes) -> tuple[bytes, list[list]]:
    """A gcc 11 .gcda: its magic, version and stamp, and its records [tag, values]: the object summary (runs,
    sum_max) and each function's header as words, its arc counters as int64 (a negative length: libgcov's form for
    that many words of zero counters). Another record (-fprofile-generate's value profiles, which libgcov does not
    sum) raises ValueError."""
    if len(data) < 12 or data[:4] != b"adcg":
        raise ValueError("not a .gcda")
    pos, recs = 12, []
    while pos < len(data):
        if pos + 4 == len(data) and data[pos:] == b"\0\0\0\0":         # the end marker
            break
        tag, n = struct.unpack_from("<Ii", data, pos)
        pos += 8
        if tag == TAG_ARCS and n < 0:
            recs.append([tag, [0] * (-n // 2)])
            continue
        if tag == TAG_ARCS:
            recs.append([tag, list(struct.unpack_from(f"<{n // 2}q", data, pos))])
        elif tag in (TAG_FUNCTION, TAG_SUMMARY) and n >= 0:
            recs.append([tag, list(struct.unpack_from(f"<{n}I", data, pos))])
        else:
            raise ValueError(f"record {tag:#010x} (length {n}) at {pos - 8}: not summed here")
        pos += 4 * n
    return data[:12], recs


def write_gcda(head: bytes, recs: list[list]) -> bytes:
    """read_gcda's inverse, as libgcov writes: an arc record of zeros by its negative length."""
    out = [head]
    for tag, v in recs:
        if tag == TAG_ARCS:
            out.append(struct.pack(f"<Ii{len(v)}q", tag, 2 * len(v), *v) if any(v) else
                       struct.pack("<Ii", tag, -2 * len(v)))
        else:
            out.append(struct.pack(f"<Ii{len(v)}I", tag, len(v), *v))
    return b"".join(out) + b"\0\0\0\0"


class GcdaSum:
    """merge_gcda one run at a time (F-10: for a caller that sums each process as it ends): add() each run's .gcda,
    data() the file. Its words add (integers, the summary's modulo 2**32), so any order of the runs gives the same
    bytes; a run that does not merge raises ValueError and leaves the sum as it was."""

    def __init__(self):
        self.head = self.acc = self.shape = None

    def add(self, data: bytes) -> None:
        h, recs = read_gcda(data)
        if self.acc is None:
            self.head, self.acc, self.shape = h, recs, _shape(recs)
            return
        if h != self.head or _shape(recs) != self.shape:
            raise ValueError("profiles of different objects")
        for a, (t, v) in zip(self.acc, recs):
            if t == TAG_ARCS and any(v):
                a[1] = list(map(operator.add, a[1], v))
            elif t == TAG_SUMMARY:
                a[1] = [(x + y) & 0xffffffff for x, y in zip(a[1], v)]

    def data(self) -> bytes:
        if self.acc is None:
            raise ValueError("no profile")
        return write_gcda(self.head, self.acc)


def _shape(recs: list[list]) -> list:
    return [(t, len(v) if t != TAG_FUNCTION else v) for t, v in recs]


def merge_gcda(datas) -> bytes:
    """The .gcda libgcov leaves when the runs datas write to one path (gcc 11 libgcov-driver.c): the arc counters and
    the summary's runs and sum_max add (the summary's words modulo 2**32: libgcov writes sum_max, a gcov_type, as one
    word). Another stamp or another function list raises ValueError (libgcov: a merge mismatch)."""
    s = GcdaSum()
    for data in datas:
        s.add(data)
    return s.data()


def gcda_problem(data: bytes, gcno_head: bytes) -> str:
    """Why data is not a whole .gcda of the .gcno whose first 12 bytes are gcno_head, or "". A process that hits
    RLIMIT_FSIZE (or dies) while libgcov writes leaves the file cut, mid-record or at a record's end: whole is what
    read_gcda reads and write_gcda writes back byte for byte (libgcov's own layout, its end marker included)."""
    if data[:4] != b"adcg":
        return f"not a .gcda ({len(data)} bytes)"
    if gcno_head[:4] != b"oncg" or data[4:12] != gcno_head[4:12]:
        return f"version and stamp {data[4:12].hex()}, its .gcno's {gcno_head[4:12].hex()} (another build's)"
    try:
        head, recs = read_gcda(data)
    except struct.error:
        return f"cut at {len(data)} bytes (inside a record)"
    except ValueError as e:
        return f"unreadable ({e})"
    if write_gcda(head, recs) != data:
        return f"cut at {len(data)} bytes (no end marker after its last whole record)"
    return ""


# merge_into's layout, which harness_entry writes (it imports nothing from here): <tree>/<key>/ each test's
# GCOV_PREFIX, <tree>/<key>.nodeid its nodeid; SHARED the processes started outside a test (collection, a fixture
# of a wider scope set up before the first test's prefix)
SHARED = "shared"


def merge_into(build: Path, trees: list[Path], wanted: list[str]) -> dict:
    """The isolated runs' profiles (trees: one per run, a GCOV_PREFIX dir per test in each, GCOV_PREFIX_STRIP=0) summed
    into the build's .gcda of the objects collect reads (gcov._search_paths) as libgcov sums the runs of one
    path (merge_gcda), the build's own .gcda (the shared run's) first. A profile is refused, named and left out, when
    it is not whole (gcda_problem: cut by the test's RLIMIT_FSIZE), has no .gcno in the build, or does not merge with
    the object's other profiles (another function list). TreeProblem when the build's own .gcda is not whole: a file
    of the shared run cut it, and the run is no measurement. A profile of an object collect does not read is counted
    (outside), never written. The record: profiles, objects, merged into, refused [{test, gcda, why}], outside."""
    build = Path(os.path.realpath(build))
    tops = [Path(os.path.realpath(t)) for t in gcov._search_paths(build, wanted)]
    by_target: dict[Path, list[tuple[str, Path]]] = {}
    refused: list[dict] = []
    outside = 0
    for tree in trees:
        for d in sorted(p for p in Path(tree).iterdir() if p.is_dir()):
            nid = Path(tree) / f"{d.name}.nodeid"
            test = nid.read_text(encoding="utf-8").strip() if nid.is_file() else \
                "(outside a test: collection or a wider fixture)" if d.name == SHARED else f"(prefix {d.name})"
            for g in sorted(d.rglob("*.gcda")):
                orig = Path("/") / g.relative_to(d)
                real = Path(os.path.realpath(orig.parent)) / orig.name
                if not any(real.is_relative_to(t) for t in tops):
                    outside += 1
                    continue
                by_target.setdefault(real, []).append((test, g))
    merged = 0
    for target, profiles in sorted(by_target.items()):
        gcno = target.with_suffix(".gcno")
        if not gcno.is_file():
            refused += [{"test": t, "gcda": str(g), "why": f"no {gcno.name} in the build"} for t, g in profiles]
            continue
        ghead = gcno.read_bytes()[:12]
        acc = None
        if target.is_file():
            acc = target.read_bytes()
            if why := gcda_problem(acc, ghead):
                raise TreeProblem(f"{target}, the shared run's: {why}; a test file outside the isolated ones cut it "
                                  "(suite.runner.fsize_files did not see its RLIMIT_FSIZE)")
        took = 0
        for test, g in profiles:
            data = g.read_bytes()
            if why := gcda_problem(data, ghead):
                refused.append({"test": test, "gcda": str(g), "why": why})
                continue
            try:
                acc = data if acc is None else merge_gcda([acc, data])
            except ValueError as e:
                refused.append({"test": test, "gcda": str(g), "why": f"does not merge with the object's other "
                                                                     f"profiles ({e})"})
                continue
            took += 1
        if took:
            part = target.with_name(target.name + ".merging")
            try:
                part.write_bytes(acc)
                if target.is_file():
                    shutil.copymode(target, part)
                os.replace(part, target)
            finally:
                part.unlink(missing_ok=True)
            merged += 1
    return {"profiles": sum(map(len, by_target.values())), "objects": len(by_target), "merged_into": merged,
            "refused": refused, "outside": outside}


def collect(build: Path, tree: Path, python: Path, source: str, omit: list[str], out_json: Path) -> tuple[dict, dict]:
    """gcov.collect of the tree's counters on the build (report, shadow record); TreeProblem when a .gcda is not
    of the build's .gcno or lies outside the dirs collect reads."""
    wanted = gcov.scored_sources(source)
    info = shadow(build, tree, wanted)
    if info["stamp_mismatch"] or info["gcda_without_gcno"] or info["gcda_outside"]:
        raise TreeProblem(".gcda not of the build's .gcno, or outside its object dirs: "
                          f"{(info['stamp_mismatch'] + info['gcda_without_gcno'] + info['gcda_outside'])[:3]}")
    with redirected(tree):
        report = gcov.collect(Path(build), python, source, omit, out_json)
    return report, info


def fresh(tree: Path, build: Path) -> Path:
    """An empty tree with the build's prefix dir in it; returns that dir."""
    shutil.rmtree(tree, ignore_errors=True)
    d = prefix_dir(tree, build)
    d.mkdir(parents=True)
    return d
