"""Whole programs (paper Section 5.4 (RQ4), Table 6).

A program is cut into functional modules (`targets/modules/<prog>-functional.json`). Each module gets coverage
rounds of its own, round-robin over a few worker builds of the whole program, one counted round per module per
pass, under RQ1's protocol (`Protocol.whole()`). After each round the module's suite is measured on the whole program,
and the union of those measurements after round R is the program's SWE-Fuzz score.

The whole program's developer-test run belongs to worker 1's build, as every developer-test line does (`Build.developer_dir`:
work/<prog>-w1/developer/upstream.{coverage,metrics}.json [upstream.cli.coverage.json], written by `setup`).

Results, under `results/whole/<prog>/`:

    modules/<id>/                    one RoundRunner results dir per module (run.json, curve.tsv, rounds/, suite/)
    modules/<id>/developer/              the module's developer-test ceiling, the whole run filtered to its files (`ceilings`);
                                     the module's RoundRunner checks it (F-13) instead of the worker build's

The module's suite lives in its worker's clone at agent_tests/<id>/gcov/system (the path its task names);
modules/<id>/suite/ is the RoundRunner's copy of it.
    whole/r<R>/<id>.{coverage,metrics}.json   the module's suite after its R-th counted round, on the whole program
    whole_r<R>.{json,md,tsv}         the union after round R (`union`)
    whole.status                     one line per step

Fixes: F-59 (union ∩ U, refuse > 0.5% lost arms, worker-only arms named), F-60 (the R-th counted round is the
one measured; spend includes the provider rounds before it), F-61 (a module without round R uses its latest earlier
snapshot, named in the report).
"""
from __future__ import annotations

import argparse
import collections
import copy
import dataclasses
import gzip
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Iterable, Iterator

if TYPE_CHECKING:                                     # imported where used
    from .coverage.scorer import CoverageReport

PROGRAMS = {"sqlite": "SQLite", "cpython": "CPython", "gcc": "GCC", "ffmpeg": "FFmpeg", "imagemagick": "ImageMagick",
            "openssl": "OpenSSL"}
LOST_MAX = 0.005                                     # F-59: more than 0.5% of U missing from a measurement: refuse
ROOT = Path(__file__).resolve().parent.parent

Arm = tuple[str, int, int]


class WholeError(RuntimeError):
    """A step that cannot go on (partition, ceiling, counted round, arm set)."""


class ArmSetMismatch(WholeError):
    """A module's measurement lacks more than 0.5% of the developer-test run's arms: another build (F-59)."""


# ---------------------------------------------------------------------------------------------------------------
# partition

@dataclass(frozen=True)
class ModuleSpec:
    """One module of a partition: its files, its arms in the whole developer-test run, and its one-sentence description."""
    id: str
    name: str
    files: tuple[str, ...]
    arms: int
    developer_cov: int
    slice: str

    @classmethod
    def from_json(cls, d: dict) -> ModuleSpec:
        return cls(d["id"], d["name"], tuple(d["files"]), int(d["arms"]), int(d["developer_cov"]), d.get("slice") or "")


def load_partition(path: Path) -> list[ModuleSpec]:
    return [ModuleSpec.from_json(m) for m in json.loads(Path(path).read_text(encoding="utf-8"))["modules"]]


def check_partition(modules: list[ModuleSpec], developer_files: dict) -> list[str]:
    """The modules partition the program: every file of the developer-test JSON in exactly one module, and the modules' arms
    add up to the program's. Returns the problems found ([] = a partition)."""
    listed = [f for m in modules for f in m.files]
    scope = set(developer_files)
    dup = sorted(f for f, n in collections.Counter(listed).items() if n > 1)
    missing = sorted(scope - set(listed))
    extra = sorted(set(listed) - scope)
    total = sum(developer_files[f]["summary"]["num_branches"] for f in scope)
    summed = sum(m.arms for m in modules)
    problems = []
    if dup:
        problems.append(f"{len(dup)} file(s) in more than one module: {' '.join(dup[:5])}")
    if missing:
        problems.append(f"{len(missing)} file(s) of the program in no module: {' '.join(missing[:5])}")
    if extra:
        problems.append(f"{len(extra)} module file(s) not in the program: {' '.join(extra[:5])}")
    if summed != total:
        problems.append(f"the modules' arms add up to {summed}, the program has {total}")
    return problems


def assign_workers(modules: list[ModuleSpec], workers: int) -> dict[str, int]:
    """Module id -> worker index (0-based): largest module first, round robin (the functional cut's rule: modules of
    different sizes take about the same round time, so the count is balanced)."""
    return {m.id: k % workers for k, m in enumerate(sorted(modules, key=lambda m: -m.arms))}


# ---------------------------------------------------------------------------------------------------------------
# per-module developer-test ceilings: the whole developer-test run filtered to the module's files (no re-run)

def _summ(files: dict, keys: list[str]) -> dict:
    t = {k: 0 for k in ("covered_lines", "num_statements", "covered_branches", "num_branches", "missing_lines",
                        "missing_branches", "excluded_lines")}
    for k in keys:
        for f in t:
            t[f] += files[k]["summary"].get(f, 0)
    t["percent_covered"] = 100.0 * t["covered_lines"] / t["num_statements"] if t["num_statements"] else 100.0
    return t


