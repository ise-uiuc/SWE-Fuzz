#!/usr/bin/env python3
"""Table 6 (RQ4, whole programs) of the paper from the shipped key files, no model calls (scripts/reproduce_rq4.sh).

    whole_table.py [KEYS.tsv.gz [BASELINES.tsv.gz]]
        default data/whole/union-r3.keys.tsv.gz and data/whole/baselines.keys.tsv.gz

KEYS (the runs' round-3 union, as `swefuzz whole` writes it): per program a `#P` header, then `A` (every arm of the
program), `U` (the union of its module suites after round 3) and `H` (the developer tests through the command line)
lines. SWE-Fuzz = U / A.
BASELINES (measured on the baseline builds of the same programs): per program a `#B <prog> arms=.. hcli=.. whole=..
corpus=.. harness=.. inproc=..` header, then `H` (developer tests through the command line), `W` (the whole developer
suite), `I` (SQLite's in-process Tcl suite), `C` (the OSS-Fuzz corpus through the command line; GCC has no corpus) and
`O` (the same corpus through its fuzz harnesses) lines, and for GCC, whose two builds differ in a few arms, `X` (arms
only the runs' build has) and `Y` (arms only the baseline build has).
Each baseline counts all its entries: Developer tests = (H | W | I) / arms, OSS-Fuzz corpus =
(C | O) / arms, Both combined = the union of the two / arms. The All row sums over the programs a column has. Below
the table: the same cells through the command line only (H, C and H | C, as the RQ4 text quotes them), and the arms
only SWE-Fuzz reaches, U - both, and those only the baselines reach, both - U, on the arms the two builds share.
Exit 1 when a header disagrees with its key lines.
"""
from __future__ import annotations

import collections
import gzip
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from swefuzz.whole import read_keys_counts, whole_table_rows  # noqa: E402

NAMES = {"sqlite": "SQLite", "cpython": "CPython", "gcc": "GCC", "ffmpeg": "FFmpeg", "imagemagick": "ImageMagick",
         "openssl": "OpenSSL"}
TAGS = (("H", "hcli"), ("W", "whole"), ("C", "corpus"), ("O", "harness"), ("I", "inproc"))


def baselines(path: Path):
    """(program, header, {tag: set}) per program, in file order; one program in memory at a time."""
    prog, head, sets = None, {}, collections.defaultdict(set)
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            x = line.rstrip("\n").split("\t")
            if x[0] == "#B":
                if prog is not None:
                    yield prog, head, sets
                prog, head, sets = x[1], dict(kv.split("=", 1) for kv in x[2:]), collections.defaultdict(set)
                head = {k: int(v) for k, v in head.items()}
            else:
                sets[x[0]].add((x[2], int(x[3]), int(x[4])))
    if prog is not None:
        yield prog, head, sets


def union_sets(path: Path) -> dict[str, set]:
    """The `U` keys of each program in KEYS."""
    out = collections.defaultdict(set)
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("U\t"):
                x = line.rstrip("\n").split("\t")
                out[x[1]].add((x[2], int(x[3]), int(x[4])))
    return out


def pct(a: int, n: int) -> str:
    return f"{100 * a / n:.1f}" if n else "--"


def main(argv: list[str]) -> int:
    data = Path(__file__).resolve().parent.parent / "data" / "whole"
    keys = Path(argv[1]) if len(argv) > 1 else data / "union-r3.keys.tsv.gz"
    base_path = Path(argv[2]) if len(argv) > 2 else data / "baselines.keys.tsv.gz"
    rows, problems = whole_table_rows(read_keys_counts(keys))
    rows = {r["program"]: r for r in rows if r["program"] != "all"}
    if not base_path.is_file():
        print(f"no {base_path}: the baselines' cells need it (data/MANIFEST.md)", file=sys.stderr)
        return 1
    union = union_sets(keys)
    base, only = {}, collections.Counter()
    for prog, head, sets in baselines(base_path):
        for tag, key in TAGS:
            if head.get(key, -1) >= 0 and head[key] != len(sets[tag]):
                problems.append(f"{prog}: baselines header {key}={head[key]} but {len(sets[tag])} {tag} keys")
        has_corpus = head.get("corpus", -1) >= 0
        developer, corpus = sets["H"] | sets["W"] | sets["I"], sets["C"] | sets["O"]
        both = developer | corpus
        only.update(swe=len(union[prog] - sets["X"] - both), base=len(both - sets["Y"] - union[prog]),
                    shared=rows[prog]["U"] - len(sets["X"]) if prog in rows else 0)
        base[prog] = {"arms": head["arms"], "developer": len(developer), "corpus": len(corpus) if has_corpus else None,
                      "both": len(both), "hcli": len(sets["H"]), "ccli": len(sets["C"]) if has_corpus else None,
                      "bcli": len(sets["H"] | sets["C"])}
    print("| Program | Branches | Modules | Developer tests | OSS-Fuzz corpus | Both combined | SWE-Fuzz |\n"
          "|---|---:|---:|---:|---:|---:|---:|")
    tot = collections.Counter()
    for prog, r in rows.items():
        b = base[prog]
        corpus = pct(b["corpus"], b["arms"]) if b["corpus"] is not None else "--"
        print(f"| {NAMES.get(prog, prog)} | {r['U']:,} | {r['modules']} | {pct(b['developer'], b['arms'])} | {corpus} | "
              f"{pct(b['both'], b['arms'])} | {pct(r['union'], r['U'])} |")
        tot.update(U=r["U"], union=r["union"], modules=r["modules"] or 0, arms=b["arms"], developer=b["developer"],
                   both=b["both"], hcli=b["hcli"], bcli=b["bcli"])
        if b["corpus"] is not None:
            tot.update(corpus=b["corpus"], ccli=b["ccli"], corpus_arms=b["arms"])
    print(f"| All {len(rows)} | {tot['U']:,} | {tot['modules']} | {pct(tot['developer'], tot['arms'])} | "
          f"{pct(tot['corpus'], tot['corpus_arms'])} | {pct(tot['both'], tot['arms'])} | {pct(tot['union'], tot['U'])} |")
    print(f"\nSWE-Fuzz: {tot['union']:,} of {tot['U']:,} branches ({100 * tot['union'] / tot['U']:.2f}%); developer "
          f"tests {tot['developer']:,} and both combined {tot['both']:,} of {tot['arms']:,} on the baseline builds.")
    print("\nThrough the command line only (RQ4 text): " + "; ".join(
        f"{NAMES.get(p, p)} developer tests {pct(b['hcli'], b['arms'])}, both combined {pct(b['bcli'], b['arms'])}"
        for p, b in base.items()) + f"; All {len(base)}: developer tests {pct(tot['hcli'], tot['arms'])}, OSS-Fuzz "
        f"corpus {pct(tot['ccli'], tot['corpus_arms'])}, both combined {pct(tot['bcli'], tot['arms'])}.")
    print(f"Only SWE-Fuzz reaches {only['swe']:,} branches; only the developer tests or the corpus reach "
          f"{only['base']:,} (on the {only['shared']:,} branches both builds have).")
    for p in problems:
        print(f"MISMATCH {p}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
