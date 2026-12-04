"""TargetedRunner end to end with fakes (the round tests' fake sandbox, acceptor and adapter): the verdict after
drop-fail by default and before it with --credit-failing (F-58), the credit and hit-incidental items (F-52),
not-run units skipped and three in a row stopping the pass (F-51), provider records (F-55), the merge into test_r0.py,
a binary whose .gcda path is another build's refused (F-56)."""
import json
from pathlib import Path
from types import SimpleNamespace

from tests.unit.rounds.test_runner import PROTOCOL, FakeAdapter, FakeSandbox, RunnerBase
from swefuzz.rounds import RunStopped
from swefuzz.targeted import TargetedRunner
from swefuzz.target import Build, load


class Acceptor:
    def __init__(self, log):
        self.log = log

    def snapshot(self, suite):
        return suite

    def accept(self, suite, prior, round_id, *, prepass, cache, session, targeted=False):
        self.log.append("accept" if targeted else "accept as a round")
        return SimpleNamespace(status="ok", dropped_failing=0, dropped_unit=0, conftest_removed=[], violations=[],
                               log="")


def item(i, n, start, file="a.c"):
    return {"id": f"{file}__f{i}", "file": file, "function": f"f{i}", "start": start, "end": start + 5,
            "branches": [[start + k, 0] for k in range(n)]}


class Pass(RunnerBase):
    def targeted(self, script, verdicts, items, **kw):
        log, sb = [], FakeSandbox(script)
        verdicts = list(verdicts)

        def check(files, unit):
            log.append("check")
            hit = verdicts.pop(0)
            return {"hit": [b for b in unit["branches"] if b[0] in hit], "miss": [], "audit": [], "pytest": {},
                    "taken_all": [["a.c", h, 0] for h in hit] + [["b.c", 1, 0]]}
        tr = TargetedRunner(self.target, self.build, "sol", "openai", PROTOCOL, self.results, 4, sb,
                            acceptor=Acceptor(log), adapter=FakeAdapter(), creds=self.creds,
                            render=lambda t, env: f"targeted {env['TASK_TARGET_TEST_FILE']} ({t.name})",
                            tools=lambda *a, **k: None, check=check, merge=lambda label: log.append(f"merge {label}"),
                            log=self.log.append, **kw)
        tr.tdir.mkdir(parents=True, exist_ok=True)
        tr.items_path.write_text(json.dumps({"items": items}))
        return tr, sb, log

    def test_units_verdicts_credit_and_records(self):
        items = [item(1, 50, 10), item(2, 5, 300), item(3, 3, 310), item(4, 2, 600)]
        # session 1: f1 alone (50 arms); it takes f4's arms 600-601 too; session 2: f2+f3 bundled
        tr, sb, log = self.targeted(["reached", "reached"], [{10, 11, 600, 601}, {300, 301, 302, 303, 304}], items)
        out = tr.run()
        recs = tr.records()
        self.assertEqual([(r["id"], r["outcome"]) for r in recs],
                         [("a.c__f1", "partial"), ("a.c__f4", "hit-incidental"), ("a.c__f2", "hit"),
                          ("a.c__f3", "miss-no-reason")])
        self.assertEqual(recs[2]["bundle"], "a.c__f2_and1")
        self.assertEqual(log, ["accept", "check", "merge a.c__f1", "accept", "check", "merge a.c__f2_and1"])
        taken = {tuple(x) for x in json.loads(tr.taken_path.read_text())}
        self.assertIn(("b.c", 1, 0), taken)                          # credit from any file (F-52)
        self.assertEqual(out["outcomes"], {"partial": 1, "hit-incidental": 1, "hit": 1, "miss-no-reason": 1})
        self.assertEqual(sb.calls[0]["task"], "targeted test_r0_temp.py (targeted.txt)")
        self.assertEqual(sb.calls[0]["env"]["SWEFUZZ_MAX_CALLS"], "100")       # a round's budget (F-39)

    def test_credit_failing_takes_the_verdict_before_drop_fail(self):
        tr, sb, log = self.targeted(["reached"], [{10}], [item(1, 50, 10)], credit_failing=True)
        tr.run()
        self.assertEqual(log[:2], ["check", "accept"])

    def test_not_run_units_are_skipped_and_three_stop(self):
        items = [item(i, 45, 100 * i) for i in range(1, 6)]
        tr, sb, log = self.targeted(["silent"] * 5, [set()] * 5, items)
        tr.run()
        self.assertEqual(len(sb.calls), 3)
        self.assertEqual(tr.records(), [])                          # not-run: no record, asked again later
        self.assertEqual(len(Path(str(tr.results_path) + ".notrun").read_text().splitlines()), 3)

    def test_provider_records_and_retry_on_another_backend(self):
        items = [item(1, 45, 100), item(2, 45, 300)]
        tr, sb, log = self.targeted(["provider", "reached"], [set(), {300}], items)
        tr.run()
        self.assertEqual([(r["id"], r["outcome"]) for r in tr.records()],
                         [("a.c__f1", "provider"), ("a.c__f2", "partial")])
        tr2, sb2, _ = self.targeted(["reached"], [{100, 101}], items, retry_provider_ended=True)
        tr2.run()
        self.assertEqual(len(sb2.calls), 1)                          # only the provider-ended unit again
        self.assertEqual(tr2.records()[-1]["id"], "a.c__f1")
        self.assertEqual(tr2.records()[-1]["outcome"], "partial")


class GcdaRef(RunnerBase):
    def test_a_binary_of_another_build_is_refused(self):
        """F-56 through the targeted pass: Build.check_gcda_path (job A) refuses a copied build before any session."""
        b = self.tmp / "hold" / "build"
        b.mkdir(parents=True)
        build = Build.at(load("curl-http"), self.tmp / "hold" / "repo", b, None)
        build.measure_binary.parent.mkdir(parents=True, exist_ok=True)
        build.measure_binary.write_bytes(b"\x7fELF\x00/elsewhere/build/obj/a.gcda\x00")
        tr = TargetedRunner(build.target, build, "sol", "openai", PROTOCOL, self.results, 4, FakeSandbox([]),
                            acceptor=Acceptor([]), adapter=FakeAdapter(), creds=self.creds, log=self.log.append)
        with self.assertRaises(RunStopped) as e:
            tr.run()
        self.assertIn("/elsewhere/build/obj", str(e.exception.code))
        build.measure_binary.write_bytes(b"\x7fELF\x00" + str(b / "obj/a.gcda").encode() + b"\x00")
        tr.preflight()                                               # its own build: no refusal


class BuildChangedMarkers(RunnerBase):
    """One rule for both runners (F-12): a session's build_changed marker newer than the build's stamp blocks the run;
    each runner reads its own sessions' markers."""

    def test_each_runner_reads_its_own_markers(self):
        from swefuzz.rounds import RoundRunner
        res = self.tmp / "res"
        for rel in ("rounds/r01/build_changed", "targeted/sessions/u1/build_changed"):
            (res / rel).parent.mkdir(parents=True)
            (res / rel).write_text("changed\n")
        for cls, want in ((RoundRunner, "rounds/r01/build_changed"),
                          (TargetedRunner, "targeted/sessions/u1/build_changed")):
            r = object.__new__(cls)
            r.results, r.build = res, SimpleNamespace(stamp_file=self.tmp / "no-stamp")
            self.assertEqual(r.build_changed_marker(), res / want)
