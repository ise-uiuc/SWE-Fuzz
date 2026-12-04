"""Accept(T'): keep-prior (F-33), conftest purge (F-32), drop-fail (F-28..F-31), drop-unit (F-26, F-27).

`Acceptor` at the end runs them in this order.
"""

from __future__ import annotations

import contextlib
import io
import re
import ast
import json
import os
import shutil
import sys
import tempfile
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from .. import known
from ..known import Known, Unknown
from .incremental import _batch_detail, _batch_new, _batch_save, measure_incremental_on, round_plan
from .runner import BROKEN_RUN, HELD, SuiteRun, XDIST_DIST, _entry_lines, _junit_nodeid, run_problem, run_pytest, save_prepass
from .testfiles import DROPPED, _dropped, _extra_keys, _extra_module_source, _is_superset, _iter_test_files, _set_dropped, _strip_file, _unique_round_path, _unshadow, _used_test_names, _with_dropped


def _resolve_case_path(repo: Path, tests_dir: Path, rec: dict[str, str]) -> Path | None:
    rel = rec.get("file") or ""
    if rel:
        cand = Path(rel)
        if not cand.is_absolute():
            cand = repo / rel
        if cand.is_file():
            return cand.resolve()
        hits = list(tests_dir.rglob(Path(rel).name))
        if len(hits) == 1:
            return hits[0].resolve()
    # pytest's default junit family (xunit2) writes no `file` attribute; the
    # classname is the dotted module path, plus the class for methods:
    # `agent_tests.claude-haiku-low.closed.system.test_r2_main.TestBasicOptions`.
    # Try the longest dotted prefix that is a file under the repo, then fall
    # back to a unique test_*.py whose stem matches one of the components.
    classname = rec.get("classname") or ""
    parts = [c for c in classname.split(".") if c]
    for i in range(len(parts), 0, -1):
        cand = repo.joinpath(*parts[:i]).with_suffix(".py")
        if cand.is_file():
            return cand.resolve()
    for mod in reversed(parts):
        if not mod.startswith("test_"):
            continue
        hits = list(tests_dir.rglob(f"{mod}.py"))
        if len(hits) == 1:
            return hits[0].resolve()
    return None


def snapshot_agent_tests(src: Path, dst: Path) -> int:
    dst.mkdir(parents=True, exist_ok=True)
    n = 0
    for rel, path in _iter_test_files(src).items():
        dest = dst / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
        n += 1
    print(f"keep-prior snapshot: {n} test_*.py", flush=True)
    return 0


