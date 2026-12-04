"""Acceptance and measurement of an agent suite: drop-fail's keys and collection errors, prompts.main on data with
"{{", cov_omit globs, a huge suite's xdist workers and the retry's, data modules, snippets, xunit1-style
tests, setup's instrumented objects; an inherited failing test, a subset run's suite, the instrumented gate, the memory
choice; drop-fail's shadow in its class, from the junit, an unreadable .gcno, a failing test it cannot place; a file
whose every test went, a pin that fails later, an imported class, an assigned test, a dir named like its file, a run
xdist cut short; each read's fault injection (Read*); the junit decides what goes, no read counts as zero tests, the
tests container's memory ask; a parametrized test loses only its failing cases (DropCase), a suite of no test is no
measurement, no edit of a def or of the list deselects a passing case (DropCaseEdits); F-30: a file whose every test
failed stays, stripped, while a file that stays imports it (DropHelper).
python3 -m unittest <this file>"""
import ast
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
from tests.unit.suite.compat import a
from swefuzz.coverage import gcov

from swefuzz import envvars, known
from swefuzz.known import Known
from swefuzz.target import BuildError

MOD = "agent_tests.m.h.system"
def _pinned_gcc() -> str | None:
    """The compiler the measurement builds use: gcc 11 (docker/env.lock 11.4; the .gcno reader knows gcc <= 11 by
    design): a host's plain `gcc` may be gcc 12, whose .gcno the reader refuses, so gcc-11 is looked for first."""
    for c in ("gcc-11", "gcc"):
        p = shutil.which(c)
        v = subprocess.run([p, "-dumpversion"], capture_output=True, text=True).stdout.strip() if p else ""
        if v.split(".")[0] == "11":
            return p
    return None


GCC = _pinned_gcc()
CLI = ("class TestA:\n    def test_basic(self):\n        assert False\n\nclass TestB:\n    def test_basic(self):\n"
       "        pass\n\nclass CliCase(unittest.TestCase):\n    def test_basic(self):\n        assert False\n\n"
       "def test_basic():\n    pass\n")


def tmp(test) -> Path:
    test.addCleanup((d := tempfile.TemporaryDirectory()).cleanup)
    return Path(d.name)


def ends(fn) -> int:
    try:
        fn()
        return 0
    except Exception:
        return 1


def collect(td: Path) -> list[tuple[str, str, int]]:
    """What pytest collects from the suite td and how each test ends, as DropFail.strip's cases (there is no pytest
    here): a file that does not import fails at collection; then a module's callable test_*, and a Test* class's or a
    TestCase's callable test_* attributes, read from its own __dict__ first, then its bases' (pytest's collector)."""
    rows = []
    sys.path.insert(0, str(td))
    try:
        for f in sorted(td.glob("test_*.py")):
            m, ns = f"{MOD}.{f.stem}", {"__name__": f.stem}
            if ends(lambda: exec(compile(f.read_text(), str(f), "exec"), ns)):
                rows.append(("", m, 1))
                continue
            for name, obj in list(ns.items()):
                if isinstance(obj, type) and (name.startswith("Test") or issubclass(obj, unittest.TestCase)):
                    seen = set()
                    for t, v in ((t, v) for k in obj.__mro__ for t, v in vars(k).items()):
                        if t not in seen and t.startswith("test") and callable(v):
                            rows.append((f"{m}.{name}", t, ends(lambda: getattr(obj(), t)())))
                        seen.add(t)
                elif name.startswith("test") and callable(obj):
                    rows.append((m, name, ends(obj)))
    finally:
        sys.path.remove(str(td))
        sys.modules.pop("cases", None)
    return rows


class DropFail(unittest.TestCase):
    def strip(self, files: dict | Path, cases: list | None = None, xunit1: bool = False) -> Path:
        """drop-fail of a suite (files, or the suite dir) whose run ended as cases (classname, name, failed), or as
        collect() runs it: xunit2 writes no `file`; the classname is the dotted module path, plus the class for a
        method, or "" for a file that failed at collection, whose name is then the module path. xunit1 adds the
        module's `file`."""
        if isinstance(files, Path):
            td, root = files, files.parents[len(MOD.split("."))]
        else:
            (td := (root := tmp(self)) / MOD.replace(".", "/")).mkdir(parents=True)
            [(td / name).write_text(text) for name, text in files.items()]
        cases = collect(td) if cases is None else cases

        def file(c, n):
            parts = (c or n).split(".")
            return f' file="{"/".join(parts[:next(i for i, p in enumerate(parts) if p.startswith("test_")) + 1])}.py"'
        rows = "".join(f'<testcase classname="{c}" name="{n}"{file(c, n) if xunit1 else ""}>'
                       f'{"<failure/>" if bad else ""}</testcase>' for c, n, bad in cases)
        (root / "j.xml").write_text(f'<testsuites><testsuite tests="{len(cases)}">{rows}</testsuite></testsuites>')
        outcomes, failed, counts = a._junit_of(root / "j.xml")
        with redirect_stdout(out := io.StringIO()):
            self.rc = a._strip_failed(root, td, a.SuiteRun(1, failed, counts, {}, root / "cov.json", outcomes=outcomes))
        self.out = out.getvalue()
        return td

    def test_a_failing_test_takes_only_itself(self):
        m = f"{MOD}.test_r1_cli"
        td = self.strip({"test_r1_cli.py": CLI}, [(f"{m}.TestA", "test_basic", 1), (f"{m}.TestB", "test_basic", 0),
                                                   (f"{m}.CliCase", "test_basic", 1), (m, "test_basic", 0)])
        left = (td / "test_r1_cli.py").read_text()
        # TestB's and the module's stay; TestA's and CliCase's go, and their classes stay; nothing is left to
        # inherit there, so no shadow ()
        self.assertEqual((left.count("def test_basic"), left.count("test_basic = None")), (2, 0), left)
        td = self.strip({"test_r1_cli.py": CLI}, [(f"{m}.TestA", "test_basic", 0), (f"{m}.TestB", "test_basic", 0),
                                                   (f"{m}.CliCase", "test_basic", 0), (m, "test_basic", 1)])
        self.assertEqual((td / "test_r1_cli.py").read_text().count("def test_basic(self)"), 3)

    def test_an_inherited_failing_test_goes_from_its_class_alone(self):   #
        m, src = f"{MOD}.test_r1_inh", ("import unittest\n\nclass Base:\n    def test_x(self): assert self.v == 1\n"
                                        "class TestOne(Base): v = 1\nclass TestTwo(Base): v = 2\nclass TestSub(Base):\n    v = 2\n\n"
                                        "    def test_own(self): assert False\n\nclass Mixin:\n"
                                        "    def test_y(self): assert self.v == 1\nclass OneCase(Mixin, unittest.TestCase)"
                                        ": v = 1\nclass TwoCase(Mixin, unittest.TestCase): v = 2")   # no last newline
        td = self.strip({"test_r1_inh.py": src}, [(f"{m}.TestOne", "test_x", 0), (f"{m}.TestTwo", "test_x", 1),
                                                  (f"{m}.OneCase", "test_y", 0), (f"{m}.TwoCase", "test_y", 1),
                                                  (f"{m}.TestSub", "test_x", 1), (f"{m}.TestSub", "test_own", 1)])
        exec((td / "test_r1_inh.py").read_text(), ns := {})
        # what pytest collects: a callable test_* attribute of the class; of a TestCase, what unittest's loader names
        self.assertEqual([callable(getattr(ns.get(c), t, None)) for c, t in (("TestOne", "test_x"), ("TestTwo", "test_x"),
                         ("TestSub", "test_x"), ("TestSub", "test_own"))], [True, False, False, False])
        self.assertEqual([unittest.TestLoader().getTestCaseNames(ns[c]) for c in ("OneCase", "TwoCase")], [["test_y"], []])
        self.assertIn("stripped tests in", self.out)
        self.assertIn("removed 4 failing nodeids", self.out)
        td = self.strip({"test_r1_inh.py": src}, [(f"{m}.TestOne.TestIn", "test_x", 1), (f"{m}.TestOne", "test_x", 0)])
        # not a class of the file's top level: the file is kept as it is and the round held (T6 2), not deleted
        self.assertEqual(((td / "test_r1_inh.py").read_text(), self.rc), (src, a.HELD))
        self.assertIn("drop-fail: kept agent_tests/m/h/system/test_r1_inh.py as it is: unknown: strip of ", self.out)

    def test_a_file_failing_at_collection_goes(self):   # xunit1 too
        for xunit1 in (False, True):
            td = self.strip({"test_r1_broken.py": "import nope\n", "test_r1_ok.py": "def test_y():\n    pass\n"},
                            [("", f"{MOD}.test_r1_broken", 1), (f"{MOD}.test_r1_ok", "test_y", 0)], xunit1)
            self.assertEqual([p.name for p in td.iterdir()], ["test_r1_ok.py"], xunit1)

    def test_the_shadow_travels_with_its_class(self):   #
        src = ("class Base:\n    def test_x(self): assert self.v == 1\nclass TestOne(Base): v = 1\n"
               "class TestTwo(Base): v = 2\ndef test_mod(): assert 1\n")
        td = self.strip({"test_r1_inh.py": src})                          # TestTwo::test_x fails
        stripped = (td / "test_r1_inh.py").read_text()
        # round 2: the model changes test_mod and adds test_new; keep-prior keeps round 1's file and moves them out
        (prior := tmp(self) / "prior").mkdir()
        (prior / "test_r1_inh.py").write_text(stripped)
        (td / "test_r1_inh.py").write_text(stripped.replace("assert 1", "assert 2 > 1") + "def test_new(): pass\n")
        with redirect_stdout(io.StringIO()):
            a.keep_prior_tests(prior, td, "2")
        self.assertEqual(sorted(p.name for p in td.iterdir()), ["test_r1_inh.py", "test_r2_r1_inh.py"])
        self.assertEqual([r for r in collect(td) if r[2]], [])          # every file imports, every test passes
        self.strip(td)                                                    # round 2's drop-fail
        self.assertIn((f"{MOD}.test_r2_r1_inh", "test_new", 0), collect(td))
        # the model fixes the test at the end of TestTwo's body: it is collected
        end = next(n.end_lineno for n in ast.parse(stripped).body if getattr(n, "name", "") == "TestTwo")
        lines = stripped.splitlines(keepends=True)
        (td / "test_r1_inh.py").write_text("".join(lines[:end] + ["    def test_x(self): assert self.v == 2\n"]
                                                   + lines[end:]))
        self.assertIn((f"{MOD}.test_r1_inh.TestTwo", "test_x", 0), collect(td))

    def test_every_test_that_passed_stays(self):   # what goes is the junit's
        base = "class Base:\n    def test_x(self): assert self.v == 1\n"
        for shape, files in {
            "P1 base imported": {"cases.py": base, "test_r1_s.py": "from cases import Base\nclass TestOne(Base): v = 1\n"
                                 "class TestTwo(Base): v = 2\n"},
            "P2 subclass of a failing class": {"test_r1_s.py": base + "class TestA(Base): v = 2\n"
                                               "class TestB(TestA): v = 1\n"},
            "P2 with the base imported": {"cases.py": base, "test_r1_s.py": "from cases import Base\n"
                                          "class TestA(Base): v = 2\nclass TestB(TestA): v = 1\n"},
            "P3 a class's own test fails": {"test_r1_s.py": base + "class TestC(Base):\n    v = 1\n"
                                            "    def test_own(self): assert False\n"},
            "P4 generated module tests": {"test_r1_s.py": "def make(i):\n    def t(): assert i != 3\n    return t\n\n"
                                          "for i in range(6):\n    globals()[f'test_v{i}'] = make(i)\n"},
            "P5 a failing class's own def": {"test_r1_s.py": "class TestBase:\n    v = 2\n"
                                             "    def test_x(self): assert self.v == 1\nclass TestKid(TestBase): v = 1\n"
                                             "class Mid(TestBase): v = 1\nclass TestGrand(Mid): pass\n"},
        }.items():
            td = self.strip(files, before := collect(self.strip(files, [])))   # strip() of no case writes the suite
            self.assertTrue(any(r[2] for r in before) and any(not r[2] for r in before), shape)
            self.assertEqual(sorted(collect(td)), sorted(r for r in before if not r[2]), shape)   # each file imports
            self.assertIn("stripped tests in", self.out, shape)

    def test_a_failing_test_it_cannot_place_is_named(self):   #
        self.strip({"test_r1_ok.py": "def test_y():\n    pass\n"}, [(f"{MOD}.test_r1_gone", "test_y", 1),
                                                                    (f"{MOD}.test_r1_ok", "test_y", 0)])
        self.assertIn(f"kept 1 failing nodeids no test file of the suite holds: {MOD}.test_r1_gone::test_y", self.out)
        self.assertIn("removed 0 failing nodeids", self.out)
        self.assertEqual(self.rc, a.HELD)                                 # it still runs: the score is not known

    def test_a_test_put_back_is_collected(self):   #
        m, plain = f"{MOD}.test_r1_a", ("class TestA:\n    def test_x(self):\n        assert False\n\n"
                                        "    def test_y(self):\n        pass\n")
        inherited = "class Base:\n    def test_x(self): pass\n\n" + plain.replace("class TestA:", "class TestA(Base):")
        for shape, src in (("plain", plain), ("a base gives the name", inherited)):
            td = self.strip({"test_r1_a.py": src})                        # TestA::test_x fails
            stripped = (td / "test_r1_a.py").read_text()
            self.assertEqual(stripped.count("test_x = None"), int(shape != "plain"), shape)   # a line only over a base's
            (prior := tmp(self) / "prior").mkdir()
            (prior / "test_r1_a.py").write_text(stripped)
            # round 2: the model puts the fixed test back at the top of its class; keep-prior keeps the file
            (td / "test_r1_a.py").write_text(re.sub(r"(class TestA.*:\n)", r"\1    def test_x(self):\n        assert 2\n\n",
                                                    stripped, count=1))
            with redirect_stdout(io.StringIO()):
                a.keep_prior_tests(prior, td, "2")
            self.assertIn((f"{m}.TestA", "test_x", 0), collect(td), shape)
            self.assertNotIn(f"test_x = None   {a.SHADOW}", (td / "test_r1_a.py").read_text(), shape)
        # and test_y changed too: keep-prior restores round 1's file and moves the new tests out, where they run
        td = self.strip({"test_r1_a.py": plain})
        (prior := tmp(self) / "prior").mkdir()
        (prior / "test_r1_a.py").write_text(stripped := (td / "test_r1_a.py").read_text())
        (td / "test_r1_a.py").write_text(stripped.replace("class TestA:\n", "class TestA:\n    def test_x(self):\n"
                                                          "        assert 2\n\n").replace("pass\n", "assert 1\n"))
        with redirect_stdout(io.StringIO()):
            a.keep_prior_tests(prior, td, "2")
        self.assertIn((f"{MOD}.test_r2_r1_a.TestA", "test_x", 0), collect(td))

    def test_a_test_with_no_case_did_not_fail(self):   # xdist's worker-restart limit
        # the run's collected count says a test has no case: no measurement, nothing dropped (run_problem;
        # drop-fail reads no source for what a file may still collect)
        files = {"test_r1_big.py": "def test_crash():\n    pass\n\ndef test_a():\n    pass\n\nclass TestK:\n"
                                   "    def test_b(self):\n        pass\n", "test_r1_ok.py": "def test_y():\n    pass\n"}
        rc, out, left, _ = drop_fail(self, files, [(f"{MOD}.test_r1_ok", "test_y", 0),
                                                   (f"{MOD}.test_r1_big", "test_crash", 1)],
                                     collected=lambda p: p.write_text("4\n"))
        self.assertEqual((rc, left), (a.BROKEN_RUN, files))
        self.assertIn("pytest ran 2 of 4 collected tests", out)
        td = self.strip({"test_r1_one.py": "def test_crash():\n    pass\n"}, [(f"{MOD}.test_r1_one", "test_crash", 1)])
        self.assertEqual((list(td.iterdir()), self.rc), ([], 0))      # none passed and none is left: it goes

    def test_a_class_whose_mro_the_file_does_not_show_is_held(self):   #
        files = {"cases.py": "class Mixin:\n    def test_x(self): pass\n",   # S2: a helper's mixin ahead of TestA
                 "test_r1_m.py": "from cases import Mixin\n\nclass TestA:\n    def test_x(self): assert False\n\n"
                                 "class TestB(Mixin, TestA):\n    pass\n"}
        td = self.strip(files, before := collect(self.strip(files, [])))
        self.assertEqual((sorted(collect(td)), self.rc), (sorted(before), a.HELD))   # TestB::test_x runs Mixin's
        self.assertIn("kept agent_tests/m/h/system/test_r1_m.py as it is: unknown: strip of ", self.out)
        self.assertIn("could not place TestB::test_x: its MRO is not known in the file", self.out)
        # an MRO the file shows is C3's, not depth-first: TestD runs C's test_x, which still passes
        src = ("class TestA:\n    v = 2\n    def test_x(self): assert self.v == 1\nclass B(TestA): v = 3\n"
               "class C(TestA):\n    def test_x(self): assert self.v == 3\nclass TestD(B, C): pass\n")
        td = self.strip({"test_r1_d.py": src}, before := collect(self.strip({"test_r1_d.py": src}, [])))
        self.assertEqual((sorted(before), sorted(collect(td)), self.rc),
                         (sorted([(f"{MOD}.test_r1_d.TestA", "test_x", 1), (f"{MOD}.test_r1_d.TestD", "test_x", 0)]),
                          [(f"{MOD}.test_r1_d.TestD", "test_x", 0)], 0))

    def test_a_nested_class_is_not_the_top_level_one(self):   #
        m, src = f"{MOD}.test_r1_n", ("class TestInner:\n    def test_x(self): pass\n\nclass TestOuter:\n"
                                      "    class TestInner:\n        def test_x(self): assert False\n    def test_o(self): pass\n")
        td = self.strip({"test_r1_n.py": src}, [(f"{m}.TestInner", "test_x", 0), (f"{m}.TestOuter.TestInner", "test_x", 1),
                                                (f"{m}.TestOuter", "test_o", 0)])
        self.assertEqual(((td / "test_r1_n.py").read_text(), self.rc), (src, a.HELD))
        self.assertIn("could not place TestOuter.TestInner::test_x: no class of the file's top level", self.out)


