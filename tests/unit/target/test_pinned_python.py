"""The pinned CPython (docker/env.lock PYTHON_VERSION, PYTHON_SHA256; uv UV_VERSION, UV_SHA256): `swefuzz setup env`
installs and checks it, target venvs and contained replays are made from it and never from sys.executable, doctor
checks it, and a venv whose interpreter lives in /usr or /usr/local is never mounted over the image's directories."""
import hashlib
import io
import os
import subprocess
import sys
import tarfile
from pathlib import Path
from unittest import mock

from tests.helpers import TmpCase
from swefuzz import env, sandbox
from swefuzz.bugs import replay
from swefuzz.doctor import Doctor
from swefuzz.target import Build, BuildError

from tests.unit.target.test_target import fake

PYTHON_BYTES = b"#!/bin/sh\necho pinned python\n"
UV_BYTES = b"#!/bin/sh\nexit 0\n"


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def uv_tarball(path: Path) -> None:
    with tarfile.open(path, "w:gz") as tf:
        for name, data in (("uv-x86_64-unknown-linux-gnu/uv", UV_BYTES), ("uv-x86_64-unknown-linux-gnu/uvx", b"x")):
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o755
            tf.addfile(info, io.BytesIO(data))


class Install(TmpCase):
    def setUp(self):
        super().setUp()
        self.tc = self.tmp / "tc"
        self.src = self.tmp / "uv.tar.gz"
        uv_tarball(self.src)
        self.lock = {"UV_VERSION": "0.12.23", "UV_SHA256": sha(self.src.read_bytes()), "PYTHON_VERSION": "3.12.14",
                     "PYTHON_SHA256": sha(PYTHON_BYTES)}
        self.fetched, self.ran = [], []

    def fetch(self, url, dst):
        self.fetched.append(url)
        Path(dst).write_bytes(self.src.read_bytes())

    def run_uv(self, argv, env):
        """uv python install: what it leaves in UV_PYTHON_INSTALL_DIR (a CPython build dir per version)."""
        self.ran.append((argv, env["UV_PYTHON_INSTALL_DIR"]))
        b = Path(env["UV_PYTHON_INSTALL_DIR"]) / f"cpython-{argv[3]}-linux-x86_64-gnu" / "bin"
        b.mkdir(parents=True, exist_ok=True)
        (b / "python3.12").write_bytes(PYTHON_BYTES)
        return subprocess.CompletedProcess(argv, 0)

    def test_installs_links_and_checks_both_pins(self):
        py = env.install_python(self.lock, self.tc, fetch=self.fetch, run=self.run_uv)
        self.assertEqual(py, self.tc / "python" / "bin" / "python3.12")
        self.assertEqual(self.fetched, [env.UV_URL.format(v="0.12.23")])
        argv, dist = self.ran[0]
        self.assertEqual(argv, [str(self.tc / "uv-0.12.23" / "uv"), "python", "install", "3.12.14", "--no-bin"])
        self.assertEqual(dist, str(self.tc / "python-dist"))
        self.assertEqual(os.path.realpath(self.tc / "python"),
                         str(self.tc / "python-dist" / "cpython-3.12.14-linux-x86_64-gnu"))
        self.assertEqual((self.tc / "uv-0.12.23" / "uv").read_bytes(), UV_BYTES)
        self.assertEqual(env.python_problems(self.lock, self.tc), [])
        env.install_python(self.lock, self.tc, fetch=self.fetch, run=self.run_uv)       # again: uv is not refetched
        self.assertEqual(len(self.fetched), 1)

    def test_a_uv_tarball_off_its_pin_is_refused(self):
        self.lock["UV_SHA256"] = "0" * 64
        with self.assertRaisesRegex(RuntimeError, "UV_SHA256"):
            env.install_python(self.lock, self.tc, fetch=self.fetch, run=self.run_uv)
        self.assertEqual(self.ran, [])

    def test_an_interpreter_off_its_pin_is_refused(self):
        self.lock["PYTHON_SHA256"] = "0" * 64
        with self.assertRaisesRegex(RuntimeError, "not PYTHON_SHA256"):
            env.install_python(self.lock, self.tc, fetch=self.fetch, run=self.run_uv)

    def test_absent_is_named(self):
        bad = env.python_problems(self.lock, self.tc)
        self.assertEqual(len(bad), 1)
        self.assertIn(f"no {self.tc}/python/bin/python3.12 (swefuzz setup env", bad[0])

    def test_the_lock_pins_the_paper_interpreter(self):
        lk = env.read_lock()
        self.assertEqual((lk["PYTHON_VERSION"], len(lk["PYTHON_SHA256"]), lk["UV_VERSION"]), ("3.12.14", 64, "0.12.23"))
        self.assertEqual(env.pinned_python(lk, self.tc).name, "python3.12")


