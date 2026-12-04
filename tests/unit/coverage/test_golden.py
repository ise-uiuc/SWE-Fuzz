"""F-03: the gcov reader rebuilds gcovr 8.6's records byte for byte. golden/ holds the .gcno/.gcda of a tiny C and C++
program built and run once with gcc 11.4 in the pinned image, and the expected reports for those counters: with the
run's .gcda, and again with none (every arm missed, F-09). The reader must write these bytes. Needs gcov 11 (the
pinned image's); no compiler."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from swefuzz.coverage import gcov
from swefuzz.coverage.scorer import CoverageReport

# SWEFUZZ_GOLDEN: another golden dir of the same layout (counters and the reports written for them)
GOLDEN = Path(os.environ.get("SWEFUZZ_GOLDEN") or Path(__file__).resolve().parent / "golden")
GCOV = shutil.which("gcov-11") or (shutil.which("gcov") if shutil.which("gcov") and "11." in os.popen(
    "gcov --version").readline() else None)


@unittest.skipUnless(GCOV, "no gcov 11 (the pinned image's)")
class Golden(unittest.TestCase):
    def setUp(self):
        self.addCleanup((d := tempfile.TemporaryDirectory()).cleanup)
        self.build = Path(d.name) / "build"
        shutil.copytree(GOLDEN / "build", self.build)
        env = mock.patch.dict(os.environ, {"SWEFUZZ_GCOV": GCOV, "SWEFUZZ_GCNO_INDEX": "0"})
        env.start()
        self.addCleanup(env.stop)

    def collect(self, out: Path) -> bytes:
        gcov.collect(self.build, Path("python3"), "src lib", [], out)
        return out.read_bytes()

    def test_the_report_is_the_expected_one_byte_for_byte(self):
        out = self.build.parent / "new.json"
        self.assertEqual(self.collect(out), (GOLDEN / "expected.coverage.json").read_bytes())
        self.assertEqual(list(self.build.rglob("*.gcda")), [])            # collect clears the counters it read
        # and without .gcda: every arm of every .gcno, missed (F-09)
        self.assertEqual(self.collect(out), (GOLDEN / "expected.nodata.coverage.json").read_bytes())

    def test_a_file_list_reads_the_throw_arms_from_the_gcno(self):   # F-02: arm_kinds (a file-list cov_source)
        out = self.build.parent / "new.json"
        gcov.collect(self.build, Path("python3"), "src/main.c lib/nested/classify.c lib/shout.cc", [], out)
        self.assertEqual(out.read_bytes(), (GOLDEN / "expected.files.coverage.json").read_bytes())

    def test_save_writes_collects_bytes(self):
        out = self.build.parent / "new.json"
        rep = CoverageReport(gcov.collect(self.build, Path("python3"), "src lib", [], out))
        rep.save(self.build.parent / "saved.json")
        self.assertEqual((self.build.parent / "saved.json").read_bytes(), out.read_bytes())


if __name__ == "__main__":
    unittest.main()
