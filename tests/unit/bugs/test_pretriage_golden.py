"""Golden pretriage (F-64, F-69): a recorded pretriage input and output, run again on swefuzz/bugs/pretriage.py. Its fixture
(tests/golden/pretriage/fixture: a replay results file and its inputs, @F@ the copy's dir) and its expected output
(tests/golden/pretriage/expected.txt): a record without its input refused, then with
--allow-missing the result line, SUMMARY.md, clusters.jsonl, the batch files and each queue dir (meta.json on one
line, cmd.txt, err.txt); and a run with the fixture's known-signatures file. Times and dates are @MIN@ and @DAY@.
The golden's checking build is an LLVM build's llc ($T/bh/llvm-main/build/bin/llc), given here as --oracle."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = ROOT / "tests" / "golden" / "pretriage"


def golden_output(T: Path) -> str:
    shutil.copytree(GOLDEN / "fixture", T / "p")
    res = T / "p" / "results.jsonl"
    res.write_text(res.read_text().replace("@F@", str(T / "p")))
    out = []

    def pt(*extra):
        """pretriage's stderr and its rc line (as `rc pt ... 2>&1`), stdout to $T/log."""
        argv = [sys.executable, "-m", "swefuzz.bugs.pretriage", "--results", str(res), "--workdir", str(T / "w"),
                "--jobs", "1", "--template", str(T / "p" / "template.md"), "--batch-size", "3",
                "--oracle", str(T / "bh" / "llvm-main" / "build" / "bin" / "llc"), *extra]
        with open(T / "log", "w") as log:
            r = subprocess.run(argv, stdout=log, stderr=subprocess.PIPE, text=True, cwd=ROOT,
                               env={**os.environ, "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"})
        out.append(r.stderr + f"rc={r.returncode}\n")

    def show(*files):
        for f in files:
            out.append(f"### {str(f).removeprefix(str(T / 'w') + '/')}\n" + Path(f).read_text())

    def last_log_line():
        out.append((T / "log").read_text().splitlines()[-1] + "\n")

    Q = T / "w" / "queue"
    out.append("## no --allow-missing\n")
    pt("--no-known")
    show(T / "w" / "missing_inputs.txt")
    out.append("".join(n + "\n" for n in sorted(os.listdir(Q))))
    out.append("## --allow-missing\n")
    pt("--no-known", "--allow-missing")
    last_log_line()
    show(T / "w" / "missing_inputs.txt", Q / "SUMMARY.md", Q / "clusters.jsonl", *sorted(Q.glob("batch-*.md")))
    for d in sorted(p for p in Q.iterdir() if p.is_dir()):
        out.append(f"### {str(d).removeprefix(str(T / 'w') + '/')}: " + "".join(n + " " for n in sorted(os.listdir(d)))
                   + "\n")
        out.append(json.dumps(json.loads((d / "meta.json").read_text())) + "\n")
        show(d / "cmd.txt", d / "err.txt")
    out.append("## --known (target tool)\n")
    pt("--allow-missing", "--known", str(T / "p" / "known.tsv"), "--target-name", "tool")
    last_log_line()
    lines, inside = [], False
    for x in (Q / "SUMMARY.md").read_text().splitlines():
        if x.startswith("- known"):
            lines.append(x)
        if x.startswith("## Known"):
            inside = True
        if inside:
            lines.append(x)
        if inside and x.startswith("## Rules"):
            inside = False
    out.append("".join(x + "\n" for x in lines))
    text = "".join(out)
    text = re.sub(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2} [A-Z]+", "@DAY@", text)
    text = re.sub(r" in [0-9.]+ min ", " in @MIN@ min ", text, count=1)
    return text.replace(str(T), "$T")


class GoldenPretriage(unittest.TestCase):
    def test_expected_output(self):
        with tempfile.TemporaryDirectory() as t:
            got = golden_output(Path(t))
        want = (GOLDEN / "expected.txt").read_text()
        self.maxDiff = None
        self.assertEqual(want.splitlines(), got.splitlines())
        self.assertEqual(want, got)


if __name__ == "__main__":
    unittest.main()
