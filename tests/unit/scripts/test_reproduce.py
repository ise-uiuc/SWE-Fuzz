"""scripts/reproduce_*.sh: without their data they say what is missing (no traceback); on fixtures they print their
table; on the shipped data they print the paper's Tables 2, 4 (traditional fuzzers), 5 (coverage), 6 and 7. They run
under ${PYTHON:-python3.12} (python3 is 3.10 on Ubuntu 22.04)."""
import gzip
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data"

# rows of the paper's tables
TABLE2_ALL12 = "| All 12 | 64.8 | 58.2 | 53.3 | 52.9 | 74.2 | 76.3 | 85.5 |"
TABLE2_SQLITE = "| SQLite | 96.0 | 81.8 | 84.4 | 69.4 | 97.0 | 97.1 | 98.8 |"
TABLE2_CLI_ALL12 = "| All 12 | 59.2 | 57.6 | 53.3 | 52.7 | 72.4 |"           # the RQ1 text's command-line values
TABLE4_AFL = "| AFL++ | 59.1 | 65.8 | 84.4 | 24.5 | 72.1 | 39.5 | 54.9 |"
TABLE4_SPEC = "| Specialized fuzzer | 56.4 | 59.5 | 69.4 | 25.3 | 70.9 | 43.5 | 52.2 |"
TABLE4_SOL = "| SWE-Fuzz (Sol), rounds | 70.4 | 72.8 | 97.1 | 65.8 | 76.3 | 80.3 | 74.1 |"
TABLE4_SOL_TGT = "| SWE-Fuzz (Sol), + targeted | 80.5 | 82.4 | 98.8 | 80.6 | 78.7 | 87.9 | 83.3 |"
TABLE6_ALL6 = "| All 6 | 2,525,120 | 164 | 47.3 | 40.4 | 51.8 | 65.5 |"
TABLE6_FFMPEG = "| FFmpeg | 464,062 | 49 | 45.9 | 52.9 | 63.7 | 71.0 |"
TABLE6_SQLITE = "| SQLite | 52,060 | 8 | 81.9 | 51.3 | 83.7 | 85.8 |"
TABLE7_ALL25 = "| All 25 | | | 21,047k | 339 | 126 | 120 | 96 |"
TABLE7_LLVM = "| **LLVM** | compiler | llc, opt | 2,654k | 87 | 26 | 24 | 14 |"


def cov(taken: dict, missed: dict) -> dict:
    files = sorted(set(taken) | set(missed))
    return {"files": {f: {"executed_branches": taken.get(f, []), "missing_branches": missed.get(f, [])} for f in files}}


