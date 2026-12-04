"""Integration (needs docker and the e1 image): a session container built by
Sandbox.session runs docker/probe.sh in place of the agent, and every isolation check passes (firewall to the model
host only, clone read-only, masks, no credential but the allowlisted ones). Skipped without SWEFUZZ_INTEGRATION=1.

    SWEFUZZ_INTEGRATION=1 SWEFUZZ_PROBE_REPO=work/sqlite-planner/repo SWEFUZZ_PROBE_BUILD=work/sqlite-planner/build \
        python3.12 -m unittest tests.integration.sandbox.test_probe
"""
import os
import tempfile
import unittest
from pathlib import Path

from tests.helpers import ROOT
from swefuzz.auth import Credentials
from swefuzz.sandbox import Sandbox


@unittest.skipUnless(os.environ.get("SWEFUZZ_INTEGRATION") == "1", "needs docker and a built module")
class Probe(unittest.TestCase):
    def test_probe_passes(self):
        repo, build = Path(os.environ["SWEFUZZ_PROBE_REPO"]), Path(os.environ["SWEFUZZ_PROBE_BUILD"])
        suite = repo / "agent_tests" / "integration-probe" / "gcov" / "system"
        suite.mkdir(parents=True, exist_ok=True)
        creds = Credentials(names=[], env={}, files=[], egress=["api.anthropic.com"], secrets=[], source="none")
        with tempfile.TemporaryDirectory() as run_dir, tempfile.TemporaryDirectory() as tmp:
            out = Path(run_dir).parent / "integration-probe.out"
            o = Sandbox().session([], out=out, repo=repo, suite=suite, build=build, run_dir=Path(run_dir),
                                  tmp=Path(tmp), env={"PROBE_SUITE": str(suite)}, creds=creds, cpus=2, memory="4g",
                                  name="swefuzz-integration-probe", probe=ROOT / "docker" / "probe.sh")
            text = out.read_text()
            out.unlink()
        self.assertEqual(o.rc, 0, text)
        self.assertIn("probe: 0 failed", text)