def keep_prior_tests(prior: Path, current: Path, round_id: str) -> int:
    """Keep every earlier test. New/changed tests go to test_rN_*.py with unique names. A file it cannot read is
    left as it is and named, and it exits HELD: the round is then not measured (it would count the model's edits of
    earlier tests)."""
    if not prior.is_dir():
        print("keep-prior: no snapshot", flush=True)
        return 0
    current.mkdir(parents=True, exist_ok=True)
    restored = added = kept = 0
    held: list[str] = []
    prior_files = _iter_test_files(prior)
    # drop-fail lists the cases of the file it ran: a file new this round has a list the model copied (a test file
    # taken as a template), which would deselect the passing cases of its own defs of those names
    for rel, path in _iter_test_files(current).items():
        if rel in prior_files:
            continue
        src = known.read("prior test", path, Path.read_text, path, "utf-8")
        if isinstance(src, Unknown):
            print(f"keep-prior: kept {rel} as it is: {src.line()}", flush=True)
            held.append(rel)
            continue
        try:
            fixed = _set_dropped(src.get(), set())
        except SyntaxError:                      # a collection error: drop-fail deletes it
            continue
        if fixed != src.get():
            path.write_text(fixed, encoding="utf-8")
            print(f"keep-prior: removed the {DROPPED} list {rel} copied (no run of drop-fail wrote it)", flush=True)
    for rel, prior_path in prior_files.items():
        dest = current / rel
        prior_src = known.read("prior test", prior_path, Path.read_text, prior_path, "utf-8")
        current_src = known.read("prior test", dest, Path.read_text, dest, "utf-8", absent=(dest, None))   # None: deleted
        # `is not None`: an Unknown has no truth value (known.py), so `if bad` would raise Held out of keep-prior
        if (bad := next((r for r in (prior_src, current_src) if isinstance(r, Unknown)), None)) is not None:
            print(f"keep-prior: kept {rel} as it is: {bad.line()}", flush=True)
            held.append(rel)
            continue
        prior_src, current_src = prior_src.get(), current_src.get()
        if current_src is None:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(prior_path, dest)
            print(f"keep-prior: restored deleted {rel}", flush=True)
            restored += 1
            continue
        # drop-fail's DROPPED list is the prior's: one the model edited or removed would run its failing cases again
        if current_src == prior_src or (_is_superset(prior_src, current_src)
                                        and _dropped(current_src) == _dropped(prior_src)):
            if (fixed := _unshadow(current_src)) != current_src:   # a def added back over drop-fail's line
                dest.write_text(fixed, encoding="utf-8")
            kept += 1
            continue
        extra_keys = _extra_keys(prior_src, current_src)
        dest.unlink()       # a new file: copy2's chmod/utime need the owner; another host user's file raised (F-33)
        shutil.copy2(prior_path, dest)
        restored += 1
        extra_src: str | None = None
        if extra_keys is None:
            extra_src = current_src
        elif extra_keys:
            try:
                extra_src = _extra_module_source(
                    current_src, extra_keys, _used_test_names(prior_src), round_id
                )
            except SyntaxError:
                extra_src = current_src
        if extra_src and extra_src.strip():
            extra_path = _unique_round_path(dest, round_id)
            extra_path.write_text(_unshadow(extra_src), encoding="utf-8")
            print(f"keep-prior: restored {rel}; new tests -> {extra_path.name}", flush=True)
            added += 1
        else:
            print(f"keep-prior: restored {rel} (no new tests)", flush=True)
    print(
        f"keep-prior: restored={restored} new-files={added} unchanged={kept}" + (f" held={len(held)}" if held else ""),
        flush=True,
    )
    return HELD if held else 0


def drop_failing_tests(repo: Path, tests_rel: str, python: Path, entry_log: Path | None = None, *,
                       prepass: Path | None = None, c_cov: dict | None = None, subprocess_coverage: bool = False,
                       source: str = "", omit: str = "", cache: Path | None = None, round_id: str = "",
                       session: dict | None = None) -> int:
    tests_dir = repo / tests_rel
    if not tests_dir.is_dir():
        print(f"drop-fail: no {tests_dir}", flush=True)
        return 0
    if not any(tests_dir.rglob("test_*.py")):
        print("drop-fail: no test_*.py", flush=True)
        return 0
    if prepass is not None and c_cov is not None:
        # Rounds of a compiled target: run only the test files no earlier measured batch holds (incremental round
        # measurement); the run is kept as a batch for the round's measurement.
        return _drop_fail_round(repo, tests_rel, python, entry_log, prepass=prepass, c_cov=c_cov, source=source,
                                omit=omit, cache=cache, round_id=round_id, session=session)
    with tempfile.TemporaryDirectory(prefix="drop-fail-") as tmp:
        run = run_pytest(repo, [tests_rel], python, Path(tmp), source=source, omit=omit, c_cov=c_cov,
                         subprocess_coverage=subprocess_coverage, coverage=prepass is not None,
                         entry_log=entry_log is not None)
        if entry_log is not None:                 # the tests harness_entry saw starting the program
            entry_log.unlink(missing_ok=True)
            lines = _entry_lines(Path(tmp))
            if lines:
                entry_log.write_text("\n".join(lines) + "\n", encoding="utf-8")
        problem = run_problem(run, tests_dir, list(_iter_test_files(tests_dir)))
        if prepass is not None:
            # 5 = no tests collected; anything else but 0 (interrupted, internal or usage error) is not a measurement
            save_prepass(prepass, Path(tmp), tests_dir, c_cov, ok=not problem and run.returncode in (0, 5)
                         and not run.failed and not run.counts.get("errors"))
    if problem:
        print(f"drop-fail: {problem}: the measurement is broken, not the tests; nothing dropped", flush=True)
        return BROKEN_RUN
    return _strip_failed(repo, tests_dir, run, whole=True)


