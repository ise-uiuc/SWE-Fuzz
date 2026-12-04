"""Scoring: Cov(T, M) on the instrumented build.

`Scorer.measure_suite` measures an agent suite (incremental batches, F-20..F-25, F-09), and `Scorer.measure_developer`
the developer suite (the conf's `upstream_cmd`, split by CLI entry with cli_bins, F-15). Whether the developer-test command's
`timeout` fired is recorded (F-18), and a conf may ask for the developer-test line on an atomic-counter copy (F-16). The
coverage JSONs are written by `gcov.collect` itself (json.dumps(indent=1));
`CoverageReport.save` writes the same bytes.
"""

from __future__ import annotations

import collections
import contextlib
import json
import os
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from . import gcov
from .metrics_util import format_cov, summarize_coverage_json
from ..executor import Executor
from ..suite import containers
from ..suite.incremental import measure_round
from ..suite.lint_asserts import lint_dir
from ..suite.runner import c_cov_of, suite_fingerprint, venv_python
from ..suite.testfiles import _iter_test_files

CLI_SHIM_SRC = Path(__file__).resolve().parent.parent.parent / "native" / "cli_gcov.c"
_CTEST_RE = re.compile(r"(\d+)% tests passed, (\d+) tests failed out of (\d+)")
TEST_MEMORY_DEFAULT = "24g"        # a scoring run's memory when the conf sets no test_memory (F-23)
# F-18: every top-level `timeout` of the developer-test command runs through this function: same arguments and exit status,
# plus --verbose and one line "<rc> <duration>" in a log, so a cut developer-test line is seen. The command text stays as
# written.
TIMEOUT_SHIM = ('timeout() { command timeout --verbose "$@"; local rc=$?; '
                'printf "%s %s\\n" "$rc" "$1" >> "$SWEFUZZ_TIMEOUT_LOG"; return $rc; }; eval "$1"')


class MeasureBroken(RuntimeError):
    """The measurement is broken, not the tests: the round is not measured."""


class CoverageReport:
    """The coverage.py-shaped report collect writes: `files` (per file executed/missing lines and branches as
    [line, index], gcov_functions, arm_kinds), `totals`, `meta`."""

    def __init__(self, data: dict):
        self.data = data

    @classmethod
    def load(cls, p: Path) -> CoverageReport:
        return cls(json.loads(Path(p).read_text(encoding="utf-8")))

    def save(self, p: Path) -> None:
        Path(p).parent.mkdir(parents=True, exist_ok=True)
        Path(p).write_text(json.dumps(self.data, indent=1), encoding="utf-8")

    def _arms(self, keys: tuple[str, ...]) -> set[tuple[str, int, int]]:
        return {(f, int(b[0]), int(b[1])) for f, info in (self.data.get("files") or {}).items()
                for k in keys for b in info.get(k) or [] if isinstance(b, list) and len(b) >= 2}

    def arms(self) -> set[tuple[str, int, int]]:
        """Every arm of the report (the denominator), as (file, line, index)."""
        return self._arms(("executed_branches", "missing_branches"))

    def taken(self) -> set[tuple[str, int, int]]:
        return self._arms(("executed_branches",))

    def pct(self) -> float:
        t = self.data.get("totals") or {}
        return 100.0 * t.get("covered_branches", 0) / max(t.get("num_branches", 0), 1)

    def union(self, other: CoverageReport) -> CoverageReport:
        """gcov.union's semantics: an arm of this report is taken when either report took it."""
        with tempfile.TemporaryDirectory(prefix="cov-union-") as tmp:
            a, b = Path(tmp) / "a.json", Path(tmp) / "b.json"
            self.save(a)
            other.save(b)
            gcov.union(a, b)
            return CoverageReport.load(a)


@dataclass
class DeveloperResult:
    whole: CoverageReport
    cli: CoverageReport | None
    metrics: dict
    timed_out: bool | None          # F-18: True: a top-level timeout fired; None: the command ran no timeout


