"""The in-session tools on the agent's PATH (the wrappers write_path_wrappers writes):

    coverage-gaps        rounds: measure the suite on disk, list the gaps per function (gap_report)
    target-check    targeted units: run the unit's test_r0_temp*.py alone, mark each target arm
    input-coverage            run one command against the instrumented build / show source lines with arm states

Each wrapper runs the package with the target's venv python and names gcov by absolute path in SWEFUZZ_GCOV (F-62:
a session's PATH may hold the target's own gcov first).
"""

from __future__ import annotations

import shlex
from pathlib import Path
from typing import Literal

PACKAGE_ROOT = Path(__file__).resolve().parent.parent.parent      # the directory holding swefuzz/
IMAGE_GCOV = "/usr/bin/gcov-11"


def _measure_args(build, suite_rel: str) -> str:
    t = build.target
    a = ["--repo", str(build.repo), "--tests", suite_rel, "--python", str(build.venv_python), "--source", t.cov_source,
         "--omit", t.cov_omit, "--c-build-dir", str(build.build_dir), "--c-binary", str(build.measure_binary)]
    return " ".join(shlex.quote(x) for x in a) + " "


def _launch(build, module: str) -> str:
    """The target venv's python running a module of this package; the package path is added inside that process only
    (no PYTHONPATH: it would reach the suite's pytest runs and change their environment)."""
    code = f"import runpy, sys; sys.path.insert(0, {str(PACKAGE_ROOT)!r}); runpy.run_module({module!r}, run_name='__main__')"
    return f"{shlex.quote(str(build.venv_python))} -c {shlex.quote(code)}"


def _write(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(0o755)


def write_path_wrappers(bin_dir: Path, *, build, suite_rel: str, mode: Literal["round", "targeted"],
                        item: Path | None = None, gcov: str = IMAGE_GCOV) -> None:
    """Write the session's tools into bin_dir (mounted read-only, first on the session's PATH). item: the unit's
    item JSON (targeted sessions), placed beside bin_dir by the caller."""
    bin_dir = Path(bin_dir)
    bin_dir.mkdir(parents=True, exist_ok=True)
    gcov_env = f"export SWEFUZZ_GCOV={shlex.quote(gcov)}"

    def tool(name: str, sub: str) -> None:
        _write(bin_dir / name, f"""#!/usr/bin/env bash
{gcov_env}
log="$(mktemp)"
if {_launch(build, "swefuzz.suite.cli")} {sub} 2>"$log"; then rm -f "$log"; else
  echo "{name}: measurement failed" >&2; cat "$log" >&2; rm -f "$log"; exit 1; fi
""")

    if mode == "targeted":
        if item is None:
            raise ValueError("a targeted session needs the unit's item file")
        tests_abs = shlex.quote(str(build.repo / suite_rel))
        tool("target-check", f"target-check {_measure_args(build, suite_rel)}--item {shlex.quote(str(item))} "
                                   f"--files \"$(cd {tests_abs} && ls test_r0_temp*.py 2>/dev/null | paste -sd, -)\"")
    else:
        tool("coverage-gaps", f"gaps {_measure_args(build, suite_rel)}")
    t = build.target
    _write(bin_dir / "input-coverage", f"""#!/usr/bin/env bash
{gcov_env}
exec {_launch(build, "swefuzz.feedback.gcov_probe")} --build-dir {shlex.quote(str(build.build_dir))} \
--binary {shlex.quote(str(build.measure_binary))} --source {shlex.quote(t.cov_source)} --omit {shlex.quote(t.cov_omit)} \
--python {shlex.quote(str(build.venv_python))} --state /tmp/input-coverage "$@"
""")
