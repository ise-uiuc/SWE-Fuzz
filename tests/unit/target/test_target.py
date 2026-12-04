"""Target.load of the 12 module confs gives the expected values (fixtures/load_target.json, README);
lint; Build's filter flag (F-10), atomic developer-test copy (F-16), stale ceiling (F-13), foreign build path (F-56)."""
import json
import os
import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from swefuzz.target import (TARGETS_DIR, Build, BuildError, CeilingMissing, ConfError, StampMismatch, Target,
                            build_snapshot, load)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "load_target.json"
MODULES = ("sqlite-planner", "curl-http", "gcc-vect", "llvm-dag", "cpython-frontend", "php-jit", "openssl-x509",
           "git-pack", "ffmpeg-h264", "imagemagick-coders", "wireshark-tls", "nginx-http")
FIELDS = {"TARGET_URL": "url", "TARGET_COMMIT": "commit", "TARGET_CLI": "cli", "TARGET_EXTRAS": "extras",
          "TARGET_COV_SOURCE": "cov_source", "TARGET_COV_OMIT": "cov_omit", "TARGET_UPSTREAM_TESTS": "upstream_tests",
          "TARGET_UPSTREAM_CMD": "upstream_cmd", "TARGET_CLI_BINS": "cli_bins", "TARGET_LANG": "lang",
          "TARGET_BUILD": "build", "TARGET_BINARY": "binary", "TARGET_SUBMODULES": "submodules",
          "TARGET_SHALLOW": "shallow", "TARGET_CLI_ENV": "cli_env", "TARGET_SLICE": "slice",
          "TARGET_SESSION_MEMORY": "session_memory", "TARGET_TEST_MEMORY": "test_memory"}
ORACLE = {"conf_oracle_build": "build", "conf_oracle_bin": "bin", "conf_oracle_env": "env", "conf_oracle_args": "args",
          "conf_oracle_desc": "desc"}


def tmp(t) -> Path:
    t.addCleanup((d := tempfile.TemporaryDirectory()).cleanup)
    return Path(d.name)


class Load(unittest.TestCase):
    def test_the_twelve_confs_give_load_targets_values(self):
        want = json.loads(FIXTURE.read_text())["targets"]
        self.assertEqual(sorted(want), sorted(MODULES))
        self.assertEqual(sorted(p.stem for p in TARGETS_DIR.glob("*.conf")), sorted(MODULES))
        for m in MODULES:
            with self.subTest(m):
                t = load(m)
                for k, f in FIELDS.items():
                    self.assertEqual(getattr(t, f), want[m][k], f)
                for k, f in ORACLE.items():
                    self.assertEqual(getattr(t.oracle, f), want[m][k], f)
                self.assertEqual(t.oracle.args_at, want[m]["conf_oracle_args_at"] or "end")
                self.assertEqual(t.lint(), [])

    def test_cli_bins_where_the_paper_had_a_cli_copy(self):
        with_bins = {m for m in MODULES if load(m).cli_bins}
        self.assertEqual(with_bins, {"cpython-frontend", "curl-http", "ffmpeg-h264", "gcc-vect", "git-pack",
                                     "imagemagick-coders", "openssl-x509", "wireshark-tls"})

    def test_only_cpython_asks_for_the_atomic_developer_copy(self):   # F-16
        self.assertEqual({m for m in MODULES if load(m).developer_profile_update}, {"cpython-frontend"})

    def test_shell_text_reaches_the_value_as_bash_reads_it(self):
        c = tmp(self) / "t.conf"
        c.write_text("url=u\ncommit=c\ncli=x\nlang=c\nbinary=x\ncov_source='a.c'\n"
                     "build=\"make CFLAGS=\\\"-g \\${COV_CFLAGS:-}\\\" && echo \\$PWD\"\nupstream_cmd='timeout 9 make check; true'\n")
        t = Target.load(c)
        self.assertEqual(t.build, 'make CFLAGS="-g ${COV_CFLAGS:-}" && echo $PWD')
        self.assertEqual(t.upstream_cmd, "timeout 9 make check; true")

    def test_incomplete_and_unknown(self):
        c = tmp(self) / "t.conf"
        c.write_text("url=u\ncommit=c\ncli=x\nlang=c\n")
        with self.assertRaisesRegex(ConfError, "missing cov_source"):
            Target.load(c)
        c.write_text("url=u\ncommit=c\ncli=x\nlang=c\nbinary=x\nbuild=make\ncov_source=a.c\nfuzz_args=x\n"
                     "upstream_cmd='ls | xargs -n1 ./t'\ntest_memory=lots\n")
        bad = Target.load(c).lint()
        self.assertEqual(len(bad), 3, bad)
        self.assertIn("unknown key fuzz_args", bad[0])
        self.assertIn("F-14", bad[1])

    def test_a_module_of_a_whole_program(self):
        t = load("sqlite-planner").module("sf01", ["src/where.c", "src/select.c"], "the planner")
        self.assertEqual((t.name, t.cov_source, t.slice, t.build), ("sqlite-planner-sf01", "src/where.c src/select.c",
                                                                     "the planner", load("sqlite-planner").build))


