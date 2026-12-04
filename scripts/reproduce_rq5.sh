#!/usr/bin/env bash
# Table 7 (RQ5) from the shipped bug lists, no model calls, a second: per program its command, its size in lines of code (LOC, in thousands: k), the
# previously unknown bugs and our reports of them (reported, confirmed, fixed), then the kinds, the bugs that appear only
# in runs the agents discarded and the report states. Usage: scripts/reproduce_rq5.sh [bugs.csv [bug-reports.csv [bug-programs.csv]]]
# (default data/bugs.csv, data/bug-reports.csv and data/bug-programs.csv; columns in data/MANIFEST.md); PYTHON: the
# interpreter (default python3.12, else python3; Python >= 3.10)
set -euo pipefail
case "${1:-}" in -h|--help) awk 'NR == 1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "$0"; exit 0 ;; esac
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CSV=${1:-"$ROOT/data/bugs.csv"}
REPORTS=${2:-"$ROOT/data/bug-reports.csv"}
PROGRAMS=${3:-"$ROOT/data/bug-programs.csv"}
if [[ ! -f "$CSV" ]]; then
  echo "$(basename "$0"): no $CSV: the shipped list is data/bugs.csv (data/MANIFEST.md);" \
    "pass another file as the first argument" >&2
  exit 1
fi
PY=${PYTHON:-$(command -v python3.12 || command -v python3)}
"$PY" -c 'import sys; sys.exit(sys.version_info < (3, 10))' || { echo "needs Python >= 3.10: set PYTHON" >&2; exit 2; }
exec "$PY" - "$CSV" "$REPORTS" "$PROGRAMS" <<'PY'
import collections, csv, os, sys
bugs = list(csv.DictReader(open(sys.argv[1], newline="")))
reports = list(csv.DictReader(open(sys.argv[2], newline=""))) if os.path.isfile(sys.argv[2]) else []
progs = list(csv.DictReader(open(sys.argv[3], newline=""))) if os.path.isfile(sys.argv[3]) else []
meta = {p["program"]: p for p in progs}
order = [p["program"] for p in progs] + sorted({b["program"] for b in bugs} - set(meta))
found = collections.Counter(b["program"] for b in bugs)
rep = {k: collections.Counter() for k in ("reported", "confirmed", "fixed")}
for r in reports:
    rep["reported"][r["program"]] += 1
    rep["confirmed"][r["program"]] += r["status"] in ("confirmed", "fixed")
    rep["fixed"][r["program"]] += r["status"] == "fixed"
print("| Program | Domain | Command | LOC | Previously unknown | Reported | Confirmed | Fixed |\n"
      "|---|---|---|---:|---:|---:|---:|---:|")
tot = collections.Counter()
for p in order:
    m = meta.get(p, {})
    name = f"**{p}**" if m.get("table1") == "yes" else p
    loc = int(m["code_lines"]) if m.get("code_lines") else 0
    cells = [found[p], rep["reported"][p], rep["confirmed"][p], rep["fixed"][p]]
    tot.update(loc=loc, found=cells[0], reported=cells[1], confirmed=cells[2], fixed=cells[3])
    print(f"| {name} | {m.get('domain', '')} | {m.get('command', '')} | {round(loc / 1000):,}k | "
          + " | ".join(str(c) for c in cells) + " |")
print(f"| All {len(order)} | | | {round(tot['loc'] / 1000):,}k | {tot['found']} | {tot['reported']} | "
      f"{tot['confirmed']} | {tot['fixed']} |")
print("\n(bold: a program that contains one of the 12 core modules of Table 1; LOC: C/C++ code lines, k = thousand, at "
      "the commit in data/bug-programs.csv, counted by scripts/code_lines.py)")
print("\nkinds: " + ", ".join(f"{k} {n}" for k, n in collections.Counter(b["kind"] for b in bugs).most_common()))
staged = [b for b in bugs if b["stages"]]
print(f"only in runs the agents discarded: {sum(b['discarded_only'] == 'true' for b in staged)} of the {len(bugs)} bugs")
print(f"previously unknown: {len(bugs)}")
states = collections.Counter(r["status"] for r in reports)
print(f"reports: {len(reports)}, confirmed {states['confirmed'] + states['fixed']}, fixed {states['fixed']}, "
      f"still open {states['pending']}")
PY
