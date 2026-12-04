"""`swefuzz`: the command line.

    swefuzz doctor   [--agent A] [--backend B] [--probe [--module M]] [--online]
    swefuzz setup    env | <module>... | whole <prog>
    swefuzz developer    <module> [--out-dir D] [--no-cli-split]
    swefuzz rounds   <module> --agent A --backend B [--rounds N] [--stop-after K] [--cpus 16] [--run-id ID]
    swefuzz targeted <module> --agent A --backend B [--run-id ID] [--from-run RUN] [--arms F] [--coverage-json F]
                     [--credit-failing] [--retry-provider-ended] [--limit N]
    swefuzz targeted <module> --plan-only --coverage-json F [--arms F] --out items.json
    swefuzz bugs     <module> --run-id ID [--steps capture,replay,pretriage,mine,triage] [--backend B]
    swefuzz bugs     <module> --steps replay,pretriage --corpus DIR --checking BIN --release BIN --out DIR
    swefuzz whole    <prog> --rounds 3 --workers 4 --agent A --backend B
    swefuzz whole    setup|check|ceilings <prog> | union [<prog>] --rounds 3 [--ops DIR --developer F] [--keys]
    swefuzz score    suite <module> --suite DIR [--full] --out F | collect <module> --out F | union <a.json>... --out F
    swefuzz score    union --from-tsv F                   # Table 6's SWE-Fuzz cell from a keys file

Module subcommands take --conf, --repo and --build (point the code at another clone or build),
--work and --results (default work/ and results/ in the artifact), --dotenv (default .env). `developer`, `score` and
`whole` have their own parsers (coverage/scorer.py, whole.py) and get the rest of the command line; their scoring
runs go through the Sandbox. Protocol defaults are the paper's (swefuzz/protocol.py); --agent is a key of
agents/registry.py, --backend one of auth.BACKENDS.
"""
from __future__ import annotations

import argparse
import importlib
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK, RESULTS = ROOT / "work", ROOT / "results"
HANDLERS = {   # subcommand -> "module:function", called with the parsed namespace
    "doctor": "swefuzz.doctor:main",
    "setup": "swefuzz.cli:setup_main",
    "rounds": "swefuzz.rounds:main",
    "targeted": "swefuzz.targeted:main",
    "bugs": "swefuzz.bugs.finder:main",
}
PASS_THROUGH = {   # subcommand -> "module:function", called with the rest of the command line (their own parsers)
    "developer": "swefuzz.cli:developer_main",
    "score": "swefuzz.cli:score_main",
    "whole": "swefuzz.whole:main",
}


@dataclass
class Context:
    target: object
    build: object
    sandbox: object
    scorer: object
    acceptor: object
    protocol: object
    results: Path
    work: Path


def load_target(args):
    from swefuzz.target import Target
    return Target.load(Path(args.conf) if getattr(args, "conf", None) else ROOT / "targets" / f"{args.module}.conf")


def context(args) -> Context:
    """The target, its build, the sandbox and the scoring objects for a module subcommand (with the --conf, --repo,
    --build overrides)."""
    from swefuzz.coverage.scorer import Scorer
    from swefuzz.protocol import Protocol
    from swefuzz.sandbox import Sandbox
    from swefuzz.suite.accept import Acceptor
    from swefuzz.target import Build
    target = load_target(args)
    work = Path(args.work)
    sandbox = Sandbox.for_target(target, work)
    if getattr(args, "repo", None) or getattr(args, "build", None):
        if not (args.repo and args.build):
            raise SystemExit("--repo and --build go together")
        build = Build.at(target, Path(args.repo), Path(args.build), sandbox)
    else:
        build = Build(target, work, sandbox)
    return Context(target, build, sandbox, Scorer(build, sandbox), Acceptor(build, sandbox), Protocol(),
                   Path(args.results), work)