def fake(source="src/a.c", **kw):
    t = mock.Mock(cov_source=source, binary="bin/prog", **{"developer_profile_update": "", **kw})
    t.name = "t"
    return t


class BuildRules(unittest.TestCase):
    def test_the_filter_flag(self):   # F-10: a file list filters byte for byte as before; a directory not at all
        w = tmp(self)
        b = Build(fake("src/a.c lib/b.c"), w, None)
        b.repo.mkdir(parents=True)
        root = re.sub(r"[.\[*^$()+?{|]", lambda m: "\\" + m.group(0), os.path.realpath(b.build_dir))   # as a regex
        self.assertEqual(b.cov_flags(), f"--coverage -O0 -g -fprofile-filter-files='(^|^{root}/)src/a\\.c;"
                                        f"(^|^{root}/)lib/b\\.c'")
        (b.repo / "src").mkdir()
        self.assertEqual(Build(fake("src"), w, None).cov_flags(), "--coverage -O0 -g")
        self.assertEqual(Build(fake("."), w, None).cov_flags(), "--coverage -O0 -g")

    def test_the_developer_line_of_an_atomic_conf_has_its_own_copy(self):   # F-16
        w = tmp(self)
        b = Build(fake("src", developer_profile_update="atomic"), w, None)
        hb = b.developer_build()
        self.assertIsNot(hb, b)
        self.assertEqual((hb.repo, hb.build_dir), (b.repo, w / "t-ha" / "build"))
        self.assertTrue(hb.cov_flags().endswith(" -fprofile-update=atomic"))
        self.assertFalse(b.cov_flags().endswith("atomic"))
        self.assertIs(Build(fake("src"), w, None).developer_build().__class__, Build)

    def test_a_ceiling_missing_or_older_than_the_build_stops(self):   # F-13
        b = Build(fake(), tmp(self), None)
        b.hold.mkdir(parents=True)
        with self.assertRaisesRegex(CeilingMissing, "no developer-test ceiling"):
            b.check_ceiling()
        b.developer_dir.mkdir()
        (m := b.developer_dir / "upstream.metrics.json").write_text("{}")
        b.stamp_file.write_text("{}")
        old = time.time() - 100
        os.utime(m, (old, old))
        with self.assertRaisesRegex(CeilingMissing, "predates the build"):
            b.check_ceiling()
        os.utime(m, None)
        self.assertEqual(b.check_ceiling(), m)

    def test_a_stamp_of_another_environment_stops(self):   # F-04
        b = Build(fake(), tmp(self), None)
        b.hold.mkdir(parents=True)
        with self.assertRaisesRegex(StampMismatch, "no build stamp"):
            b.check_stamp()
        b.stamp_file.write_text(json.dumps({"env_name": "e0", "pkg_sha256": "x"}))
        with self.assertRaisesRegex(StampMismatch, "from environment e0"):
            b.check_stamp()

    def test_a_binary_writing_into_another_build_is_refused(self):   # F-56
        w = tmp(self)
        b = Build(fake(), w, None)
        b.build_dir.joinpath("bin").mkdir(parents=True)
        b.measure_binary.write_bytes(b"\x7fELF\0\0" + f"{b.build_dir}/src/a.gcda\0".encode())
        b.check_gcda_path()                                                   # its own tree
        b.measure_binary.write_bytes(b"\x7fELF\0\0/elsewhere/work/t/build/src/a.gcda\0more")
        with self.assertRaisesRegex(BuildError, "writes .gcda under /elsewhere/work/t/build/src"):
            b.check_gcda_path()
        link = w / "via"
        link.symlink_to(b.build_dir)
        b2 = Build.at(fake(), w / "repo", link, None)                         # reached through a link: its real path
        b.measure_binary.write_bytes(f"{os.path.realpath(b.build_dir)}/src/a.gcda\0".encode())
        b2.check_gcda_path()

    def test_the_snapshot_ignores_counters_and_the_lock(self):   # F-12
        d = tmp(self)
        (d / "x.o").write_bytes(b"1")
        before = build_snapshot(d)
        (d / "x.gcda").write_bytes(b"1")
        (d / ".measure.lock").write_bytes(b"")
        self.assertEqual(build_snapshot(d), before)
        (d / "x.o").write_bytes(b"22")
        self.assertNotEqual(build_snapshot(d), before)


if __name__ == "__main__":
    unittest.main()
