"""MeasureCache: the rounds' incremental measurement (F-21, F-22): batches, fingerprint, measure_round.

The fingerprint hashes the artifact's own measurement-code files.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from collections import defaultdict
from pathlib import Path
from typing import NamedTuple

from ..coverage import gcov
from . import containers
from .. import known
from ..known import Known, Unknown
from .runner import COUNTS, PLUGIN_DIR, PYTEST_OPTS, RUN_FLAGS, SuiteRun, XDIST_DIST, _entry_lines, _junit_nodeid, run_problem, run_pytest
from .testfiles import _collected_by_pytest, _local_imports


# ---- incremental coverage-gaps ---------------------------------------------
# Coverage is a union: with the earlier tests unchanged, coverage(old + new) = coverage(old) | coverage(new).
# coverage-gaps keeps one batch per run (the test files it ran, with content hashes, and their coverage)
# and runs only test files no valid batch holds. A batch is void once one of its files changed or went,
# a support file it saw changed (helpers, data; new ones are fine), or the measured binary changed.
# Scores never come from here: the rounds' measurement has its own, stricter cache (MEASURE_CACHE_VERSION).
COV_CACHE_IGNORE = {"coverage_gaps.txt", "ROUND", "unit_violations.txt", "unreachable.md"}
CORE_NAME_RE = re.compile(r"core(\.[0-9]+)?")


def _core_dump(p: Path) -> bool:
    """p is a crash's core dump (core or core.<pid>, an ELF of type ET_CORE): a session without a core limit leaves
    them in its suite, and as support files they would void every cached batch."""
    if not CORE_NAME_RE.fullmatch(p.name):
        return False
    try:
        with p.open("rb") as f:
            head = f.read(18)
    except OSError:
        return False
    return len(head) == 18 and head[:4] == b"\x7fELF" and \
        int.from_bytes(head[16:18], "little" if head[5] == 1 else "big") == 4


def _suite_files(tests_dir: Path) -> tuple[dict[str, str], dict[str, str]]:
    """(test files, support files) of a suite, relative path -> content hash."""
    tests: dict[str, str] = {}
    support: dict[str, str] = {}
    for p in sorted(tests_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(tests_dir)
        if rel.parts[0] in ("crashes", ".pytest_cache") or "__pycache__" in rel.parts or p.suffix == ".pyc" \
                or rel.as_posix() in COV_CACHE_IGNORE or _core_dump(p):
            continue
        h = hashlib.sha256(p.read_bytes()).hexdigest()[:20]
        (tests if p.name.startswith("test_") and p.suffix == ".py" else support)[rel.as_posix()] = h
    return tests, support


def _merge_cov(paths: list[Path]) -> dict:
    """Union of batch coverage reports on the score's terms (unique arms, as gcov.union): an arm or a line counts
    once and is taken if any batch took it. Every file of every batch is kept (a batch that never started the program
    may lack files), and a report that lists an arm once per function instance folds onto the same basis."""
    reports = [json.loads(Path(p).read_text(encoding="utf-8")) for p in paths]
    out = json.loads(json.dumps(reports[0]))
    out["files"] = {}
    tot = {"covered_lines": 0, "num_statements": 0, "covered_branches": 0, "num_branches": 0}
    for path in sorted({p for r in reports for p in r.get("files") or {}}):
        infos = [r["files"][path] for r in reports if path in (r.get("files") or {})]
        info = json.loads(json.dumps(infos[0]))
        arms = {tuple(b) for i in infos for b in (i.get("executed_branches") or []) + (i.get("missing_branches") or [])}
        took = {tuple(b) for i in infos for b in i.get("executed_branches") or []} & arms
        lines = {n for i in infos for n in (i.get("executed_lines") or []) + (i.get("missing_lines") or [])}
        ex = {n for i in infos for n in i.get("executed_lines") or []} & lines
        info["executed_branches"] = sorted(map(list, took))
        info["missing_branches"] = sorted(map(list, arms - took))
        info["executed_lines"], info["missing_lines"] = sorted(ex), sorted(lines - ex)
        nb, cb = len(arms), len(took)
        info.setdefault("summary", {}).update(
            covered_lines=len(ex), num_statements=len(lines), missing_lines=len(lines) - len(ex),
            covered_branches=cb, num_branches=nb, missing_branches=nb - cb,
            percent_covered=(100.0 * len(ex) / len(lines)) if lines else 0.0)
        out["files"][path] = info
        tot["covered_lines"] += len(ex); tot["num_statements"] += len(lines)
        tot["covered_branches"] += cb; tot["num_branches"] += nb
    st = tot["num_statements"]
    out["totals"] = {**tot, "missing_lines": st - tot["covered_lines"],
                     "missing_branches": tot["num_branches"] - tot["covered_branches"], "excluded_lines": 0,
                     "percent_covered": (100.0 * tot["covered_lines"] / st) if st else 0.0}
    return out


# ---- incremental round measurement ----------------------------------------------------------------
# A round's drop-fail and measurement would run the whole accumulated suite on the instrumented build, though every
# earlier test passed on the same build. Coverage is a union, so a test file byte-identical to one measured before,
# with the same builds, harness, pytest options and support files, adds what it added then. The unit of reuse is a
# batch: the test files one pytest run ran together, with their content hashes, junit outcomes, the nodeids seen
# starting the program (drop-unit's entry log) and that run's coverage (the coverage of files run together cannot be
# split per file). Every round adds batches for its new and changed files only. A batch is reused while each of its
# files is unchanged and it had no failure or error; any change in the fingerprint (measure_fingerprint: builds,
# support files, harness code, pytest options, tools, coverage backend, sandbox image) voids every batch.
# Layout: the run's measure-cache/ (index.json, <id>.coverage.json, <id>.detail.json), outside the session
# container's mounts. drop-fail keeps its run as a pending batch in the prepass dir (pending.json); measure
# validates it, runs what no valid batch holds, merges (_merge_cov: unique arms [line, idx], taken if any batch
# took one; counts and junit cases summed) and rewrites the cache. SWEFUZZ_MEASURE_INCREMENTAL=0: full runs
# (drop-fail's run reused only when it holds every test file); the cache is still written.
MEASURE_CACHE_VERSION = 1
MEASURE_CODE = ("suite/runner.py", "suite/incremental.py", "suite/accept.py", "suite/testfiles.py", "suite/containers.py",
                "coverage/gcov.py", "coverage/gcda.py", "coverage/metrics_util.py", "coverage/scorer.py")
SCRIPT_DIR = Path(__file__).resolve().parent.parent   # the swefuzz package: MEASURE_CODE's paths are relative to it


def measure_incremental_on() -> bool:
    return os.environ.get("SWEFUZZ_MEASURE_INCREMENTAL", "1").strip().lower() not in ("0", "no", "off", "false")


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:24]


_CRASHES_DIR_RE = re.compile(r"(?<![\w.-])crashes(?![\w.-])")
_LISTS_DIR_RE = re.compile(r"\b(?:glob|rglob|iglob|iterdir|listdir|scandir|walk)\s*\(")


def _names_crashes(tests_dir: Path) -> bool:
    """May a test enumerate crashes/? A Python file of the suite (outside crashes/) that lists directories and
    names `crashes` in a string. Then the saved crash inputs are data the suite reads, and they join the
    fingerprint. Otherwise they are left out: bug-hunt rounds add crash inputs every round, and tests
    name them in messages and comments only ("see crashes/x32-..."); a file there is written once, not edited."""
    import io
    import tokenize
    kinds = {tokenize.STRING} | ({tokenize.FSTRING_MIDDLE} if hasattr(tokenize, "FSTRING_MIDDLE") else set())
    for p in tests_dir.rglob("*.py"):
        rel = p.relative_to(tests_dir)
        if rel.parts[0] == "crashes" or "__pycache__" in rel.parts:
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        if not (_CRASHES_DIR_RE.search(text) and _LISTS_DIR_RE.search(text)):
            continue
        try:
            if any(t.type in kinds and _CRASHES_DIR_RE.search(t.string)
                   for t in tokenize.generate_tokens(io.StringIO(text).readline)):
                return True
        except (tokenize.TokenError, IndentationError, SyntaxError):
            return True                              # unreadable as Python: assume it does
    return False


def round_suite_files(tests_dir: Path) -> tuple[dict[str, str], dict[str, str]]:
    """(test files, support files), relative path -> content hash. Test files: every test_*.py a run of the suite
    directory collects (crashes/ included); their hash also covers the suite modules they import (_with_imports).
    Support: every other file (helpers, conftest, data, uncollected test_*.py) except the harness's notes
    (COV_CACHE_IGNORE), caches, core dumps, and crashes/ unless a test names it."""
    tests: dict[str, str] = {}
    support: dict[str, str] = {}
    crashes: dict[str, str] = {}
    for p in sorted(tests_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(tests_dir)
        if rel.parts[0] == ".pytest_cache" or "__pycache__" in rel.parts or p.suffix == ".pyc" \
                or rel.as_posix() in COV_CACHE_IGNORE or _core_dump(p):
            continue
        if p.name.startswith("test_") and p.suffix == ".py" and _collected_by_pytest(tests_dir, rel):
            tests[rel.as_posix()] = _sha(p)
        else:
            (crashes if rel.parts[0] == "crashes" else support)[rel.as_posix()] = _sha(p)
    if crashes and _names_crashes(tests_dir):
        support.update(crashes)
    return _with_imports(tests_dir, tests, support), support


def _with_imports(tests_dir: Path, tests: dict[str, str], support: dict[str, str]) -> dict[str, str]:
    """Test file -> a hash of its content and of every suite module it imports, transitively. Agents import
    helpers from other test files (`from test_r2_common import run_suite`); when
    keep-prior keeps such a file as a superset, its helpers may have changed, and its importers must run
    again. (Helpers outside test_*.py are support files: any change there runs everything.)"""
    pyfiles = {rel: h for rel, h in {**tests, **support}.items() if rel.endswith(".py")}
    by_name: dict[str, set[str]] = defaultdict(set)
    for rel in pyfiles:
        parts = rel.split("/")
        by_name[parts[-1][:-3]].add(rel)
        for d in parts[:-1]:                          # a package directory: every module under it
            by_name[d].add(rel)
    deps = {rel: _local_imports(tests_dir / rel, by_name) for rel in pyfiles}
    succ = {x: sorted(set(pyfiles if d is None else d) - {x}) for x, d in deps.items()}
    # Strongly connected components (iterative Tarjan; import cycles happen), emitted successors first, so one
    # pass gives every component a hash of its members and of everything they import (transitively).
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on: set[str] = set()
    stack: list[str] = []
    comp: dict[str, int] = {}
    chash: list[str] = []
    for root in pyfiles:
        if root in index:
            continue
        work = [(root, 0)]
        while work:
            v, i = work.pop()
            if i == 0:
                index[v] = low[v] = len(index)
                stack.append(v)
                on.add(v)
            for j in range(i, len(succ[v])):
                w = succ[v][j]
                if w not in index:
                    work += [(v, j + 1), (w, 0)]
                    break
                if w in on:
                    low[v] = min(low[v], index[w])
            else:
                if low[v] == index[v]:
                    members = []
                    while True:
                        w = stack.pop()
                        on.discard(w)
                        comp[w] = len(chash)
                        members.append(w)
                        if w == v:
                            break
                    below = sorted({chash[comp[s]] for m in members for s in succ[m] if comp.get(s, -1) != len(chash)
                                    and s in comp})
                    chash.append(hashlib.sha256("\0".join(sorted(f"{m}:{pyfiles[m]}" for m in members) + below)
                                                .encode()).hexdigest()[:24])
                if work:
                    u = work[-1][0]
                    low[u] = min(low[u], low[v])
    return {f: h if not succ[f] else hashlib.sha256(f"{h}\0{chash[comp[f]]}".encode()).hexdigest()[:24]
            for f, h in tests.items()}


def _dir_id(binary: Path | None) -> list[str]:
    """Name, size and mtime of every file next to a binary (a wrapper script such as Verilator's bin/verilator
    execs its siblings; LLVM tests call other tools from the same bin/); not the build's measurement lock."""
    if not binary:
        return []
    out = []
    try:
        for f in sorted(Path(binary).parent.iterdir()):
            if f.is_file() and f.name != gcov.LOCK_NAME:
                st = f.stat()
                out.append(f"{f.name}:{st.st_size}:{st.st_mtime_ns}")
    except OSError:
        pass
    return out