class Reproduce(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="reproduce-", dir=os.environ.get("TMPDIR")))
        self.addCleanup(subprocess.run, ["rm", "-rf", str(self.tmp)])

    def run_script(self, name, *args, python=sys.executable):
        env = {**os.environ, "PYTHON": python}
        return subprocess.run(["bash", str(ROOT / "scripts" / name), *args], env=env, capture_output=True, text=True)

    def test_missing_data_is_named(self):
        for name, arg in (("reproduce_rq4.sh", "keys.tsv.gz"), ("reproduce_rq1.sh", "rq1"),
                          ("reproduce_rq5.sh", "bugs.csv"), ("reproduce_rq3.sh", "data")):
            with self.subTest(name):
                r = self.run_script(name, str(self.tmp / arg))
                self.assertEqual(r.returncode, 1)
                self.assertIn(f"{name}: no {self.tmp / arg}", r.stderr)
                self.assertIn("data/MANIFEST.md", r.stderr)
                self.assertNotIn("Traceback", r.stderr)

    def test_the_interpreter_is_python_else_python312_else_python3(self):
        for name in ("reproduce_rq4.sh", "reproduce_rq1.sh", "reproduce_rq5.sh", "reproduce_rq3.sh"):
            text = (ROOT / "scripts" / name).read_text()
            self.assertIn('PY=${PYTHON:-$(command -v python3.12 || command -v python3)}', text, name)
            self.assertIn("sys.version_info < (3, 10)", text, name)      # Python >= 3.10, or a clear stop
            self.assertNotRegex(text, r"exec python3 ", name)

    def write_gz(self, path: Path, doc) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(gzip.compress(json.dumps(doc).encode()))

    def test_rq1_on_fixtures(self):
        m = self.tmp / "rq1" / "toy"
        arms = {"a.c": [[1, 0], [1, 1], [2, 0], [2, 1]]}
        def part(took):                                          # noqa: E306
            return cov({"a.c": took}, {"a.c": [x for x in arms["a.c"] if x not in took]})
        self.write_gz(m / "developer.coverage.json.gz", part([[1, 0], [2, 0]]))      # the whole suite, own entry
        self.write_gz(m / "developer.cli.coverage.json.gz", part([[1, 0]]))
        self.write_gz(m / "aflpp.t1.coverage.json.gz", part([[1, 1]]))
        self.write_gz(m / "fuzzer.t1.coverage.json.gz", part([]))
        (m / "rounds.coverage.json").write_text(json.dumps(part([[2, 1]])))     # not gzipped: also read
        self.write_gz(m / "targeted.taken.json.gz", [["a.c", 1, 1], ["b.c", 9, 0]])  # b.c is not the module's
        r = self.run_script("reproduce_rq1.sh", str(self.tmp / "rq1"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("| toy | 50.0 | -- | 25.0 | 0.0 | 75.0 | 25.0 | 50.0 |", r.stdout)      # all entries
        self.assertIn("| toy | 25.0 | -- | 25.0 | 0.0 | 50.0 |", r.stdout)                     # command line only
        self.assertIn("reaches 1 branches that no baseline reaches, and the baselines together reach 1 that it misses",
                      r.stdout)

    def test_rq1_refuses_a_file_of_another_build(self):
        m = self.tmp / "rq1" / "toy"
        self.write_gz(m / "developer.coverage.json.gz", cov({"a.c": [[1, 0]]}, {"a.c": [[1, 1]]}))
        self.write_gz(m / "rounds.coverage.json.gz", cov({"a.c": [[1, 0]]}, {"a.c": [[1, 1], [3, 0]]}))
        r = self.run_script("reproduce_rq1.sh", str(self.tmp / "rq1"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("refused: toy/rounds: 3 arms, not the module's 2", r.stderr)

    def test_rq3_on_fixtures(self):
        d = self.tmp / "data"
        full = cov({"a.c": [[1, 0]]}, {"a.c": [[1, 1]]})
        self.write_gz(d / "rq1" / "gcc-vect" / "developer.coverage.json.gz", full)
        self.write_gz(d / "rq1" / "gcc-vect" / "rounds.coverage.json.gz", cov({"a.c": [[1, 0], [1, 1]]}, {}))
        self.write_gz(d / "rq3" / "opus" / "gcc-vect.coverage.json.gz", full)
        self.write_gz(d / "rq3" / "luna" / "gcc-vect.coverage.json.gz", cov({}, {"a.c": [[1, 0], [1, 1], [2, 0]]}))
        r = self.run_script("reproduce_rq3.sh", str(d))
        self.assertEqual(r.returncode, 1)                       # luna's file has another arm set
        self.assertIn("| Sol | 100.0 | -- | -- | -- | -- | -- | -- |", r.stdout)
        self.assertIn("| Opus | 50.0 | -- |", r.stdout)
        self.assertIn("refused: luna/gcc-vect: 3 arms, not the module's 2", r.stderr)

    def test_whole_table_on_fixtures(self):
        keys, base = self.tmp / "keys.tsv.gz", self.tmp / "base.tsv.gz"
        with gzip.open(keys, "wt") as f:
            f.write("#P\ttoy\tU=4\tunion=2\thuman=1\thcli=1\tmodules=2\n"
                    + "".join(f"A\ttoy\ta.c\t{l}\t0\n" for l in range(1, 5))
                    + "U\ttoy\ta.c\t1\t0\nU\ttoy\ta.c\t2\t0\nH\ttoy\ta.c\t3\t0\n")
        with gzip.open(base, "wt") as f:
            f.write("#B\ttoy\tarms=4\thcli=1\twhole=2\tcorpus=1\tharness=1\tinproc=-1\n"
                    "H\ttoy\ta.c\t3\t0\nW\ttoy\ta.c\t3\t0\nW\ttoy\ta.c\t4\t0\nC\ttoy\ta.c\t1\t0\nO\ttoy\ta.c\t2\t0\n")
        r = self.run_script("reproduce_rq4.sh", str(keys), str(base))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("| toy | 4 | 2 | 50.0 | 50.0 | 100.0 | 50.0 |", r.stdout)            # all entries
        self.assertIn("toy developer tests 25.0, both combined 50.0", r.stdout)              # command line only
        self.assertIn("Only SWE-Fuzz reaches 0 branches; only the developer tests or the corpus reach 2 (on the 4 "
                      "branches", r.stdout)
        with gzip.open(base, "wt") as f:                          # a header that disagrees with its lines
            f.write("#B\ttoy\tarms=4\thcli=2\twhole=0\tcorpus=-1\nH\ttoy\ta.c\t3\t0\n")
        r = self.run_script("reproduce_rq4.sh", str(keys), str(base))
        self.assertEqual(r.returncode, 1)
        self.assertIn("MISMATCH toy: baselines header hcli=2 but 1 H keys", r.stdout)

    def test_rq5_on_fixtures(self):
        csv = self.tmp / "bugs.csv"
        csv.write_text("bug,program,repository,kind,stages,discarded_only,evidence,report,status\n"
                       "1,Toy,t/t,crash or ICE,RF+RTE,false,our report,https://example.org/1,confirmed\n"
                       "2,Toy,t/t,hang,TTE,true,\"latest, no upstream issue\",,\n"
                       "3,Other,o/o,wrong result,,,our report,https://example.org/2,fixed\n")
        reports = self.tmp / "reports.csv"
        reports.write_text("program,repository,tracker,report,url,title,status,fix,bug\n"
                           "Toy,t/t,GitHub,#1,https://example.org/1,x,confirmed,,1\n"
                           "Other,o/o,GitHub,#2,https://example.org/2,y,fixed,,3\n")
        programs = self.tmp / "programs.csv"
        programs.write_text("program,repository,domain,command,commit,code_lines,table1\n"
                            "Toy,t/t,toys,toy,0000,1600,yes\nOther,o/o,other,\"o1, o2\",1111,400,no\n")
        r = self.run_script("reproduce_rq5.sh", str(csv), str(reports), str(programs))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("| **Toy** | toys | toy | 2k | 2 | 1 | 1 | 0 |", r.stdout)
        self.assertIn("| Other | other | o1, o2 | 0k | 1 | 1 | 1 | 1 |", r.stdout)
        self.assertIn("| All 2 | | | 2k | 3 | 2 | 2 | 1 |", r.stdout)
        self.assertIn("only in runs the agents discarded: 1 of the 3 bugs\n", r.stdout)
        self.assertIn("previously unknown: 3\n", r.stdout)
        self.assertIn("reports: 2, confirmed 2, fixed 1, still open 0", r.stdout)


@unittest.skipUnless((DATA / "rq1" / "modules.json").is_file(), "data/rq1 is not in this tree")
class ShippedRQ1(unittest.TestCase):
    def test_the_papers_table2_table4_figures(self):
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "rq1_table.py")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        for row in (TABLE2_ALL12, TABLE2_SQLITE, TABLE2_CLI_ALL12, TABLE4_AFL, TABLE4_SPEC, TABLE4_SOL, TABLE4_SOL_TGT):
            self.assertIn(row, r.stdout)
        self.assertIn("SQLite Specialized fuzzer: 69.35, 67.40, 57.42, 62.78, 59.80; mean 63.4, sd 5.01", r.stdout)
        self.assertIn("reaches 21,652 branches that no baseline reaches, and the baselines together reach 214", r.stdout)
        self.assertIn("| GCC | 2,947 | 44 |", r.stdout)
        self.assertIn("| All 12 | 21,652 | 214 |", r.stdout)
        self.assertIn("Even when everything the baselines run is counted, 19,518 of the 21,652 stay out", r.stdout)
        for region in ("SWE-Fuzz and developer tests: 15,862", "SWE-Fuzz and fuzzers: 21,284", "all three: 80,512",
                       "developer tests only: 50", "fuzzers only: 114", "developer tests and fuzzers: 50",
                       "neither: 23,317"):
            self.assertIn(region, r.stdout)                                     # Figure 5


@unittest.skipUnless((DATA / "whole" / "baselines.keys.tsv.gz").is_file()
                     and (DATA / "whole" / "union-r3.keys.tsv.gz").is_file(), "data/whole is not in this tree")
class ShippedTable6(unittest.TestCase):
    def test_the_papers_table6(self):
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "whole_table.py")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for row in (TABLE6_ALL6, TABLE6_FFMPEG, TABLE6_SQLITE):
            self.assertIn(row, r.stdout)
        self.assertIn("OpenSSL developer tests 39.6, both combined 41.8", r.stdout)       # RQ4 text, command line
        self.assertIn("both combined 49.3.", r.stdout)
        self.assertIn("Only SWE-Fuzz reaches 458,611 branches; only the developer tests or the corpus reach 113,876 "
                      "(on the 2,525,068 branches both builds have).", r.stdout)       # RQ4 text
        self.assertNotIn("MISMATCH", r.stdout)


@unittest.skipUnless((DATA / "rq3").is_dir() and (DATA / "rq1").is_dir(), "data/rq3 is not in this tree")
class ShippedTable5(unittest.TestCase):
    def test_the_papers_coverage_column(self):
        r = subprocess.run(["bash", str(ROOT / "scripts" / "reproduce_rq3.sh")], capture_output=True, text=True,
                           env={**os.environ, "PYTHON": sys.executable})
        self.assertEqual(r.returncode, 0, r.stderr)
        got = {line.split(" | ")[0].lstrip("| "): line.rsplit(" | ", 1)[1].rstrip(" |")
               for line in r.stdout.splitlines()[3:]}
        self.assertEqual(got, {"Sol": "74.1", "Opus": "74.1", "Sonnet": "73.6", "Kimi": "60.3",
                               "MiniMax": "57.7", "Grok": "52.3", "GLM": "47.3", "Luna": "39.2"})


@unittest.skipUnless((DATA / "bugs.csv").is_file() and (DATA / "bug-reports.csv").is_file(), "no bug lists")
class ShippedTable7(unittest.TestCase):
    def test_the_papers_table7(self):
        r = subprocess.run(["bash", str(ROOT / "scripts" / "reproduce_rq5.sh")], capture_output=True, text=True,
                           env={**os.environ, "PYTHON": sys.executable})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(TABLE7_ALL25, r.stdout)
        self.assertIn(TABLE7_LLVM, r.stdout)
        self.assertIn("kinds: crash or ICE 157, wrong result 81, assertion only 35, undecided 28, sanitizer only 21, "
                      "hang 17", r.stdout)
        self.assertIn("only in runs the agents discarded: 216 of the 339 bugs\n", r.stdout)
        self.assertIn("previously unknown: 339\n", r.stdout)
        self.assertIn("reports: 126, confirmed 120, fixed 96, still open 6", r.stdout)


if __name__ == "__main__":
    unittest.main()
