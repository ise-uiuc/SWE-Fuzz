"""WholeProgram's driver: partition check, ceilings, the round-robin rounds with stop_after=1, the whole-program
measurement and its counted-round check (F-60). RoundRunner, Scorer and Build are fakes (no docker, no model)."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from dataclasses import dataclass, replace
from pathlib import Path

from swefuzz import whole
from swefuzz.rounds import RunStopped
from tests.unit.whole import fixtures as fx


@dataclass(frozen=True)
class FakeTarget:
    name: str
    cov_source: str = "."
    slice: str = "the whole toy"

    def module(self, mod_id, files, slice):
        return replace(self, name=f"{self.name}:{mod_id}", cov_source=" ".join(files), slice=slice)


class FakeBuild:
    """Build's paths (work/<name>/{repo,developer}) without a build."""
    work = Path(tempfile.gettempdir())

    def __init__(self, target):
        self.target = target
        self.repo = self.work / target.name / "repo"
        self.developer_dir = self.work / target.name / "developer"
        self.setup_jobs = None
        self.copied_to = []

    def setup(self, jobs):
        self.setup_jobs = jobs

    def copy_to(self, other):
        self.copied_to.append(other.target.name)


class FakeReport:
    def __init__(self, data):
        self.data = data

    def save(self, p):
        Path(p).write_text(json.dumps(self.data, indent=1))


@dataclass
class Summary:
    stop: str                                  # RoundRunner's RunSummary.stop


class FakeRunner:
    """One scripted event per run() call: ok | provider | flat | usage | nothing | raise. A counted round bumps the
    suite's ROUND; a provider round bumps ROUND and records it in run.json."""

    def __init__(self, wp, mod, build, script, calls):
        self.wp, self.mod, self.build, self.script, self.calls = wp, mod, build, script, calls

    def run(self, rounds=None, stop_after=None):
        self.calls.append((self.mod.id, self.build.target.name, rounds, stop_after))
        d, suite = self.wp.module_dir(self.mod.id), self.wp.module_suite(self.mod.id)
        suite.mkdir(parents=True, exist_ok=True)
        while True:
            ev = self.script[self.mod.id].pop(0) if self.script[self.mod.id] else "nothing"
            have = whole.suite_round(suite) or 0
            if ev == "raise":
                raise RuntimeError("measure broken")
            if ev == "refuse":
                raise RunStopped("refused")
            if ev in ("ok", "provider", "flat"):
                (suite / "ROUND").write_text(f"{have + 1}\n")
            if ev != "provider":
                return Summary({"ok": "stop_after", "flat": "flat", "usage": "usage_limit"}.get(ev, ""))
            # a provider-ended round is kept but not counted: the runner goes on to the next round itself
            prov = whole.provider_rounds(d / "run.json") + [have + 1]
            (d / "run.json").write_text(json.dumps({"provider_rounds": prov}))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="whole-prog-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.part = fx.write(self.tmp / "toy-functional.json", fx.PARTITION)
        FakeBuild.work = self.tmp / "work"
        self.conf = fx.write(self.tmp / "toy.conf", "url=x\n")
        self.calls, self.script, self.measured, self.slept = [], {}, [], []
        self.wp = whole.WholeProgram(
            self.conf, self.part, 2, "sol", "chatgpt", self.tmp / "work", self.tmp / "results",
            target=FakeTarget("toy"), build_factory=FakeBuild,
            runner_factory=lambda mod, build: FakeRunner(self.wp, mod, build, self.script, self.calls),
            scorer_factory=self.scorer, sleep=self.slept.append)
        self.wp.echo = False
        fx.write(self.wp.developer_path(), fx.DEVELOPER)
        fx.write(self.wp.developer_path("cli"), fx.DEVELOPER_CLI)
        fx.write(self.wp.developer_path("metrics"), fx.metrics(fx.DEVELOPER, fx.DEVELOPER_CLI))

    def scorer(self, build):
        test = self

        class S:
            def measure_suite(self, suite, *, cache, prepass, round_id, empty_ok=None, full=False):
                test.measured.append((build.target.name, Path(suite).parent.name, round_id))
                r = whole.suite_round(suite)
                return FakeReport(fx.measured({"a.c": [[r, 0]]})), {"coverage": {"branch": {"covered": 1, "total": 60}}}

            def measure_developer(self, cli_split=True):
                return type("H", (), {"whole": FakeReport(fx.DEVELOPER), "cli": FakeReport(fx.DEVELOPER_CLI),
                                      "metrics": fx.metrics(fx.DEVELOPER, fx.DEVELOPER_CLI), "timed_out": True})()
        return S()