def _filter_cov(doc: dict, keys: list[str]) -> dict:
    miss = [k for k in keys if k not in doc["files"]]
    if miss:
        raise WholeError(f"files not in the whole JSON: {miss[:5]}")
    return {"meta": dict(doc.get("meta") or {}, module_filter="the whole run's files filtered to the module"),
            "files": {k: doc["files"][k] for k in keys}, "totals": _summ(doc["files"], keys)}


def _metric_block(fb_all: dict, keys: list[str]) -> dict:
    fb = {k: fb_all[k] for k in keys if k in fb_all}
    bc = sum(v["branch"]["covered"] for v in fb.values()); bt = sum(v["branch"]["total"] for v in fb.values())
    lc = sum(v["line"]["covered"] for v in fb.values()); lt = sum(v["line"]["total"] for v in fb.values())
    pct = lambda c, t: round(100.0 * c / t, 2) if t else 0.0
    return {"branch": {"covered": bc, "total": bt, "pct": pct(bc, bt)}, "line": {"covered": lc, "total": lt, "pct": pct(lc, lt)},
            "files": fb}


def module_ceiling(mod: ModuleSpec, cov: dict, met: dict, cli: dict | None) -> tuple[dict, dict, dict | None]:
    """(coverage, metrics, CLI coverage or None) of one module's developer-test ceiling; raises when the filtered totals differ
    from the partition's arms / developer_cov."""
    keys = list(mod.files)
    cov_m = _filter_cov(cov, keys)
    mm = copy.deepcopy(met)
    mm["target"] = mod.id
    mm["source"] = " ".join(keys)
    up = mm["upstream"]
    up["coverage"] = _metric_block(met["upstream"]["coverage"]["files"], keys)
    up["coverage_json"] = "upstream.coverage.json"
    cli_m = None
    if cli is not None and isinstance(up.get("cli"), dict) and "coverage" in up["cli"]:
        cli_m = _filter_cov(cli, keys)
        up["cli"]["coverage"] = _metric_block(met["upstream"]["cli"]["coverage"]["files"], keys)
        up["cli"]["coverage_json"] = "upstream.cli.coverage.json"
        up["cli"].pop("other_coverage_json", None)
    up["module_filter"] = {"from": "the whole program's upstream.*.json", "by": "WholeProgram.ceilings", "files": len(keys)}
    b = up["coverage"]["branch"]
    if b["total"] != mod.arms or b["covered"] != mod.developer_cov:
        raise WholeError(f"ceiling of {mod.id}: metrics {b['covered']}/{b['total']}, partition {mod.developer_cov}/{mod.arms}")
    return cov_m, mm, cli_m


# ---------------------------------------------------------------------------------------------------------------
# rounds: counted rounds, provider rounds, spend

def load_files(p: Path) -> dict:
    return json.loads(Path(p).read_text(encoding="utf-8"))["files"]


def arms(files: dict) -> set[Arm]:
    """Taken arms of a coverage JSON's files."""
    return {(f, a[0], a[1]) for f, e in files.items() for a in e["executed_branches"]}


def all_arms(files: dict) -> set[Arm]:
    return {(f, a[0], a[1]) for f, e in files.items() for a in e["executed_branches"] + e["missing_branches"]}


