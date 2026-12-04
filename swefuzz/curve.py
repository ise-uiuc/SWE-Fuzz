"""The round curve (curve.tsv): one row per measured round, from that round's metrics.json. RoundRunner reads it
back for the stop rule (F-35) and to resume a run."""

from __future__ import annotations

import json
from pathlib import Path

HEADER = "round\tpassed\tfailed\tskipped\tbranch_pct\tbranches\tline_pct\tlines\tweak_asserts\tspent\n"


def row(round_no: int | str, metrics: dict, spent: str = "") -> str:
    """One curve line of a round's metrics.json (columns as HEADER)."""
    cov = metrics.get("coverage") or {}
    br, ln = cov.get("branch") or {}, cov.get("line") or {}
    py = metrics.get("pytest") or {}
    asserts = metrics.get("asserts") or {}
    return (f"{round_no}\t{py.get('passed', '')}\t{py.get('failed', '')}\t{py.get('skipped', '')}\t"
            f"{br.get('pct', '')}\t{br.get('covered', '')}/{br.get('total', '')}\t"
            f"{ln.get('pct', '')}\t{ln.get('covered', '')}/{ln.get('total', '')}\t"
            f"{asserts.get('flagged_tests', '')}/{asserts.get('test_functions', '')}\t{spent}\n")


class Curve:
    def __init__(self, path: Path):
        self.path = Path(path)

    def append(self, round_no: int | str, metrics: dict | Path, spent: str = "") -> str:
        """Add the round's row (the file gets its header first); returns the row."""
        m = json.loads(Path(metrics).read_text(encoding="utf-8")) if isinstance(metrics, (str, Path)) else metrics
        if self.path.exists() and not self.path.read_text(encoding="utf-8").startswith(HEADER):
            raise ValueError(f"{self.path}: not a round curve (header differs)")
        if not self.path.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(HEADER, encoding="utf-8")
        line = row(round_no, m, spent)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(line)
        return line

    def rows(self) -> list[dict[str, str]]:
        """The rows as dicts by column name (empty when there is no curve yet)."""
        if not self.path.is_file():
            return []
        lines = self.path.read_text(encoding="utf-8").splitlines()
        cols = lines[0].split("\t") if lines else []
        return [dict(zip(cols, l.split("\t"))) for l in lines[1:] if l.strip()]

    def pcts(self) -> list[tuple[str, str]]:
        """(round, branch_pct as written: two decimals) per row, for the stop rule in hundredths (F-35)."""
        return [(r["round"], r["branch_pct"]) for r in self.rows()]


def write_metrics(path: Path, metrics: dict) -> None:
    """Write metrics.json (indent 2, UTF-8, trailing newline)."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(metrics, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
