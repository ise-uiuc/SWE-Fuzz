"""The checking build runs the conf's oracle_build with the variables a conf line may use (Target.build_env, job A):
nginx's line reuses the clone's static deps ($SWEFUZZ_REPO), Wireshark's runs $SWEFUZZ_INCLUDE/ws-deps."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from swefuzz.bugs.oracle import CheckingBuild
from swefuzz.target import INCLUDE_DIR, load


class Executor:
    def __init__(self, tree: Path, binary: str):
        self.calls, self.tree, self.binary = [], tree, binary

    def tool(self, cmd, *, cwd, env=None, net=False, ro=(), cpus=None, memory=None, **kw):
        self.calls.append({"cmd": cmd, "env": dict(env or {}), "net": net, "ro": list(ro)})
        b = self.tree / self.binary
        b.parent.mkdir(parents=True, exist_ok=True)
        b.write_text("#!/bin/sh\n")
        b.chmod(0o755)
        return subprocess.CompletedProcess(cmd, 0, "", "")


class ConfVariables(unittest.TestCase):
    def test_oracle_build_gets_the_clone_and_include_dir(self):
        t = load("nginx-http")
        with tempfile.TemporaryDirectory() as d:
            repo, tree = Path(d) / "work/nginx-http/repo", Path(d) / "work/nginx-http/checking"
            (repo / ".venv").mkdir(parents=True)
            ex = Executor(tree, t.oracle.bin)
            cb = CheckingBuild(t, ex, tree, jobs=4, venv=repo / ".venv")
            with mock.patch.object(CheckingBuild, "checkout"), \
                    mock.patch("swefuzz.bugs.oracle.binary_id", return_value="id"):
                spec = cb.build()
            env = ex.calls[0]["env"]
            self.assertEqual(env["SWEFUZZ_REPO"], str(repo.resolve()))
            self.assertEqual(env["SWEFUZZ_INCLUDE"], str(INCLUDE_DIR))
            self.assertEqual(env["SWEFUZZ_JOBS"], "4")
            self.assertTrue(ex.calls[0]["net"])
            self.assertIn("$SWEFUZZ_REPO/.venv/deps", ex.calls[0]["cmd"][-1])
            self.assertEqual(json.loads(cb.record.read_text())["bin"], spec["bin"])


if __name__ == "__main__":
    unittest.main()