def _gcno_id(c_cov: dict) -> list[str]:
    """The scored files' .gcno (all of them when the whole program is scored): a rebuild rewrites them."""
    b = Path(c_cov["build_dir"])
    wanted = gcov.scored_sources(c_cov["source"])
    if wanted:
        gcnos = gcov.scored_gcnos(b, wanted)
    else:
        gcnos = [Path(r) / f for r, ds, fs in os.walk(b) for f in fs if f.endswith(".gcno")]
    out = []
    for g in gcnos:
        st = g.stat()
        out.append(f"{g.relative_to(b)}:{st.st_size}:{st.st_mtime_ns}")
    return sorted(out)


def _tool_ids(python: Path) -> dict:
    site = Path(python).absolute().parent.parent
    dists = sorted(d.name for pat in ("pytest-*.dist-info", "pytest_xdist-*.dist-info", "gcovr-*.dist-info")
                   for d in site.glob(f"lib/python*/site-packages/{pat}"))
    try:
        gcov_version = subprocess.run([gcov.gcov_bin(), "--version"], capture_output=True,
                                      text=True).stdout.splitlines()[0]
    except (OSError, IndexError):
        gcov_version = ""
    return {"dists": dists, "gcov": gcov_version, "python": os.path.realpath(python)}


def _image_id() -> str:
    try:
        r = containers.docker(["image", "inspect", "-f", "{{.Id}}", containers.IMAGE], capture_output=True, text=True)
        return r.stdout.strip()
    except OSError:
        return ""