def setup_main(args) -> int:
    """`setup env`: the pinned CPython (env.install_python: uv UV_VERSION, PYTHON_VERSION into <toolchain>/python, both
    sha256-checked), the image (docker/build.sh) and the pinned agent CLIs (agents/install.sh); `setup <module>...`:
    clone and builds (target.Build.setup_once: one setup per module at a time, a waiting second caller then
    finds the stamp and stops); `setup whole <prog>`: the worker builds and the whole developer-test run."""
    if args.what == ["env"]:
        from swefuzz import env
        try:
            py = env.install_python()
        except (OSError, RuntimeError) as e:
            print(f"swefuzz setup env: {e}", file=sys.stderr)
            return 1
        print(f"==> pinned CPython: {py}", file=sys.stderr)
        for script in (ROOT / "docker" / "build.sh", ROOT / "agents" / "install.sh"):
            r = subprocess.run(["bash", str(script)], env={**os.environ, "SWEFUZZ_PYTHON": str(py)})
            if r.returncode:
                return r.returncode
        return 0
    if args.what[:1] == ["whole"]:
        if len(args.what) != 2:
            raise SystemExit("setup whole <prog>")
        return _call("swefuzz.whole:main", ["setup", args.what[1], "--jobs", str(args.jobs), "--work", args.work,
                                            "--results", args.results])
    from swefuzz.sandbox import Sandbox
    from swefuzz.target import Build, Target
    for m in args.what:
        target = Target.load(ROOT / "targets" / f"{m}.conf")
        Build(target, Path(args.work), Sandbox.for_target(target, Path(args.work))).setup_once(args.jobs)
    return 0


def _scoring_sandbox(argv: list[str]):
    """The Sandbox for `developer` / `score` as their module or --conf asks (its developer tests masked in scoring runs)."""
    from swefuzz.sandbox import Sandbox
    from swefuzz.target import Target
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("module", nargs="?")
    ap.add_argument("--conf")
    ap.add_argument("--work", default=str(WORK))
    a, _ = ap.parse_known_args(argv)
    if not (a.module or a.conf):
        return Sandbox(work=Path(a.work))
    conf = Path(a.conf) if a.conf else ROOT / "targets" / f"{a.module}.conf"
    return Sandbox.for_target(Target.load(conf), Path(a.work)) if conf.is_file() else Sandbox(work=Path(a.work))


def developer_main(argv: list[str]) -> int:
    """`swefuzz developer <module> ...` = `swefuzz score developer <module> ...`: the developer-test line in the image."""
    from swefuzz.coverage import scorer
    return scorer.main(["developer", *argv], executor=_scoring_sandbox(argv))


def score_main(argv: list[str]) -> int:
    """`swefuzz score ...`: coverage/scorer.py's commands through the Sandbox; `union --from-tsv F`: Table 6's SWE-Fuzz cell
    from a keys file (whole.print_tsv_table)."""
    if argv[:1] == ["union"] and any(a == "--from-tsv" or a.startswith("--from-tsv=") for a in argv):
        ap = argparse.ArgumentParser(prog="swefuzz score union")
        ap.add_argument("--from-tsv", type=Path, required=True)
        from swefuzz.whole import print_tsv_table
        return print_tsv_table(ap.parse_args(argv[1:]).from_tsv)
    from swefuzz.coverage import scorer
    return scorer.main(argv, executor=_scoring_sandbox(argv[1:]))


def _call(spec: str, args) -> int:
    mod, fn = spec.split(":")
    try:
        f = getattr(importlib.import_module(mod), fn)
    except (ImportError, AttributeError) as e:
        print(f"swefuzz: {spec} is not available ({e})", file=sys.stderr)
        return 2
    return int(f(args) or 0)


def parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--conf", help="a target conf instead of targets/<module>.conf")
    common.add_argument("--repo", help="the clone (default work/<module>/repo)")
    common.add_argument("--build", help="the instrumented build (default work/<module>/build)")
    common.add_argument("--work", default=str(WORK))
    common.add_argument("--results", default=str(RESULTS))
    common.add_argument("--dotenv", type=Path, default=None, help="credentials file (default .env)")
    common.add_argument("--cpus", type=int, default=16, help="session and scoring CPUs (the paper's runs: 16)")
    ap = argparse.ArgumentParser(prog="swefuzz", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("doctor", parents=[common], help="check host, image, pins, credentials, targets")
    d.add_argument("--agent", action="append", help="an agent of the registry (repeatable; default every one)")
    d.add_argument("--backend", action="append", help="a backend (repeatable; default every one of each agent)")
    d.add_argument("--probe", action="store_true", help="the isolation self-test in a session container")
    d.add_argument("--module", help="the built module --probe uses (default the first built one)")
    d.add_argument("--online", action="store_true", help="free authenticated calls (no model tokens)")

    s = sub.add_parser("setup", parents=[common], help="image and CLIs (env), or a module's clone and builds")
    s.add_argument("what", nargs="+", help="env | <module>... | whole <prog>")
    s.add_argument("--jobs", type=int, default=os.cpu_count() or 4)

    for name, hlp in (("developer", "the developer-test line of a module (coverage/scorer.py's parser)"),
                      ("score", "measure a suite, read counters, union reports (coverage/scorer.py's parser)"),
                      ("whole", "whole programs, paper Section 5.4 (RQ4), Table 6 (whole.py's parser)")):
        sub.add_parser(name, help=hlp, add_help=False).add_argument("rest", nargs=argparse.REMAINDER)

    r = sub.add_parser("rounds", parents=[common], help="coverage rounds (Algorithm SWE-Fuzz l.1-5)")
    r.add_argument("module", nargs="?")
    r.add_argument("--agent", required=True)
    r.add_argument("--backend", required=True)
    r.add_argument("--rounds", type=int, help="rounds to run in this call (default the cap, 20); the task always "
                   "states the protocol's cap (20), as run.json records it")
    r.add_argument("--stop-after", type=int, help="end after K counted rounds.")
    r.add_argument("--run-id")

    t = sub.add_parser("targeted", parents=[common], help="targeted sessions (Algorithm SWE-Fuzz l.6-8)")
    t.add_argument("module", nargs="?")
    t.add_argument("--agent")
    t.add_argument("--backend")
    t.add_argument("--run-id")
    t.add_argument("--from-run", help="the rounds' run: its suite and last coverage JSON start the pass")
    t.add_argument("--coverage-json")
    t.add_argument("--arms", help="an explicit arm list [[file, line, index], ...]")
    t.add_argument("--credit-failing", action="store_true",
                   help="verdict before drop-fail: arms only failing tests took count")
    t.add_argument("--retry-provider-ended", action="store_true",
                   help="ask again only the units a model provider ended (pair with another --backend)")
    t.add_argument("--limit", type=int, default=0)
    t.add_argument("--plan-only", action="store_true", help="gather the items only (no session)")
    t.add_argument("--out", help="--plan-only: the items JSON")

    from swefuzz.bugs.finder import add_arguments
    add_arguments(sub.add_parser("bugs", parents=[common], help="bug finding (FindBugs in Algorithm 1)"))
    return ap


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not (ROOT / "targets").is_dir():         # a non-editable install: the package alone, without the clone's files
        print(f"swefuzz: no {ROOT / 'targets'}: install from a clone with `pip install -e .` (editable only; the "
              "package reads targets/, prompts/, docker/ and native/ beside it)", file=sys.stderr)
        return 2
    try:
        if argv and argv[0] in PASS_THROUGH:
            return _call(PASS_THROUGH[argv[0]], argv[1:])
        args = parser().parse_args(argv)
        if getattr(args, "module", None) is None and args.cmd in ("rounds", "targeted", "bugs") and not args.conf:
            print(f"swefuzz {args.cmd}: name a module or --conf", file=sys.stderr)
            return 2
        if args.cmd == "targeted" and not args.plan_only and not (args.agent and args.backend):
            print("swefuzz targeted: --agent and --backend (or --plan-only)", file=sys.stderr)
            return 2
        if args.cmd == "targeted" and args.plan_only and not (args.coverage_json and args.out):
            print("swefuzz targeted --plan-only: --coverage-json and --out", file=sys.stderr)
            return 2
        return _call(HANDLERS[args.cmd], args)
    except SystemExit as e:                  # a refusal: its message, no traceback
        if isinstance(e.code, str):
            print(f"swefuzz {argv[0] if argv else ''}: {e.code}", file=sys.stderr)
            return 2
        return int(e.code or 0)


if __name__ == "__main__":
    raise SystemExit(main())
