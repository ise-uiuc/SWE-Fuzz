#!/usr/bin/env bash
# RQ1 from the shipped coverage files in data/rq1/, no model calls, under a minute: Table 2 (per module the developer
# tests, OSS-Fuzz corpus, AFL++, specialized fuzzer and all combined over all their entries, SWE-Fuzz's rounds and
# rounds + targeted, the All 12 row), the baselines through the command line only, Table 4's AFL++, specialized-
# fuzzer and SWE-Fuzz (Sol) rows, Figure 7's five runs of the two, Figure 5's regions and the branches only one side
# reaches, also against every baseline entry.
# Usage: scripts/reproduce_rq1.sh [DATA_DIR]   (default data/rq1; layout in data/MANIFEST.md and scripts/rq1_table.py)
# PYTHON: the interpreter (default python3.12, else python3; Python >= 3.10).
set -euo pipefail
case "${1:-}" in -h|--help) awk 'NR == 1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "$0"; exit 0 ;; esac
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DIR=${1:-"$ROOT/data/rq1"}
if ! compgen -G "$DIR/*/developer.coverage.json*" >/dev/null; then
  echo "$(basename "$0"): no $DIR/<module>/developer.coverage.json.gz: the shipped data is in data/rq1/" \
    "(data/MANIFEST.md); pass another directory as the first argument" >&2
  exit 1
fi
PY=${PYTHON:-$(command -v python3.12 || command -v python3)}
"$PY" -c 'import sys; sys.exit(sys.version_info < (3, 10))' || { echo "needs Python >= 3.10: set PYTHON" >&2; exit 2; }
exec "$PY" "$ROOT/scripts/rq1_table.py" "$DIR"