def provider_rounds(run_json: Path) -> list[int]:
    """The rounds the model provider ended (run.json `provider_rounds`): kept and measured, but not counted."""
    try:
        rec = json.loads(Path(run_json).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return sorted({int(r) for r in (rec or {}).get("provider_rounds") or []})


def suite_round(suite: Path) -> int | None:
    try:
        return int((Path(suite) / "ROUND").read_text().strip())
    except (OSError, ValueError):
        return None


def counted_rounds(suite_round_no: int, provider: list[int]) -> int:
    """Counted rounds of a suite whose ROUND file says suite_round_no (F-60: provider rounds are in ROUND too)."""
    return suite_round_no - len(provider)


def curve_round(counted: int, provider: Iterable[int]) -> int:
    """The curve row of the counted-th counted round: provider rounds before it shift it (F-60)."""
    prov = {int(x) for x in provider}
    k = counted
    while sum(1 for x in prov if x <= k) > k - counted:
        k += 1
    return k


def read_curve(p: Path) -> dict[int, float]:
    """round -> cumulative list-price spend (the curve's `spent` column; a leading `~` marks an estimate)."""
    rows = [l.split("\t") for l in Path(p).read_text(encoding="utf-8").splitlines()[1:] if l.strip()]
    return {int(r[0]): float(r[9].lstrip("~")) for r in rows}


def pick_round(have: Callable[[int], bool], R: int) -> int | None:
    """The snapshot a union after round R uses: R, else the latest earlier one (a module the stop rule ended, F-61),
    else the next later one (a module that ran a later round first)."""
    got = [k for k in range(R, 0, -1) if have(k)]
    got = got or [k for k in range(R + 1, R + 10) if have(k)]
    return got[0] if got else None


class Snapshots:
    """Where `union_round` reads: whole/r<k>/<id>.coverage.json, and (optional) each module's curve and run.json
    for the spend. `modules=None` reads snapshots only (`whole union --ops DIR`: DIR/whole/r<k>/<id>.coverage.json, one
    coverage JSON per module and round)."""

    def __init__(self, whole: Path, modules: Path | None = None):
        self.whole, self.modules = Path(whole), (Path(modules) if modules else None)

    def path(self, mod_id: str, k: int) -> Path:
        return self.whole / f"r{k}" / f"{mod_id}.coverage.json"

    def spend(self, mod_id: str, counted: int) -> float | None:
        if self.modules is None or not (self.modules / mod_id / "curve.tsv").is_file():
            return None
        c = read_curve(self.modules / mod_id / "curve.tsv")
        k = curve_round(counted, provider_rounds(self.modules / mod_id / "run.json"))
        earlier = [x for x in c if x <= k]
        return c[max(earlier)] if earlier else None


# ---------------------------------------------------------------------------------------------------------------
# the union after round R

def _pct(n: int, t: int) -> float:
    return round(100.0 * n / t, 2) if t else 0.0


@dataclass
class UnionResult:
    """The module suites after round R, scored together on the whole program's arm set U."""
    program: str
    round: int
    modules: int
    U: set[Arm]
    developer: set[Arm]
    developer_cli: set[Arm] | None
    union: set[Arm]
    rows: list[dict] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    other_round: list[str] = field(default_factory=list)
    worker_only: set[Arm] = field(default_factory=set)
    worker_only_hit: set[Arm] = field(default_factory=set)
    lost: set[Arm] = field(default_factory=set)

    @property
    def developer_cell(self) -> set[Arm]:
        """The developer tests' command-line cell (the command-line value of the RQ4 text; Table 6 counts all their
        entries, scripts/whole_table.py): where the program's run has no CLI split (SQLite: only sqlite3 is
        instrumented), the whole run, which equals its CLI part."""
        return self.developer_cli if self.developer_cli is not None else self.developer

    def spend(self) -> float | None:
        costs = [r["spend"] for r in self.rows]
        return round(sum(costs), 2) if costs and None not in costs else None

    def cells(self) -> dict:
        n = len(self.U)
        return {
            "program": self.program, "round": self.round, "modules": self.modules, "measured": len(self.rows),
            "missing": self.missing, "other_round": self.other_round,
            "arms": n, "swe_fuzz": len(self.union), "swe_fuzz_pct": _pct(len(self.union), n),
            "developer": len(self.developer), "developer_pct": _pct(len(self.developer), n),
            "developer_cli": None if self.developer_cli is None else len(self.developer_cli),
            "developer_cell": len(self.developer_cell), "developer_cell_pct": _pct(len(self.developer_cell), n),
            "swe_fuzz_only": len(self.union - self.developer_cell), "developer_only": len(self.developer_cell - self.union),
            "developer_or_swe_fuzz": len(self.developer_cell | self.union),
            "spend_usd": self.spend(),
            "worker_only_arms": len(self.worker_only),
            "worker_only_executed": [list(a) for a in sorted(self.worker_only_hit)[:5]],
            "lost_arms": len(self.lost), "lost_files": len({a[0] for a in self.lost}),
            "per_module": self.rows,
        }

    def keys_lines(self) -> Iterator[str]:
        """The `--keys` stream (one program): `#P` header, then U (union), A (all arms) and H (developer-test CLI) keys,
        sorted."""
        hcli = len(self.developer_cli) if self.developer_cli is not None else -1
        yield (f"#P\t{self.program}\tU={len(self.U)}\tunion={len(self.union)}\thuman={len(self.developer)}\thcli={hcli}"
               f"\tmodules={len(self.rows)}\n")
        for tag, keys in (("U", self.union), ("A", self.U), ("H", self.developer_cli)):
            for f, l, a in sorted(keys or ()):
                yield f"{tag}\t{self.program}\t{f}\t{l}\t{a}\n"

    def markdown(self) -> str:
        c = self.cells()
        name = PROGRAMS.get(self.program, self.program)
        spend = f"${c['spend_usd']:.2f}" if c["spend_usd"] is not None else "not recorded"
        out = [f"# {name}: module suites after round {self.round}, scored on the whole program", "",
               f"Suites measured: {c['measured']}/{c['modules']}"
               + (f"; missing: {' '.join(self.missing)}" if self.missing else "")
               + (f"; suite of another round used: {' '.join(self.other_round)}" if self.other_round else "")
               + f". Module spend (list price): {spend}."
               + (f" Arms only in the worker build (not in the developer-test run's arm set), left out: {len(self.worker_only)}"
                  f" ({len(self.worker_only_hit)} executed)." if self.worker_only else "")
               + (f" Arms the worker build lacks, counted as not covered: {c['lost_arms']} in {c['lost_files']} files."
                  if self.lost else ""), "",
               f"| set | arms of {c['arms']:,} | % |", "|---|---:|---:|",
               f"| SWE-Fuzz: union of {c['measured']} module suites | {c['swe_fuzz']:,} | {c['swe_fuzz_pct']:.2f} |",
               f"| developer tests (whole suite) | {c['developer']:,} | {c['developer_pct']:.2f} |"]
        if self.developer_cli is not None:
            out.append(f"| developer tests through the CLI | {c['developer_cli']:,} | "
                       f"{_pct(c['developer_cli'], c['arms']):.2f} |")
        out += [f"| developer-test CLI cell or SWE-Fuzz | {c['developer_or_swe_fuzz']:,} | "
                f"{_pct(c['developer_or_swe_fuzz'], c['arms']):.2f} |",
                f"| only SWE-Fuzz (not the developer-test cell) | {c['swe_fuzz_only']:,} | |",
                f"| only the developer-test cell (not SWE-Fuzz) | {c['developer_only']:,} | |", "",
                "Per module: own = arms in its own files, whole = anywhere in the program.", "",
                "| id | arms | own | own % | whole-program arms | spend $ |", "|---|---:|---:|---:|---:|---:|"]
        for r in self.rows:
            sp = f"{r['spend']:.2f}" if r["spend"] is not None else "-"
            out.append(f"| {r['id']} | {r['arms']:,} | {r['own']:,} | {r['own_pct']:.2f} | {r['whole_arms']:,} | {sp} |")
        return "\n".join(out) + "\n"

    def tsv(self) -> str:
        lines = ["id\tround\tarms\town\town_pct\twhole_arms\tspend"]
        for r in self.rows:
            sp = f"{r['spend']:.4f}" if r["spend"] is not None else ""
            lines.append(f"{r['id']}\t{r['round']}\t{r['arms']}\t{r['own']}\t{r['own_pct']:.2f}\t{r['whole_arms']}\t{sp}")
        return "\n".join(lines) + "\n"


def union_round(program: str, R: int, modules: list[ModuleSpec], developer_files: dict, cli_files: dict | None,
                snaps: Snapshots) -> UnionResult:
    """Union of the module suites' whole-program measurements after round R, on U = every arm of the developer-test run.

    Arms a module's measurement lacks (objects only the developer-test run built) count as not covered; more than 0.5% of U
    lacking stops (ArmSetMismatch). Arms only the worker build reports are left out of U and named (F-59)."""
    U = all_arms(developer_files)
    res = UnionResult(program, R, len(modules), U, arms(developer_files) & U,
                      (arms(cli_files) & U) if cli_files is not None else None, set())
    mod_of = {f: m.id for m in modules for f in m.files}
    for m in modules:
        rr = pick_round(lambda k: snaps.path(m.id, k).is_file(), R)
        if rr is None:
            res.missing.append(m.id)
            continue
        if rr != R:
            res.other_round.append(f"{m.id}:r{rr}")
        files = load_files(snaps.path(m.id, rr))
        A, ex = all_arms(files), arms(files)
        lost, extra = U - A, A - U
        if len(lost) > LOST_MAX * len(U):
            raise ArmSetMismatch(f"{program} {m.id}: {len(lost)} developer-test arms not in the measurement {sorted(lost)[:5]}")
        res.lost |= lost
        res.worker_only |= extra
        res.worker_only_hit |= ex - U
        s = ex & U
        res.union |= s
        own = {a for a in s if mod_of.get(a[0]) == m.id}
        res.rows.append({"id": m.id, "round": rr, "arms": m.arms, "own": len(own),
                         "own_pct": round(100 * len(own) / m.arms, 2) if m.arms else 0.0,
                         "whole_arms": len(s), "spend": snaps.spend(m.id, rr)})
    return res


# ---------------------------------------------------------------------------------------------------------------
# Table 6 (RQ4) from a keys file (`--keys` output, such as data/whole/union-r3.keys.tsv.gz)

def _open_text(path: Path):
    return gzip.open(path, "rt", encoding="utf-8") if str(path).endswith(".gz") else open(path, encoding="utf-8")


def read_keys_counts(path: Path) -> dict[str, dict]:
    """program -> {"header": {...}, "U": n union keys, "A": n arms of U, "H": n developer-test CLI keys}, in file order."""
    out: dict[str, dict] = {}
    with _open_text(path) as fh:
        for line in fh:
            x = line.rstrip("\n").split("\t")
            if x[0] == "#P":
                head = {"modules": None}
                for kv in x[2:]:
                    k, v = kv.split("=", 1)
                    head[k] = int(v)
                out.setdefault(x[1], {"U": 0, "A": 0, "H": 0})["header"] = head
            elif x[0] in ("U", "A", "H"):
                out.setdefault(x[1], {"U": 0, "A": 0, "H": 0, "header": {}})[x[0]] += 1
    return out


def whole_table_rows(counts: dict[str, dict]) -> tuple[list[dict], list[str]]:
    """Rows of the whole-program table (one per program, then `all`), and any header/key-count disagreement."""
    rows, problems = [], []
    tot = collections.Counter()
    for prog, c in counts.items():
        h = c.get("header") or {}
        for key, tag in (("union", "U"), ("U", "A")):
            if h.get(key) is not None and h[key] != c[tag]:
                problems.append(f"{prog}: header {key}={h[key]} but {c[tag]} {tag} keys")
        hcli = h.get("hcli", -1)
        if hcli >= 0 and hcli != c["H"]:
            problems.append(f"{prog}: header hcli={hcli} but {c['H']} H keys")
        developer = c["H"] if hcli >= 0 else h.get("human", 0)   # the stream's field name
        row = {"program": prog, "name": PROGRAMS.get(prog, prog), "modules": h.get("modules"), "U": c["A"],
               "union": c["U"], "developer": developer, "developer_is_whole": hcli < 0}
        rows.append(row)
        for k in ("modules", "U", "union", "developer"):
            tot[k] += row[k] or 0
    rows.append({"program": "all", "name": f"all {len(counts)}", "modules": tot["modules"], "U": tot["U"],
                 "union": tot["union"], "developer": tot["developer"], "developer_is_whole": False})
    return rows, problems


def format_whole_table(rows: list[dict]) -> str:
    out = ["| program | modules | U (arms) | union | SWE-Fuzz % | developer-test CLI | developer % | SWE-Fuzz, developer tests (CLI) |",
           "|---|---:|---:|---:|---:|---:|---:|---|"]
    for r in rows:
        s, h = 100.0 * r["union"] / r["U"], 100.0 * r["developer"] / r["U"]
        hc = f"{r['developer']:,}" + (" (whole = CLI)" if r["developer_is_whole"] else "")
        out.append(f"| {r['name']} | {r['modules']} | {r['U']:,} | {r['union']:,} | {s:.2f} | {hc} | {h:.2f} | {s:.1f}, {h:.1f} |")
    return "\n".join(out) + "\n"


def print_tsv_table(path: Path, out=None) -> int:
    """`swefuzz score union --from-tsv F`: Table 6's SWE-Fuzz cell and the developer tests' CLI cell from a keys file."""
    out = out or sys.stdout
    rows, problems = whole_table_rows(read_keys_counts(Path(path)))
    out.write(format_whole_table(rows))
    for p in problems:
        out.write(f"MISMATCH {p}\n")
    return 1 if problems else 0


# ---------------------------------------------------------------------------------------------------------------
# the driver

class WholeProgram:
    """Coverage rounds on every module of one program, the whole-program measurement after each round, the union.

    workers: number of worker builds of the whole program; each runs its modules one at a time (a session and a
    measurement own the build's counters). The modules of one worker share its clone and instrumented build."""

    wait_on_limit = 1200                               # seconds between retries after a usage-limit stop
    max_waits = 30
    echo = True                                        # also print status lines on stderr

    def __init__(self, conf: Path, partition: Path, workers: int, agent: str, backend: str, work: Path, results: Path,
                 *, cpus: int = 16, executor=None, sandbox=None, protocol=None, target=None,
                 runner_factory: Callable | None = None, scorer_factory: Callable | None = None,
                 build_factory: Callable | None = None, sleep: Callable[[float], None] = time.sleep):
        self.conf, self.partition = Path(conf), Path(partition)
        self.prog = self.conf.stem
        self.workers, self.agent, self.backend, self.cpus = workers, agent, backend, cpus
        self.work, self.dir = Path(work), Path(results) / "whole" / self.prog
        self.modules = load_partition(self.partition)
        self.by_id = {m.id: m for m in self.modules}
        self.assignment = assign_workers(self.modules, workers)
        self._executor, self._sandbox, self._protocol, self._target = executor, sandbox, protocol, target
        self._runner_factory, self._scorer_factory, self._build_factory = runner_factory, scorer_factory, build_factory
        self._builds: list | None = None
        self.sleep = sleep
        self._log_lock = threading.Lock()

    # --- paths and collaborators ------------------------------------------------------------------------------
    def developer_path(self, kind: str = "coverage", base: Path | None = None) -> Path:
        """The whole program's developer-test run (worker 1's Build.developer_dir), or with base=module_dir(id) the module's
        ceiling filtered from it."""
        name = {"coverage": "upstream.coverage.json", "cli": "upstream.cli.coverage.json",
                "metrics": "upstream.metrics.json"}[kind]
        return base / "developer" / name if base is not None else Path(self.builds[0].developer_dir) / name

    def module_dir(self, mod_id: str) -> Path:
        return self.dir / "modules" / mod_id

    def module_suite(self, mod_id: str) -> Path:
        """The module's suite in its worker's clone (RoundRunner's suite for run id <id>)."""
        return Path(self.builds[self.assignment[mod_id]].repo) / "agent_tests" / mod_id / "gcov" / "system"

    def snapshot(self, mod_id: str, round_no: int) -> Path:
        return self.dir / "whole" / f"r{round_no}" / f"{mod_id}.coverage.json"

    def log(self, msg: str) -> None:
        line = f"{time.strftime('%F %T')} {msg}\n"
        with self._log_lock:
            self.dir.mkdir(parents=True, exist_ok=True)
            with open(self.dir / "whole.status", "a", encoding="utf-8") as f:
                f.write(line)
        if self.echo:
            print(line, end="", file=sys.stderr, flush=True)

    @property
    def target(self):
        if self._target is None:
            from .target import Target
            self._target = Target.load(self.conf)
        return self._target

    @property
    def executor(self):
        if self._executor is None:
            self._executor = self.sandbox
        return self._executor

    @property
    def sandbox(self):
        if self._sandbox is None:
            from .sandbox import Sandbox
            self._sandbox = Sandbox.for_target(self.target, self.work)
        return self._sandbox

    @property
    def protocol(self):
        if self._protocol is None:
            from .protocol import Protocol
            self._protocol = Protocol.whole()
        return self._protocol

    @property
    def builds(self) -> list:
        """One Build per worker: the whole conf under the name <prog>-w<k>."""
        if self._builds is None:
            make = self._build_factory
            if make is None:
                from .target import Build
                make = lambda t: Build(t, self.work, self.executor)
            self._builds = [make(dataclasses.replace(self.target, name=f"{self.prog}-w{k + 1}"))
                            for k in range(self.workers)]
        return self._builds

    def scorer(self, build):
        if self._scorer_factory is not None:
            return self._scorer_factory(build)
        from .coverage.scorer import Scorer
        return Scorer(build, self.executor)

    def module_build(self, mod: ModuleSpec):
        """The module's view of its worker: the worker's clone and build, the module's target (its cov_source =
        its files, its slice) for the session, its scoring and its task."""
        worker = self.builds[self.assignment[mod.id]]
        b = copy.copy(worker)
        b.target = worker.target.module(mod.id, list(mod.files), mod.slice)
        return b

    def runner(self, mod: ModuleSpec):
        build = self.module_build(mod)
        if self._runner_factory is not None:
            return self._runner_factory(mod, build)
        from .rounds import RoundRunner
        from .suite.accept import Acceptor
        return RoundRunner(build.target, build, self.agent, self.backend, self.protocol, self.module_dir(mod.id),
                           self.cpus, self.sandbox, scorer=self.scorer(build), acceptor=Acceptor(build, self.executor),
                           developer=self.developer_path("metrics", base=self.module_dir(mod.id)))

    # --- setup, check, ceilings -------------------------------------------------------------------------------
    def setup(self, jobs: int = 16) -> None:
        """Clone and build worker 1, copy it to the other workers, run the whole developer suite once on worker 1."""
        first = self.builds[0]
        first.setup(jobs)
        for other in self.builds[1:]:
            first.copy_to(other)
        res = self.scorer(first).measure_developer(cli_split=True)      # writes worker 1's developer_dir
        if res.timed_out:
            self.log(f"WARNING {self.prog} developer-test run: the command's timeout fired (F-18); the developer-test "
                     "line may be truncated")
        self.log(f"{self.prog} setup done: {self.workers} worker build(s), developer-test run measured")

    def check(self) -> None:
        """The partition covers every file of the whole developer-test run exactly once and its arms add up (raises)."""
        developer = load_files(self.developer_path())
        problems = check_partition(self.modules, developer)
        if problems:
            raise WholeError(f"{self.partition.name} does not partition {self.prog}: " + "; ".join(problems))
        self.log(f"{self.prog}: {len(self.modules)} modules partition {len(developer)} files, "
                 f"{sum(m.arms for m in self.modules)} arms: OK")

    def ceilings(self) -> None:
        """Each module's developer-test ceiling, filtered from the whole developer-test run (no re-run); totals checked
        against the partition."""
        cov = json.loads(self.developer_path().read_text(encoding="utf-8"))
        met = json.loads(self.developer_path("metrics").read_text(encoding="utf-8"))
        clip = self.developer_path("cli")
        cli = json.loads(clip.read_text(encoding="utf-8")) if clip.is_file() else None
        for m in self.modules:
            cov_m, met_m, cli_m = module_ceiling(m, cov, met, cli)
            d = self.module_dir(m.id)
            self.developer_path(base=d).parent.mkdir(parents=True, exist_ok=True)
            self.developer_path(base=d).write_text(json.dumps(cov_m), encoding="utf-8")
            if cli_m is not None:
                self.developer_path("cli", base=d).write_text(json.dumps(cli_m), encoding="utf-8")
            self.developer_path("metrics", base=d).write_text(json.dumps(met_m), encoding="utf-8")
        self.log(f"{self.prog}: {len(self.modules)} module ceilings written")

    # --- rounds -----------------------------------------------------------------------------------------------
    def rounds_done(self, mod_id: str) -> int:
        """Counted rounds of the module's suite (its ROUND minus the provider-ended rounds)."""
        have = suite_round(self.module_suite(mod_id))
        return counted_rounds(have, provider_rounds(self.module_dir(mod_id) / "run.json")) if have is not None else 0

    def _stopped(self, mod_id: str) -> str | None:
        p = self.module_dir(mod_id) / "STOPPED"
        return p.read_text().strip() if p.is_file() else None

    def advance(self, mod: ModuleSpec, r: int) -> str:
        """Run the module until it has r counted rounds, one counted round per RoundRunner call (stop_after=1).
        Returns 'done', 'complete' (its stop rule ended it), or 'gave-up: <why>'."""
        if not self.developer_path("metrics", base=self.module_dir(mod.id)).is_file():
            return "gave-up: no module ceiling (run `whole ceilings` first)"
        waits = 0
        while True:
            d = self.rounds_done(mod.id)
            if d >= r:
                return "done"
            if (why := self._stopped(mod.id)) is not None:
                return f"complete: {why}"
            self.log(f"{mod.id} (w{self.assignment[mod.id] + 1}) round {d + 1} start")
            t0 = time.time()
            try:
                summary = self.runner(mod).run(rounds=None, stop_after=1)
            except (Exception, SystemExit) as e:        # a broken round or a refusal (RunStopped, F-20, F-38): the
                return f"gave-up: {type(e).__name__}: {e}"   # module stops here
            reason = str(summary.stop or "")          # RunSummary.stop: stop_after, flat, usage_limit, ...
            d2 = self.rounds_done(mod.id)
            self.log(f"{mod.id} round run ended ({reason or 'no reason given'}) after {(time.time() - t0) / 60:.0f} min, "
                     f"counted rounds {d2}")
            if reason == "flat":
                (self.module_dir(mod.id) / "STOPPED").write_text("flat: the stop rule ended the rounds\n")
                return "complete: flat" if d2 < r else "done"
            if reason == "usage_limit":
                waits += 1
                if waits > self.max_waits:
                    return "gave-up: usage limit"
                self.log(f"{mod.id} usage limit; retry in {self.wait_on_limit // 60} min ({waits})")
                self.sleep(self.wait_on_limit)
                continue
            if d2 <= d:
                return f"gave-up: no new counted round ({reason or 'no reason given'})"

    def run(self, rounds: int = 3) -> None:
        """`rounds` counted rounds on every module, round robin per worker; the whole-program measurement after each
        module round; the union after the last pass."""
        self.check()
        lanes = collections.defaultdict(list)
        for m in sorted(self.modules, key=lambda m: -m.arms):
            lanes[self.assignment[m.id]].append(m)

        def lane(w: int) -> None:
            for r in range(1, rounds + 1):
                for m in lanes[w]:
                    status = self.advance(m, r)
                    if status != "done":
                        self.log(f"{m.id} round {r}: {status}")
                    if self.rounds_done(m.id) >= r:
                        try:
                            self.measure_whole(m.id, r)
                        except WholeError as e:
                            self.log(f"{m.id} r{r} whole measure SKIPPED: {e}")
                self.log(f"worker w{w + 1}: pass {r} done")

        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            for f in [pool.submit(lane, w) for w in sorted(lanes)]:
                f.result()
        cells = self.union(rounds)["cells"]
        self.log(f"{self.prog} union r{rounds}: {cells['swe_fuzz']:,} / {cells['arms']:,} = {cells['swe_fuzz_pct']:.2f}%")

    def measure_whole(self, module: str, round_no: int) -> CoverageReport:
        """The module's suite after its round_no-th counted round, measured with the whole conf on its worker build;
        kept as whole/r<R>/<id>.coverage.json. Refused unless the suite holds exactly round_no counted rounds (F-60)."""
        out = self.snapshot(module, round_no)
        if out.is_file():
            from .coverage.scorer import CoverageReport
            return CoverageReport.load(out)
        d = self.module_dir(module)
        suite = self.module_suite(module)
        have, prov = suite_round(suite), provider_rounds(d / "run.json")
        if have is None or counted_rounds(have, prov) != round_no:
            raise WholeError(f"suite ROUND is {have if have is not None else '?'} ({len(prov)} provider rounds), "
                             f"not counted round {round_no}")
        self.log(f"{module} r{round_no} whole measure start")
        t0 = time.time()
        build = self.builds[self.assignment[module]]
        report, metrics = self.scorer(build).measure_suite(suite, cache=self.dir / "whole" / "cache" / module,
                                                           prepass=None, round_id=f"whole-r{round_no}")
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.name + ".tmp")
        report.save(tmp)
        out.with_name(f"{module}.metrics.json").write_text(json.dumps(metrics, indent=1), encoding="utf-8")
        tmp.replace(out)
        b = (metrics.get("coverage") or {}).get("branch") or {}
        self.log(f"{module} r{round_no} whole measure done in {(time.time() - t0) / 60:.0f} min: "
                 f"{b.get('covered', '?')} / {b.get('total', '?')} {b.get('pct', '')}")
        return report

    def union_result(self, round_no: int) -> UnionResult:
        developer = load_files(self.developer_path())
        clip = self.developer_path("cli")
        return union_round(self.prog, round_no, self.modules, developer, load_files(clip) if clip.is_file() else None,
                           Snapshots(self.dir / "whole", self.dir / "modules"))

    def union(self, round_no: int) -> dict:
        """The SWE-Fuzz and developer-test CLI cells after round_no (written to whole_r<R>.{json,md,tsv}) and the key sets."""
        res = self.union_result(round_no)
        self.dir.mkdir(parents=True, exist_ok=True)
        cells = res.cells()
        (self.dir / f"whole_r{round_no}.json").write_text(json.dumps(cells, indent=1) + "\n", encoding="utf-8")
        (self.dir / f"whole_r{round_no}.md").write_text(res.markdown(), encoding="utf-8")
        (self.dir / f"whole_r{round_no}.tsv").write_text(res.tsv(), encoding="utf-8")
        if res.missing:
            self.log(f"{self.prog} union r{round_no}: suites missing: {' '.join(res.missing)}")
        return {"cells": cells, "U": res.U, "union": res.union, "developer": res.developer, "developer_cli": res.developer_cli}