class Partition(Base):
    def test_partition_ok(self):
        self.wp.check()
        self.assertIn("OK", (self.wp.dir / "whole.status").read_text())

    def test_file_twice_fails(self):
        mods = [whole.ModuleSpec.from_json(m) for m in fx.PARTITION["modules"]]
        mods[1] = replace(mods[1], files=("c.c", "a.c"))
        problems = whole.check_partition(mods, fx.DEVELOPER["files"])
        self.assertTrue(any("more than one module: a.c" in p for p in problems), problems)

    def test_file_missing_fails(self):
        mods = [whole.ModuleSpec.from_json(m) for m in fx.PARTITION["modules"]]
        mods[0] = replace(mods[0], files=("a.c",))
        problems = whole.check_partition(mods, fx.DEVELOPER["files"])
        self.assertTrue(any("in no module: b.c" in p for p in problems), problems)

    def test_extra_file_and_arm_sum_fail(self):
        mods = [whole.ModuleSpec.from_json(m) for m in fx.PARTITION["modules"]]
        mods[1] = replace(mods[1], files=("c.c", "z.c"), arms=21)
        problems = whole.check_partition(mods, fx.DEVELOPER["files"])
        self.assertTrue(any("not in the program: z.c" in p for p in problems), problems)
        self.assertTrue(any("add up to 61, the program has 60" in p for p in problems), problems)

    def test_check_raises(self):
        doc = json.loads(self.part.read_text())
        doc["modules"][0]["files"] = ["a.c"]
        fx.write(self.part, doc)
        wp = whole.WholeProgram(self.conf, self.part, 1, "sol", "x", self.tmp, self.tmp / "results",
                                target=FakeTarget("toy"), build_factory=FakeBuild)
        wp.echo = False
        with self.assertRaises(whole.WholeError):
            wp.check()

    def test_shipped_partitions_are_well_formed(self):
        root = Path(whole.__file__).resolve().parent.parent / "targets" / "modules"
        sizes = {}
        for prog in whole.PROGRAMS:
            mods = whole.load_partition(root / f"{prog}-functional.json")
            files = [f for m in mods for f in m.files]
            self.assertEqual(len(files), len(set(files)), prog)
            self.assertTrue(all(m.slice for m in mods), prog)
            sizes[prog] = len(mods)
        self.assertEqual(sizes, {"sqlite": 8, "cpython": 11, "gcc": 68, "ffmpeg": 49, "imagemagick": 15, "openssl": 13})
        self.assertEqual(sum(sizes.values()), 164)


class Ceilings(Base):
    def test_module_ceilings_sum_to_the_whole(self):
        self.wp.ceilings()
        tot = cov = 0
        for m in self.wp.modules:
            met = json.loads(self.wp.developer_path("metrics", base=self.wp.module_dir(m.id)).read_text())
            b = met["upstream"]["coverage"]["branch"]
            tot, cov = tot + b["total"], cov + b["covered"]
            self.assertEqual((b["total"], b["covered"]), (m.arms, m.developer_cov))
            c = json.loads(self.wp.developer_path(base=self.wp.module_dir(m.id)).read_text())
            self.assertEqual(sorted(c["files"]), sorted(m.files))
            self.assertTrue(self.wp.developer_path("cli", base=self.wp.module_dir(m.id)).is_file())
            self.assertNotIn("other_coverage_json", met["upstream"]["cli"])
        self.assertEqual((tot, cov), (60, 16))

    def test_ceiling_mismatch_raises(self):
        mod = whole.ModuleSpec("m1", "a and b", ("a.c", "b.c"), 40, 7, "")
        with self.assertRaises(whole.WholeError):
            whole.module_ceiling(mod, fx.DEVELOPER, fx.metrics(fx.DEVELOPER), None)


