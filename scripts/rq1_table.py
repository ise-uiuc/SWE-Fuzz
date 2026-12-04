#!/usr/bin/env python3
"""RQ1's Table 2 and Figure 5, and the traditional fuzzers' rows of Table 4 and Figure 7, from the shipped coverage
files, no model calls (scripts/reproduce_rq1.sh runs it).

    rq1_table.py [DATA_DIR]        (default data/rq1; one directory per module, data/MANIFEST.md)

Unit: the unique branch arms [file, line, arm] of a module's files on its measurement build; every file of a module
must have the same arm set as its developer.coverage.json (else the module is refused). Cells, in % of the module's arms,
each baseline over all its entries:

  Developer tests     developer.cli | developer (the whole suite) | developer.inproc (SQLite's in-process Tcl suite)
  OSS-Fuzz corpus     corpus (its inputs through the command-line tool; GCC has none) | corpus.harness
  AFL++               aflpp.t1 (run 1)
  Specialized fuzzer  fuzzer.t1 (run 1) | fuzzer.harness
  All combined        the union of the four
  Rounds              rounds (SWE-Fuzz with Sol, run 1, final coverage round)
  Rounds + targeted   rounds plus targeted.taken.json (every arm Sol's targeted sessions took, as the paper credited)

The "All 12" row sums covered arms over the arms of the modules a column has. Then: the baselines through the
command line only (the RQ1 text's values); Table 4's AFL++ and specialized-fuzzer rows on the six representative
modules (run 1, all entries; the All 6 row pooled by branches); Figure 7's five runs of the two (run 1 as
replayed with runs 2-5, *.t1q, through the command line); Figure 5's regions (through the command line, fuzzers =
corpus, AFL++ and the specialized fuzzer in run 1); and the branches only one side reaches per module. A file a
module does not have leaves its cell "--". Exit 1 when a module's files disagree on the arm set.
"""
from __future__ import annotations

import gzip
import json
import statistics
import sys
from pathlib import Path

SIX = ("gcc-vect", "cpython-frontend", "sqlite-planner", "openssl-x509", "ffmpeg-h264", "imagemagick-coders")
COLUMNS = ("Developer tests", "OSS-Fuzz corpus", "AFL++", "Specialized fuzzer", "All combined", "Rounds",
           "Rounds + targeted")


def read_json(d: Path, name: str):
    """d/name.gz (as shipped) or d/name (e.g. a file you measured yourself); None when neither exists."""
    for p in (d / f"{name}.gz", d / name):
        if p.is_file():
            raw = p.read_bytes()
            return json.loads(gzip.decompress(raw) if p.suffix == ".gz" else raw)
    return None


class Module:
    """One module's arm sets, read from its directory."""

    def __init__(self, d: Path):
        self.name = d.name
        self.arms: set | None = None
        self.sets: dict[str, set] = {}
        for p in sorted(d.iterdir()):
            stem = p.name.removesuffix(".gz")
            if stem.endswith(".coverage.json"):
                self.add(stem.removesuffix(".coverage.json"), read_json(d, stem))
        taken = read_json(d, "targeted.taken.json")
        if taken is not None:
            self.sets["targeted.taken"] = {(f, l, a) for f, l, a in taken} & self.arms

    def add(self, key: str, doc: dict) -> None:
        files = doc["files"]
        took = {(f, l, a) for f, e in files.items() for l, a in e["executed_branches"]}
        arms = took | {(f, l, a) for f, e in files.items() for l, a in e["missing_branches"]}
        if self.arms is None:
            self.arms = arms
        elif arms != self.arms:
            raise ValueError(f"{self.name}/{key}: {len(arms):,} arms, not the module's {len(self.arms):,}")
        self.sets[key] = took

    def get(self, *keys: str) -> set | None:
        """The union of the named sets; None when the first is absent (the column has no value)."""
        if keys[0] not in self.sets:
            return None
        return set().union(*(self.sets.get(k, set()) for k in keys))

    def cells(self) -> dict[str, tuple[set | None, set | None]]:
        """column -> (CLI set, own-entry set or None)."""
        g = self.get
        developer, developer_own = g("developer.cli"), g("developer.cli", "developer", "developer.inproc")
        corpus, corpus_own = g("corpus"), g("corpus", "corpus.harness")
        aflpp, fuzzer, fuzzer_own = g("aflpp.t1"), g("fuzzer.t1"), g("fuzzer.t1", "fuzzer.harness")
        parts = [s for s in (developer, corpus, aflpp, fuzzer) if s is not None]
        allc = set().union(*parts) if parts else None
        own = [s for s in (developer_own, corpus_own, fuzzer_own) if s is not None]
        allc_own = allc.union(*own) if allc is not None else None
        rounds = g("rounds")
        plus = rounds | self.sets["targeted.taken"] if rounds is not None and "targeted.taken" in self.sets else None
        return {"Developer tests": (developer, developer_own), "OSS-Fuzz corpus": (corpus, corpus_own), "AFL++": (aflpp, None),
                "Specialized fuzzer": (fuzzer, fuzzer_own), "All combined": (allc, allc_own), "Rounds": (rounds, None),
                "Rounds + targeted": (plus, None)}