class DropUnit(unittest.TestCase):
    def test_drop_unit_edits_as_drop_fail_does(self):   # one editor, no class or file guessed
        from swefuzz.suite import system_level
        base, cli = "class Base:\n    def test_x(self): pass\n", "\ndef test_cli():\n    pass\n"
        for shape, files, bad, kept in (
            ("P1 base imported", {"cases.py": base, "test_r1_s.py": "from cases import Base\nclass TestOne(Base): v = 1\n"
                                  "\ndef test_unit():\n    import json\n" + cli}, ("test_unit", None), ("TestOne", "test_x")),
            ("P3 a class's own test", {"test_r1_s.py": base + "class TestC(Base):\n    def test_own(self): import json\n"
                                       + cli}, ("test_own", "TestC"), ("TestC", "test_x"))):
            (td := (repo := tmp(self)) / "t").mkdir()
            [(td / n).write_text(t) for n, t in files.items()]
            rows = {"test_r1_s.py": [{"test": bad[0], "class": bad[1], "verdict": "no-entry", "reason": "imports json"},
                                     SYSTEM]}
            with mock.patch.object(system_level, "scan", lambda *a_: rows), redirect_stdout(io.StringIO()):
                a.drop_unit_tests(repo, "t", "json", "")
            got = [r for r in collect(td) if r[0].endswith(f"test_r1_s.{kept[0]}")]
            self.assertEqual(got, [(f"{MOD}.test_r1_s.{kept[0]}", kept[1], 0)], shape)
            self.assertNotIn(f"def {bad[0]}", (td / "test_r1_s.py").read_text(), shape)
        self.assertFalse(hasattr(a, "_drop_from_file"))


class ImportCycle(unittest.TestCase):
    """F-27: helper modules that import each other. The drop-unit classifier analyses a helper, which analyses the
    other, which would analyse the first again (cached only once built) until RecursionError: a helper being analysed
    counts as unresolved inside the cycle."""

    def test_helpers_that_import_each_other(self):
        from swefuzz.suite import system_level
        td = tmp(self) / "t"
        td.mkdir()
        (td / "helper_a.py").write_text("from helper_b import run_b\n\ndef run_a():\n    return run_b()\n")
        (td / "helper_b.py").write_text("from helper_a import run_a\n\ndef run_b():\n    return 1\n")
        (td / "test_r1_s.py").write_text("from helper_a import run_a\n\ndef test_cli():\n    run_a()\n")
        system_level._ANALYSIS_CACHE.clear()
        rows = system_level.classify_file(td / "test_r1_s.py", set(), set(), td)
        self.assertEqual([r["test"] for r in rows], ["test_cli"])

    def test_a_cycle_does_not_hide_a_package_call(self):
        # F-27 xc: with the module in progress cached as None, the verdict depended on the test's import order and a
        # unit test (a package call reached through the cycle) stayed in as a system test
        from swefuzz.suite import system_level
        for order in (("helpers", "oracle"), ("oracle", "helpers")):
            td = tmp(self) / "t"
            td.mkdir()
            (td / "helpers.py").write_text("from mytool.render import render_report\nfrom oracle import normalize\n\n"
                                           "def expected_report():\n    return render_report()\n")
            (td / "oracle.py").write_text("from helpers import expected_report\n\ndef normalize(x):\n    return x\n\n"
                                          "def check_report():\n    return expected_report()\n")
            (td / "test_r1_s.py").write_text("".join(f"import {m}\n" for m in order)
                                             + "from oracle import check_report\n\ndef test_report():\n    check_report()\n")
            system_level._ANALYSIS_CACHE.clear()
            [row] = system_level.classify_file(td / "test_r1_s.py", {"mytool"}, set(), td)
            self.assertEqual(row["verdict"], "module", (order, row))


