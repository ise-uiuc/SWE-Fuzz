#!/usr/bin/env bash
# Table 5's (RQ3) coverage column from the shipped final coverage rounds, with each agent's coverage per module, no
# model calls, seconds: the coverage rounds of each agent on the six representative modules, one run each (Sol: run 1,
# data/rq1/<module>/rounds; the other seven: data/rq3/<agent>).
# Usage: scripts/reproduce_rq3.sh [DATA_DIR]   (default data; reads DATA_DIR/rq3/<agent>/<module>.coverage.json.gz
# and DATA_DIR/rq1/<module>/{rounds,developer}.coverage.json.gz); PYTHON: the interpreter (default python3.12, else python3; Python >= 3.10)
set -euo pipefail
case "${1:-}" in -h|--help) awk 'NR == 1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "$0"; exit 0 ;; esac
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DIR=${1:-"$ROOT/data"}
if ! compgen -G "$DIR/rq3/*/*.coverage.json*" >/dev/null; then
  echo "$(basename "$0"): no $DIR/rq3/<agent>/<module>.coverage.json.gz: the shipped data is in data/rq3/" \
    "(data/MANIFEST.md); pass another data directory as the first argument" >&2
  exit 1
fi
PY=${PYTHON:-$(command -v python3.12 || command -v python3)}
"$PY" -c 'import sys; sys.exit(sys.version_info < (3, 10))' || { echo "needs Python >= 3.10: set PYTHON" >&2; exit 2; }
exec "$PY" - "$DIR" <<'PY'
import gzip, json, sys
from pathlib import Path
SIX = (("gcc-vect", "GCC"), ("cpython-frontend", "CPython"), ("sqlite-planner", "SQLite"),
       ("openssl-x509", "OpenSSL"), ("ffmpeg-h264", "FFmpeg"), ("imagemagick-coders", "ImageMagick"))
ORDER = ("sol", "opus", "sonnet", "kimi", "minimax", "grok", "glm", "luna")
NAMES = {"sol": "Sol", "opus": "Opus", "sonnet": "Sonnet", "kimi": "Kimi", "minimax": "MiniMax", "grok": "Grok",
         "glm": "GLM", "luna": "Luna"}
root = Path(sys.argv[1])

def sets(p):
    if not p.is_file():
        return None
    raw = p.read_bytes()
    files = json.loads(gzip.decompress(raw) if p.suffix == ".gz" else raw)["files"]
    took = {(f, l, a) for f, e in files.items() for l, a in e["executed_branches"]}
    return took, took | {(f, l, a) for f, e in files.items() for l, a in e["missing_branches"]}

agents = sorted({p.name for p in (root / "rq3").iterdir() if p.is_dir()} | {"sol"},
                key=lambda a: (ORDER.index(a) if a in ORDER else len(ORDER), a))
print("Table 5 (RQ3), the agents' coverage rounds on the six modules: the Coverage column, per module before it\n"
      "| Agent | " + " | ".join(n for _, n in SIX) + " | Coverage (%) |\n|---|" + "---:|" * (len(SIX) + 1))
bad = 0
for ag in agents:
    cells, cov, tot = [], 0, 0
    for mod, _ in SIX:
        base = sets(root / "rq1" / mod / "developer.coverage.json.gz")
        s = sets(root / "rq1" / mod / "rounds.coverage.json.gz" if ag == "sol" else
                 root / "rq3" / ag / f"{mod}.coverage.json.gz")
        if s is None or base is None:
            cells.append("--"); continue
        if s[1] != base[1]:
            print(f"refused: {ag}/{mod}: {len(s[1]):,} arms, not the module's {len(base[1]):,}", file=sys.stderr)
            bad = 1; cells.append("--"); continue
        cells.append(f"{100 * len(s[0]) / len(s[1]):.1f}"); cov += len(s[0]); tot += len(s[1])
    whole = f"{100 * cov / tot:.1f}" if tot and "--" not in cells else "--"
    print(f"| {NAMES.get(ag, ag)} | " + " | ".join(cells) + f" | {whole} |")
sys.exit(bad)
PY
