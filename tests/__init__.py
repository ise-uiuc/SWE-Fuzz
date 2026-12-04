"""The test suite. Everything the tests and the code under test put in the temp dir goes into one fresh directory
under $TMPDIR, removed when the test run ends (several of the code's own caches live in the temp dir)."""
import atexit
import os
import shutil
import subprocess
import tempfile

_TMP = tempfile.mkdtemp(prefix="swefuzz-tests-")
os.environ["TMPDIR"] = _TMP
tempfile.tempdir = None                 # gettempdir() reads TMPDIR again


def _cleanup() -> None:
    subprocess.run(["chmod", "-R", "u+w", _TMP], capture_output=True)     # some tests make trees read-only
    shutil.rmtree(_TMP, ignore_errors=True)


atexit.register(_cleanup)
