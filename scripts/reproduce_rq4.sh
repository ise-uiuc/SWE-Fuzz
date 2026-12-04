#!/usr/bin/env bash
# Table 6 (RQ4, whole programs: the union after three coverage rounds per module) from the shipped key files in
# data/whole/, no model calls, about twenty seconds: SWE-Fuzz from the runs' key file; the developer tests, the
# OSS-Fuzz corpus and both combined over all their entries from the baselines' key file; then the same baselines
# through the command line only and the branches only one side reaches (scripts/whole_table.py).
# Usage: scripts/reproduce_rq4.sh [KEYS.tsv.gz [BASELINES.tsv.gz]]; PYTHON: the interpreter (default python3.12, else python3; Python >= 3.10)
set -euo pipefail
case "${1:-}" in -h|--help) awk 'NR == 1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "$0"; exit 0 ;; esac
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
KEYS="${1:-$ROOT/data/whole/union-r3.keys.tsv.gz}"
if [[ ! -f "$KEYS" ]]; then
  echo "$(basename "$0"): no $KEYS: the shipped key file is data/whole/union-r3.keys.tsv.gz (data/MANIFEST.md);" \
    "pass another file as the first argument" >&2
  exit 1
fi
PY=${PYTHON:-$(command -v python3.12 || command -v python3)}
"$PY" -c 'import sys; sys.exit(sys.version_info < (3, 10))' || { echo "needs Python >= 3.10: set PYTHON" >&2; exit 2; }
exec "$PY" "$ROOT/scripts/whole_table.py" "$KEYS" ${2:+"$2"}