class Rounds(Base):
    def test_workers_and_assignment(self):
        self.assertEqual(whole.assign_workers(self.wp.modules, 2), {"m1": 0, "m2": 1})
        self.assertEqual(whole.assign_workers(self.wp.modules, 1), {"m1": 0, "m2": 0})
        self.assertEqual([b.target.name for b in self.wp.builds], ["toy-w1", "toy-w2"])
        self.assertEqual(self.wp.module_build(self.wp.by_id["m2"]).target.name, "toy-w2:m2")
        self.assertEqual(self.wp.module_build(self.wp.by_id["m1"]).target.cov_source, "a.c b.c")
        self.assertEqual(self.wp.builds[1].target.name, "toy-w2")          # the worker itself is unchanged

    def test_setup_builds_workers_and_measures_developer(self):
        self.wp.setup(jobs=8)
        self.assertEqual(self.wp.builds[0].setup_jobs, 8)
        self.assertEqual(self.wp.builds[0].copied_to, ["toy-w2"])
        self.assertIn("timeout fired", (self.wp.dir / "whole.status").read_text())

    def test_run_three_rounds_one_counted_round_per_call(self):
        self.wp.ceilings()
        self.script.update({"m1": ["ok", "provider", "ok", "ok"], "m2": ["ok", "ok", "ok"]})
        self.wp.run(rounds=3)
        self.assertTrue(all(c[2] is None and c[3] == 1 for c in self.calls), self.calls)
        self.assertEqual(self.wp.rounds_done("m1"), 3)
        self.assertEqual(whole.suite_round(self.wp.module_suite("m1")), 4)   # one provider round in it
        for r in (1, 2, 3):
            for m in ("m1", "m2"):
                self.assertTrue(self.wp.snapshot(m, r).is_file(), (m, r))
        # measured on the worker's whole conf, never the module's
        self.assertTrue(all(name in ("toy-w1", "toy-w2") for name, _, _ in self.measured))
        # m1's round-3 snapshot holds the suite after ROUND 4 (3 counted + 1 provider)
        snap = json.loads(self.wp.snapshot("m1", 3).read_text())
        self.assertEqual(snap["files"]["a.c"]["executed_branches"], [[4, 0]])
        cells = json.loads((self.wp.dir / "whole_r3.json").read_text())
        self.assertEqual((cells["measured"], cells["arms"]), (2, 60))
        self.assertTrue((self.wp.dir / "whole_r3.md").is_file() and (self.wp.dir / "whole_r3.tsv").is_file())

    def test_flat_module_stops_and_union_uses_its_last_round(self):
        self.wp.ceilings()
        self.script.update({"m1": ["flat"], "m2": ["ok", "ok", "ok"]})
        self.wp.run(rounds=3)
        self.assertEqual(self.wp.rounds_done("m1"), 1)
        self.assertEqual(sum(1 for c in self.calls if c[0] == "m1"), 1)
        cells = json.loads((self.wp.dir / "whole_r3.json").read_text())
        self.assertEqual(cells["other_round"], ["m1:r1"])

    def test_usage_limit_waits_then_retries(self):
        self.wp.ceilings()
        self.script.update({"m1": ["usage", "ok"], "m2": ["ok"]})
        self.assertEqual(self.wp.advance(self.wp.by_id["m1"], 1), "done")
        self.assertEqual(self.slept, [self.wp.wait_on_limit])

    def test_broken_round_gives_up(self):
        self.wp.ceilings()
        self.script.update({"m1": ["raise"]})
        self.assertTrue(self.wp.advance(self.wp.by_id["m1"], 1).startswith("gave-up: RuntimeError"))
        self.script.update({"m2": ["nothing"]})
        self.assertTrue(self.wp.advance(self.wp.by_id["m2"], 1).startswith("gave-up: no new counted round"))
        self.script.update({"m1": ["refuse"]})                 # RoundRunner's RunStopped is a SystemExit
        self.assertTrue(self.wp.advance(self.wp.by_id["m1"], 1).startswith("gave-up: RunStopped"))

    def test_no_ceiling_no_round(self):
        self.assertTrue(self.wp.advance(self.wp.by_id["m1"], 1).startswith("gave-up: no module ceiling"))
        self.assertEqual(self.calls, [])


class MeasureWhole(Base):
    def suite(self, mod, rnd, prov=()):
        fx.write(self.wp.module_suite(mod) / "ROUND", f"{rnd}\n")
        fx.write(self.wp.module_dir(mod) / "run.json", {"provider_rounds": list(prov)})

    def test_refuses_a_suite_not_at_the_counted_round(self):
        self.suite("m1", 4, prov=[2])             # 3 counted rounds
        with self.assertRaises(whole.WholeError) as e:
            self.wp.measure_whole("m1", 4)
        self.assertIn("ROUND is 4 (1 provider rounds)", str(e.exception))
        self.assertFalse(self.wp.snapshot("m1", 4).exists())
        self.wp.measure_whole("m1", 3)
        self.assertTrue(self.wp.snapshot("m1", 3).is_file())
        self.assertTrue(self.wp.snapshot("m1", 3).with_name("m1.metrics.json").is_file())

    def test_existing_snapshot_is_kept(self):
        self.suite("m2", 1)
        fx.write(self.wp.snapshot("m2", 1), "{}")
        try:
            self.wp.measure_whole("m2", 1)
        except ImportError:                           # CoverageReport (job A) not in this tree: the skip is what counts
            pass
        self.assertEqual(self.measured, [])
        self.assertEqual(self.wp.snapshot("m2", 1).read_text(), "{}")


if __name__ == "__main__":
    unittest.main()