# ---------------------------------------------------------------------------------------------------------------
# command line: swefuzz whole ...

def _prog_conf(prog: str) -> Path:
    return ROOT / "targets" / "whole" / f"{prog}.conf"


def _prog_partition(prog: str) -> Path:
    return ROOT / "targets" / "modules" / f"{prog}-functional.json"


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="swefuzz whole", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--conf", type=Path, help="whole-program conf (default targets/whole/<prog>.conf)")
    common.add_argument("--partition", type=Path, help="partition JSON (default targets/modules/<prog>-functional.json)")
    common.add_argument("--work", type=Path, default=ROOT / "work")
    common.add_argument("--results", type=Path, default=ROOT / "results")
    common.add_argument("--workers", type=int, default=4)
    for name, hlp in (("run", "coverage rounds on every module, whole-program measurement, union"),
                      ("setup", "build the worker copies and run the whole developer suite"),
                      ("check", "check that the partition covers every file once"),
                      ("ceilings", "write each module's developer-test ceiling")):
        sp = sub.add_parser(name, parents=[common], help=hlp)
        sp.add_argument("prog", choices=sorted(PROGRAMS))
        if name == "run":
            sp.add_argument("--rounds", type=int, default=3)
            sp.add_argument("--agent", default="sol")
            sp.add_argument("--backend", required=True)
            sp.add_argument("--cpus", type=int, default=16)
        if name == "setup":
            sp.add_argument("--jobs", type=int, default=16)
    sp = sub.add_parser("union", parents=[common], help="score the stored module measurements after round R")
    sp.add_argument("prog", nargs="?", choices=sorted(PROGRAMS), help="default: from the partition file name")
    sp.add_argument("--rounds", type=int, default=3)
    sp.add_argument("--ops", type=Path, help="read snapshots from <ops>/whole/r<k>/<id>.coverage.json (one per module <id> and round k)")
    sp.add_argument("--developer", type=Path, help="whole developer-test coverage JSON (its .cli. twin is used when present)")
    sp.add_argument("--keys", action="store_true", help="print the key stream (#P, U, A, H lines) instead of the cells")
    sp = sub.add_parser("table", help="Table 6's SWE-Fuzz cell and the developer tests' CLI cell from a keys file")
    sp.add_argument("--from-tsv", type=Path, required=True)
    return ap