def pct(cov: int | None, n: int) -> str:
    return "--" if cov is None else f"{100 * cov / n:.1f}"


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parent.parent / "data" / "rq1"
    order = []
    meta = root / "modules.json"
    if meta.is_file():
        order = [(m["module"], m["program"]) for m in json.loads(meta.read_text())["modules"]]
    dirs = {p.name for p in root.iterdir() if p.is_dir()}
    order = [(m, n) for m, n in order if m in dirs] + [(m, m) for m in sorted(dirs - {m for m, _ in order})]
    head = "| Program | " + " | ".join(COLUMNS) + " |\n|---|" + "---:|" * len(COLUMNS)
    print("Table 2 (RQ1), branch coverage (%), baselines over all their entries:\n" + head)
    tot = {c: [0, 0, 0] for c in COLUMNS}          # CLI covered, all-entries covered, arms over the modules with it
    cli_rows, table4, fig7, sides, venn, one_side, bad = [], [], [], [], [0] * 8, [0, 0], 0
    beyond = 0                                   # branches only SWE-Fuzz reaches even against every baseline entry
    for mod, program in order:
        try:
            m = Module(root / mod)
        except ValueError as e:
            print(f"refused: {e}", file=sys.stderr)
            bad = 1
            continue
        if m.arms is None:
            continue
        n, cells = len(m.arms), m.cells()
        row, cli = [], []
        for c in COLUMNS:
            s, own = cells[c]
            every = own if own is not None else s
            row.append(pct(len(every) if every is not None else None, n))
            cli.append(pct(len(s) if s is not None else None, n))
            if s is not None:
                tot[c][0] += len(s)
                tot[c][1] += len(every)
                tot[c][2] += n
        print(f"| {program} | " + " | ".join(row) + " |")
        cli_rows.append((program, cli))
        if mod in SIX:
            afl, spec = cells["AFL++"], cells["Specialized fuzzer"]
            rounds, plus = cells["Rounds"][0], cells["Rounds + targeted"][0]
            table4.append((program, n, len(afl[0]), len(spec[1] if spec[1] is not None else spec[0]),
                           len(rounds) if rounds is not None else None, len(plus) if plus is not None else None))
            for line, label in (("aflpp", "AFL++"), ("fuzzer", "Specialized fuzzer")):
                trials = [f"{line}.t1q" if f"{line}.t1q" in m.sets else f"{line}.t1"] + [f"{line}.t{k}" for k in range(2, 6)]
                vals = [100 * len(m.sets[t]) / n for t in trials if t in m.sets]
                if vals:
                    fig7.append((program, label, vals))
        allc, plus = cells["All combined"][0], cells["Rounds + targeted"][0]
        if allc is not None and plus is not None:
            one_side[0] += len(allc - plus)
            one_side[1] += len(plus - allc)
            sides.append((program, len(plus - allc), len(allc - plus)))
            beyond += len(plus - cells["All combined"][1])
            developer = cells["Developer tests"][0] or set()
            fuzz = set().union(*(cells[c][0] for c in ("OSS-Fuzz corpus", "AFL++", "Specialized fuzzer")
                                 if cells[c][0] is not None))
            for a in m.arms:      # region index: SWE-Fuzz 4 + developer tests 2 + fuzzers 1
                venn[4 * (a in plus) + 2 * (a in developer) + (a in fuzz)] += 1
    print(f"| All {len(order)} | " + " | ".join(pct(b, k) if k else "--" for a, b, k in tot.values()) + " |")
    print("\nThe baselines through the command line only (RQ1 text):\n| Program | " + " | ".join(COLUMNS[:5]) + " |\n|---|"
          + "---:|" * 5)
    for program, cli in cli_rows:
        print(f"| {program} | " + " | ".join(cli[:5]) + " |")
    print(f"| All {len(order)} | " + " | ".join(pct(a, k) if k else "--" for a, b, k in list(tot.values())[:5]) + " |")
    if table4:
        n6 = sum(r[1] for r in table4)
        print("\nTable 4 (RQ2), the six modules (run 1; AFL++ and the specialized fuzzer over all their entries):\n"
              "| Technique | " + " | ".join(r[0] for r in table4) + f" | All {len(table4)} |\n|---|" + "---:|" * (len(table4) + 1))
        for k, label in ((2, "AFL++"), (3, "Specialized fuzzer"), (4, "SWE-Fuzz (Sol), rounds"),
                         (5, "SWE-Fuzz (Sol), + targeted")):
            if any(r[k] is None for r in table4):
                continue
            print(f"| {label} | " + " | ".join(pct(r[k], r[1]) for r in table4) + f" | {pct(sum(r[k] for r in table4), n6)} |")
    if fig7:
        print("\nFigure 7 (RQ3), the traditional fuzzers' five runs on the six modules (run 1 replayed with runs 2-5; through "
              "the command line, so OpenSSL's specialized fuzzer differs from Figure 7's mean of 25.4):")
        for program, label, vals in fig7:
            sd = f", sd {statistics.stdev(vals):.2f}" if len(vals) > 1 else ""
            print(f"  {program} {label}: " + ", ".join(f"{v:.2f}" for v in vals) + f"; mean {statistics.mean(vals):.1f}{sd}")
    names = {4: "SWE-Fuzz only", 6: "SWE-Fuzz and developer tests", 5: "SWE-Fuzz and fuzzers", 7: "all three",
             2: "developer tests only", 1: "fuzzers only", 3: "developer tests and fuzzers", 0: "neither"}
    if sides:
        print("\nFigure 5 (RQ1), all branches of the modules by who reaches them through the command line (fuzzers = "
              "corpus, AFL++ and the specialized fuzzer in run 1):\n"
              + "\n".join(f"  {names[k]}: {venn[k]:,}" for k in (4, 6, 5, 7, 2, 1, 3, 0)))
        print(f"\nThrough the command line, SWE-Fuzz (rounds + targeted) reaches {one_side[1]:,} branches that no "
              f"baseline reaches, and the baselines together reach {one_side[0]:,} that it misses. Per module:\n"
              "| Program | Only SWE-Fuzz | Only some baseline |\n|---|---:|---:|")
        for program, only_s, only_b in sides:
            print(f"| {program} | {only_s:,} | {only_b:,} |")
        print(f"| All {len(sides)} | {one_side[1]:,} | {one_side[0]:,} |")
        print(f"\nEven when everything the baselines run is counted, {beyond:,} of the {one_side[1]:,} stay out of the "
              "baselines' reach.")
    return bad


if __name__ == "__main__":
    sys.exit(main(sys.argv))
