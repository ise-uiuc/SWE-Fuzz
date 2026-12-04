#!/usr/bin/env python3
"""Compare coverage JSONs of one suite: earlier runs, then the new run last, and optionally the shipped record.

    verify_coverage.py [OLD1.json ...] NEW.json [--recorded R.json[.gz]]

For example, re-measure a shipped suite and compare it with the paper's final round:
    swefuzz score suite sqlite-planner --suite data/suites/sqlite-planner/rounds --full --out new.metrics.json
    scripts/verify_coverage.py new.coverage.json --recorded data/rq1/sqlite-planner/rounds.coverage.json.gz

For every pair: byte-equal?, arm sets equal?, taken/total of each, and the taken arms only one side has. With two
or more old files that differ (a nondeterministic suite), the new file passes when its taken arms lie within the band
old1 ∩ old2 ... ⊆ new ⊆ old1 ∪ old2 ...; the arms outside it are listed. --recorded: each file against a recorded
coverage JSON (taken/total and how many taken arms differ). Exit 0 when every file is byte-identical, or when the new
one is inside the band with the same arm set, or (one file and --recorded) when it equals the record; 1 otherwise.
Files ending in .gz are read gzipped.
"""
from __future__ import annotations

import argparse
import gzip
import itertools
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from swefuzz.whole import all_arms as arms, arms as taken  # noqa: E402

SHOW = 5


def load(p: Path) -> dict:
    raw = Path(p).read_bytes()
    return json.loads(gzip.decompress(raw) if str(p).endswith(".gz") else raw)["files"]


def fmt(keys) -> str:
    keys = sorted(keys)
    return " ".join(f"{f}:{l}:{a}" for f, l, a in keys[:SHOW]) + (f" (+{len(keys) - SHOW})" if len(keys) > SHOW else "")


def compare(a: Path, b: Path, fa: dict, fb: dict, out) -> bool:
    """One pair; True when byte-identical."""
    same_bytes = Path(a).read_bytes() == Path(b).read_bytes()
    ta, tb, aa, ab = taken(fa), taken(fb), arms(fa), arms(fb)
    out.write(f"{a.name} vs {b.name}: bytes {'equal' if same_bytes else 'differ'}; arm sets "
              f"{'equal' if aa == ab else 'differ'}; taken {len(ta):,}/{len(aa):,} vs {len(tb):,}/{len(ab):,}\n")
    if aa != ab:
        out.write(f"  arms only in {a.name}: {fmt(aa - ab)}\n  arms only in {b.name}: {fmt(ab - aa)}\n")
    if ta != tb:
        out.write(f"  taken only in {a.name}: {fmt(ta - tb)}\n  taken only in {b.name}: {fmt(tb - ta)}\n")
    return same_bytes


def main(argv: list[str] | None = None, out=sys.stdout) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", type=Path, help="old run(s) first, the new run last")
    ap.add_argument("--recorded", type=Path)
    a = ap.parse_args(argv)
    docs = {p: load(p) for p in a.files}
    all_bytes = True
    for x, y in itertools.combinations(a.files, 2):
        all_bytes &= compare(x, y, docs[x], docs[y], out)
    ok = all_bytes
    if not all_bytes and len(a.files) >= 2:
        olds, new = a.files[:-1], a.files[-1]
        lo = set.intersection(*(taken(docs[p]) for p in olds))
        hi = set.union(*(taken(docs[p]) for p in olds))
        tn = taken(docs[new])
        below, above = lo - tn, tn - hi
        same_arms = all(arms(docs[p]) == arms(docs[new]) for p in olds)
        nondet = len(olds) > 1 and len({frozenset(taken(docs[p])) for p in olds}) > 1
        out.write(f"band ({'old runs differ: nondeterministic suite' if nondet else 'old runs agree'}): "
                  f"{len(lo):,} <= new {len(tn):,} <= {len(hi):,}\n")
        if below:
            out.write(f"  taken in every old run, not in new: {fmt(below)}\n")
        if above:
            out.write(f"  taken in new, in no old run: {fmt(above)}\n")
        ok = nondet and same_arms and not below and not above
        out.write(f"new {'inside' if ok else 'OUTSIDE'} the band\n")
    if a.recorded:
        rec = load(a.recorded)
        tr, ar = taken(rec), arms(rec)
        out.write(f"recorded {a.recorded.name}: taken {len(tr):,}/{len(ar):,}\n")
        for p in a.files:
            t, s = taken(docs[p]), arms(docs[p])
            out.write(f"  {p.name}: taken {len(t):,}/{len(s):,} "
                      f"({'equal to the record' if t == tr and s == ar else f'{len(t - tr)} more, {len(tr - t)} fewer taken'})\n")
        if len(a.files) == 1:
            ok = taken(docs[a.files[0]]) == tr and arms(docs[a.files[0]]) == ar
    out.write("OK\n" if ok else "DIFFER\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
