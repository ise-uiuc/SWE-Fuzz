"""Shared helpers of the unit tests (fixtures only: no docker, no network, no model)."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
AGENTS = ROOT / "swefuzz" / "agents"
PY = sys.executable
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def events(path: Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


class TmpCase(unittest.TestCase):
    """A test with its own temp dir (self.tmp), removed after."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="swefuzz-test-", dir=os.environ.get("TMPDIR")))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        # the tests may themselves run inside a sandbox container: the code under test must not think so
        was = os.environ.pop("SWEFUZZ_IN_SANDBOX", None)
        if was is not None:
            self.addCleanup(os.environ.__setitem__, "SWEFUZZ_IN_SANDBOX", was)