class BuildUsesIt(TmpCase):
    def test_venvs_come_from_the_pinned_interpreter_not_sys_executable(self):
        tc = self.tmp / "tc"
        with mock.patch.dict(os.environ, {"SWEFUZZ_TOOLCHAIN": str(tc)}):
            b = Build(fake(), self.tmp / "work", None)
        self.assertEqual(b.python, tc / "python" / "bin" / "python3.12")
        self.assertNotEqual(b.python, Path(sys.executable))

    def test_no_venv_without_the_pinned_interpreter(self):
        tc = self.tmp / "tc"
        with mock.patch.dict(os.environ, {"SWEFUZZ_TOOLCHAIN": str(tc)}):
            b = Build(fake(), self.tmp / "work", None)
            b.repo.mkdir(parents=True)
            with mock.patch("subprocess.run") as run, self.assertRaisesRegex(BuildError, "swefuzz setup env"):
                b._venv()
        run.assert_not_called()
        self.assertFalse(b.venv.exists())


def venv_to(root: Path, python: str, home: str | None = None) -> Path:
    v = root / "venv"
    (v / "bin").mkdir(parents=True)
    (v / "bin" / "python").symlink_to(python)
    if home:
        (v / "pyvenv.cfg").write_text(f"home = {home}\n")
    return v


class Homes(TmpCase):
    def test_a_distro_or_local_python_is_refused(self):
        for i, py in enumerate(("/usr/bin/python3.12", "/usr/local/bin/python3.12", "/bin/python3")):
            with self.subTest(py):
                v = venv_to(self.tmp / str(i), py)
                with self.assertRaisesRegex(sandbox.SystemPython, "would be mounted over the image"):
                    sandbox.python_homes(v)

    def test_a_link_name_in_a_system_dir_is_refused(self):
        real = self.tmp / "dist" / "cpython" / "bin"
        real.mkdir(parents=True)
        (real / "python3.12").write_bytes(PYTHON_BYTES)
        v = venv_to(self.tmp, str(real / "python3.12"), home="/usr/local/bin")
        with self.assertRaises(sandbox.SystemPython):
            sandbox.python_homes(v)

    def test_the_pinned_toolchain_home_is_mounted(self):
        real = self.tmp / "dist" / "cpython" / "bin"
        real.mkdir(parents=True)
        (real / "python3.12").write_bytes(PYTHON_BYTES)
        (self.tmp / "python").symlink_to(self.tmp / "dist" / "cpython")
        v = venv_to(self.tmp, str(real / "python3.12"), home=str(self.tmp / "python" / "bin"))
        home = os.path.realpath(self.tmp / "dist" / "cpython")
        self.assertEqual(sandbox.python_homes(v), [(home, home), (home, str(self.tmp / "python"))])

    def test_shadow_rule(self):
        for p in ("/", "/usr", "/usr/", "/usr/local", "/usr/lib/python3", "/opt", "/etc", "/lib64", "/var/lib/x"):
            self.assertTrue(sandbox.shadows_image(p), p)
        for p in ("/opt/python-3.12", "/home/u/.local/share/uv/python/cpython-3.12.14", "/srv/x/toolchain/python",
                  "/tmp/t/python-dist/cpython-3.12.14-linux-x86_64-gnu"):
            self.assertFalse(sandbox.shadows_image(p), p)


class ReplayUsesIt(TmpCase):
    def test_contained_replay_needs_the_pinned_interpreter(self):
        r = replay.Replay(self.tmp / "out", sandbox=mock.Mock())
        with mock.patch.dict(os.environ, {"SWEFUZZ_TOOLCHAIN": str(self.tmp / "tc")}), \
                self.assertRaisesRegex(RuntimeError, "swefuzz setup env"):
            r.base(self.tmp / "rel")
        r.sandbox.target.assert_not_called()

    def test_a_distro_interpreter_is_refused(self):
        (self.tmp / "out").mkdir()
        (self.tmp / "out" / "results.jsonl").write_text("")
        r = replay.Replay(self.tmp / "out", sandbox=mock.Mock(), python="/usr/bin/python3")
        with self.assertRaises(sandbox.SystemPython):
            r.base(self.tmp / "rel")
        r.sandbox.target.assert_not_called()


class DoctorChecksIt(TmpCase):
    def test_absent_and_present(self):
        tc = self.tmp / "tc"
        lines = []
        with mock.patch.dict(os.environ, {"SWEFUZZ_TOOLCHAIN": str(tc)}):
            Doctor(out=lines.append).pins()
        self.assertTrue(lines[0].startswith("FAIL pinned CPython 3.12.14: no "), lines[0])
        lk = env.read_lock()
        b = tc / "python" / "bin"
        b.mkdir(parents=True)
        (b / "python3.12").write_bytes(PYTHON_BYTES)
        lines = []
        with mock.patch.dict(os.environ, {"SWEFUZZ_TOOLCHAIN": str(tc)}), \
                mock.patch.object(env, "read_lock", lambda path=env.LOCK: {**lk, "PYTHON_SHA256": sha(PYTHON_BYTES)}):
            Doctor(out=lines.append).pins()
        self.assertEqual(lines[0], f"PASS pinned CPython 3.12.14: {b / 'python3.12'}")
