"""F-33: a second host user runs the harness on a copy another user owns (group write, not the owner).

Both tests fail without F-33's handling.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
from tests.unit.suite.compat import a


class KeepPriorOtherOwner(unittest.TestCase):
    def test_restore_over_a_file_this_user_does_not_own(self):
        """keep-prior restores the prior file over the model's edit: copystat (chmod, utime) on a file another user
        owns raises EPERM; the restore must write a new file instead."""
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            tests, prior = td / "tests", td / "prior"
            tests.mkdir()
            f = tests / "test_a.py"
            f.write_text("def test_a():\n    assert True\n")
            a.snapshot_agent_tests(tests, prior)
            f.write_text("def test_a():\n    assert 1 == 2\n")      # the model edits the prior test in place
            # the file is the other user's: written over in place it stays theirs (copystat raises), a new one is ours
            theirs = {str(f)}
            real_copyfile, real_copystat = shutil.copyfile, shutil.copystat

            def copyfile(src, dst, **kw):
                if not Path(dst).exists():
                    theirs.discard(str(dst))
                return real_copyfile(src, dst, **kw)

            def copystat(src, dst, **kw):
                if str(dst) in theirs:
                    raise PermissionError(1, "Operation not permitted", str(dst))
                return real_copystat(src, dst, **kw)

            with mock.patch.object(shutil, "copyfile", copyfile), mock.patch.object(shutil, "copystat", copystat):
                a.keep_prior_tests(prior, tests, "2")
            self.assertEqual(f.read_text(), "def test_a():\n    assert True\n")
            self.assertNotIn(str(f), theirs)



if __name__ == "__main__":
    unittest.main()
