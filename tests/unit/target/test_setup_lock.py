"""`swefuzz setup <module>` takes an exclusive lock on work/<module>/setup.lock: two callers started
together never build in one tree, and a caller that waited finds the other's stamp and stops. Build.setup is a fake
here (no git, no docker)."""
import fcntl
import threading
import time
from unittest import mock

from tests.helpers import TmpCase
from swefuzz import cli, env
from swefuzz.target import Build


def stamp(path):
    env.write_stamp(path, {"pkg_sha256": env.read_lock().get("PKG_SHA256"), "image_id": "sha256:test"})


class SetupLock(TmpCase):
    def setUp(self):
        super().setUp()
        self.work = self.tmp / "work"
        self.calls, self.running, self.overlap = [], 0, 0

    def fake_setup(self, build, jobs):
        self.running += 1
        self.overlap = max(self.overlap, self.running)
        self.calls.append(build.hold)
        time.sleep(0.3)
        stamp(build.stamp_file)
        self.running -= 1

    def fake(self):
        return mock.patch.object(Build, "setup", lambda b, jobs: self.fake_setup(b, jobs))

    def setup_cmd(self, rcs):
        rcs.append(cli.main(["setup", "sqlite-planner", "--work", str(self.work)]))

    def test_a_waiting_caller_finds_the_stamp_and_does_not_build(self):
        hold = self.work / "sqlite-planner"
        hold.mkdir(parents=True)
        rcs = []
        with open(hold / "setup.lock", "a") as fh, self.fake():
            fcntl.flock(fh, fcntl.LOCK_EX)               # the first caller, building
            t = threading.Thread(target=self.setup_cmd, args=(rcs,))
            t.start()
            time.sleep(0.5)
            self.assertTrue(t.is_alive(), "the second caller did not wait for the lock")
            self.assertEqual(self.calls, [])
            stamp(hold / "env.stamp")                     # the first caller's build done
            fcntl.flock(fh, fcntl.LOCK_UN)
            t.join(10)
        self.assertEqual(rcs, [0])
        self.assertEqual(self.calls, [], "the second caller built again after the first had stamped")

    def test_two_callers_build_once_never_together(self):
        rcs = []
        with self.fake():
            ts = [threading.Thread(target=self.setup_cmd, args=(rcs,)) for _ in range(2)]
            for t in ts:
                t.start()
            for t in ts:
                t.join(10)
        self.assertEqual(rcs, [0, 0])
        self.assertEqual(self.overlap, 1)
        self.assertEqual(len(self.calls), 1)

    def test_an_explicit_setup_of_a_built_module_builds_again(self):
        hold = self.work / "sqlite-planner"
        hold.mkdir(parents=True)
        stamp(hold / "env.stamp")
        with self.fake():
            self.assertEqual(cli.main(["setup", "sqlite-planner", "--work", str(self.work)]), 0)
        self.assertEqual(self.calls, [hold])
