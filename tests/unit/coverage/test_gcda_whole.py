"""F-10 (swefuzz/coverage/gcda.py shadow, collect): the isolated tree check on a whole program. The F-10 build
instruments every object, so a run writes .gcda in object dirs that no cov_source directory names (FFmpeg links
libavdevice/ beside the scored libavcodec/ and fftools/): such a .gcda is counted as unscored, not refused, and collect
reads only the scored dirs; a .gcda of another compile, one without its .gcno and one outside the build stay refused.
Fixtures only (no compiler, no docker): a module's (file-list) cov_source keeps every stray refused.

    python3.12 -m unittest tests.unit.coverage.test_gcda_whole
"""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
from swefuzz.coverage import gcda

HEAD = b"*41B" + b"STMP"


def obj(build: Path, rel: str, stamp: bytes = HEAD) -> None:
    (build / rel).parent.mkdir(parents=True, exist_ok=True)
    (build / rel).write_bytes(b"oncg" + stamp + b"\0" * 8)
    (build / rel).with_suffix(".c").write_text("int f(void) { return 0; }\n")


def counters(tree: Path, build: Path, rel: str, stamp: bytes = HEAD) -> str:
    g = gcda.prefix_dir(tree, build) / rel
    g.parent.mkdir(parents=True, exist_ok=True)
    g.write_bytes(b"adcg" + stamp + b"\0" * 8)
    return str(g)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gcda-whole-test-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict(os.environ, {"SWEFUZZ_GCNO_INDEX": "0"})
        env.start()
        self.addCleanup(env.stop)
        self.build, self.tree = self.tmp / "build", self.tmp / "tree"
        obj(self.build, "libavcodec/h264dec.gcno")
        obj(self.build, "libavcodec/bsf/null.gcno")
        obj(self.build, "libavdevice/oss.gcno")             # linked into ffmpeg, in no cov_source directory
        self.tree.mkdir()


class WholeProgram(Base):
    def test_unscored_object_dirs_are_counted_not_refused(self):
        a = counters(self.tree, self.build, "libavcodec/h264dec.gcda")
        counters(self.tree, self.build, "libavcodec/bsf/null.gcda")
        u = counters(self.tree, self.build, "libavdevice/oss.gcda")
        info = gcda.shadow(self.build, self.tree, ["libavcodec", "fftools"])
        self.assertEqual((info["stamp_mismatch"], info["gcda_without_gcno"], info["gcda_outside"]), ([], [], []))
        self.assertEqual(info["gcda_unscored"], [u])
        self.assertTrue(Path(a).with_suffix(".gcno").is_symlink())
        self.assertFalse((Path(u).with_suffix(".gcno")).exists())     # not linked: collect does not read it

    def test_collect_reads_the_scored_ones(self):
        counters(self.tree, self.build, "libavcodec/h264dec.gcda")
        counters(self.tree, self.build, "libavdevice/oss.gcda")
        seen = []
        with mock.patch.object(gcda.gcov, "collect",
                               lambda b, *a: seen.append(gcda.gcov._search_paths(b, ["libavcodec"])) or {}):
            _rep, info = gcda.collect(self.build, self.tree, Path(sys.executable), "libavcodec/ fftools/", [],
                                           self.tmp / "out.json")
        self.assertEqual(len(info["gcda_unscored"]), 1)
        self.assertEqual(seen, [[str(gcda.in_tree(self.tree, self.build / "libavcodec")),
                                 str(gcda.in_tree(self.tree, self.build / "libavcodec" / "bsf"))]])

    def test_still_refused(self):
        obj(self.build, "libavdevice/v4l2.gcno")
        stale = counters(self.tree, self.build, "libavdevice/v4l2.gcda", b"*41B" + b"OTHR")   # another compile's
        orphan = counters(self.tree, self.build, "libavdevice/gone.gcda")                    # no .gcno in the build
        other = self.tmp / "tree" / "elsewhere" / "x.gcda"                                     # not under the build
        other.parent.mkdir(parents=True)
        other.write_bytes(b"adcg" + HEAD + b"\0" * 8)
        info = gcda.shadow(self.build, self.tree, ["libavcodec"])
        self.assertEqual(sorted(info["gcda_outside"]), sorted([stale, orphan, str(other)]))
        self.assertNotIn("gcda_unscored", info)
        with mock.patch.object(gcda.gcov, "collect", lambda *a: {}), \
                self.assertRaises(gcda.TreeProblem):
            gcda.collect(self.build, self.tree, Path(sys.executable), "libavcodec/", [], self.tmp / "o.json")


class Module(Base):
    def test_a_file_list_refuses_as_before(self):
        """A module's cov_source (files): the record has no unscored list, the stray is refused."""
        counters(self.tree, self.build, "libavcodec/h264dec.gcda")
        u = counters(self.tree, self.build, "libavdevice/oss.gcda")
        info = gcda.shadow(self.build, self.tree, ["libavcodec/h264dec.c"])
        self.assertEqual(info, {"gcno_links": 2, "gcda": 1, "stamp_mismatch": [], "gcda_without_gcno": [],
                                "gcda_outside": [u]})



if __name__ == "__main__":
    unittest.main()