class RenderTask(unittest.TestCase):
    def test_a_source_line_with_braces_is_quoted_verbatim(self):
        line, d = "if (bad) return {{}, Failure}; // {{cli}}", tmp(self)
        (d / "item.json").write_text(json.dumps({"id": "x", "file": "a.cpp", "function": "f", "start": 1, "end": 9,
                                                 "branches": [[2, 0]], "line_text": {"2": line}}))
        (d / "t.txt").write_text("{{cli}} {{no_such_key}}\n")
        env = dict(os.environ, TASK_CLI="wasm-opt", TASK_TARGET_JSON=str(d / "item.json"))
        render = [sys.executable, "-m", "swefuzz.prompts"]
        p = subprocess.run([*render, str(ROOT / "prompts/targeted.txt")], env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn(f"`a.cpp:2` branch#0: `{line}`", p.stdout)
        p = subprocess.run([*render, str(d / "t.txt")], env=env, capture_output=True, text=True)
        self.assertIn("unfilled placeholder", p.stderr)          # an unknown key in the template still fails

    def test_a_new_snippet_is_filled(self):   # no second list of snippet names
        from swefuzz import prompts
        (t := tmp(self) / "t.txt").write_text("- {{cli_rule}}\n")
        out = io.StringIO()
        with mock.patch.dict(prompts.C, cli_rule="call `{{entry}}`"), \
                mock.patch.dict(os.environ, TASK_ENTRY="m:f"), \
                mock.patch.object(sys, "argv", ["swefuzz.prompts", str(t)]), redirect_stdout(out):
            self.assertEqual(prompts.main(), 0)
        self.assertEqual(out.getvalue(), "- call `m:f`\n")




class CovOmit(unittest.TestCase):
    def test_an_omit_glob_matches_the_whole_path(self):
        exc = gcov._filter_regexes(["src"], ["*/ltests.c", "*/testes/*"])[1]
        for rel, hit in (("src/ltests.c", True), ("src/testes/a.c", True), ("src/.venv/a.c", True),
                         ("src/ltests.cpp", False), ("src/ltests.c.inc", False), ("src/xvenv/a.c", False)):
            self.assertEqual(any(re.match(r, rel) for r in exc), hit, rel)


class SuiteSize(unittest.TestCase):
    def workers(self, mb: int, memory: str = "24g", base: str = "", data: str = "test_r2_grid.py",
                path: str = "test_r2_grid.py") -> tuple[list, int, str]:
        """run_pytest of `path` (a file or nodeid in suite s/, the test file there; "" for all of it) of an agent suite
        whose `data` holds mb MB, in a 63-CPU tests container that asks for `memory`, the suite's base ask `base`
        (memory_asks), mounting the suite as drop-fail does: (-n, workers, stderr)."""
        root, case, cmd, err = tmp(self), "    (1, 2, 'x86', 'nop', 'mov eax, ebx'),\n", [], io.StringIO()
        (test := root / "s" / (path.split("::")[0] or "test_r2_grid.py")).parent.mkdir(parents=True)
        test.write_text("from cases import C\n\ndef test_c():\n    assert C\n")
        (root / "s" / data).write_text("C = [\n" + case * (mb * 2**20 // len(case)) + "]\n")
        env = {k: v for k, v in os.environ.items() if k not in envvars.SESSION}
        env.update(SWEFUZZ_TEST_MEMORY=memory, **({"SWEFUZZ_TEST_MEMORY_BASE": base} if base else {}))
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(a.containers, "test_cpus", lambda: 63), \
                mock.patch.object(a.containers, "run_tests", lambda c, **kw: cmd.extend(c) or mock.Mock(returncode=0)), \
                mock.patch.object(a, "_xdist_version", lambda p: (3, 8)), redirect_stderr(err):
            run = a.run_pytest(root, [f"s/{path}".rstrip("/")], Path(sys.executable), root, coverage=False,
                               mount_tests=root / "s")
        return cmd[cmd.index("-n") + 1:][:1], run.workers, err.getvalue()

    def test_a_huge_suite_gets_the_workers_its_memory_holds(self):
        n, workers, err = self.workers(2)
        self.assertEqual((n, workers, "SUITE SIZE" in err), (["63"], 63, False))   # a usual suite: as before
        n, workers, err = self.workers(40)
        self.assertEqual((n, workers), (["3"], 3))
        self.assertRegex(err, r"==> SUITE SIZE: 1 Python files, \d+ lines, 40 MB: about 5.6 GB per pytest process to "
                              "collect it; 3 xdist workers of 63 in 24 GB")

    def test_the_retry_at_twice_the_memory_has_more_per_worker(self):   #
        n, workers, err = self.workers(40, memory="48g", base="24g")     # with_test_retry after a kill at 24g
        self.assertEqual((n, workers), (["3"], 3))
        self.assertIn("3 xdist workers of 63 in 24 GB", err)

    def test_a_data_module_counts(self):   #
        for path in ("", "test_r2_grid.py"):                              # the suite, or a run of some of its files
            n, workers, err = self.workers(40, data="cases.py", path=path)
            self.assertEqual((n, workers), (["3"], 3), path)
            self.assertIn("SUITE SIZE: 2 Python files", err)

    def test_the_workers_fit_the_cap_the_run_gets(self):   # sandbox.run_tests' choice
        with mock.patch.object(a.containers, "test_memory", lambda base=False: "18g"):
            n, workers, err = self.workers(40)
        self.assertEqual((n, workers), (["2"], 2))
        self.assertIn("2 xdist workers of 63 in 18 GB", err)

    def test_a_file_in_a_subdir_or_a_nodeid_counts_the_suite(self):   #
        for data, path in (("cases.py", "sub/test_r2_grid.py"), ("test_r2_grid.py", "test_r2_grid.py::test_c")):
            n, workers, err = self.workers(40, data=data, path=path)
            self.assertEqual((n, workers), (["3"], 3), path)


class CovFilterFlag(unittest.TestCase):   # F-10
    def sh(self, script, source, repo="/nonexistent"):
        return subprocess.run(["bash", "-c", f"source {ROOT}/swefuzz/cov_filter.sh; TARGET_REPO={repo}; {script}", "_", source],
                              capture_output=True, text=True, check=True).stdout

    def flag(self, source, repo="/nonexistent", root="/b/build"):
        return self.sh(f'cov_filter_flag "$1" {root}', source, repo)

    def test_a_file_list_keeps_the_filter_byte_for_byte(self):   # every module slice: the file-list flag F-10 keeps
        n = 0
        for conf in sorted((ROOT / "targets").glob("*.conf")):
            m = re.search(r"^cov_source=(['\"])(.*?)\1", conf.read_text(), re.M)
            src = m.group(2).strip() if m else ""
            if not src or src == "." or any(e.endswith("/") for e in src.split()):
                continue
            repo = ROOT / "work" / conf.stem / "repo"
            want = self.sh("printf %s \"-fprofile-filter-files='$(cov_filter_regex \"$1\" /b/build)'\"", src, repo)
            self.assertEqual(self.flag(src, repo), want, conf.name)
            n += 1
        self.assertGreater(n, 8)

    def test_a_directory_or_the_tree_is_not_filtered(self):
        repo = tmp(self)
        (repo / "lib").mkdir()
        for source in (".", "./", "src/", "src/ lib/x.c", "./src/ x.c", "lib", "a.c lib"):
            self.assertEqual(self.flag(source, repo), "", source)
        self.assertEqual(self.flag(""), "")
        self.assertIn("-fprofile-filter-files='(^|^/b/build/)a\\.c'", self.flag("./a.c"))

    @unittest.skipUnless(GCC, "no gcc 11 (the pinned compiler)")
    def test_dot_slash_and_bare_generated_names_get_counters(self):   # CPython ./Modules, GCC _build/gcc/gen.cc
        d = tmp(self)
        for sub in ("src", "obj"):
            (d / sub).mkdir()
        (d / "src/a.c").write_text("int f(int a) { return a ? 1 : 2; }\n")
        (d / "obj/gen.c").write_text("int g(int a) { return a ? 3 : 4; }\n")
        cli = [sys.executable, "-m", "swefuzz.coverage.gcov", "instrumented", "--build-dir", str(d), "--source", "src/ obj/"]
        filt = self.sh(f'cov_filter_regex "$1" {d}', "src/ obj/", d)        # a file-list filter for a directory list
        for flags, out, rc in (([f"-fprofile-filter-files={filt}"], "0 instrumented objects, 0 of cov_source", 3),
                               (self.flag("src/ obj/", d, d).split(), "2 instrumented objects, 2 of cov_source", 0)):
            for g in d.rglob("*.gc*"):
                g.unlink()
            subprocess.run([GCC, "--coverage", "-O0", *flags, "-c", "./src/a.c", "-o", "src/a.o"], cwd=d, check=True)
            subprocess.run([GCC, "--coverage", "-O0", *flags, "-c", "gen.c", "-o", "gen.o"], cwd=d / "obj", check=True)
            p = subprocess.run(cli, capture_output=True, text=True)
            self.assertEqual((p.stdout.strip(), p.returncode), (out, rc), flags)


def fake_build(build_dir: Path, source: str):
    """A Build of target `t` whose instrumented tree is build_dir (no clone, no executor)."""
    from swefuzz.target import Build
    t = mock.Mock(cov_source=source, binary="prog")
    t.name = "t"
    return Build.at(t, build_dir / "repo", build_dir, None)


class Instrumented(unittest.TestCase):
    @unittest.skipUnless(GCC, "no gcc 11 (the pinned compiler)")
    def test_only_a_gcno_with_functions_counts(self):   # setup gap (valkey: 142, none was)
        d = tmp(self)
        (d / "src").mkdir()
        (d / "src/a.c").write_text("int f(int a) { return a ? 1 : 2; }\n")
        (d / "src/b.c").write_text("int g(int a) { return a ? 3 : 4; }\n")
        for f in ("a", "b"):          # setup.sh's -fprofile-filter-files for cov_source=src/a.c: b.gcno is header only
            subprocess.run([GCC, "--coverage", "-O0", "-fprofile-filter-files=^src/a\\.c", "-c", f"src/{f}.c",
                            "-o", f"src/{f}.o"], cwd=d, check=True)
        self.assertEqual(sorted(p.name for p in (d / "src").glob("*.gcno")), ["a.gcno", "b.gcno"])
        cli = [sys.executable, "-m", "swefuzz.coverage.gcov", "instrumented", "--build-dir", str(d), "--source"]
        for source, out, rc in (("src/a.c", "1 instrumented objects, 1 of cov_source", 0), (".", "1 instrumented "
                                "objects, 1 of cov_source", 0), ("src/b.c", "1 instrumented objects, 0 of cov_source", 3)):
            p = subprocess.run([*cli, source], capture_output=True, text=True)
            self.assertEqual((p.stdout.strip(), p.returncode), (out, rc), source)
        # setup and copy_to: no cov_source file instrumented fails setup before the build is stamped
        with self.assertRaisesRegex(BuildError, r"t: no cov_source file \(src/b.c\) is instrumented"):
            fake_build(d, "src/b.c").check_instrumented()
        text = (ROOT / "swefuzz/target.py").read_text()
        for f in ("def _instrumented", ):
            body = text[text.index(f):]
            self.assertLess(body.index("check_instrumented"), len(body))
        setup = text[text.index("    def setup("):text.index("    def _venv")]
        self.assertLess(setup.index("self._instrumented(jobs)"), setup.index("self.stamp()"))

    @unittest.skipUnless(GCC, "no gcc 11 (the pinned compiler)")
    def test_a_gcno_is_cov_sources_by_its_functions_source(self):   #
        d = tmp(self)
        for f, flags in (("src/server", ["-fprofile-filter-files=^src/nothing"]), ("deps/x/server", [])):
            (d / f).parent.mkdir(parents=True)
            (d / f"{f}.c").write_text("int f(int a) { return a ? 1 : 2; }\n")
            subprocess.run([GCC, "--coverage", "-O0", *flags, "-c", f"{f}.c", "-o", f"{f}.o"], cwd=d, check=True)
        cli = [sys.executable, "-m", "swefuzz.coverage.gcov", "instrumented", "--build-dir", str(d), "--source"]
        for source, out, rc in (("src/server.c", "1 instrumented objects, 0 of cov_source", 3),
                                ("deps", "1 instrumented objects, 1 of cov_source", 0)):
            p = subprocess.run([*cli, source], capture_output=True, text=True)
            self.assertEqual((p.stdout.strip(), p.returncode), (out, rc), source)

    def test_an_unreadable_gcno_is_no_verdict(self):   #
        (d := tmp(self) / "src").mkdir()
        (d / "server.gcno").write_bytes(b"oncg*12B" + bytes(64))           # gcc 12.1: "B21*"
        cli = [sys.executable, "-m", "swefuzz.coverage.gcov", "instrumented", "--build-dir", str(d.parent)]
        p = subprocess.run([*cli, "--source", "src/server.c"], capture_output=True, text=True)
        self.assertEqual((p.stdout.strip(), p.returncode), ("0 instrumented objects, 0 of cov_source, 1 unreadable", 4))
        with self.assertRaisesRegex(BuildError, "cannot read 1 .gcno files") as e:
            fake_build(d.parent, "src/server.c").check_instrumented()
        self.assertNotIn("no cov_source file", str(e.exception))


# Each read of the acceptance and measurement code, failed (absent, unreadable, not parsed, a reader that raises), and
# what its consumer does then: drop-fail, keep-prior and drop-unit hold (HELD) and keep the file as it is, drop-fail
# exits BROKEN_RUN on a run it cannot read, fit_workers takes one worker, pytest_workers its default, the gcov reader
# exits 4; each says its unknown line. Beside each, a control: the read that works.
C_COV = ROOT / "swefuzz/coverage/gcov.py"
M, CLS = f"{MOD}.test_r1_a", ("class TestA:\n    def test_x(self):\n        assert False\n\n    def test_y(self):\n"
                              "        pass\n")
STRIPPED = "class TestA:\n\n    def test_y(self):\n        pass\n"
SYSTEM = {"test": "test_cli", "class": None, "verdict": "system", "reason": "runs prog"}   # scan's row of a kept test
CASES = [(f"{M}.TestA", "test_x", 1), (f"{M}.TestA", "test_y", 0)]


def junit_of(cases) -> str:
    return (f'<testsuites><testsuite tests="{len(cases)}" failures="{sum(bad for *_, bad in cases)}">'
            + "".join(f'<testcase classname="{c}" name="{n}">{"<failure/>" if bad else ""}</testcase>'
                      for c, n, bad in cases) + "</testsuite></testsuites>")


def faulty(method: str, name: str, exc: OSError):
    """Path.<method> raising exc for a file called name, as it reads every other one."""
    real = getattr(Path, method)
    return mock.patch.object(Path, method, lambda p, *a_, **kw: (_ for _ in ()).throw(exc) if p.name == name
                             else real(p, *a_, **kw))


def drop(t, files=None, cases=CASES, junit=None, fault=None):
    """_strip_failed of a suite (files) whose run ended as cases, its junit written by junit(path) (default
    junit_of(cases)), fault a patch of the reads: (rc, stdout, {file: text after})."""
    (td := (root := tmp(t)) / MOD.replace(".", "/")).mkdir(parents=True)
    [(td / n).write_text(x) for n, x in (files or {"test_r1_a.py": CLS}).items()]
    (junit or (lambda p: p.write_text(junit_of(cases))))(j := root / "j.xml")
    outcomes, failed, counts = a._junit_of(j)
    run = a.SuiteRun(1, failed, counts, {}, root / "cov.json", outcomes=outcomes)
    with fault or mock.patch.dict({}), redirect_stdout(out := io.StringIO()):
        rc = a._strip_failed(root, td, run)
    return rc, out.getvalue(), {p.name: p.read_text() for p in td.iterdir()}


def pytest_run(cases=CASES, junit=None, collected=None, coverage=None):
    """A pytest run (sandbox.run_tests' or subprocess.run's; there is no pytest here) that ends as cases and writes the
    junit (junit(path), default junit_of(cases)), in an agent run harness_entry's count of the tests it collected
    (collected(path), default len(cases)) and, with --cov-report, coverage.json (coverage(path), default no file
    measured)."""
    def run(cmd, **kw):
        arg = lambda k: next((Path(c[len(k):]) for c in cmd if c.startswith(k)), None)   # noqa: E731
        (junit or (lambda p: p.write_text(junit_of(cases))))(arg("--junitxml="))
        if "SWEFUZZ_COLLECTED" in kw["env"]:
            (collected or (lambda p: p.write_text(f"{len(cases)}\n")))(Path(kw["env"]["SWEFUZZ_COLLECTED"]))
        if (cov := arg("--cov-report=json:")) is not None:
            (coverage or (lambda p: p.write_text('{"files": {}}')))(cov)
        return mock.Mock(returncode=int(any(bad for *_, bad in cases)))
    return run


@contextmanager
def pytest_faked(run):
    """run as every pytest of the block, in a clean environment (none of envvars.SESSION), a C build's .gcda
    reset and read as no file measured."""
    env = {k: v for k, v in os.environ.items() if k not in envvars.SESSION}
    with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(a.containers, "test_cpus", lambda: 1), \
            mock.patch.object(a.containers, "run_tests", run), mock.patch.object(a.subprocess, "run", run), \
            mock.patch.object(a, "_xdist_version", lambda p: None), mock.patch.object(gcov, "reset", lambda *a_: 0), \
            mock.patch.object(gcov, "collect", lambda *a_: a_[-1].write_text('{"files": {}}')), \
            redirect_stderr(io.StringIO()):
        yield


def drop_fail(t, files=None, cases=CASES, junit=None, collected=None, coverage=None, prepass=False, fault=None):
    """drop_failing_tests of a suite (files) whose pytest run is pytest_run(cases, junit, collected, coverage), with a
    prepass or not: (rc, or the Held it raised; stdout; {file: text after}; the prepass dir)."""
    (td := (repo := tmp(t)) / MOD.replace(".", "/")).mkdir(parents=True)
    [(td / n).write_text(x) for n, x in (files or {"test_r1_a.py": CLS}).items()]
    pre = tmp(t) / "prepass"
    with pytest_faked(pytest_run(cases, junit, collected, coverage)), fault or mock.patch.dict({}), \
            redirect_stdout(out := io.StringIO()):
        try:
            rc = a.drop_failing_tests(repo, MOD.replace(".", "/"), Path(sys.executable),
                                      prepass=pre if prepass else None)
        except known.Held as e:
            rc = e
    return rc, out.getvalue(), {p.name: p.read_text() for p in td.iterdir()}, pre


def fit(t, memory=None, fault=None, env=None) -> tuple[int, str]:
    """fit_workers of 8 for a one-file suite in a session (every suite counted: SUITE_WARN_MB 0), its memory.max
    written by memory(path), or in the tests container of env: (workers, stderr)."""
    (root := tmp(t) / "r").mkdir()
    (root / "s").mkdir()
    (root / "s" / "test_a.py").write_text("def test_a():\n    pass\n")
    (memory or (lambda p: p.write_text("max\n")))(mem := root / "memory.max")
    with mock.patch.object(a, "CGROUP_MEMORY", mem), mock.patch.object(a, "SUITE_WARN_MB", 0), \
            mock.patch.dict(os.environ, {**{k: v for k, v in os.environ.items() if k not in envvars.SESSION},
                                         **(env or {"SWEFUZZ_IN_SANDBOX": "1"})}, clear=True), \
            fault or mock.patch.dict({}), \
            redirect_stderr(err := io.StringIO()):
        return a.fit_workers(root, ["s"], root / "s", 8, 0), err.getvalue()


def problem_of(t, files: dict, names: list[str], collected=Known(0)) -> str:
    """run_problem of a run of no test (an empty junit) of the suite files (None: a dir), of its files names."""
    (td := tmp(t) / "s").mkdir()
    for n, x in files.items():
        (td / n).mkdir() if x is None else (td / n).write_text(x)
    return a.run_problem(a.SuiteRun(0, [], {"tests": 0}, {}, td / "cov.json", outcomes=Known([]), collected=collected),
                         td, names)


def gcno(t, setup) -> tuple[int, str, str]:
    """`python -m swefuzz.coverage.gcov instrumented` of the build dir d/b that setup(d) makes, cov_source src/a.c:
    (rc, stdout, stderr)."""
    setup(d := tmp(t))
    p = subprocess.run([sys.executable, "-m", "swefuzz.coverage.gcov", "instrumented", "--build-dir", str(d / "b"), "--source", "src/a.c"],
                       capture_output=True, text=True)
    return p.returncode, p.stdout.strip(), p.stderr


def gcc(d: Path) -> Path:
    if not GCC:
        raise unittest.SkipTest("no gcc 11 (the pinned compiler)")
    (d / "b/src").mkdir(parents=True)
    (d / "b/src/a.c").write_text("int f(int a) { return a ? 1 : 2; }\n")
    subprocess.run([GCC, "--coverage", "-O0", "-c", "src/a.c", "-o", "src/a.o"], cwd=d / "b", check=True)
    return d / "b/src/a.gcno"


def cut(p: Path, by: int) -> None:
    p.write_bytes(p.read_bytes()[:-by])


def unreadable(t, p: Path) -> Path:
    """p with no permissions (restored at cleanup, before its dir goes)."""
    if os.geteuid() == 0:
        raise unittest.SkipTest("root reads a file of mode 0")
    p.chmod(0)
    t.addCleanup(p.chmod, 0o755)
    return p


class ReadStrip(unittest.TestCase):
    """strip: drop-fail's and drop-unit's read and edit of a test file (_strip_file)."""

    def test_a_file_it_cannot_read_or_place_is_held(self):
        self.assertEqual(drop(self)[0::2], (0, {"test_r1_a.py": STRIPPED}))   # control
        for why, kw in (
                ("FileNotFoundError", dict(fault=faulty("read_text", "test_r1_a.py", FileNotFoundError(2, "gone")))),
                ("OSError: [Errno 5] Input/output error",
                 dict(fault=faulty("read_text", "test_r1_a.py", OSError(5, "Input/output error")))),
                ("UnicodeDecodeError", dict(fault=faulty("read_text", "test_r1_a.py",
                                                         UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid")))),
                ("unparsable", dict(files={"test_r1_a.py": "class TestA:\n    def test_x(self"})),
                ("could not place TestA.TestIn::test_x: no class of the file's top level",
                 dict(cases=[(f"{M}.TestA.TestIn", "test_x", 1), (f"{M}.TestA", "test_y", 0)])),
                ("could not place TestA::test_x: no class body of its MRO defines it",    # changed since the run
                 dict(files={"test_r1_a.py": "class TestA:\n    def test_y(self):\n        pass\n"}))):
            with self.subTest(why):
                rc, out, left = drop(self, **kw)
                src = kw.get("files", {"test_r1_a.py": CLS})["test_r1_a.py"]
                self.assertEqual((rc, left["test_r1_a.py"]), (a.HELD, src))     # kept as it is
                self.assertIn("drop-fail: kept agent_tests/m/h/system/test_r1_a.py as it is: unknown: strip of ", out)
                self.assertIn(why, out)
                self.assertIn("drop-fail: the round's score of agent_tests/m/h/system/test_r1_a.py: unknown", out)
                self.assertIn("removed 0 failing nodeids", out)

    def test_drop_unit_holds_a_file_it_cannot_read(self):
        from swefuzz.suite import system_level
        for fault in (None, faulty("read_text", "test_r1_s.py", OSError(5, "Input/output error"))):
            (td := (repo := tmp(self)) / "t").mkdir()
            (td / "test_r1_s.py").write_text(src := "def test_unit():\n    import json\n\ndef test_cli():\n    pass\n")
            rows = {"test_r1_s.py": [{"test": "test_unit", "class": None, "verdict": "no-entry", "reason": "json"},
                                     SYSTEM]}
            with mock.patch.object(system_level, "scan", lambda *a_: rows), fault or mock.patch.dict({}), \
                    redirect_stdout(out := io.StringIO()):
                rc = a.drop_unit_tests(repo, "t", "json", "")
            if fault is None:                                             # control: the unit test goes
                self.assertEqual((rc, "def test_unit" in (td / "test_r1_s.py").read_text()), (0, False))
                continue
            self.assertEqual((rc, (td / "test_r1_s.py").read_text()), (a.HELD, src))
            self.assertIn("drop-unit: kept test_r1_s.py as it is: unknown: strip of ", out.getvalue())


class ReadJunit(unittest.TestCase):
    """junit: the run's junit (_junit_of), for drop-fail."""
    FAULTS = (("absent", lambda p: None, "FileNotFoundError"),
              ("cut", lambda p: p.write_text(junit_of(CASES)[:-30]), "partial XML"),
              ("a dir", lambda p: p.mkdir(), "IsADirectoryError"),
              ("no name", lambda p: p.write_text(junit_of(CASES).replace(' name="test_x"', "")), "KeyError: 'name'"))

    def test_drop_fail_holds_on_a_junit_it_cannot_read(self):
        for shape, junit, why in self.FAULTS:
            with self.subTest(shape):
                rc, out, left = drop(self, junit=junit)
                self.assertEqual((rc, left), (a.HELD, {"test_r1_a.py": CLS}))
                self.assertIn("drop-fail: unknown: junit of ", out)
                self.assertIn(why, out)

    def test_a_run_whose_junit_does_not_read_is_no_measurement(self):
        self.assertEqual(drop_fail(self)[0:3:2], (0, {"test_r1_a.py": STRIPPED}))   # control
        for shape, junit, why in self.FAULTS:
            with self.subTest(shape):
                rc, out, left, _ = drop_fail(self, junit=junit)   # a cut junit: no ParseError
                self.assertEqual((rc, left), (a.BROKEN_RUN, {"test_r1_a.py": CLS}))
                self.assertIn("drop-fail: unknown: junit of ", out)
                self.assertIn(why, out)
                self.assertIn("the measurement is broken, not the tests; nothing dropped", out)


class ReadWorkers(unittest.TestCase):
    """memory.max and suite size (fit_workers), cpu.max (pytest_workers)."""

    def test_a_cap_or_size_it_cannot_read_is_one_worker(self):
        self.assertEqual(fit(self)[0], 8)                                 # controls: no cap, a 1 GB one
        self.assertEqual(fit(self, lambda p: p.write_text(f"{2**30}\n"))[0], 5)
        self.assertIn("1 Python files, 2 lines, 0 MB", fit(self)[1])
        for site, kw in (("memory.max", dict(memory=lambda p: None)), ("memory.max", dict(memory=lambda p: p.write_text(""))),
                         ("memory.max", dict(memory=lambda p: p.write_text("12g\n"))),
                         ("memory.max", dict(memory=lambda p: p.mkdir())),
                         ("suite size", dict(fault=faulty("read_bytes", "test_a.py", FileNotFoundError(2, "gone")))),
                         ("suite size", dict(fault=faulty("read_bytes", "test_a.py", PermissionError(13, "denied"))))):
            with self.subTest(site, **{k: str(v) for k, v in kw.items()}):
                workers, err = fit(self, **kw)
                self.assertEqual(workers, 1)                              # the minimum, not the 8 asked
                self.assertIn(f"==> SUITE SIZE: unknown: {site} of ", err)
                self.assertIn(": 1 xdist worker of 8", err)

    def test_a_memory_ask_it_cannot_read_is_one_worker(self):   # it was 64 GB's workers
        self.assertEqual(fit(self, env={"SWEFUZZ_TEST_MEMORY_BASE": "24g"})[0], 8)   # control: the tests container's
        for ask in ("lots", "1.2.3g"):
            with self.subTest(ask):
                workers, err = fit(self, env={"SWEFUZZ_TEST_MEMORY_BASE": ask})
                self.assertEqual(workers, 1)
                self.assertIn(f"==> SUITE SIZE: unknown: memory ask of {ask} ", err)

    def test_a_cpu_quota_it_cannot_read_is_said_and_the_default_stands(self):
        def workers(write):
            write(cpu := tmp(self) / "cpu.max")
            env = {k: v for k, v in os.environ.items() if k != "SWEFUZZ_PYTEST_WORKERS"}
            with mock.patch.object(a, "CGROUP_CPUS", cpu), mock.patch.dict(os.environ, env, clear=True), \
                    redirect_stderr(err := io.StringIO()):
                return a.pytest_workers(), err.getvalue()
        self.assertEqual(workers(lambda p: None), (4, ""))                # controls: no cgroup file, no quota, 2 CPUs
        self.assertEqual(workers(lambda p: p.write_text("max 100000\n")), (4, ""))
        self.assertEqual(workers(lambda p: p.write_text("200000 100000\n")), (2, ""))
        for shape, write in (("a dir", lambda p: p.mkdir()), ("empty", lambda p: p.write_text("")),
                             ("not a count", lambda p: p.write_text("x 100000\n")),
                             ("unreadable", lambda p: (p.write_text("200000 100000\n"), unreadable(self, p)))):
            with self.subTest(shape):
                n, err = workers(write)
                self.assertEqual(n, 4)
                self.assertIn("==> pytest workers: unknown: cpu.max of ", err)


class ReadCoverage(unittest.TestCase):
    """coverage: the drop-fail run's coverage.json, kept as the prepass."""

    def test_a_coverage_json_it_cannot_read_stops_the_step(self):
        ok = {"test_r1_a.py": STRIPPED}
        rc, out, left, pre = drop_fail(self, files=ok, cases=CASES[1:], prepass=True)   # control
        self.assertEqual((rc, left, (pre / "coverage.json").is_file()), (0, ok, True))
        rc, out, left, pre = drop_fail(self, files=ok, cases=CASES[1:], prepass=True, coverage=lambda p: None)
        self.assertEqual((rc, left, pre.is_dir()), (0, ok, True))         # none written: no file measured
        for shape, coverage, why in (("not JSON", lambda p: p.write_text('{"files": {'), "JSONDecodeError"),
                                     ("no files", lambda p: p.write_text('{"meta": {}}'), "KeyError"),
                                     ("a dir", lambda p: p.mkdir(), "IsADirectoryError")):
            with self.subTest(shape):
                rc, out, left, pre = drop_fail(self, cases=CASES, prepass=True, coverage=coverage)
                # drop-fail stops (exit 1: run.sh's not_measured), nothing dropped, no run kept for the measurement
                self.assertIsInstance(rc, known.Held)
                self.assertIn("unknown: coverage of ", str(rc))
                self.assertIn(why, str(rc))
                self.assertEqual((left, pre.exists()), ({"test_r1_a.py": CLS}, False))


class ReadCollected(unittest.TestCase):
    """collected: harness_entry's count of the tests pytest collected ()."""

    def test_a_count_it_cannot_read_is_no_measurement(self):
        for shape, collected, why in (("absent", lambda p: None, "FileNotFoundError"),
                                      ("not a count", lambda p: p.write_text("two\n"), "ValueError"),
                                      ("a dir", lambda p: p.mkdir(), "IsADirectoryError")):
            with self.subTest(shape):
                rc, out, left, _ = drop_fail(self, collected=collected)
                self.assertEqual((rc, left), (a.BROKEN_RUN, {"test_r1_a.py": CLS}))
                self.assertIn("drop-fail: unknown: collected of ", out)
                self.assertIn(why, out)

    def test_a_run_xdist_cut_short_is_no_measurement(self):
        rc, out, left, _ = drop_fail(self, collected=lambda p: p.write_text("5\n"))   # 2 junit cases of 5 collected
        self.assertEqual((rc, left), (a.BROKEN_RUN, {"test_r1_a.py": CLS}))
        self.assertIn("drop-fail: pytest ran 2 of 5 collected tests (xdist stopped scheduling the others): the "
                      "measurement is broken", out)
        self.assertEqual(drop_fail(self, collected=lambda p: p.write_text("2\n"))[0], 0)   # control
        self.assertTrue(a.run_problem(a.SuiteRun(0, [], {"tests": 0}, {}, Path("c"), outcomes=Known([])), Path("s"),
                                      []).startswith("unknown: collected of this run not read (not an agent run)"))


class ReadTestFile(unittest.TestCase):
    """test file: run_problem's read of a test file after a run of no test."""

    def test_a_test_file_it_cannot_read_is_no_measurement(self):
        self.assertEqual(problem_of(self, {"test_a.py": "x = 1\n"}, ["test_a.py"]), "")   # controls
        self.assertEqual(problem_of(self, {"test_a.py": "def test_a(): pass\n"}, ["test_a.py"]),
                         "pytest ran no test from 1 test files that define 1")
        for shape, files in (("absent", {}), ("a dir", {"test_a.py": None})):
            with self.subTest(shape):
                self.assertTrue(problem_of(self, files, ["test_a.py"]).startswith("unknown: test file of "))
        rc, out, left, _ = drop_fail(self, cases=[], fault=faulty("read_text", "test_r1_a.py",
                                                                  OSError(5, "Input/output error")))
        self.assertEqual((rc, left), (a.BROKEN_RUN, {"test_r1_a.py": CLS}))
        self.assertIn("drop-fail: unknown: test file of ", out)


class ReadPriorTest(unittest.TestCase):
    """prior test: keep-prior's read of a file of the snapshot and of the suite."""

    def keep(self, prior_text: str | None = CLS, dest=lambda p: p.write_text(CLS + "def test_z():\n    pass\n")):
        (prior := tmp(self) / "prior").mkdir()
        (cur := tmp(self) / "cur").mkdir()
        (prior / "test_r1_a.py").write_text(prior_text)
        dest(cur / "test_r1_a.py")
        with redirect_stdout(out := io.StringIO()):
            rc = a.keep_prior_tests(prior, cur, "2")
        return rc, out.getvalue(), prior, cur

    def test_a_file_it_cannot_read_is_held(self):
        rc, out, _, cur = self.keep(dest=lambda p: None)                  # control: a deleted file is restored
        self.assertEqual((rc, (cur / "test_r1_a.py").read_text()), (0, CLS))
        self.assertIn("keep-prior: restored deleted test_r1_a.py", out)
        for shape, dest, why in (
                ("the suite's a dir", lambda p: p.mkdir(), "IsADirectoryError"),
                ("the suite's not utf-8", lambda p: p.write_bytes(b"def test_x():\n    '\xff'\n"), "UnicodeDecodeError"),
                ("the snapshot's unreadable", None, "PermissionError")):
            with self.subTest(shape):
                if dest is None:
                    real = Path.read_text
                    with mock.patch.object(Path, "read_text", lambda p, *a_, **kw: (
                            unreadable(self, p), real(p, *a_, **kw))[1] if p.parent.name == "prior" else
                            real(p, *a_, **kw)):
                        rc, out, _, cur = self.keep()
                else:
                    rc, out, _, cur = self.keep(dest=dest)
                self.assertEqual(rc, a.HELD)
                self.assertIn("keep-prior: kept test_r1_a.py as it is: unknown: prior test of ", out)
                self.assertIn(why, out)
                self.assertIn("held=1", out)
                self.assertEqual(sorted(p.name for p in cur.iterdir()), ["test_r1_a.py"])   # no file added
                if dest is None:
                    self.assertEqual((cur / "test_r1_a.py").read_text(), CLS + "def test_z():\n    pass\n")


class ReadEntryLog(unittest.TestCase):
    """entry log: the tests harness_entry saw starting the program, drop-unit's rescue."""

    def unit(self, log):
        from swefuzz.suite import system_level
        (td := (repo := tmp(self)) / "t").mkdir()
        (td / "test_r1_s.py").write_text(src := "def test_unit():\n    import json\n\ndef test_cli():\n    pass\n")
        log(entry := tmp(self) / "entry.log")
        rows = {"test_r1_s.py": [{"test": "test_unit", "class": None, "verdict": "no-entry", "reason": "json"}, SYSTEM]}
        with mock.patch.object(system_level, "scan", lambda *a_: rows), redirect_stdout(out := io.StringIO()):
            rc = a.drop_unit_tests(repo, "t", "json", "", entry)
        return rc, out.getvalue(), src, td

    def test_a_log_it_cannot_read_drops_nothing(self):
        rc, _, _, td = self.unit(lambda p: None)                          # controls: no log, one that rescues
        self.assertEqual((rc, "def test_unit" in (td / "test_r1_s.py").read_text()), (0, False))
        rc, _, src, td = self.unit(lambda p: p.write_text("t/test_r1_s.py::test_unit[1]\n"))
        self.assertEqual((rc, (td / "test_r1_s.py").read_text()), (0, src))
        for shape, log, why in (("a dir", lambda p: p.mkdir(), "IsADirectoryError"),
                                ("not utf-8", lambda p: p.write_bytes(b"t/test_r1_s.py::test_unit\xff\n"),
                                 "UnicodeDecodeError")):
            with self.subTest(shape):
                rc, out, src, td = self.unit(log)
                self.assertEqual((rc, (td / "test_r1_s.py").read_text()), (a.HELD, src))
                self.assertIn("drop-unit: dropped nothing: unknown: entry log of ", out)
                self.assertIn(why, out)
                self.assertFalse((td / "unit_violations.txt").exists())


class ReadGcno(unittest.TestCase):
    """gcno: a .gcno of the measurement build (swefuzz.coverage.gcov instrumented)."""

    def test_a_gcno_it_cannot_read_is_no_verdict(self):
        self.assertEqual(gcno(self, gcc)[:2], (0, "1 instrumented objects, 1 of cov_source"))   # control
        for shape, setup in (
                ("no build dir", lambda d: None),
                ("cut", lambda d: cut(gcc(d), 2)),                        # the last word half written
                ("a tag without its length", lambda d: (p := gcc(d)).write_bytes(p.read_bytes() + b"\0\0\0\1")),
                ("unreadable", lambda d: unreadable(self, gcc(d))),
                ("gcc 12's header", lambda d: ((d / "b/src").mkdir(parents=True),
                                               (d / "b/src/a.gcno").write_bytes(b"oncg*12B" + bytes(64)))),
                ("a dir it cannot list", lambda d: unreadable(self, gcc(d).parent))):
            with self.subTest(shape):
                rc, out, err = gcno(self, setup)
                self.assertEqual((rc, out), (4, "0 instrumented objects, 0 of cov_source, 1 unreadable"))   # no verdict
                self.assertIn("unknown: gcno of ", err)
                self.assertIn("cannot read 1 .gcno files", err)


class HoldShapes(unittest.TestCase):
    """Suite shapes each step must delete, hold or keep as the run's evidence says."""
    strip = DropFail.strip

    def test_a_file_whose_every_test_went_goes(self):   # drop-fail
        for head, base in (("import unittest\n", "unittest.TestCase"), ("from unittest import TestCase\n", "TestCase"),
                           ("", "object"), ("", "Exception")):
            m = f"{MOD}.test_r1_u"
            td = self.strip({"test_r1_u.py": f"{head}OUT = 1\n\nclass TestX({base}):\n    def test_a(self):\n"
                                             "        assert False\n"}, [(f"{m}.TestX", "test_a", 1)])
            self.assertEqual((list(td.iterdir()), self.rc), ([], 0), base)
            self.assertIn("deleted agent_tests/m/h/system/test_r1_u.py (every test of it failed)", self.out)

    def test_drop_unit_removes_a_file_that_calls_the_package_at_import_time(self):   # drop-unit, scan's own rows
        (td := (repo := tmp(self)) / "t").mkdir()
        (td / "test_r1_u.py").write_text("import subprocess\nimport unittest\n\nimport mypkg\n\nSTATE = mypkg.internal()"
                                         "\n\n\nclass TestCli(unittest.TestCase):\n    def test_help(self):\n"
                                         "        subprocess.run(['prog', '--help'])\n")
        with redirect_stdout(out := io.StringIO()):
            rc = a.drop_unit_tests(repo, "t", "mypkg", "prog")
        self.assertEqual((rc, sorted(p.name for p in td.iterdir())), (0, ["unit_violations.txt"]))
        self.assertIn("drop-unit: removed test_r1_u.py (no system-level tests left)", out.getvalue())

    def test_a_pinned_test_that_fails_later_goes(self):
        m, src = f"{MOD}.test_r1_p", ("class TestA:\n    v = 2\n    def test_x(self): assert self.v == 1\n"
                                      "class TestB(TestA): v = 1\n\ndef test_m(): pass\n")
        td = self.strip({"test_r1_p.py": src})                            # TestA::test_x fails, TestB's passes: pinned
        self.assertEqual((self.rc, sorted(collect(td))), (0, [(m, "test_m", 0), (f"{m}.TestB", "test_x", 0)]))
        self.strip(td, [(f"{m}.TestB", "test_x", 1), (m, "test_m", 0)])   # round 2: the pinned test fails
        self.assertEqual((self.rc, sorted(collect(td))), (0, [(m, "test_m", 0)]))

    def test_an_imported_test_class_is_stripped_in_the_file(self):
        files = {"cases.py": "class TestCommon:\n    v = 2\n    def test_x(self): assert self.v == 1\n"
                             "    def test_y(self): pass\n", "test_r1_d.py": "from cases import TestCommon\n"}
        td = self.strip(files, before := collect(self.strip(files, [])))
        self.assertIn((f"{MOD}.test_r1_d.TestCommon", "test_x", 1), before)
        self.assertEqual((self.rc, sorted(collect(td))), (0, [(f"{MOD}.test_r1_d.TestCommon", "test_y", 0)]))

    def test_a_test_bound_by_assignment_is_stripped(self):
        files = {"test_r1_g.py": "def _make(i):\n    def t(self): assert i != 0\n    return t\n\nclass TestA:\n"
                                 "    test_zero = _make(0)\n    test_one = _make(1)\n"}
        td = self.strip(files, before := collect(self.strip(files, [])))
        self.assertIn((f"{MOD}.test_r1_g.TestA", "test_zero", 1), before)
        self.assertEqual((self.rc, sorted(collect(td))), (0, [(f"{MOD}.test_r1_g.TestA", "test_one", 0)]))

    def test_a_module_test_in_a_dir_named_like_its_file(self):
        (td := (root := tmp(self)) / MOD.replace(".", "/") / "test_cli").mkdir(parents=True)
        (td / "test_cli.py").write_text("def test_a():\n    assert False\n\ndef test_b():\n    pass\n")
        c = f"{MOD}.test_cli.test_cli"
        (root / "j.xml").write_text(junit_of([(c, "test_a", 1), (c, "test_b", 0)]))
        outcomes, failed, counts = a._junit_of(root / "j.xml")
        with redirect_stdout(out := io.StringIO()):
            rc = a._strip_failed(root, td.parent, a.SuiteRun(1, failed, counts, {}, root / "cov.json", outcomes=outcomes))
        self.assertEqual((rc, (td / "test_cli.py").read_text().strip()), (0, "def test_b():\n    pass"), out.getvalue())


# What decides is the run's own evidence, and a junit or a batch it cannot read is no count of zero at any reader.
EVERY_FAILED = {   # shapes whose one test fails: the file and its import-time code must go by the junit
    "test_* data": "import subprocess\n\nOUT = subprocess.run(['true'])\ntest_inputs = [1, 2]\ntest_dir = 'd'\n\n\n"
                   "def test_a():\n    assert False\n",
    "a module alias": "import unittest as ut\n\nOUT = 1\n\n\nclass TestCli(ut.TestCase):\n    def test_a(self):\n"
                      "        assert False\n",
    "a name alias": "from unittest import TestCase as TC\n\nOUT = 1\n\n\nclass TestCli(TC):\n    def test_a(self):\n"
                    "        assert False\n"}
REL = MOD.replace(".", "/")
C_BUILD = {"build_dir": Path("b"), "binary": Path(sys.executable), "source": "src", "omit": [],   # a C target's
           "plain": None}                                                                       # (pytest_faked's)


def suite(t) -> Path:
    """A repo whose suite REL is test_r1_a.py (CLS)."""
    (td := (repo := tmp(t)) / REL).mkdir(parents=True)
    (td / "test_r1_a.py").write_text(CLS)
    return repo


def measure(repo: Path, *argv: str) -> tuple[int, str, dict | None]:
    """Scorer.measure_suite of repo's suite REL on a build dir repo/b (a C target's measurement; the paper's
    Python-target path is not in the artifact): (3 and the reason when the measurement is
    broken, else 0; stderr; the metrics or None)."""
    from swefuzz.coverage.scorer import MeasureBroken, Scorer
    from swefuzz.target import Build
    t = mock.Mock(cov_source="pkg", cov_omit="", binary=os.path.relpath(sys.executable, repo / "b"), cli_env="",
                  upstream_tests="", test_memory="")       # the instrumented binary: --c-binary sys.executable
    t.name = "t"
    b = Build.at(t, repo, repo / "b", None)
    with redirect_stderr(err := io.StringIO()):
        try:
            empty_ok = Path(argv[argv.index("--empty-ok") + 1]) if "--empty-ok" in argv else None
            _report, metrics = Scorer(b, None).measure_suite(repo / REL, cache=None, prepass=None, round_id="",
                                                             empty_ok=empty_ok)
            return 0, err.getvalue(), metrics
        except MeasureBroken as e:
            return 3, err.getvalue() + f"measure: {e}", None


class JunitDecides(unittest.TestCase):
    """drop-fail deletes a file from its junit, drop-unit from scan's rows, not from a guess at what the edited
    source may still collect; each file it edits imports."""
    strip = DropFail.strip

    def test_a_file_whose_every_test_failed_goes(self):
        for shape, src in EVERY_FAILED.items():
            with self.subTest(shape):
                td = self.strip({"test_r1_u.py": src})                    # collect(): its one test fails
                self.assertEqual((list(td.iterdir()), self.rc), ([], 0))
                self.assertIn("deleted agent_tests/m/h/system/test_r1_u.py (every test of it failed)", self.out)
        # control: a test of it passed; only the failing def goes, the data stays, and the file imports
        td = self.strip({"test_r1_u.py": EVERY_FAILED["test_* data"] + "\n\ndef test_b():\n    pass\n"})
        self.assertIn("test_inputs = [1, 2]", (td / "test_r1_u.py").read_text())
        self.assertEqual(collect(td), [(f"{MOD}.test_r1_u", "test_b", 0)])

    def test_drop_unit_removes_a_file_with_no_system_level_test(self):
        from swefuzz.suite import system_level
        for shape, src in EVERY_FAILED.items():
            unit = {"test": "test_a", "class": "TestCli" if "TestCli" in src else None, "verdict": "no-entry",
                    "reason": "mypkg.f"}
            for rows in ([unit], [unit, SYSTEM]):                         # control: a system-level test stays
                with self.subTest(shape, system=len(rows) > 1):
                    (td := (repo := tmp(self)) / "t").mkdir()
                    (td / "test_r1_u.py").write_text(src + ("\n\ndef test_cli():\n    pass\n" if len(rows) > 1 else ""))
                    with mock.patch.object(system_level, "scan", lambda *a_: {"test_r1_u.py": rows}), \
                            redirect_stdout(out := io.StringIO()):
                        rc = a.drop_unit_tests(repo, "t", "mypkg", "")
                    if len(rows) > 1:
                        self.assertEqual((rc, collect(td)), (0, [(f"{MOD}.test_r1_u", "test_cli", 0)]))
                        continue
                    self.assertEqual((rc, sorted(p.name for p in td.iterdir())), (0, ["unit_violations.txt"]))
                    self.assertIn("drop-unit: removed test_r1_u.py (no system-level tests left)", out.getvalue())


class ReadJunitCounts(unittest.TestCase):
    """junit: the run's counts and failed cases (_junit_of) at each reader, run_problem's or not: run_pytest,
    the measurement's developer suite and its reuse of drop-fail's run, coverage-gaps, the incremental cache,
    target-check, run_problem, drop-fail's round and the round's measurement."""
    FAULTS = ReadJunit.FAULTS

    def runs(self, call):
        """call(repo) of suite(), under a run of CASES with its junit read and with each of FAULTS: [(shape, what it
        returned or the Held or SystemExit it raised, why, repo)]."""
        got = []
        for shape, junit, why in (("control", None, ""), *self.FAULTS):
            repo = suite(self)
            with pytest_faked(pytest_run(junit=junit)), redirect_stdout(io.StringIO()):
                try:
                    r = call(repo)
                except (known.Held, SystemExit) as e:
                    r = e
            got.append((shape, r, why, repo))
        return got

    def test_run_pytest_counts_nothing_it_did_not_read(self):
        for shape, run, why, _ in self.runs(lambda repo: a.run_pytest(repo, [REL], Path(sys.executable), tmp(self),
                                                                      agent=False, coverage=False)):
            with self.subTest(shape):
                if shape == "control":
                    self.assertEqual((run.counts, len(run.failed)),
                                     ({"tests": 2, "passed": 1, "failed": 1, "errors": 0, "skipped": 0}, 1))
                    continue
                self.assertEqual([type(x) for x in (run.counts, run.failed)], [known.Unknown] * 2)   # no zeros
                self.assertIn(why, run.counts.line())

    def test_agent_coverage_and_target_check_stop(self):
        (item := tmp(self) / "item.json").write_text(json.dumps({"id": "i1", "file": "pkg/a.py", "function": "f",
                                                                 "start": 1, "end": 2, "branches": [[1, 0]],
                                                                 "line_text": {}}))
        for tool, call, said in (
                ("coverage-gaps", lambda repo: a.gaps_report(repo, REL, Path(sys.executable), "pkg", ""),
                 lambda repo, r: r if r is not None and "pytest: 1 passed, 1 failed" in r else None),
                ("target-check", lambda repo: a.target_check(
                    repo, REL, ["test_r1_a.py"], item, Path(sys.executable), "pkg", "", subprocess_coverage=False,
                    c_build_dir=None, c_binary=None, out=repo / "v.json"),
                 lambda repo, r: json.loads((repo / "v.json").read_text())["pytest"]["failed"] == 1 and r == 0)):
            for shape, r, why, repo in self.runs(call):
                with self.subTest(tool, shape=shape):
                    if shape == "control":
                        self.assertTrue(said(repo, r), r)
                        continue
                    self.assertIsInstance(r, known.Held)                  # the step stops (exit 1), no 0 passed
                    self.assertIn("unknown: junit of ", str(r))
                    self.assertIn(why, str(r))
                    self.assertEqual([p.name for p in repo.iterdir() if p.is_file()], [])   # no verdict written
                    self.assertFalse((repo / REL / "coverage_gaps.txt").exists())

    def test_the_incremental_cache_keeps_no_batch_of_unknown_counts(self):   # coverage-gaps's cache
        for shape, r, why, repo in self.runs(lambda repo: a.measure_incremental(
                repo, REL, Path(sys.executable), tmp(self), source="src", omit="", c_cov=C_BUILD, cache=repo / "cache")):
            with self.subTest(shape):
                if shape == "control":
                    self.assertEqual(r[0].counts["tests"], 2)
                    continue
                self.assertIsInstance(r, known.Held)
                self.assertIn(why, str(r))
                self.assertFalse((repo / "cache" / "index.json").exists())
        # a cached batch with no counts is no batch of 0 tests: its files run again
        repo = suite(self)
        with pytest_faked(pytest_run()):
            (cache := repo / "cache").mkdir()
            (cache / "batch-1.json").write_text('{"files": {}}')
            (cache / "index.json").write_text(json.dumps({"binary": a._binary_id(C_BUILD), "batches": [
                {"files": a._suite_files(repo / REL)[0], "support": {}, "cov": "batch-1.json"}]}))
            run, note = a.measure_incremental(repo, REL, Path(sys.executable), tmp(self), source="src", omit="",
                                              c_cov=C_BUILD, cache=cache)
        self.assertEqual((run.counts["tests"], note), (2, "ran all 1 test files"))

    def test_a_crashed_run_says_its_tests_are_unknown(self):   # run_problem
        for shape, junit, why in (("control", None, ""), *self.FAULTS):
            with self.subTest(shape):
                (junit or (lambda p: p.write_text(junit_of(CASES))))(j := tmp(self) / "j.xml")
                outcomes, failed, counts = a._junit_of(j)
                said = a.run_problem(a.SuiteRun(2, failed, counts, {}, Path("c"), outcomes=outcomes), Path("s"), [])
                self.assertTrue(said.startswith(f"pytest exited 2 after {'2' if junit is None else 'unknown ('}"), said)
                self.assertIn(why, said)

    def test_a_round_whose_junit_does_not_read_is_no_measurement(self):   # drop-fail's round, the measurement's
        plan = lambda repo: a.RoundPlan({"test_r1_a.py": "h"}, {}, "fp", [], ["test_r1_a.py"], "")   # noqa: E731

        def drop(repo):
            with mock.patch.object(a, "round_plan", lambda *a_, **kw: plan(repo)):
                return a._drop_fail_round(repo, REL, Path(sys.executable), None, prepass=repo / "pre", c_cov=C_BUILD,
                                          source="src", omit="", cache=None, round_id="1", session=None)
        for shape, rc, why, repo in self.runs(drop):
            with self.subTest("drop-fail", shape=shape):
                tests_run = json.loads((repo / "pre" / "resources.json").read_text())["drop_fail"]["tests_run"]
                if shape == "control":
                    self.assertEqual((rc, tests_run, (repo / REL / "test_r1_a.py").read_text()), (0, 2, STRIPPED))
                    continue
                self.assertEqual((rc, (repo / REL / "test_r1_a.py").read_text()), (a.BROKEN_RUN, CLS))
                self.assertTrue(tests_run.startswith("unknown (") and why in tests_run, tests_run)   # not 0 run
                self.assertFalse((repo / "pre" / "pending.json").exists())

        def measure_round(repo):
            with mock.patch.object(a, "round_plan", lambda *a_, **kw: plan(repo)):
                return a.measure_round(repo, REL, Path(sys.executable), tmp(self), c_cov=C_BUILD, source="src",
                                       omit="", cache=repo / "cache", prepass=None, round_id="1")
        for shape, r, why, repo in self.runs(measure_round):
            with self.subTest("measure", shape=shape):
                if shape == "control":
                    self.assertEqual(r[0].counts["tests"], 2)
                    continue
                self.assertIsInstance(r, SystemExit)
                self.assertIn("measure: unknown: junit of ", str(r))
                self.assertIn(why, str(r))
        # a batch with no counts is none to reuse (it runs again), not one of 0 tests
        self.assertEqual([a._batch_ok(dict(b, files={"test_r1_a.py": "h"}, returncode=0), {"test_r1_a.py": "h"})
                          for b in ({"counts": dict.fromkeys(a.COUNTS, 0)}, {}, {"counts": {"tests": 1}})],
                         [True, False, False])


class ReadBatchDetail(unittest.TestCase):
    """batch detail: a measured batch's cases and entry log (_batch_detail) reused by drop-fail's round (drop-unit's
    rescue) and by the round's measurement (its cases)."""

    def faults(self):
        return (("absent", lambda p: None, "FileNotFoundError"),
                ("not JSON", lambda p: p.write_text('{"cases": ['), "JSONDecodeError"),
                ("no entries", lambda p: p.write_text('{"cases": []}'), "without 'entries'"),
                ("a dir", lambda p: p.mkdir(), "IsADirectoryError"),
                ("unreadable", lambda p: (p.write_text(self.DETAIL), unreadable(self, p)), "PermissionError"))
    NODE = f"{REL}/test_r1_a.py::TestA::test_y"
    DETAIL = json.dumps({"cases": [[NODE, "passed"]], "entries": [NODE]})

    def reused(self, detail, call):
        """call(repo, cache) of a round whose one test file batch b1 of cache measured, its detail written by
        detail(path): what it returned or the SystemExit it raised, and stdout."""
        repo, tests = suite(self), {"test_r1_a.py": "h"}
        (cache := tmp(self) / "cache").mkdir()
        b = {"id": "b1", "dir": str(cache), "t": 1.0, "round": "1", "step": "measure", "fp": "fp", "files": tests,
             "counts": {"tests": 1, "passed": 1, "failed": 0, "errors": 0, "skipped": 0}, "returncode": 0}
        (cache / "b1.coverage.json").write_text('{"files": {}}')
        detail(cache / "b1.detail.json")
        with pytest_faked(None), mock.patch.object(a, "round_plan", lambda *a_, **kw: a.RoundPlan(
                tests, {}, "fp", [b], [], "")), redirect_stdout(out := io.StringIO()):   # no pytest: nothing to run
            try:
                return call(repo, cache), out.getvalue()
            except SystemExit as e:
                return e, out.getvalue()

    def test_drop_fail_holds_on_a_detail_it_cannot_read(self):
        def drop(repo, cache):
            return a._drop_fail_round(repo, REL, Path(sys.executable), repo / "entry.log", prepass=repo / "pre",
                                      c_cov=C_BUILD, source="src", omit="", cache=cache, round_id="2", session=None), repo
        (rc, repo), out = self.reused(lambda p: p.write_text(self.DETAIL), drop)   # control: its entries reach drop-unit
        self.assertEqual((rc, (repo / "entry.log").read_text()), (0, self.NODE + "\n"))
        for shape, detail, why in self.faults():
            with self.subTest(shape):
                (rc, repo), out = self.reused(detail, drop)
                self.assertEqual((rc, (repo / "entry.log").exists()), (a.HELD, False))   # no log of no entries
                self.assertIn("drop-fail: unknown: batch detail of batch b1", out)
                self.assertIn(why, out)

    def test_the_measurement_stops_on_a_detail_it_cannot_read(self):
        def measure_round(repo, cache):
            return a.measure_round(repo, REL, Path(sys.executable), tmp(self), c_cov=C_BUILD, source="src", omit="",
                                   cache=cache, prepass=None, round_id="2")[0]
        run, _ = self.reused(lambda p: p.write_text(self.DETAIL), measure_round)   # control: its cases count
        self.assertEqual((run.counts["tests"], [list(c) for c in run.cases]), (1, [[self.NODE, "passed"]]))
        for shape, detail, why in self.faults():
            with self.subTest(shape):
                r, _ = self.reused(detail, measure_round)
                self.assertIsInstance(r, SystemExit)                      # no round of no cases
                self.assertIn("measure: unknown: batch detail of batch b1", str(r))
                self.assertIn(why, str(r))


# a DuckDB optimizer run, round 2: drop-fail keyed a junit case by its def, so a parametrized def with one failing
# case went whole, and a file whose defs each had one went as "every test of it failed" (41 of 44 cases passed)
TPC = ("import pytest\n\n\n@pytest.mark.parametrize(\"q\", range(1, 23))\ndef test_tpch_query_plans_agree(q):\n"
       "    assert q != 7\n\n\n@pytest.mark.parametrize(\"q\", range(1, 23))\ndef test_tpch_explain(q):\n"
       "    assert q not in (4, 20)\n")
DS = "\n\n@pytest.mark.parametrize(\"q\", [1, 2, 3])\ndef test_tpcds_query(q):\n    assert False\n"
TPC_M = f"{MOD}.test_r1_tpc"


def tpc_cases(bad=lambda name, q: (name, q) in {("test_tpch_query_plans_agree", 7), ("test_tpch_explain", 4),
                                                ("test_tpch_explain", 20)}, ds=False):
    """DropFail.strip's cases of TPC (and DS): 22 cases a def, bad(name, q) failing."""
    rows = [(TPC_M, f"{n}[{q}]", int(bad(n, q))) for n in ("test_tpch_query_plans_agree", "test_tpch_explain")
            for q in range(1, 23)]
    return rows + ([(TPC_M, f"test_tpcds_query[{q}]", 1) for q in (1, 2, 3)] if ds else [])


class DropCase(unittest.TestCase):
    """drop-fail removes the failing cases of a parametrized test, not its def: the passing ones are measured, the
    failing ones listed in the file (DROPPED) and deselected by harness_entry in every later run."""
    strip = DropFail.strip

    def test_only_the_failing_cases_go(self):
        td = self.strip({"test_r1_tpc.py": TPC + DS}, tpc_cases(ds=True))
        self.assertTrue((f := td / "test_r1_tpc.py").exists(), self.out)
        left = f.read_text()
        self.assertEqual((self.rc, "def test_tpch_query_plans_agree" in left, "def test_tpch_explain" in left,
                          "def test_tpcds_query" in left), (0, True, True, False), self.out)
        self.assertEqual(a._dropped(left), {"test_tpch_query_plans_agree[7]", "test_tpch_explain[4]",
                                            "test_tpch_explain[20]"})
        self.assertNotIn("every test of it failed", self.out)
        self.assertIn("drop-fail: stripped tests in agent_tests/m/h/system/test_r1_tpc.py", self.out)
        self.assertIn("drop-fail: deselected 3 failing cases of 2 parametrized tests in agent_tests/m/h/system/"
                      "test_r1_tpc.py whose other cases passed: test_tpch_explain, test_tpch_query_plans_agree", self.out)
        self.assertIn("drop-fail: removed 6 failing nodeids", self.out)          # 3 deselected + test_tpcds_query's 3
        ast.parse(left)

    def test_round_2s_file_stays(self):   # the r2 run: 3 failed, 41 passed; the file was deleted
        td = self.strip({"test_r1_tpc.py": TPC}, tpc_cases())
        self.assertEqual(((td / "test_r1_tpc.py").read_text(), self.rc),
                         (TPC + "_drop_fail_cases = ['test_tpch_explain[20]', 'test_tpch_explain[4]', "
                          "'test_tpch_query_plans_agree[7]']   # drop-fail: failing cases whose other cases passed, "
                          "deselected\n", 0), self.out)
        self.assertNotIn("stripped tests in", self.out)
        # a test whose every case failed still goes, and a file of nothing else too
        td = self.strip({"test_r1_tpc.py": TPC}, tpc_cases(bad=lambda n, q: True))
        self.assertEqual((list(td.iterdir()), self.rc), ([], 0))
        self.assertIn("deleted agent_tests/m/h/system/test_r1_tpc.py (every test of it failed)", self.out)

    def test_a_later_round_adds_to_the_list_and_a_stripped_def_leaves_it(self):
        td = self.strip({"test_r1_tpc.py": TPC}, tpc_cases())
        first = (td / "test_r1_tpc.py").read_text()
        # round 2: [7] is not run (deselected), [5] of explain fails now
        later = [r for r in tpc_cases(bad=lambda n, q: (n, q) == ("test_tpch_explain", 5))
                 if r[1] not in a._dropped(first)]
        td = self.strip({"test_r1_tpc.py": first}, later)
        text = (td / "test_r1_tpc.py").read_text()
        self.assertEqual(a._dropped(text), {"test_tpch_query_plans_agree[7]", "test_tpch_explain[4]",
                                            "test_tpch_explain[20]", "test_tpch_explain[5]"}, self.out)
        self.assertEqual(text.count("_drop_fail_cases ="), 1)
        # round 3: every case left of explain fails: its def goes, and its cases leave the list
        later = [r if r[1].startswith("test_tpch_query") else (*r[:2], 1) for r in later
                 if r[1] != "test_tpch_explain[5]"]
        td = self.strip({"test_r1_tpc.py": text}, later)
        text = (td / "test_r1_tpc.py").read_text()
        self.assertEqual(("def test_tpch_explain" in text, a._dropped(text)),
                         (False, {"test_tpch_query_plans_agree[7]"}), self.out)

    def test_a_method_case_is_listed_under_its_class(self):
        src = "import pytest\n\nclass TestPlans:\n    @pytest.mark.parametrize('q', ['a', 'b'])\n" \
              "    def test_m(self, q):\n        assert q == 'a'\n"
        td = self.strip({"test_r1_c.py": src}, [(f"{MOD}.test_r1_c.TestPlans", "test_m[a]", 0),
                                                (f"{MOD}.test_r1_c.TestPlans", "test_m[b]", 1)])
        self.assertEqual(a._dropped((td / "test_r1_c.py").read_text()), {"TestPlans::test_m[b]"}, self.out)

    def test_keep_prior_keeps_the_list(self):
        listed = TPC + "_drop_fail_cases = ['test_tpch_explain[4]']   # drop-fail: x\n"
        new_def = "\n\ndef test_new():\n    pass\n"
        for shape, current, kept in (("unchanged", listed, listed), ("a test added", listed + new_def, listed + new_def),
                                     ("the list removed", TPC, listed), ("the list removed, a test added",
                                                                         TPC + new_def, listed),
                                     ("the list edited", TPC + "_drop_fail_cases = []\n", listed)):
            with self.subTest(shape):
                (prior := tmp(self) / "prior").mkdir()
                (cur := tmp(self) / "cur").mkdir()
                (prior / "test_r1_tpc.py").write_text(listed)
                (cur / "test_r1_tpc.py").write_text(current)
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(a.keep_prior_tests(prior, cur, "2"), 0)
                self.assertEqual((cur / "test_r1_tpc.py").read_text(), kept)
                extra = {p.name: p.read_text() for p in cur.iterdir() if p.name != "test_r1_tpc.py"}
                self.assertEqual(list(extra), ["test_r2_r1_tpc.py"] if shape == "the list removed, a test added" else [])
                self.assertTrue(all("def test_new" in t and "_drop_fail_cases" not in t for t in extra.values()))

    def test_a_suite_of_no_test_is_no_measurement(self):   # r2's measurement of the emptied suite: 0.0
        for shape, argv in (("c", ("--c-build-dir", "b", "--c-binary", sys.executable)),):
            with self.subTest(shape):
                (repo := tmp(self)).joinpath(REL).mkdir(parents=True)
                (repo / REL / "ROUND").write_text("1\n")
                (repo / "b").mkdir()
                empty = a.RoundPlan({}, {}, "fp", [], [], "")             # every test file deleted
                with pytest_faked(pytest_run(cases=[])), mock.patch.object(a, "round_plan", lambda *a_, **kw: empty):
                    rc, err, metrics = measure(repo, "--agent-tests", REL, *argv)
                self.assertEqual((rc, metrics), (3, None), err)
                self.assertIn("measure: the agent suite ran no test (0 test files in agent_tests/m/h/system", err)


# F-30: every test of test_r1_scalar.py fails, but other files import its compile_module: deleting it would leave
# them uncollectable, so it stays, stripped of its tests
SCALAR = ("def compile_module(src):\n    return src.upper()\n\n\ndef load_library(mod):\n    return len(mod)\n\n\n"
          "def test_integer_bitvector_semantics():\n    assert compile_module('i8') == 'i16'\n\n\n"
          "def test_scalar_widths():\n    assert load_library('') == 1\n")
CODEGEN = "import test_r1_scalar as scalar\n\n\ndef test_codegen_modes():\n    assert scalar.compile_module('o2') == 'O2'\n"
VECTORS = ("from test_r1_scalar import compile_module, load_library\n\n\ndef test_vector_lanes():\n"
           "    assert load_library(compile_module('v4')) == 2\n\n\ndef test_vector_widen():\n    assert False\n")
SELECTS = "import test_r1_scalar as scalar\n\n\ndef test_guarded_selects():\n    assert scalar.load_library('ab') == 3\n"
OTHER = "def test_other():\n    pass\n"


def ran(t, files: dict) -> list[tuple[str, str, int]]:
    """collect() of the suite files (the measurement's collection and run), in a dir of its own; the suite's modules
    are not left in sys.modules."""
    (td := tmp(t) / MOD.replace(".", "/")).mkdir(parents=True)
    [(td / n).write_text(x) for n, x in files.items()]
    with mock.patch.dict(sys.modules):
        return collect(td)


class DropHelper(unittest.TestCase):
    """F-30: a file whose every test failed stays, its tests stripped, while a file that stays imports it: its
    helpers still import and the measurement collects the suite. One that only files going import goes, as before."""

    def test_a_helper_file_a_kept_file_imports_stays(self):   # the LLVM shape
        files = {"test_r1_scalar.py": SCALAR, "test_r1_codegen_modes.py": CODEGEN, "test_r1_vectors.py": VECTORS}
        rc, out, left, _ = drop_fail(self, files, ran(self, files))
        self.assertEqual((rc, sorted(left)), (0, sorted(files)), out)
        self.assertIn("drop-fail: kept agent_tests/m/h/system/test_r1_scalar.py (imported by 2 kept files); stripped "
                      "its tests\n", out)
        self.assertIn("drop-fail: stripped tests in agent_tests/m/h/system/test_r1_vectors.py\n", out)
        self.assertIn("drop-fail: removed 3 failing nodeids", out)
        self.assertNotIn("deleted", out)
        self.assertEqual(left["test_r1_codegen_modes.py"], CODEGEN)
        self.assertEqual(a._test_map(left["test_r1_scalar.py"]), {})              # a helper module now
        self.assertIn("def compile_module(src):\n    return src.upper()\n\n\ndef load_library(mod):\n",
                      left["test_r1_scalar.py"])
        # the measurement's collection: every file imports, the helper has no test, the others pass
        self.assertEqual(ran(self, left), [(f"{MOD}.test_r1_codegen_modes", "test_codegen_modes", 0),
                                           (f"{MOD}.test_r1_vectors", "test_vector_lanes", 0)])
        # a run of the helper alone (an incremental round's, it alone changed) is no broken measurement
        self.assertEqual(problem_of(self, {"test_r1_scalar.py": left["test_r1_scalar.py"]}, ["test_r1_scalar.py"]), "")

    def test_a_failing_file_nobody_imports_goes(self):   # as before: a name in a string, a file that does not parse
        files = {"test_r1_scalar.py": SCALAR, "test_r1_other.py": OTHER, "notes.py": "import test_r1_scalar\nnot (\n",
                 "test_r1_report.py": "NAME = 'import test_r1_scalar'\n\n\ndef test_report():\n    assert NAME\n"}
        rc, out, left, _ = drop_fail(self, files, ran(self, files))
        self.assertEqual((rc, sorted(left)), (0, ["notes.py", "test_r1_other.py", "test_r1_report.py"]), out)
        self.assertEqual(out, "drop-fail: deleted agent_tests/m/h/system/test_r1_scalar.py (every test of it failed)\n"
                              "drop-fail: removed 2 failing nodeids (passed=2 failed=2 errors=0)\n")

    def test_a_file_only_a_deleted_file_imports_goes(self):   # the fixed point
        deleted = "drop-fail: deleted agent_tests/m/h/system/test_r1_{} (every test of it failed)"
        files = {"test_r1_scalar.py": SCALAR, "test_r1_selects.py": SELECTS, "test_r1_other.py": OTHER}
        rc, out, left, _ = drop_fail(self, files, ran(self, files))
        self.assertEqual((rc, sorted(left)), (0, ["test_r1_other.py"]), out)
        self.assertIn(deleted.format("scalar.py"), out)
        self.assertIn(deleted.format("selects.py"), out)
        self.assertNotIn("kept", out)
        # two that import each other, neither imported by a file that stays: both go
        cycle = {"test_r1_scalar.py": "import test_r1_selects\n\n" + SCALAR, "test_r1_selects.py": SELECTS,
                 "test_r1_other.py": OTHER}
        rc, out, left, _ = drop_fail(self, cycle, [(f"{MOD}.test_r1_scalar", "test_scalar_widths", 1),
                                                   (f"{MOD}.test_r1_selects", "test_guarded_selects", 1),
                                                   (f"{MOD}.test_r1_other", "test_other", 0)])
        self.assertEqual((rc, sorted(left)), (0, ["test_r1_other.py"]), out)
        # control (a file that imports another file): a file that stays imports
        # the importer, so both stay
        files["test_r1_partial_apx.py"] = ("import test_r1_selects as selects\n\n\ndef test_partial():\n"
                                           "    assert selects.scalar.compile_module('a') == 'A'\n")
        rc, out, left, _ = drop_fail(self, files, ran(self, files))
        self.assertEqual((rc, sorted(left)), (0, sorted(files)), out)
        self.assertIn("kept agent_tests/m/h/system/test_r1_selects.py (imported by 1 kept files)", out)
        self.assertIn("kept agent_tests/m/h/system/test_r1_scalar.py (imported by 1 kept files)", out)
        self.assertEqual(ran(self, left), [(f"{MOD}.test_r1_other", "test_other", 0),
                                           (f"{MOD}.test_r1_partial_apx", "test_partial", 0)])

    def test_a_helper_in_a_package_stays(self):   # a dotted import, relative or from the package
        files = {"__init__.py": "", "test_r1_scalar.py": SCALAR,
                 "test_r1_codegen_modes.py": CODEGEN.replace("import test_r1", "from . import test_r1"),
                 "test_r1_vectors.py": VECTORS.replace("from test_r1", "from system.test_r1"),
                 "test_r1_fp.py": "from .test_r1_scalar import load_library\n\n\ndef test_fp():\n"
                                  "    assert load_library('f') == 1\n"}
        rc, out, left, _ = drop_fail(self, files, [(f"{MOD}.test_r1_scalar", "test_scalar_widths", 1),
                                                   (f"{MOD}.test_r1_codegen_modes", "test_codegen_modes", 0),
                                                   (f"{MOD}.test_r1_vectors", "test_vector_lanes", 0),
                                                   (f"{MOD}.test_r1_fp", "test_fp", 0)])
        self.assertEqual((rc, sorted(left)), (0, sorted(files)), out)
        self.assertIn("kept agent_tests/m/h/system/test_r1_scalar.py (imported by 3 kept files)", out)
        (pkg := tmp(self) / "system").mkdir()
        [(pkg / n).write_text(x) for n, x in left.items()]
        with mock.patch.dict(sys.modules), mock.patch.object(sys, "path", [str(pkg.parent), *sys.path]):
            import importlib
            for m in ("test_r1_codegen_modes", "test_r1_vectors", "test_r1_fp"):
                importlib.import_module(f"system.{m}")


def _stub_pytest():
    """A pytest of what harness_entry and a test file use at import (there is no pytest here)."""
    import types
    stub, mark = types.ModuleType("pytest"), types.SimpleNamespace(parametrize=lambda *a_, **kw: lambda f: f)
    stub.mark, stub.fixture, stub.fail = mark, lambda f: f, lambda msg: None
    stub.hookimpl = lambda **kw: lambda f: f
    return stub


def measured(td: Path, cases: dict[str, list[str]]) -> dict[str, list[str]]:
    """What harness_entry's pytest_collection_modifyitems leaves of the collected cases ({file: [nodeid tail]}) of the
    suite td, each file run as its module."""
    import importlib.util
    import types
    with mock.patch.dict(sys.modules, {"pytest": _stub_pytest()}):
        spec = importlib.util.spec_from_file_location("harness_entry_t", a.PLUGIN_DIR / "harness_entry.py")
        sys.modules["harness_entry_t"] = entry = importlib.util.module_from_spec(spec)   # a dataclass reads it
        spec.loader.exec_module(entry)
        items = []
        for name, tails in cases.items():
            mod = types.ModuleType(Path(name).stem)
            exec(compile((td / name).read_text(), str(td / name), "exec"), mod.__dict__)
            items += [types.SimpleNamespace(module=mod, nodeid=f"{name}::{t}") for t in tails]
    entry.pytest_collection_modifyitems(types.SimpleNamespace(hook=types.SimpleNamespace(
        pytest_deselected=lambda items: None)), items)
    out: dict[str, list[str]] = {}
    for i in items:
        out.setdefault(i.nodeid.split("::", 1)[0], []).append(i.nodeid.split("::", 1)[1])
    return out


# The deselect list follows its defs: drop-unit takes a removed def's cases off it, a list copied with a file goes, a
# nested class's case is held (no crash) and merge-r0 renames its entries; the fixtures are files and junits
PX = "import pytest\n\n\n@pytest.mark.parametrize('q', [1, 2, 3])\ndef test_x(q):\n    assert q != 2\n"
CLI_T = "\n\ndef test_cli(run_cli):\n    run_cli('--help')\n"


class DropCaseEdits(unittest.TestCase):
    """A listed case deselects only the failing case of the def that failed in its file: an edit that removes,
    renames, re-adds or copies a def or the list deselects no passing case."""
    strip = DropFail.strip

    def drop_unit(self, td: Path, rows: list[dict]) -> int:
        from swefuzz.suite import system_level
        with mock.patch.object(system_level, "scan", lambda *a_: {"test_r1_s.py": rows}), \
                redirect_stdout(io.StringIO()):
            return a.drop_unit_tests(td.parents[len(MOD.split(".")) - 1], REL, "json", "")

    def keep(self, prior: dict, current: dict) -> tuple[int, str, Path]:
        (p := tmp(self) / "prior").mkdir()
        (c := tmp(self) / "cur").mkdir()
        [(p / n).write_text(t) for n, t in prior.items()]
        [(c / n).write_text(t) for n, t in current.items()]
        with redirect_stdout(out := io.StringIO()):
            rc = a.keep_prior_tests(p, c, "2")
        return rc, out.getvalue(), c

    def test_drop_unit_takes_its_defs_cases_off_the_list(self):
        m = f"{MOD}.test_r1_s"
        td = self.strip({"test_r1_s.py": PX + CLI_T}, [(m, "test_x[1]", 0), (m, "test_x[2]", 1), (m, "test_x[3]", 0),
                                                       (m, "test_cli", 0)])
        self.assertEqual(a._dropped((td / "test_r1_s.py").read_text()), {"test_x[2]"}, self.out)
        # the same round's drop-unit: test_x imports the package; the next round the model writes it back as a
        # system test, same name, same cases, and keep-prior keeps the file (a superset, the same list)
        self.assertEqual(self.drop_unit(td, [{"test": "test_x", "class": None, "verdict": "no-entry",
                                              "reason": "imports json"}, SYSTEM]), 0)
        after = (td / "test_r1_s.py").read_text()
        self.assertEqual((a._dropped(after), "def test_x" in after), (frozenset(), False), after)
        back = after + "\n\n@pytest.mark.parametrize('q', [1, 2, 3])\ndef test_x(q, run_cli):\n    run_cli(str(q))\n"
        rc, _, cur = self.keep({"test_r1_s.py": after}, {"test_r1_s.py": back})
        self.assertEqual((rc, (cur / "test_r1_s.py").read_text()), (0, back))
        got = measured(cur, {"test_r1_s.py": ["test_cli", "test_x[1]", "test_x[2]", "test_x[3]"]})
        self.assertEqual(got, {"test_r1_s.py": ["test_cli", "test_x[1]", "test_x[2]", "test_x[3]"]})   # 4, not 3

    def test_drop_unit_takes_an_inherited_case_off_too(self):   # Base.test_x's def goes from TestSub as well
        src = ("import pytest\n\n\nclass Base:\n    @pytest.mark.parametrize('q', [1, 2])\n    def test_x(self, q):\n"
               "        assert q != 2\n\n\nclass TestSub(Base):\n    pass\n" + CLI_T
               + "_drop_fail_cases = ['Base::test_x[2]', 'TestSub::test_x[2]']   # drop-fail: x\n")
        (td := tmp(self) / REL).mkdir(parents=True)
        (td / "test_r1_s.py").write_text(src)
        self.assertEqual(self.drop_unit(td, [{"test": "test_x", "class": "Base", "verdict": "no-entry",
                                              "reason": "imports json"}, SYSTEM]), 0)
        self.assertEqual(a._dropped((td / "test_r1_s.py").read_text()), frozenset())
        # a pin drop-fail wrote still binds its class's test: its case stays listed
        pinned = src.replace("    pass\n", "    test_x = Base.test_x   # drop-fail: passed in this class\n")
        tree = ast.parse(pinned)
        self.assertEqual(a._with_dropped(Path("t"), pinned, set(), {("Base", "test_x")}).get().count("TestSub::"), 1)
        self.assertTrue(a._still_bound(tree, ("TestSub", "test_x")))

    def test_a_list_copied_into_a_new_file_goes(self):
        listed = PX + "_drop_fail_cases = ['test_x[2]']   # drop-fail: failing cases whose other cases passed\n"
        copy = listed.replace("assert q != 2", "assert q")                  # its test_x[2] passes
        for shape, prior in (("a later round", {"test_r1_a.py": listed}), ("no file before", {})):
            with self.subTest(shape):
                current = {**prior, "test_r2_b.py": copy}
                rc, out, cur = self.keep(prior, current)
                self.assertEqual((rc, a._dropped((cur / "test_r2_b.py").read_text())), (0, frozenset()), out)
                self.assertIn("keep-prior: removed the _drop_fail_cases list test_r2_b.py copied", out)
                tails = {n: ["test_x[1]", "test_x[2]", "test_x[3]"] for n in current}
                self.assertEqual(measured(cur, tails)["test_r2_b.py"], ["test_x[1]", "test_x[2]", "test_x[3]"])
                if prior:   # the file drop-fail ran keeps its list
                    self.assertEqual(((cur / "test_r1_a.py").read_text(), measured(cur, tails)["test_r1_a.py"]),
                                     (listed, ["test_x[1]", "test_x[3]"]))

    def test_a_nested_class_case_is_held_not_a_crash(self):
        m = f"{MOD}.test_r1_n"
        src = ("import pytest\n\n\nclass TestPlans:\n    class TestInner:\n        @pytest.mark.parametrize('q', [1, 2])\n"
               "        def test_x(self, q):\n            assert q != 2\n\n    def test_o(self):\n        pass\n")
        td = self.strip({"test_r1_n.py": src}, [(f"{m}.TestPlans.TestInner", "test_x[1]", 0),
                                                (f"{m}.TestPlans.TestInner", "test_x[2]", 1), (f"{m}.TestPlans", "test_o", 0)])
        self.assertEqual(((td / "test_r1_n.py").read_text(), self.rc), (src, a.HELD))
        self.assertIn("could not list the failing cases of TestPlans.TestInner::test_x: a nested class", self.out)
        # a nested class's passing test beside another def's failure: that def goes, the class stays as it was
        src2 = src.replace("assert q != 2", "pass") + "\n\ndef test_m():\n    assert False\n"
        td = self.strip({"test_r1_n.py": src2}, [(f"{m}.TestPlans.TestInner", "test_x[1]", 0),
                                                 (f"{m}.TestPlans.TestInner", "test_x[2]", 0), (m, "test_m", 1)])
        left = (td / "test_r1_n.py").read_text()
        self.assertEqual((left.rstrip(), self.rc), (src.replace("assert q != 2", "pass").rstrip(), 0), self.out)

    def test_merge_r0_keeps_one_list_under_the_renamed_defs(self):
        dst = PX + "_drop_fail_cases = ['test_x[2]']   # drop-fail: x\n"
        temp = PX.replace("q != 2", "q != 3") + "_drop_fail_cases = ['test_x[3]']   # drop-fail: x\n"
        for shape, d, want in (("both listed", dst, {"test_x[2]", "test_x_s1[3]"}),
                               ("only the session's", PX.replace("q != 2", "q"), {"test_x_s1[3]"})):
            with self.subTest(shape):
                (td := tmp(self)).joinpath("test_r0.py").write_text(d)
                (td / "test_r0_temp.py").write_text(temp)
                with redirect_stdout(io.StringIO()):
                    a.merge_r0(td, "test_r0_temp.py", "test_r0.py", "s1", python=None, repo=None, tests_rel="")
                merged = (td / "test_r0.py").read_text()
                self.assertEqual((a._dropped(merged), merged.count("_drop_fail_cases")), (want, 1), merged)
                tails = [f"{n}[{q}]" for n in ("test_x", "test_x_s1") for q in (1, 2, 3)]
                self.assertEqual(measured(td, {"test_r0.py": tails})["test_r0.py"], sorted(set(tails) - want))


def _pytest_python() -> str | None:
    """A python with pytest and pytest-xdist (SWEFUZZ_TEST_PYTEST_PYTHON; this one has neither as a rule)."""
    for p in filter(None, (os.environ.get("SWEFUZZ_TEST_PYTEST_PYTHON"), sys.executable)):
        if subprocess.run([p, "-c", "import pytest, xdist"], capture_output=True).returncode == 0:
            return p
    return None


@unittest.skipUnless(_pytest_python(), "no python with pytest and xdist (SWEFUZZ_TEST_PYTEST_PYTHON)")
class DropCasePytest(unittest.TestCase):
    """The real thing: pytest runs TPC (one failing case of each def), drop-fail reads its junit, and the next run,
    serial and under xdist, runs the 41 passing cases and no failing one, with harness_entry's count equal to the
    junit's (run_problem)."""

    def run_suite(self, repo: Path, *args: str) -> a.SuiteRun:
        t = tmp(self)
        env = {**os.environ, "PYTEST_ADDOPTS": a.PYTEST_OPTS, "PYTHONPATH": str(a.PLUGIN_DIR),
               "SWEFUZZ_COLLECTED": str(t / "collected")}
        subprocess.run([_pytest_python(), "-m", "pytest", REL, f"--junitxml={t / 'junit.xml'}", *a.RUN_FLAGS, *args],
                       cwd=repo, env=env, capture_output=True)
        outcomes, failed, counts = a._junit_of(t / "junit.xml")
        return a.SuiteRun(1 if failed else 0, failed, counts, {}, t / "cov.json", outcomes=outcomes,
                          collected=Known(int((t / "collected").read_text())))

    def test_the_failing_cases_never_run_again(self):
        (td := (repo := tmp(self)) / REL).mkdir(parents=True)
        (td / "test_r1_tpc.py").write_text(TPC + DS)
        run = self.run_suite(repo)
        self.assertEqual((run.counts["passed"], run.counts["failed"]), (41, 6))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(a._strip_failed(repo, td, run), 0)
        for args in ((), ("-n", "2")):
            with self.subTest(args=args):
                run = self.run_suite(repo, *args)
                self.assertEqual((run.counts["tests"], run.counts["passed"], run.counts["failed"], run.collected.get()),
                                 (41, 41, 0, 41))
                self.assertEqual(a.run_problem(run, td, ["test_r1_tpc.py"]), "")
                names = {c["name"] for c, _ in run.outcomes.get()}
                self.assertFalse(names & {"test_tpch_query_plans_agree[7]", "test_tpch_explain[4]",
                                          "test_tpch_explain[20]"})
                self.assertIn("test_tpch_explain[5]", names)


if __name__ == "__main__":
    unittest.main()