def measure_fingerprint(c_cov: dict, python: Path, support: dict[str, str]) -> dict:
    """What must be equal for an earlier batch to count again (the test files themselves are checked per batch)."""
    h = hashlib.sha256()
    for f in [SCRIPT_DIR / n for n in MEASURE_CODE] + sorted(PLUGIN_DIR.glob("*.py")):
        if f.is_file():
            h.update(f.name.encode() + b"\0" + f.read_bytes() + b"\0")
    return {
        "version": MEASURE_CACHE_VERSION,
        "harness": h.hexdigest()[:24],                     # the measurement code and the run_cli plugin
        "pytest": " ".join([PYTEST_OPTS, *RUN_FLAGS, "--continue-on-collection-errors"]),
        "env": {k: os.environ.get(k, "") for k in ("SWEFUZZ_LANG", "SWEFUZZ_ENTRY",
                                                   "SWEFUZZ_CLI_ENV", "SWEFUZZ_UPSTREAM_TESTS")},
        "slice": [c_cov["source"], sorted(c_cov.get("omit") or [])],
        "build": {"bin": _dir_id(c_cov.get("binary")), "gcno": _gcno_id(c_cov)},   # the instrumented build
        "plain": _dir_id(c_cov.get("plain")),                                      # the plain build
        "tools": _tool_ids(python),
        "backend": gcov.backend(),                   # SWEFUZZ_COV_BACKEND (gcov or gcovr)
        "image": f"{containers.IMAGE} {_image_id()}",
        "support": support,
    }