def _union_cli(a) -> int:
    if a.prog is None:
        if a.partition is None:
            raise SystemExit("union: give <prog> or --partition")
        a.prog = a.partition.name.split("-functional")[0]
    partition = a.partition or _prog_partition(a.prog)
    modules = load_partition(partition)
    if a.ops is not None:
        snaps = Snapshots(a.ops / "whole")
        if a.developer is None:
            raise SystemExit("union --ops needs --developer")
    else:
        base = a.results / "whole" / a.prog
        snaps = Snapshots(base / "whole", base / "modules")
    developer = a.developer or (a.work / f"{a.prog}-w1" / "developer" / "upstream.coverage.json")   # worker 1's run
    clip = Path(str(developer).replace("upstream.coverage.json", "upstream.cli.coverage.json"))
    res = union_round(a.prog, a.rounds, modules, load_files(developer), load_files(clip) if clip.is_file() else None, snaps)
    if a.keys:
        for line in res.keys_lines():
            sys.stdout.write(line)
    else:
        sys.stdout.write(res.markdown())
    return 2 if res.missing else 0


def main(argv: list[str] | None = None) -> int:
    """`swefuzz whole <prog> ...` runs the rounds (`run` implied); `swefuzz whole setup|check|ceilings|union|table ...`."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in PROGRAMS:
        argv.insert(0, "run")
    a = build_parser().parse_args(argv)
    if a.cmd == "table":
        return print_tsv_table(a.from_tsv)
    if a.cmd == "union":
        return _union_cli(a)
    wp = WholeProgram(a.conf or _prog_conf(a.prog), a.partition or _prog_partition(a.prog), a.workers,
                      getattr(a, "agent", "sol"), getattr(a, "backend", ""), a.work, a.results,
                      cpus=getattr(a, "cpus", 16))
    try:
        if a.cmd == "setup":
            wp.setup(a.jobs)
        elif a.cmd == "check":
            wp.check()
        elif a.cmd == "ceilings":
            wp.ceilings()
        else:
            wp.run(a.rounds)
    except WholeError as e:
        print(f"swefuzz whole: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