class Scorer:
    """Measures suites on one Build (its instrumented copy), in containers of the given executor."""

    def __init__(self, build, executor: Executor):
        self.build, self.executor = build, executor

    @contextlib.contextmanager
    def _env(self, build=None):
        """What load_target exported for every measurement (read by harness_entry and the fingerprint), and the
        executor and memory ask the suite functions use (F-23: the conf's test_memory, else 24g)."""
        b = build or self.build
        t = b.target
        names = {"SWEFUZZ_LANG": "c", "SWEFUZZ_ENTRY": t.binary, "SWEFUZZ_CLI_ENV": t.cli_env,
                 "SWEFUZZ_BINARY": str(b.repo / t.binary), "SWEFUZZ_UPSTREAM_TESTS": t.upstream_tests,
                 "SWEFUZZ_TEST_MEMORY_BASE": t.test_memory or TEST_MEMORY_DEFAULT}
        old = {k: os.environ.get(k) for k in names}
        os.environ.update(names)
        containers.use(self.executor, memory=t.test_memory or TEST_MEMORY_DEFAULT)
        try:
            yield
        finally:
            containers.use(None)
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def c_cov(self, build=None) -> dict:
        b = build or self.build
        return c_cov_of(b.build_dir.resolve(), b.measure_binary.resolve(), b.target.cov_source, b.target.cov_omit,
                        plain=b.plain_binary.resolve())

    def collect(self, out: Path) -> CoverageReport:
        """Read the build's counters as they are (under the measurement lock), write the report, clear them."""
        b = self.build
        with gcov.measure_lock(b.build_dir):
            rep = gcov.collect(b.build_dir, b.venv_python, b.target.cov_source,
                                     b.target.cov_omit.replace(",", " ").split(), Path(out))
        return CoverageReport(rep)

    # ---- the agent suite -------------------------------------------------------------------------------------------
    def measure_suite(self, suite: Path, *, cache: Path | None, prepass: Path | None, round_id: str,
                      empty_ok: Path | None = None, full: bool = False,
                      out: Path | None = None) -> tuple[CoverageReport, dict]:
        """One round's measurement of the suite (a dir under the clone): earlier batches still valid + drop-fail's
        run + a run of the rest; full=True runs everything (SWEFUZZ_MEASURE_INCREMENTAL=0). out: the metrics file
        (`<stem>.metrics.json`; the report beside it as `<stem>.coverage.json`). Raises MeasureBroken."""
        b = self.build
        repo = b.repo.resolve()
        suite = Path(suite).resolve()
        if not suite.is_dir():
            raise MeasureBroken(f"no agent tests: {suite}")
        agent_rel = os.path.relpath(suite, repo)
        if agent_rel.startswith(".."):
            raise MeasureBroken(f"the suite {suite} is not under the clone {repo}")
        python = venv_python(b.venv_python)
        c_cov = self.c_cov()
        if not round_id and (suite / "ROUND").is_file():
            round_id = (suite / "ROUND").read_text(encoding="utf-8").strip()
        metrics: dict[str, Any] = {"lang": "c", "target": repo.name, "timestamp": datetime.now().isoformat(timespec="seconds"),
                                   "source": b.target.cov_source, "agent_tests": agent_rel,
                                   "metric": "branch coverage (primary), line coverage (secondary)"}
        old_inc = os.environ.get("SWEFUZZ_MEASURE_INCREMENTAL")
        if full:
            os.environ["SWEFUZZ_MEASURE_INCREMENTAL"] = "0"
        try:
            with self._env(), tempfile.TemporaryDirectory(prefix="measure-tests-") as tmp:
                run, minfo = measure_round(repo, agent_rel, python, Path(tmp), c_cov=c_cov, source=b.target.cov_source,
                                           omit=b.target.cov_omit, cache=cache, prepass=prepass, round_id=round_id)
                metrics["measurement"] = minfo
                if len(minfo["batches"]) == 1 and minfo["batches"][0]["step"] == "drop-fail":
                    metrics["pytest_reused_from"] = "drop-fail"
                resources = {}
                if prepass and (prepass / "resources.json").is_file():
                    try:
                        resources = json.loads((prepass / "resources.json").read_text(encoding="utf-8"))
                    except ValueError:
                        resources = {}
                resources["measure"] = {k: minfo[k] for k in ("mode", "files_run", "files_reused", "cpus", "workers",
                                                              "dist", "run_wall_s", "wall_s")}
                metrics["resources"] = resources
                if run.counts["tests"] == 0:            # a suite that ran no test is no measurement (F-09)
                    n = len(_iter_test_files(suite))
                    if n == 0 and empty_ok is not None and empty_ok.is_file():
                        metrics["empty_suite"] = {"why": "the harness removed the agent-written conftest.py",
                                                  "record": empty_ok.name,
                                                  "removed": empty_ok.read_text(encoding="utf-8").splitlines()[1:]}
                        print(f"measure: no test file left in {agent_rel} after the harness removed the agent's "
                              f"conftest.py ({empty_ok.name}): measured as it is, every arm missed (F-09)",
                              file=sys.stderr)
                    else:
                        raise MeasureBroken(f"the agent suite ran no test ({n} test files in {agent_rel}; drop-fail may "
                                            "have deleted or stripped every test, see its lines): no measurement, not "
                                            "0.0; the round is not recorded")
                metrics["pytest"] = {**run.counts, "exit_code": run.returncode}
                metrics["coverage"] = summarize_coverage_json(run.cov_json)
                if "empty_suite" in metrics and not ((metrics["coverage"] or {}).get("branch") or {}).get("total"):
                    raise MeasureBroken("the empty suite's coverage report holds no branch: no measurement; the round is "
                                        "not recorded")
                metrics["suite_fingerprint"] = suite_fingerprint(suite, c_cov)
                report = CoverageReport.load(run.cov_json)
                if out is not None:
                    cov_out = _coverage_path(out)
                    cov_out.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(run.cov_json, cov_out)
                    metrics["coverage_json"] = cov_out.name
                metrics["asserts"] = lint_dir(suite)
                if prepass:
                    shutil.rmtree(prepass, ignore_errors=True)
        except SystemExit as e:                      # the suite functions stop a broken measurement this way
            raise MeasureBroken(str(e)) from None
        finally:
            if full:
                if old_inc is None:
                    os.environ.pop("SWEFUZZ_MEASURE_INCREMENTAL", None)
                else:
                    os.environ["SWEFUZZ_MEASURE_INCREMENTAL"] = old_inc
        developer = b.developer_dir / "upstream.metrics.json"
        if developer.is_file():                           # the developer-test ceiling is measured once and reused
            saved = json.loads(developer.read_text(encoding="utf-8"))
            metrics["upstream"] = dict(saved.get("upstream") or {}, reused_from=str(developer),
                                       measured_at=saved.get("timestamp"))
        if out is not None:
            Path(out).write_text(json.dumps(metrics, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        asserts = metrics.get("asserts") or {}
        print(f"agent suite: passed={metrics['pytest'].get('passed')} failed={metrics['pytest'].get('failed')}  "
              f"{format_cov(metrics.get('coverage'))}  "
              f"weak_asserts={asserts.get('flagged_tests')}/{asserts.get('test_functions')}", file=sys.stderr)
        return report, metrics

    # ---- the developer tests -------------------------------------------------------------------------------------------
    def measure_developer(self, *, cli_split: bool = True, out_dir: Path | None = None, jobs: int = 16) -> DeveloperResult:
        """The conf's developer-test command in the pinned image against the instrumented copy (the atomic-counter copy
        when the conf asks, F-16), split by CLI entry when the conf has cli_bins (F-15). Writes out_dir (default the
        build's developer_dir): upstream.metrics.json, upstream.coverage.json, and with the split upstream.cli/.other."""
        hb = self.build.developer_build()
        t = hb.target
        out_dir = Path(out_dir or self.build.developer_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        python = venv_python(self.build.venv_python)
        c_cov = self.c_cov(hb)
        bins = t.cli_bins.split() if cli_split else []
        metrics: dict[str, Any] = {"lang": "c", "target": self.build.repo.name,
                                   "timestamp": datetime.now().isoformat(timespec="seconds"), "source": t.cov_source,
                                   "agent_tests": None, "metric": "branch coverage (primary), line coverage (secondary)",
                                   "pytest": None, "coverage": None, "asserts": None}
        with self._env(hb), tempfile.TemporaryDirectory(prefix="measure-developer-") as tmp:
            cov_json = Path(tmp) / "upstream.coverage.json"
            with gcov.measure_lock(hb.build_dir):
                try:
                    info = self._upstream_cmd(python, t.upstream_cmd, cov_json, c_cov, bins, hb, jobs)
                except ValueError as e:
                    raise MeasureBroken(str(e)) from None
            summary = summarize_coverage_json(cov_json)
            if t.upstream_cmd != "true" and not ((summary or {}).get("branch") or {}).get("covered"):
                raise MeasureBroken(f"the developer suite covered nothing (exit {info['exit_code']})")
            cli = info.pop("cli", None)
            if cli:
                if not cli["processes"]["cli"]:
                    raise MeasureBroken(f"cli_bins: no process of the developer suite ran {' '.join(cli['bins'])} "
                                        f"(processes {cli['processes']})")
                cli["coverage"] = summarize_coverage_json(cli.pop("json"))
                shutil.copyfile(Path(tmp) / "upstream.cli.coverage.json", out_dir / "upstream.cli.coverage.json")
                cli["coverage_json"] = "upstream.cli.coverage.json"
                shutil.copyfile(cli.pop("other_json"), out_dir / "upstream.other.coverage.json")
                cli["other_coverage_json"] = "upstream.other.coverage.json"
            shutil.copyfile(cov_json, out_dir / "upstream.coverage.json")
            metrics["upstream"] = {"path": t.upstream_tests, "pytest": info, "coverage": summary,
                                   "coverage_json": "upstream.coverage.json", **({"cli": cli} if cli else {})}
            if hb is not self.build:
                metrics["upstream"]["build"] = {"profile_update": hb.profile_update, "build_dir": str(hb.build_dir)}
        (out_dir / "upstream.metrics.json").write_text(json.dumps(metrics, indent=2, ensure_ascii=False) + "\n",
                                                       encoding="utf-8")
        to = info.get("timed_out")
        print(f"developer suite: {format_cov(summary)}" + (f"; CLI entry: {format_cov(cli['coverage'])}" if cli else "")
              + {True: "; TIMEOUT FIRED: the developer-test line may be cut short (F-18)", False: "; no timeout fired",
                 None: "; the command ran no timeout"}[to], file=sys.stderr)
        whole = CoverageReport.load(out_dir / "upstream.coverage.json")
        cli_rep = CoverageReport.load(out_dir / "upstream.cli.coverage.json") if cli else None
        return DeveloperResult(whole, cli_rep, metrics, to)

    def _upstream_cmd(self, python: Path, command: str, cov_json: Path, c_cov: dict, cli_bins: list[str], hb,
                      jobs: int) -> dict[str, Any]:
        """Reset, the command in a tool
        container (cwd the instrumented copy), collect (split by entry with cli_bins), the command's extra coverage."""
        print(f"reset {gcov.reset(c_cov['build_dir'])} .gcda files", file=sys.stderr, flush=True)
        extra = cov_json.with_name("upstream.extra.coverage.json")
        tlog = cov_json.with_name("timeouts.log")
        envv = {"SWEFUZZ_UPSTREAM_EXTRA_COV": str(extra), "SWEFUZZ_LIT_JOBS": str(jobs),
                "SWEFUZZ_TIMEOUT_LOG": str(tlog), **hb.target.build_env(self.build.repo)}
        cli = _cli_setup(cov_json.parent, c_cov, cli_bins, self.executor) if cli_bins else None
        if cli:
            envv.update(cli["env"])
        print(f"developer suite: {jobs} jobs\n+ {command}", file=sys.stderr, flush=True)
        proc = self.executor.tool(["bash", "-o", "pipefail", "-c", TIMEOUT_SHIM, "developer", command],
                                  cwd=Path(c_cov["build_dir"]), env=envv, cpus=jobs,
                                  venvs=[python.parent.parent], rw=[cov_json.parent])
        tail = ((proc.stdout or "") + (proc.stderr or "")).strip().splitlines()[-25:]
        print("\n".join(tail), file=sys.stderr, flush=True)
        info: dict[str, Any] = {"command": command, "exit_code": proc.returncode, "tail": tail}
        info.update(_timeouts(tlog))
        if cli:
            info["cli"] = _cli_collect(python, cov_json, c_cov, cli)
        else:
            gcov.collect(c_cov["build_dir"], python, c_cov["source"], c_cov["omit"], cov_json)
        if extra.is_file():
            info["extra_coverage_branches_gained"] = gcov.union(cov_json, extra)
        m = _CTEST_RE.search(proc.stdout or "")
        if m:
            total, failed = int(m.group(3)), int(m.group(2))
            info.update({"tests": total, "passed": total - failed, "failed": failed})
        return info


def _coverage_path(metrics_out: Path) -> Path:
    name = Path(metrics_out).name
    base = name[:-len(".metrics.json")] if name.endswith(".metrics.json") else Path(metrics_out).stem
    return Path(metrics_out).with_name(f"{base}.coverage.json")


def _timeouts(log: Path) -> dict[str, Any]:
    """F-18: the exit status of every top-level `timeout` the developer-test command ran; 124 (or 137 after -k) = it fired."""
    rows = []
    if log.is_file():
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            rc, _, limit = line.partition(" ")
            if rc.isdigit():
                rows.append({"rc": int(rc), "limit": limit})
    fired = [r for r in rows if r["rc"] in (124, 137)]
    return {"timeouts": rows, "timed_out": bool(fired) if rows else None}


def _cli_setup(tmp: Path, c_cov: dict, bins: list[str], executor: Executor) -> dict[str, Any]:
    """The CLI split of a developer-test run (F-15): the product CLI binaries of the measurement copy (conf cli_bins,
    relative to it), cli_gcov.so built in the pinned image (its glibc), and the env that preloads it."""
    build = Path(c_cov["build_dir"])
    paths = [Path(b) if os.path.isabs(b) else build / b for b in bins]
    bad = [str(p) for p in paths if not (p.is_file() and os.access(p, os.X_OK)) or ":" in str(p)]
    if bad:
        raise ValueError(f"cli_bins: not an executable of the measurement copy: {' '.join(bad)}")
    so, gcda, log = tmp / "cli_gcov.so", tmp / "cli-gcda", tmp / "cli-procs.log"
    gcda.mkdir()
    shutil.copyfile(CLI_SHIM_SRC, tmp / "cli_gcov.c")
    r = executor.tool(["gcc", "-O2", "-fPIC", "-shared", "-o", str(so), str(tmp / "cli_gcov.c"), "-ldl"], cwd=tmp,
                      cpus=1)
    if r.returncode != 0 or not so.is_file():
        raise ValueError(f"cli_gcov.so: gcc exit {r.returncode}: {(r.stderr or '').strip()[-300:]}")
    env = {"LD_PRELOAD": str(so), "SWEFUZZ_CLI_BINS": ":".join(map(str, paths)),
           "SWEFUZZ_CLI_GCOV": str(gcda), "SWEFUZZ_CLI_LOG": str(log)}
    return {"bins": paths, "gcda": gcda, "log": log, "env": env}


def _cli_collect(python: Path, cov_json: Path, c_cov: dict, cli: dict[str, Any]) -> dict[str, Any]:
    """After the run: the build's counters are the other processes', the CLI tree's are the CLI's. Each is read on its
    own (collect clears the build's counters), and the whole suite is their union: an arm or line is taken in the
    merged counters exactly when one of the two took it."""
    build = Path(c_cov["build_dir"])
    other_json, cli_json = cov_json.with_name("upstream.other.coverage.json"), cov_json.with_name("upstream.cli.coverage.json")
    gcov.collect(build, python, c_cov["source"], c_cov["omit"], other_json)
    placed, unplaced = 0, []
    for f in sorted(cli["gcda"].rglob("*.gcda")):
        dest = Path("/") / f.relative_to(cli["gcda"])     # GCOV_PREFIX_STRIP=0: the prefix, then the object's path
        if dest.parent.is_dir():                         # the object directory, with its .gcno
            shutil.copyfile(f, dest)
            placed += 1
        else:
            unplaced.append(str(dest))
    gcov.collect(build, python, c_cov["source"], c_cov["omit"], cli_json)
    shutil.copyfile(other_json, cov_json)
    gcov.union(cov_json, cli_json)
    whole = json.loads(cov_json.read_text(encoding="utf-8"))
    whole.setdefault("meta", {}).pop("union", None)
    whole["meta"]["cli_split"] = "union of the CLI's and the other processes' counters (F-15)"
    cov_json.write_text(json.dumps(whole), encoding="utf-8")
    kinds: collections.Counter = collections.Counter()
    others: collections.Counter = collections.Counter()
    for line in (cli["log"].read_text(errors="replace").splitlines() if cli["log"].is_file() else []):
        kind, _, exe = line.partition(" ")
        kinds[kind] += 1
        if kind == "other":
            others[os.path.basename(exe)] += 1
    return {"bins": [str(b) for b in cli["bins"]], "processes": {k: kinds[k] for k in ("cli", "desc", "other")},
            "other_programs": dict(others.most_common(40)), "gcda_placed": placed, "gcda_unplaced": unplaced[:20],
            "json": cli_json, "other_json": other_json}


# ---- `swefuzz score` and `swefuzz developer` (cli.py dispatches here) -------------------------------------------------

def _build_of(args):
    """The Build the command measures: targets/<module>.conf, or --conf; --repo/--build point it at existing trees."""
    from ..suite.containers import executor as default_executor
    from ..target import Build, load
    t = load(str(args.conf or args.module))
    ex = getattr(args, "executor", None) or default_executor()
    if args.repo or args.build:
        if not (args.repo and args.build):
            raise SystemExit("--repo and --build go together")
        return Build.at(t, args.repo, args.build, ex), ex
    return Build(t, args.work, ex), ex


WORK_DIR = Path(__file__).resolve().parent.parent.parent / "work"      # the artifact's work/ (cli.WORK)


@contextlib.contextmanager
def suite_in_clone(suite: Path, repo: Path):
    """The suite as a dir under the clone, where the measurement runs it: a suite from elsewhere (e.g. data/suites/)
    is copied for the run to <clone>/agent_tests/ext-<name>/gcov/system, the depth at which the rounds keep a suite
    (agents' tests find the clone from their own path), and removed afterwards."""
    suite, repo = Path(suite).resolve(), Path(repo).resolve()
    if not os.path.relpath(suite, repo).startswith(".."):
        yield suite
        return
    top = repo / "agent_tests" / f"ext-{suite.name}"
    dst = top / "gcov" / "system"
    shutil.rmtree(top, ignore_errors=True)
    shutil.copytree(suite, dst)
    try:
        yield dst
    finally:
        shutil.rmtree(top, ignore_errors=True)


def main(argv: list[str] | None = None, executor: Executor | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="swefuzz score", description="Measure suites, read counters, union reports.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("module", nargs="?", default="", help="a module of targets/ (or give --conf)")
        p.add_argument("--conf", type=Path)
        p.add_argument("--repo", type=Path, help="the clone (with --build: existing trees)")
        p.add_argument("--build", type=Path, help="the instrumented copy")
        p.add_argument("--work", type=Path, default=WORK_DIR)
    c = sub.add_parser("collect", help="read the build's counters as they are into a report (clears them)")
    common(c)
    c.add_argument("--out", type=Path, required=True)
    s = sub.add_parser("suite", help="measure a suite on the instrumented copy (a dir outside the clone is copied in)")
    common(s)
    s.add_argument("--suite", type=Path, required=True)
    s.add_argument("--full", action="store_true", help="run every test file (no incremental cache)")
    s.add_argument("--cache", type=Path, default=None)
    s.add_argument("--round", default="")
    s.add_argument("--out", type=Path, required=True, help="<stem>.metrics.json; the report is <stem>.coverage.json")
    h = sub.add_parser("developer", help="the developer-test line (whole suite and, with cli_bins, CLI entry)")
    common(h)
    h.add_argument("--no-cli-split", action="store_true")
    h.add_argument("--jobs", type=int, default=16)
    h.add_argument("--out-dir", type=Path, default=None)
    u = sub.add_parser("union", help="union of coverage reports (an arm is taken when any report took it)")
    u.add_argument("reports", type=Path, nargs="+")
    u.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    a.executor = executor
    if a.cmd == "union":
        rep = CoverageReport.load(a.reports[0])
        for p in a.reports[1:]:
            rep = rep.union(CoverageReport.load(p))
        rep.save(a.out)
        t = rep.data.get("totals") or {}
        print(f"union of {len(a.reports)}: {t.get('covered_branches')}/{t.get('num_branches')} arms -> {a.out}")
        return 0
    build, ex = _build_of(a)
    sc = Scorer(build, ex)
    try:
        if a.cmd == "collect":
            rep = sc.collect(a.out)
        elif a.cmd == "suite":
            build.check_gcda_path()
            with suite_in_clone(a.suite, build.repo) as suite:
                rep, _m = sc.measure_suite(suite, cache=a.cache, prepass=None, round_id=a.round,
                                           full=a.full or not a.cache, out=a.out)
        else:
            res = sc.measure_developer(cli_split=not a.no_cli_split, out_dir=a.out_dir, jobs=a.jobs)
            rep = res.whole
    except MeasureBroken as e:
        print(f"measure: {e}: the measurement is broken, not the tests", file=sys.stderr)
        return 3
    t = rep.data.get("totals") or {}
    print(f"branch {rep.pct():.2f}% ({t.get('covered_branches')}/{t.get('num_branches')})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
