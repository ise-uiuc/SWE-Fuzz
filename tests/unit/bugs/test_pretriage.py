"""Pretriage (the pretriage parts of test_multisrc.py): every family queued with --queue-max 0 (F-69), failures
counted by origin, a seen cluster kept but not queued, and a signature without detail split by the failure site of
its replay row (F-64)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.unit.bugs import fakes
from swefuzz.bugs import replay as rg
from swefuzz.bugs.failsite import SITE_V, failure_site
from swefuzz.bugs.pretriage import Pretriage

ROOT = Path(__file__).resolve().parents[3]
FIX = ROOT / "tests" / "golden" / "pretriage" / "fixture"


def pretriage(results: Path, workdir: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "swefuzz.bugs.pretriage", "--results", str(results), "--workdir",
                           str(workdir), "--oracle", "/chk/tool", "--jobs", "1", "--template", str(FIX / "template.md"),
                           "--no-known", *args], capture_output=True, text=True, cwd=ROOT, env=fakes.child_env())


class Origins(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp(dir=os.environ.get("TMPDIR")))
        self.addCleanup(shutil.rmtree, self.t, True)
        shutil.copytree(FIX, self.t / "p")
        self.res = self.t / "p/results.jsonl"
        self.res.write_text(self.res.read_text().replace("@F@", str(self.t / "p")))

    def test_queue_max_zero_queues_every_family(self):
        got = {}
        for cap in ("1", "0"):
            w = self.t / f"w{cap}"
            p = pretriage(self.res, w, "--allow-missing", "--queue-max", cap)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            got[cap] = len(list(w.glob("queue/*/meta.json")))
        self.assertEqual(got["1"], 1)
        self.assertEqual(got["0"], 8)

    def test_the_finders_defaults(self):
        """Pretriage (the class) queues every family and counts origins."""
        q = Path(Pretriage(self.res, self.t / "w", "/chk/tool", template=FIX / "template.md", allow_missing=True,
                           jobs=1).run())
        metas = [json.loads(m.read_text()) for m in sorted(q.glob("*/meta.json"))]
        self.assertEqual(len(metas), 8)
        for m in metas:
            self.assertEqual(sum(m["origins"].values()), m["n"], m)
        orig = {k for m in metas for k in m["origins"]}
        self.assertIn("tests/test_a.py", orig)
        self.assertIn("suites/beta", orig)                    # a record without a test: its corpus dir

    def test_more_than_150_families_all_queued(self):
        """F-69: the finder's pretriage queues every family, not only the top 150."""
        rows = [{"rec": str(self.t / "c" / f"r{i}"), "argv": ["-x"], "stdin": None, "key": f"k{i}", "test": "",
                 "rc": -6, "err": "", "sig": f"ASSERT: check {'v' * (i % 7)}{i:03d}x failed @ f{i}.c"}
                for i in range(160)]
        (self.t / "many.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        q = Path(Pretriage(self.t / "many.jsonl", self.t / "w", "/chk/tool", template=FIX / "template.md", jobs=1).run())
        self.assertEqual(len(list(q.glob("*/meta.json"))), 160)

    def test_without_origins_none_is_counted(self):
        p = pretriage(self.res, self.t / "w", "--allow-missing")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse([m for m in (self.t / "w").glob("queue/*/meta.json") if "origins" in json.loads(m.read_text())])

    def test_a_missing_input_stops_it(self):
        with self.assertRaisesRegex(RuntimeError, "1 of 10 failures have no input file"):
            Pretriage(self.res, self.t / "w", "/chk/tool", template=FIX / "template.md", jobs=1).run()

    def test_seen_clusters_are_kept_but_not_queued(self):
        base = self.t / "base"
        p = pretriage(self.res, base, "--allow-missing", "--queue-max", "0")
        self.assertEqual(p.returncode, 0, p.stderr)
        rows = [json.loads(x) for x in self.res.read_text().splitlines()]
        keep = [r for r in rows if r["sig"].startswith(("ASSERT", "TIMEOUT"))]
        new = dict(keep[0], sig="CRASH(rc=-11): Other::visit", rc=-11, key="new")
        (self.t / "addon.jsonl").write_text("".join(json.dumps(r) + "\n" for r in keep + [new]))
        w = self.t / "addon"
        p = pretriage(self.t / "addon.jsonl", w, "--allow-missing", "--queue-max", "0", "--origins", "--seen", str(base))
        self.assertEqual(p.returncode, 0, p.stderr)
        got = {c["sig"]: c for c in map(json.loads, (w / "queue/clusters.jsonl").open())}
        self.assertEqual(sorted(c["seen"].split("/")[0] for c in got.values() if c.get("seen")), ["base", "base"])
        self.assertNotIn("dir", got["ASSERT: w != N @ V3Width.cpp"])
        self.assertEqual([c["dir"] for c in got.values() if not c.get("seen")], ["001-crash-other-visit"])
        self.assertTrue(p.stdout.rstrip().endswith(" seen=2"), p.stdout)


class NoDetail(unittest.TestCase):
    """F-64: a signature with no detail ("CRASH(rc=-6): ?": LLVM ERROR, UNREACHABLE, a plain segfault) takes the root
    key of its replay row's failure site, so two different aborts are two clusters; one with detail does not."""

    def clusters(self, cases):
        """cases: (rc, stderr) each, one replay row as the replay signs it -> clusters.jsonl rows (key, n)."""
        t = Path(tempfile.mkdtemp(dir=os.environ.get("TMPDIR")))
        self.addCleanup(shutil.rmtree, t, True)
        rows = []
        for k, (rc, err) in enumerate(cases):
            rec = t / "corpus" / "s" / f"r{k}"
            rec.mkdir(parents=True)
            (rec / "in.ll").write_text(f"; input {k}\n")
            rows.append({"rec": str(rec), "argv": ["-mtriple=x86_64", str(rec / "in.ll")], "stdin": None,
                         "key": f"k{k}", "test": f"tests/test_a.py::t{k}", "rc": rc, "err": err,
                         "sig": rg.signature(rc, err), "site": failure_site(err + "\n"), "site_v": SITE_V})
        (t / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        p = pretriage(t / "results.jsonl", t / "w", "--queue-max", "0")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return sorted((c["key"], c["n"]) for c in map(json.loads, (t / "w/queue/clusters.jsonl").open()))

    SPLIT = "LLVM ERROR: Do not know how to split the result of this operator!\nPLEASE submit a bug report\nStack dump:\n"
    SELECT = "LLVM ERROR: Cannot select: intrinsic %llvm.x86.aesni.aesenc\nPLEASE submit a bug report\nStack dump:\n"

    def test_two_different_aborts_are_two_clusters(self):
        got = self.clusters([(-6, self.SPLIT), (-6, self.SELECT)])
        self.assertEqual([k[0] for k, _ in got], ["CRASH(rc=-N): ?"] * 2)
        self.assertEqual([(k[4], n) for k, n in got],
                         [("msg:fatal: cannot select: intrinsic %llvm.x86.aesni.aesenc", 1),
                          ("msg:fatal: do not know how to split the result of this operator!", 1)])

    def test_one_root_key_is_one_cluster(self):
        got = self.clusters([(-6, self.SPLIT), (-6, self.SPLIT),
                             (-6, "t12: i64 = vscale\nUNREACHABLE executed at /src/llvm/lib/X.cpp:10!\n"),
                             (-6, "t7: i64 = vscale\nUNREACHABLE executed at /src/llvm/lib/X.cpp:12!\n")])
        self.assertEqual([n for _, n in got], [2, 2], got)

    def test_a_constants_sign_is_one_cause(self):
        sel = "LLVM ERROR: Cannot select: {}\nPLEASE submit a bug report\nStack dump:\n"
        got = self.clusters([(-6, sel.format("t13: i64 = vscale Constant:i64<16>")),
                             (-6, sel.format("t18: i64 = vscale Constant:i64<-8>")),
                             (-6, sel.format("t20: i32 = vscale Constant:i32<4>"))])
        self.assertEqual(sorted(n for _, n in got), [1, 2], got)

    def test_a_signature_with_detail_keeps_its_one_cluster(self):
        frame = "#0 0x55 in foo::bar() /src/a.cc:3\n"
        got = self.clusters([(-11, frame + "LLVM ERROR: one\n"), (-11, frame + "LLVM ERROR: two\n"),
                             (-11, ""), (-11, "")])
        self.assertEqual(got, [(["CRASH(rc=-N): ?", "", "valid", "", ""], 2),
                               (["CRASH(rc=-N): foo::bar() @ a.cc", "", "valid", "", ""], 2)])

    def test_a_positive_exit_is_diag_not_a_crash(self):
        """F-64 (positive exit codes are DIAG): ffmpeg's AVERROR exit is an unsure diagnostic, not a valid crash."""
        got = self.clusters([(183, "Error opening input files: Invalid data found when processing input\n")])
        self.assertEqual([k[2:4] for k, _ in got], [["unsure", "diag"]])


if __name__ == "__main__":
    unittest.main()