def _imported(tests_dir: Path, every: set[Path], gone: set[Path]) -> dict[Path, int]:
    """The files of every (each test of them failed) that a suite file staying imports as a module, with the number
    of such files: they stay as the helper modules they are, their tests stripped (F-30: deleting such a file would
    fail every file that imports it at the measurement's collection). A file that goes (gone, failed at collection;
    one of every no file staying imports) keeps nothing alive: to a fixed point. The module is a sibling's stem
    (pytest puts the dir of a file outside a package on sys.path) or its dotted name in a package (up through the
    dirs with an __init__.py); a file that does not read or parse imports nothing. tests_dir is resolved, as the
    junit's paths are."""
    def dotted(p: Path) -> list[str]:
        parts, d = [p.stem], p.parent
        while (d / "__init__.py").is_file() and d.parent != d:
            parts, d = [d.name, *parts], d.parent
        return parts

    names = {p: ".".join(dotted(p)) for p in every}

    def uses(f: Path) -> set[Path]:
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
            # every import of a file names its stem: a file naming none is not parsed (agent files run to megabytes)
            tree = ast.parse(text) if any(p.stem in text for p in every) else None
        except (OSError, SyntaxError, ValueError, RecursionError, MemoryError):
            tree = None
        mods: set[str] = set()
        for n in ast.walk(tree) if tree else ():
            if isinstance(n, ast.Import):
                mods |= {a.name for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                base = n.module or ""
                if n.level:                          # from . import x, from .x import y: f's package
                    if not (pkg := dotted(f)[:-n.level]):
                        continue
                    base = ".".join(pkg + ([n.module] if n.module else []))
                mods |= {base} | {f"{base}.{a.name}" for a in n.names}
        return {p for p in every if p != f and (names[p] in mods or p.parent == f.parent and p.stem in mods)}

    use = {f: uses(f) for f in sorted(tests_dir.rglob("*.py"))
           if "__pycache__" not in f.parts and f.is_file() and f not in gone}
    going = every | gone
    while more := {p for p in every & going if any(p in use[f] for f in use if f not in going)}:
        going -= more
    return {p: sum(p in use[f] for f in use if f not in going) for p in every - going}


def _strip_failed(repo: Path, tests_dir: Path, run: SuiteRun, whole: bool = False) -> int:
    """Remove the run's failing tests from their files (_strip_file), from the junit, not the source. A file goes when
    its junit says every test of it failed: it failed at collection, or no case of it passed or was skipped
    (run_problem refuses a run with a collected test that has no case: one that never ran did not fail); the file's
    source is not read for what it may still collect (a `test_inputs` list or an aliased TestCase base would keep
    such a file and its import-time code in the measurement). One whose every test failed stays while a file that
    stays imports it, its tests stripped (_imported, F-30). A parametrized test some of whose cases passed or were
    skipped keeps its def: its failing cases go to the file's DROPPED list, which harness_entry deselects in every
    later run of the suite (one failing case of each def does not delete the def's passing cases). A file the edit
    cannot read or place, and a failing nodeid no file holds, stay as they are and are named: the round's score of
    them is unknown, so drop-fail exits HELD and the round is not measured."""
    failed, counts = run.failed, run.counts
    if isinstance(run.outcomes, Unknown):
        print(f"drop-fail: {run.outcomes.line()}; nothing dropped", flush=True)
        return HELD
    if not failed:
        print(
            f"drop-fail: nothing to drop "
            f"(passed={counts['passed']} failed={counts['failed']} "
            f"errors={counts['errors']} skipped={counts['skipped']})",
            flush=True,
        )
        return 0
    tests_root = tests_dir.resolve()
    paths: dict[tuple[str, str], Path | None] = {}

    def case(rec: dict[str, str]) -> tuple[Path | None, tuple[str, ...]]:
        """The suite's test file of a junit case (None: none) and its key: () a file that failed at collection,
        (name,) a module's test, (Class, name) a method's."""
        if not rec.get("classname"):
            # a file that failed at collection: name is its dotted module path (xunit1 adds its `file`)
            rec = {**rec, "classname": rec.get("name") or "", "name": ""}
        at = (rec.get("file") or "", rec["classname"])
        if at not in paths:                      # one lookup per class: a suite has thousands of cases
            path = _resolve_case_path(repo, tests_dir, rec)
            paths[at] = path if path and path.is_file() and path.name.startswith("test_") and (
                tests_root in path.parents or path.parent == tests_root) else None
        path, name = paths[at], (rec.get("name") or "").split("[", 1)[0]
        # a module-level test's classname ends in the module, a method's in its class (whatever its name: unittest),
        # a nested class's in Outer.Inner, no class of the file's top level ()
        c = rec["classname"]
        _mod, dot, cls = c.rpartition(f"{path.stem}.") if path is not None else ("", "", "")
        if path is not None and (c == path.stem or c.endswith(f".{path.stem}")):   # test_cli/test_cli.py's module
            cls = ""                             # test: its dir's name is no class
        return path, () if not name else (cls, name) if dot and cls else (name,)

    # A run of the whole suite (whole: not the incremental round run, which holds only new files) where no test passed
    # and the failures span several files: the program or its environment is broken, not the tests (F-31: e.g. a
    # scoring container without the program's binary). Nothing is dropped; the round is not measured (HELD).
    if whole and not counts.get("passed") and not counts.get("skipped"):
        broke = {case(rec)[0] for rec in failed} - {None}
        if len(broke) >= 2:
            print(f"drop-fail: no test passed and {len(broke)} files failed every test: a broken program or "
                  f"environment, not failing tests; nothing dropped (passed=0 failed={counts['failed']} "
                  f"errors={counts['errors']})", flush=True)
            return HELD

    fail: dict[Path, set[tuple[str, ...]]] = {}
    taken: dict[Path, int] = defaultdict(int)
    names: dict[tuple[Path, tuple[str, ...]], dict[str, bool]] = defaultdict(dict)   # a key's junit names: failed?
    unplaced: list[str] = []
    for rec in failed:
        path, key = case(rec)
        if path is None:
            unplaced.append(_junit_nodeid(rec.get("file") or "", rec.get("classname") or "", rec.get("name") or ""))
            continue
        fail.setdefault(path, set()).add(key)
        taken[path] += 1
        names[path, key][rec.get("name") or ""] = True
    keep: dict[Path, set[tuple[str, ...]]] = {}
    for rec, outcome in run.outcomes.get():
        if outcome in ("passed", "skipped") and (at := case(rec))[0] in fail:
            keep.setdefault(at[0], set()).add(at[1])
            names[at].setdefault(rec.get("name") or "", False)
    held: list[str] = []   # what the round's score is unknown of
    n_fail = 0   # the nodeids removed: each one taken is stripped or its file goes
    # a key is a def, a parametrized def's junit names its cases ([id]): one with a case that did not fail keeps its
    # def, its failing cases are deselected (DROPPED); every other key goes
    split = {path: {k: sorted(n for n, bad in names[path, k].items() if bad) for k in want
                    if k and all("[" in n for n in names[path, k]) and not all(names[path, k].values())}
             for path, want in fail.items()}
    every = {path for path, want in fail.items()
             if () not in want and not keep.get(path, set()) - (want - set(split[path]))}   # every test of it failed
    users = _imported(tests_root, every, {path for path, want in fail.items() if () in want}) if every else {}
    for path, want in fail.items():
        cases = split[path]
        strip = want - set(cases)
        rel, left = path.relative_to(repo), keep.get(path, set()) - strip
        if () in want or not left and path not in users:
            path.unlink(missing_ok=True)
            n_fail += taken[path]
            print(f"drop-fail: deleted {rel} ({'failed at collection' if () in want else 'every test of it failed'})",
                  flush=True)
            continue
        # keep-prior compares no nested class's defs (_test_map): a list of its cases would outlive the model's edit
        nested = sorted("::".join(k) for k in cases if len(k) == 2 and "." in k[0])
        new = Unknown("strip", path, f"could not list the failing cases of {', '.join(nested[:5])}: a nested class") \
            if nested else _strip_file(path, strip, left)
        if isinstance(new, Known) and (cases or _dropped(new.get())):   # an earlier round's list loses stripped defs
            new = _with_dropped(path, new.get(), {"::".join([*k[0].split("."), n] if len(k) == 2 else [n])
                                                  for k, ns in cases.items() for n in ns}, strip)
        if isinstance(new, Unknown):
            held.append(str(rel))
            print(f"drop-fail: kept {rel} as it is: {new.line()}", flush=True)
            continue
        n_fail += taken[path]
        path.write_text(new.get(), encoding="utf-8")
        if path in users:
            print(f"drop-fail: kept {rel} (imported by {users[path]} kept files); stripped its tests", flush=True)
        elif strip:
            print(f"drop-fail: stripped tests in {rel}", flush=True)
        if cases:
            print(f"drop-fail: deselected {sum(map(len, cases.values()))} failing cases of {len(cases)} parametrized "
                  f"tests in {rel} whose other cases passed: {', '.join('::'.join(k) for k in sorted(cases))}",
                  flush=True)
    if unplaced:
        held.append(f"{len(unplaced)} failing nodeids")
        print(f"drop-fail: kept {len(unplaced)} failing nodeids no test file of the suite holds: "
              + ", ".join(unplaced[:5]) + (" ..." if len(unplaced) > 5 else ""), flush=True)
    print(
        f"drop-fail: removed {n_fail} failing nodeids "
        f"(passed={counts['passed']} failed={counts['failed']} errors={counts['errors']})",
        flush=True,
    )
    if held:   # nothing measures a held suite: RoundRunner restores the suite and stops
        print(f"drop-fail: the round's score of {', '.join(held)}: unknown; held, the round is not measured", flush=True)
        return HELD
    return 0


def drop_unit_tests(repo: Path, tests_rel: str, packages: str, entries: str, entry_log: Path | None = None) -> int:
    """Delete tests that do not start the program at its entry point.

    The system-level task scores one thing: how much of the program a user
    entry reaches. A test that imports the package and calls a function inside
    it reaches lines without ever crossing argument parsing, config resolution
    or module wiring, so it would inflate the score with exactly the unit-level
    coverage the task exists to avoid. It is deleted, and its name is written
    to unit_violations.txt so the next round is told what was wrong. An entry log or a file it cannot read is a
    hold: that file stays as it is (the log: every file), named, and it exits HELD: the round is not measured.
    """
    from .system_level import scan

    tests_dir = repo / tests_rel
    if not tests_dir.is_dir():
        print(f"drop-unit: no {tests_dir}", flush=True)
        return 0
    # lang=c: cov_source names C files (`diff.c`, `xdiff`), not importable packages;
    # a test helper called `diff()` must not read as a package call.
    pkgs = set() if os.environ.get("SWEFUZZ_LANG") == "c" else \
        {p.split(".")[0] for p in packages.replace(",", " ").split() if p}
    from .system_level import _normalize_entries
    ents = _normalize_entries(entries)
    report = scan(tests_dir, pkgs, ents)
    # Tests seen starting the program during this round's run: ground truth the
    # static pass cannot always reach (a fixture carried on a helper object,
    # `self.run_cli(...)`). It only ever rescues a test, never condemns one.
    # a parametrised nodeid ends in [case]
    started = known.read("entry log", entry_log, lambda p: {l.strip().split("[", 1)[0] for l in
                         p.read_text(encoding="utf-8").splitlines() if l.strip()}, entry_log, absent=(entry_log, set())) \
        if entry_log is not None else Known(set())
    if isinstance(started, Unknown):              # a rescue it cannot read: no verdict to act on
        print(f"drop-unit: dropped nothing: {started.line()}", flush=True)
        return HELD
    started = started.get()
    if started:
        print(f"drop-unit: {len(started)} test(s) were seen starting the program", flush=True)

    violations: list[str] = []
    dropped, held = 0, []
    for rel, rows in report.items():
        if started:
            suffixes = {f"{rel}::" + (f"{r['class']}::" if r.get("class") else "") + r["test"]: r for r in rows}
            for node in started:
                for suf, r in suffixes.items():
                    if node.endswith(suf) and r["verdict"] == "no-entry":
                        r["verdict"], r["reason"] = "system", "seen starting the program"
        bad = {(r["class"], r["test"]) if r.get("class") else (r["test"],)
               for r in rows if r["verdict"] != "system"}
        if not bad:
            continue
        for r in rows:
            if r["verdict"] == "system":
                continue
            loc = f"{rel}::{r['class'] + '::' if r.get('class') else ''}{r['test']}"
            violations.append(f"- {loc} — {r['verdict']}: {r['reason']}")
        path = tests_dir / rel
        if all(r["verdict"] != "system" for r in rows):
            # scan's rows say no system-level test of the file is left: it goes whole, its import-time code too (not
            # a guess at what the edited source may still collect)
            path.unlink(missing_ok=True)
            dropped += len(bad)
            print(f"drop-unit: removed {rel} (no system-level tests left)", flush=True)
            continue
        # drop-fail's editor (): scan's verdict is per def, so the def goes wherever it is
        # inherited (keep: none); no class goes
        new = _strip_file(path, bad, set())
        if isinstance(new, Known) and _dropped(new.get()) != frozenset():   # its defs' cases leave the list: a def
            new = _with_dropped(path, new.get(), set(), bad)   # the model adds back under the name is a new test
        if isinstance(new, Unknown):
            print(f"drop-unit: kept {rel} as it is: {new.line()}", flush=True)
            held.append(rel)
            continue
        dropped += len(bad)
        path.write_text(new.get(), encoding="utf-8")

    note = tests_dir / "unit_violations.txt"
    if violations:
        note.write_text("\n".join(violations) + "\n", encoding="utf-8")
        print(f"drop-unit: dropped {dropped} non-system test(s); wrote {note.name}", flush=True)
    else:
        note.unlink(missing_ok=True)
        print("drop-unit: all tests start the program at its entry point", flush=True)
    return HELD if held else 0


def _drop_fail_round(repo: Path, tests_rel: str, python: Path, entry_log: Path | None, *, prepass: Path,
                     c_cov: dict, source: str, omit: str, cache: Path | None, round_id: str,
                     session: dict | None) -> int:
    """drop-fail of a round: run the test files no valid batch holds (with coverage), keep that run as the
    pending batch for the round's measurement, hand drop-unit the entry log of every test file (cached + this run),
    strip the failures."""
    t0 = time.time()
    tests_dir = repo / tests_rel
    plan = round_plan(tests_dir, c_cov, python, cache, incremental=measure_incremental_on())
    if plan.note:
        print(f"drop-fail: {plan.note}", flush=True)
    shutil.rmtree(prepass, ignore_errors=True)
    prepass.mkdir(parents=True)
    held = len(plan.tests) - len(plan.todo)
    details = [_batch_detail(b) for b in plan.reuse]
    if (bad := next((d for d in details if isinstance(d, Unknown)), None)) is not None:
        print(f"drop-fail: {bad.line()}; nothing dropped", flush=True)
        return HELD
    entries: list[str] = [l for d in details for l in d.get()["entries"]]
    run = None
    problem = ""
    if plan.todo:
        paths = [f"{tests_rel}/{f}" for f in plan.todo] if plan.reuse else [tests_rel]
        print(f"drop-fail: running {len(plan.todo)} of {len(plan.tests)} test files"
              + (f"; {held} unchanged since their measurement ({len(plan.reuse)} batches)" if held else ""),
              flush=True)
        with tempfile.TemporaryDirectory(prefix="drop-fail-") as tmp:
            run = run_pytest(repo, paths, python, Path(tmp), source=source, omit=omit, c_cov=c_cov, entry_log=True,
                             mount_tests=tests_dir)
            mine = _entry_lines(Path(tmp))
            entries += mine
            problem = run_problem(run, tests_dir, plan.todo)
            if run.cov_json.is_file() and not problem:
                b = _batch_new(run, {f: plan.tests[f] for f in plan.todo}, plan, round_id, "drop-fail")
                _batch_save(prepass, b, run, mine)
                (prepass / "pending.json").write_text(json.dumps(b), encoding="utf-8")
                print(f"drop-fail: kept this run for the measurement in {prepass}", flush=True)
    else:
        print(f"drop-fail: all {len(plan.tests)} test files unchanged since their measurement; nothing to run",
              flush=True)
    if entry_log is not None:
        entry_log.unlink(missing_ok=True)
        if entries:
            entry_log.write_text("\n".join(entries) + "\n", encoding="utf-8")
    (prepass / "resources.json").write_text(json.dumps({
        "session": session or {},
        "drop_fail": {"mode": "incremental" if plan.reuse else "full", "files_run": len(plan.todo) if run else 0,
                      "files_reused": held, "tests_run": ((known.show(run.counts) if isinstance(run.counts, Unknown)
                                                     else run.counts["tests"]) if run else 0),
                      "cpus": run.cpus if run else 0, "workers": run.workers if run else 0,
                      "run_wall_s": run.wall_s if run else 0.0, "wall_s": round(time.time() - t0, 1),
                      "dist": XDIST_DIST, "problem": problem,
                      **({"gcda_iso": run.isolated} if run and run.isolated else {})}}), encoding="utf-8")
    if problem:
        print(f"drop-fail: {problem}: the measurement is broken, not the tests; nothing dropped", flush=True)
        return BROKEN_RUN
    if run is None:
        print("drop-fail: nothing to drop", flush=True)
        return 0
    return _strip_failed(repo, tests_dir, run)


# ---- Acceptor: the steps in order -----------------------------------------------------------------------------------

@dataclass
class AcceptResult:
    """status: ok (measure the round), held (a step could not read what to drop or keep: the round is not measured,
    F-29, F-33), broken (pytest could not run the suite: not measured, the run stops, F-20). dropped_failing: test
    files drop-fail deleted or edited; dropped_unit: tests drop-unit removed. log: the steps' output."""
    status: Literal["ok", "held", "broken"]
    dropped_failing: int
    dropped_unit: int
    conftest_removed: list[str] = field(default_factory=list)
    violations: list[str] = field(default_factory=list)
    log: str = ""
    step: str = ""                       # the step that held or broke the round


def purge_conftest(suite: Path) -> list[str]:
    """F-32: delete every agent-written conftest.py of the suite (it could shadow run_cli), then empty dirs; the
    removed paths."""
    suite = Path(suite)
    suite.mkdir(parents=True, exist_ok=True)
    removed = sorted(str(p) for p in suite.rglob("conftest.py") if p.is_file())
    for p in removed:
        Path(p).unlink()
        print(f"==> removed agent-written {p}", file=sys.stderr)
    for d in sorted((d for d in suite.rglob("*") if d.is_dir()), key=lambda d: -len(d.parts)):
        with contextlib.suppress(OSError):
            d.rmdir()
    return removed


class Acceptor:
    """Accept(T') of Algorithm SWE-Fuzz: keep-prior, conftest purge, drop-fail (its run kept as the measurement's
    prepass), drop-unit, on the suite a session left. The build's instrumented copy measures drop-fail's run."""

    def __init__(self, build, executor):
        self.build, self.executor = build, executor

    def snapshot(self, suite: Path) -> Path:
        """Copy the suite's test files before a session (keep-prior's `prior`)."""
        dst = Path(tempfile.mkdtemp(prefix="prior-tests."))
        snapshot_agent_tests(Path(suite).resolve(), dst)
        return dst

    def accept(self, suite: Path, prior: Path, round_id: str, *, prepass: Path | None, cache: Path | None,
               session: dict, targeted: bool = False) -> AcceptResult:
        """Run the steps; a step that holds or breaks stops the later ones (drop-unit needs drop-fail's entry log).
        targeted=True: a targeted unit's file, no prepass or cache."""
        from ..coverage.scorer import Scorer          # the measurement environment (the target's variables)
        b = self.build
        repo, suite = b.repo.resolve(), Path(suite).resolve()
        rel = os.path.relpath(suite, repo)
        out = io.StringIO()
        res = AcceptResult("ok", 0, 0)

        def step(name: str, fn, *a, **kw) -> int:
            with contextlib.redirect_stdout(out):
                print(f"==> {name}", flush=True)
                return fn(*a, **kw)

        st = step("keeping prior tests", keep_prior_tests, Path(prior).resolve(), suite, str(round_id))
        shutil.rmtree(prior, ignore_errors=True)
        res.conftest_removed = [os.path.relpath(p, repo) for p in purge_conftest(suite)]
        if st != 0:
            return self._stop(res, out, "keep-prior", st)
        entry_log = Path(tempfile.mkstemp(prefix="entry-log.")[1])
        try:
            scorer = Scorer(b, self.executor)
            with scorer._env():
                kw = {} if targeted else dict(prepass=prepass, c_cov=scorer.c_cov(), source=b.target.cov_source,
                                              omit=b.target.cov_omit, cache=cache, round_id=str(round_id),
                                              session=session)
                st = step("dropping failing tests", drop_failing_tests, repo, rel, b.venv_python, entry_log, **kw)
                if st != 0:
                    return self._stop(res, out, "drop-fail", st)
                st = step("dropping tests that bypass the entry point", drop_unit_tests, repo, rel,
                          b.target.cov_source, b.target.binary, entry_log)
                if st != 0:
                    return self._stop(res, out, "drop-unit", st)
        finally:
            entry_log.unlink(missing_ok=True)
        log = out.getvalue()
        res.dropped_failing = len(re.findall(r"^drop-fail: (?:deleted|stripped|kept \S+ \(imported|deselected)", log, re.M))
        m = re.search(r"^drop-unit: dropped (\d+) non-system", log, re.M)
        res.dropped_unit = int(m.group(1)) if m else 0
        note = suite / "unit_violations.txt"
        res.violations = note.read_text(encoding="utf-8").splitlines() if note.is_file() and res.dropped_unit else []
        res.log = log
        return res

    @staticmethod
    def _stop(res: AcceptResult, out: io.StringIO, step: str, rc: int) -> AcceptResult:
        res.status = "broken" if step == "drop-fail" and rc == BROKEN_RUN else "held"
        res.step, res.log = step, out.getvalue()
        why = {HELD: "held what it could not read or place (exit 2)",
               BROKEN_RUN: "could not run the suite (exit 3: pytest never started, crashed or ran no test)"}
        print(f"==> NOT MEASURED: {step} {why.get(rc, f'exited {rc}')}", file=sys.stderr)
        return res