def _fp_hash(fp: dict) -> str:
    return hashlib.sha256(json.dumps(fp, sort_keys=True).encode()).hexdigest()[:24]


def _fp_diff(old: dict, new: dict) -> str:
    keys = sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))
    if "support" in keys:
        a, b = old.get("support") or {}, new.get("support") or {}
        ch = sorted(f for f in set(a) | set(b) if a.get(f) != b.get(f))
        keys[keys.index("support")] = f"support files ({', '.join(ch[:5])}{', ...' if len(ch) > 5 else ''})"
    return ", ".join(keys) or "?"


def _mc_index(cache: Path | None) -> dict:
    if cache is None:
        return {}
    try:
        d = json.loads((cache / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if d.get("version") == MEASURE_CACHE_VERSION else {}


def _mc_write(cache: Path, fp: str, fingerprint: dict, batches: list[dict]) -> None:
    """index.json (atomically) and the batches' files; files of batches no longer listed go."""
    cache.mkdir(parents=True, exist_ok=True)
    keep = {f"{b['id']}{s}" for b in batches for s in (".coverage.json", ".detail.json")}
    tmp = cache / "index.json.tmp"
    tmp.write_text(json.dumps({"version": MEASURE_CACHE_VERSION, "fp": fp, "fingerprint": fingerprint,
                               "batches": batches}), encoding="utf-8")
    tmp.replace(cache / "index.json")
    for f in cache.glob("*.json"):
        if f.name != "index.json" and f.name not in keep:
            f.unlink()


class RoundPlan(NamedTuple):
    tests: dict           # test file -> content hash, now
    fingerprint: dict
    fp: str
    reuse: list           # valid batches, newest first (each with "dir": where its files are)
    todo: list            # test files no reused batch holds (all of them when reuse is empty)
    note: str             # why earlier results do not count, if they do not


def _counted(b: dict) -> bool:
    """A batch records its run's COUNTS: one without them is no run of known counts (it runs again), not zero
    tests."""
    return isinstance(c := b.get("counts"), dict) and all(isinstance(c.get(k), int) for k in COUNTS)


def _batch_ok(b: dict, tests: dict) -> bool:
    return bool(_counted(b) and b.get("returncode") in (0, 5) and not b["counts"]["failed"]
                and not b["counts"]["errors"] and b.get("files") and all(tests.get(f) == h for f, h in b["files"].items()))


def round_plan(tests_dir: Path, c_cov: dict, python: Path, cache: Path | None, *, pending: dict | None = None,
               incremental: bool = True) -> RoundPlan:
    """Which earlier batches count for the suite on disk, and which test files must run."""
    tests, support = round_suite_files(tests_dir)
    fpd = measure_fingerprint(c_cov, python, support)
    fp = _fp_hash(fpd)
    cands: list[dict] = []
    notes: list[str] = []
    if incremental:
        idx = _mc_index(cache)
        if idx and idx.get("fp") == fp:
            cands += [dict(b, dir=str(cache)) for b in idx.get("batches") or []]
        elif idx:
            notes.append(f"earlier batches void ({_fp_diff(idx.get('fingerprint') or {}, fpd)} changed)")
    else:
        notes.append("SWEFUZZ_MEASURE_INCREMENTAL=0")
    if pending is not None:
        if pending.get("fp") != fp:
            notes.append("drop-fail's run void (the fingerprint changed since)")
        elif incremental or set(pending.get("files") or {}) == set(tests):
            cands.append(pending)
    chosen: list[dict] = []
    held: set[str] = set()
    for b in sorted(cands, key=lambda b: b.get("t", 0), reverse=True):
        if _batch_ok(b, tests) and not held & set(b["files"]):
            chosen.append(b)
            held |= set(b["files"])
    return RoundPlan(tests, fpd, fp, chosen, sorted(set(tests) - held), "; ".join(notes))


def _batch_new(run: SuiteRun, files: dict, plan: RoundPlan, round_id: str, step: str) -> dict:
    t = time.time()
    return {"id": f"r{round_id or 'x'}-{step}-{int(t * 1000)}", "round": round_id, "step": step, "t": t,
            "fp": plan.fp, "files": files, "counts": dict(run.counts), "returncode": run.returncode,
            "cpus": run.cpus, "workers": run.workers, "wall_s": run.wall_s}


def _batch_save(d: Path, b: dict, run: SuiteRun, entries: list[str]) -> None:
    d.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(run.cov_json, d / f"{b['id']}.coverage.json")
    (d / f"{b['id']}.detail.json").write_text(json.dumps({"cases": list(run.cases), "entries": entries}),
                                              encoding="utf-8")


def _batch_detail(b: dict) -> Known | Unknown:
    """Known({"cases", "entries"}) of a batch _batch_save kept; Unknown when it does not read (read as none, a reused
    batch's entry log and cases would leave its tests unseen by drop-unit's rescue and the round's cases)."""
    return known.read("batch detail", f"batch {b.get('id')}", lambda: known.need(json.loads(
        (Path(b["dir"]) / f"{b['id']}.detail.json").read_text(encoding="utf-8")), "cases", "entries"))


def measure_round(repo: Path, tests_rel: str, python: Path, tmp: Path, *, c_cov: dict, source: str, omit: str,
                  cache: Path | None, prepass: Path | None, round_id: str) -> tuple[SuiteRun, dict]:
    """The round's measurement: earlier batches still valid + drop-fail's run if still valid + a run of the
    rest, merged. Returns the merged run and what metrics.json records about it."""
    t0 = time.time()
    tests_dir = repo / tests_rel
    inc = measure_incremental_on()
    pending = None
    if prepass is not None and (prepass / "pending.json").is_file():
        try:
            pending = dict(json.loads((prepass / "pending.json").read_text(encoding="utf-8")), dir=str(prepass))
        except ValueError:
            pending = None
    plan = round_plan(tests_dir, c_cov, python, cache, pending=pending, incremental=inc)
    if plan.note:
        print(f"measure: {plan.note}", flush=True)
    batches = list(plan.reuse)
    run = None
    if plan.todo or not batches:
        paths = [f"{tests_rel}/{f}" for f in plan.todo] if batches else [tests_rel]
        print(f"measure: running {len(plan.todo)} of {len(plan.tests)} test files"
              + (f"; reusing {len(plan.tests) - len(plan.todo)} from {len(batches)} batches" if batches else ""),
              flush=True)
        rdir = tmp / "run"
        rdir.mkdir(parents=True, exist_ok=True)
        run = run_pytest(repo, paths, python, rdir, source=source, omit=omit, c_cov=c_cov, entry_log=True,
                         mount_tests=tests_dir)
        problem = run_problem(run, tests_dir, plan.todo)
        if problem:
            raise SystemExit(f"measure: {problem}: the measurement is broken, not the tests")
        # drop-fail's run of this round is pending: it stripped every failure, and its batch, which held them, is
        # void. A failure in this second run of its files is a flake, scored with its coverage
        if pending is not None and run.failed:
            c = run.failed[0]
            raise SystemExit(f"measure: {len(run.failed)} failed in a suite drop-fail left with none failing (flaky; "
                             f"{_junit_nodeid(c['file'], c['classname'], c['name'])} first): the measurement is broken, not the tests")
        if not run.cov_json.is_file():
            raise SystemExit("measure: the run left no coverage report")
        b = _batch_new(run, {f: plan.tests[f] for f in plan.todo}, plan, round_id, "measure")
        _batch_save(tmp / "new", b, run, _entry_lines(rdir))
        batches.append(dict(b, dir=str(tmp / "new")))
    else:
        print(f"measure: all {len(plan.tests)} test files measured before ({len(batches)} batches); nothing to run",
              flush=True)
    store = cache or (tmp / "cache")
    store.mkdir(parents=True, exist_ok=True)
    for b in batches:
        if Path(b["dir"]).resolve() != store.resolve():
            for suf in (".coverage.json", ".detail.json"):
                shutil.copyfile(Path(b["dir"]) / f"{b['id']}{suf}", store / f"{b['id']}{suf}")
    keep = sorted(({k: v for k, v in b.items() if k != "dir"} for b in batches), key=lambda b: b["t"])
    _mc_write(store, plan.fp, plan.fingerprint, keep)
    covs = [store / f"{b['id']}.coverage.json" for b in keep]
    merged = tmp / "merged.coverage.json"
    if len(covs) == 1:
        shutil.copyfile(covs[0], merged)          # a single batch: exactly that run's report
    else:
        merged.write_text(json.dumps(_merge_cov(covs)), encoding="utf-8")
    counts: dict[str, int] = dict.fromkeys(COUNTS, 0)
    cases: list = []
    for b in keep:
        for k in counts:
            counts[k] += int(b["counts"][k])
        detail = _batch_detail(dict(b, dir=str(store)))
        if isinstance(detail, Unknown):
            raise SystemExit(f"measure: {detail.line()}: the measurement is broken, not the tests")
        cases += detail.get()["cases"]
    bad = [b["returncode"] for b in keep if b.get("returncode") not in (0, 5)]
    rc = bad[0] if bad else (0 if counts["tests"] else 5)
    raw = json.loads(merged.read_text(encoding="utf-8")).get("files") or {}
    failed = [{"nodeid": n} for n, o in cases if o in ("failed", "error")]
    reused = {f: f"r{b.get('round') or '?'}:{b.get('step')}" for b in plan.reuse for f in b["files"]}
    info = {
        "mode": "incremental" if plan.reuse else "full",
        "incremental": inc,
        "files": len(plan.tests),
        "ran": plan.todo if plan.reuse else (["(all)"] if run else []),
        "files_run": len(plan.todo) if run else 0,
        "files_reused": len(plan.tests) - len(plan.todo),
        "reused_from": reused,
        "batches": [{"id": b["id"], "round": b.get("round"), "step": b.get("step"), "files": len(b["files"]),
                     "tests": b["counts"]["tests"]} for b in keep],
        "note": plan.note,
        "fingerprint": plan.fp,
        "cpus": run.cpus if run else 0, "workers": run.workers if run else 0, "dist": XDIST_DIST,
        "run_wall_s": run.wall_s if run else 0.0, "wall_s": round(time.time() - t0, 1),
    }
    if run and run.isolated:                      # F-24: the files that ran alone and their merge
        info["gcda_iso"] = run.isolated
    return SuiteRun(rc, failed, counts, raw, merged, tuple(cases), info["cpus"], info["workers"],
                    info["wall_s"]), info
