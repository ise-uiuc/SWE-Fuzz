"""Algorithm FindBugs(T ∪ Recover(S), P_chk): the bug stage of one run, from its final suite and its session
transcripts to triage verdicts and bugs.csv (no duplicate search, filing or issue packages: out of scope).

    <out>/capture/      Capture: the suites run once through a recording wrapper -> corpus/<suite>__<dir>/<record>/
    <out>/replay/       Replay: results.jsonl (one row per unique call: rc, sig, site; rc_rel/sig_rel), report.txt
    <out>/pretriage/    Pretriage: queue/ (clusters.jsonl, SUMMARY.md, one dir per queued cluster, batch-NN.md)
    <out>/traj/         Miner: one mining job per session transcript (Recover(S))
    <out>/triage/       Triage: one job per batch file; verdicts.json
    <out>/bugs.csv      one row per triaged item: cluster, verdict, signature, class, failures, root cause, ...

Each step reads the files of the step before it, so steps can be run apart (`--steps replay,pretriage`).
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Sequence

from swefuzz.bugs.capture import Capture, captured
from swefuzz.bugs.mining import Miner
from swefuzz.bugs.oracle import CheckingBuild, GivenChecking
from swefuzz.bugs.pretriage import TRIAGE_TEMPLATE, Pretriage
from swefuzz.bugs.replay import Replay
from swefuzz.bugs.triage import Triage

if TYPE_CHECKING:
    from swefuzz.sandbox import Sandbox
    from swefuzz.target import Build, Target

STEPS = ("checking", "capture", "replay", "pretriage", "mine", "triage")
CSV_FIELDS = ("cluster", "verdict", "signature", "class", "failures", "root_cause", "release_affected",
              "wrong_result", "impact", "options", "reproducer", "model")


class BugFinder:
    """The bug stage of one run. checking: a CheckingBuild (built on first use) or a GivenChecking. job_backend: the
    Claude backend of the mining and triage jobs (auth.resolve). release, corpus, known: overrides; jobs: replay and
    capture CPUs; parallel: model jobs at a time."""

    def __init__(self, target: Target, build: Build | None, checking: CheckingBuild | GivenChecking,
                 sandbox: Sandbox, out: Path, job_backend: str = "subscription", *, release: Path | None = None,
                 corpus: Path | None = None, known: Path | None = None, template: Path | None = None,
                 jobs: int = 16, parallel: int = 4, creds=None):
        self.target, self.build, self.checking, self.sandbox = target, build, checking, sandbox
        self.out, self.backend, self.known, self.jobs, self.parallel = Path(out), job_backend, known, jobs, parallel
        self.release = Path(release) if release else Path(build.plain_binary)
        self.release_tree = Path(build.repo) if build is not None else self.release.parent
        self.corpus = Path(corpus) if corpus else self.out / "capture" / "corpus"
        self.template = Path(template) if template else Path(TRIAGE_TEMPLATE)
        self.creds = creds

    def spec(self) -> dict:
        try:
            return self.checking.spec()
        except RuntimeError:
            return self.checking.build()

    def log(self, msg: str) -> None:
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
        print(line, flush=True)
        self.out.mkdir(parents=True, exist_ok=True)
        with open(self.out / "bugs.log", "a") as f:
            f.write(line + "\n")

    def run(self, steps: Sequence[str] = ("capture", "replay", "pretriage", "mine", "triage"),
            suites: Sequence[Path] = (), transcripts: Sequence[Path] = ()) -> Path:
        """Run the steps in order; the path of bugs.csv (written by the triage step, else the one there)."""
        bad = [s for s in steps if s not in STEPS]
        if bad:
            raise ValueError(f"unknown steps {bad} (steps: {', '.join(STEPS)})")
        for step in STEPS:
            if step in steps:
                self.log(f"step {step}")
                getattr(self, "step_" + step)(suites=suites, transcripts=transcripts)
        return self.out / "bugs.csv"

    def step_checking(self, **_) -> None:
        self.log(f"checking build: {self.checking.build()['bin']}")

    def step_capture(self, suites: Sequence[Path] = (), **_) -> None:
        if not suites:
            raise ValueError("capture: no suite dirs given")
        if self.target.bugs_in_suite:         # the checking build runs in the suite: built first
            self.spec()
        Capture(self.target, self.build, self.sandbox, self.out / "capture", jobs=self.jobs).run(
            suites, self.checking if self.target.bugs_in_suite else None)

    def step_replay(self, **_) -> None:
        dirs = sorted(p for p in self.corpus.iterdir() if p.is_dir()) if self.corpus.is_dir() else []
        if not dirs:
            raise RuntimeError(f"replay: no corpus dirs under {self.corpus} (capture step)")
        if not captured(self.corpus):
            self.log(f"replay: {self.corpus}/capture.status has no DONE line (an incomplete capture)")
        r = Replay(self.out / "replay", sandbox=self.sandbox, jobs=self.jobs)
        spec = self.spec()
        if self.target.bugs_in_suite:          # F-71: the checking build ran in the suite; pair the release twin
            made = (self.corpus / "oracle.build").read_text().strip() if (self.corpus / "oracle.build").exists() else ""
            if made != spec["build"]:
                raise RuntimeError(f"replay: capture ran on checking build {made!r}, it is now {spec['build']!r}: "
                                   "capture again")
            rel = self.corpus.with_name("corpus-release")
            rdirs = sorted(p for p in rel.iterdir() if p.is_dir()) if rel.is_dir() else []
            if not rdirs:
                raise RuntimeError(f"replay: no corpus dirs under {rel} (capture step)")
            r.records(dirs)
            r.pair(rdirs, by_suite=len({d.name.split("__")[0] for d in dirs}) > 1)
        else:
            r.run(dirs, spec["bin"], env=spec["env"].split(), extra=spec["args"].split(), extra_at=spec["args_at"])
            r.base(self.release)
        self.log("replay: " + Path(r.report()).read_text().splitlines()[0])

    def step_pretriage(self, **_) -> None:
        if (self.out / "triage").exists():     # the batches it judged are remade: its results no longer apply
            (self.out / "triage").rename(self.out / f"triage.old-{time.strftime('%Y%m%d-%H%M%S')}")
        (self.out / "pretriage" / "batches.done").unlink(missing_ok=True)
        q = Pretriage(self.out / "replay" / "results.jsonl", self.out / "pretriage", self.spec()["bin"],
                      template=self.template, target_name=self.target.name, known=self.known).run()
        self.log(f"pretriage: {q}")

    def miner(self) -> Miner:
        return Miner(self.out / "traj", cli=self.target.cli, url=self.target.url, checking=self.spec(),
                     release=self.release, release_tree=self.release_tree, sandbox=self.sandbox,
                     backend=self.backend, parallel=self.parallel, creds=self.creds)

    def step_mine(self, transcripts: Sequence[Path] = (), **_) -> None:
        st = self.miner().run(transcripts)
        self.log(f"mining: {st['jobs']} jobs, {st['mined']} sessions mined, {st['skipped']} given no job (F-70)"
                 + (f", given up: {st['given_up']}" if st["given_up"] else "")
                 + (f", HELD: {st['held']}" if st["held"] else "") + (f", FAILED: {st['failed']}" if st["failed"] else ""))
        if st["held"] or st["failed"]:
            raise RuntimeError("mining: jobs failed or held (their meta.json and traj.jsonl say why); rerun the "
                               "step to run the failed ones again, or touch <job dir>/SKIP to go on without one")

    def step_triage(self, transcripts: Sequence[Path] = (), **_) -> None:
        Q = self.out / "pretriage" / "queue"
        if not (Q / "clusters.jsonl").exists():
            raise RuntimeError(f"triage: no {Q}/clusters.jsonl (pretriage step)")
        t = Triage(self.out / "triage", Q, self.out / "replay" / "results.jsonl", url=self.target.url,
                   checking=self.spec(), release=self.release, release_tree=self.release_tree,
                   corpus=[self.corpus], sandbox=self.sandbox, backend=self.backend, parallel=self.parallel,
                   creds=self.creds)
        done = self.out / "pretriage" / "batches.done"
        if not done.exists():                  # once after pretriage: the traj batch is added each time it runs
            t.batches(self.miner().findings() if (self.out / "traj").is_dir() else [])
            done.write_text(time.strftime("%Y-%m-%d %H:%M:%S") + "\n")
        res = t.run()
        self.log(f"triage: {res['status']}, {len(res['items'])} items"
                 + "".join(f"; {k}: {res[k]}" for k in ("given_up", "held", "parked") if res[k])
                 + "".join(f"\n  {p}" for p in res["problems"]))
        if res["status"] != "done":
            raise RuntimeError(f"triage {res['status']}: see {self.out / 'bugs.log'}; a person's verdicts go to "
                               "triage/<batch>/person/verdicts.json, then rerun the triage step")
        write_csv(self.out)


def first_command(p: Path) -> str:
    """The first line of a cmd.txt that is not a comment."""
    try:
        return next((x.strip() for x in p.read_text(errors="replace").splitlines() if x.strip()
                     and not x.lstrip().startswith("#")), "")
    except OSError:
        return ""


def write_csv(out: Path) -> Path:
    """<out>/bugs.csv from triage/verdicts.json and the queue: one row per triaged item, REAL BUG first."""
    items = json.loads((out / "triage" / "verdicts.json").read_text())
    Q = out / "pretriage" / "queue"
    clusters = {}
    for x in (Q / "clusters.jsonl").read_text().splitlines() if (Q / "clusters.jsonl").exists() else []:
        c = json.loads(x)
        if c.get("dir"):
            clusters[c["dir"]] = c
    rows = []
    for it in items:
        cid = it["id"]
        c = clusters.get(cid) or {}
        f = json.loads((Q / cid / "finding.json").read_text()) if (Q / cid / "finding.json").exists() else {}
        rows.append({"cluster": cid, "verdict": it.get("verdict"), "signature": c.get("sig") or f.get("signature"),
                     "class": c.get("class") or "traj", "failures": c.get("fam_n") or c.get("n") or "",
                     "root_cause": it.get("cause"), "release_affected": it.get("release_affected"),
                     "wrong_result": it.get("wrong_result"), "impact": it.get("impact"), "options": it.get("options"),
                     "reproducer": first_command(out / "triage" / cid / "cmd.txt") or first_command(Q / cid / "cmd.txt"),
                     "model": it.get("model")})
    rows.sort(key=lambda r: (r["verdict"] != "REAL BUG", str(r["cluster"])))
    path = out / "bugs.csv"
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        w.writeheader()
        w.writerows(rows)
    return path


# ---------------------------------------------------------------- swefuzz bugs


def add_arguments(p: argparse.ArgumentParser) -> None:
    """The bug stage's options; cli.py adds the common ones (--conf, --repo, --build, --work, --results, --dotenv)."""
    p.add_argument("module", nargs="?", help="a module name (targets/<module>.conf)")
    p.add_argument("--run-id", action="append", default=[],
                   help="a run whose transcripts are mined (results/<module>/<run-id>/); repeat it for the rounds and "
                        "the targeted run: the last one's suite is the final suite that is captured")
    p.add_argument("--steps", default="capture,replay,pretriage,mine,triage",
                   help=f"comma-separated, in order: {','.join(STEPS)} (checking: build the checking build now)")
    p.add_argument("--backend", default="subscription", help="Claude backend of the mining and triage jobs")
    p.add_argument("--out", type=Path, help="default results/<module>/<run-id>/bugs")
    p.add_argument("--suite", type=Path, action="append", default=[], help="suite dir(s) to capture")
    p.add_argument("--transcript", type=Path, action="append", default=[], help="session transcript(s) to mine")
    p.add_argument("--corpus", type=Path, help="replay this corpus root instead of <out>/capture/corpus")
    p.add_argument("--checking", type=Path, help="a checking binary built elsewhere (its conf's env and args)")
    p.add_argument("--release", type=Path, help="a release binary built elsewhere")
    p.add_argument("--known", type=Path, help="a known-signatures file for pretriage")
    p.add_argument("--template", type=Path, help="the triage batch template (default prompts/triage-batch.md)")
    p.add_argument("--jobs", type=int, default=16)
    p.add_argument("--parallel", type=int, default=4)


def run_inputs(runs: list[Path], repo: Path) -> tuple[list[Path], list[Path]]:
    """What `swefuzz bugs --run-id A [--run-id B]` takes from the runs: every run's session transcripts (Algorithm 1
    replays the rounds' and the targeted sessions' runs) and the last run's suite, the final suite (a rounds run keeps
    it in results/<module>/<run>/suite, a targeted run in the clone's agent_tests/<run>/gcov/system)."""
    transcripts = [t for r in runs for t in sorted(r.glob("rounds/*/traj.jsonl")) + sorted(r.glob("targeted/**/traj.jsonl"))]
    suites: list[Path] = []
    if runs:
        last = runs[-1]
        for s in (last / "suite", repo / "agent_tests" / last.name / "gcov" / "system"):
            if s.is_dir():
                suites = [s]
                break
    return suites, transcripts


def main(args: argparse.Namespace) -> int:
    """`swefuzz bugs` (cli.py parses; add_arguments above). The mining and triage jobs' credentials are resolved once
    here, by the rule the rounds use: auth.resolve(<registry key of the job model>, --backend) (jobs.job_credentials)."""
    from swefuzz.bugs.jobs import job_credentials
    from swefuzz.sandbox import Sandbox
    from swefuzz.target import Build, Target
    root = Path(__file__).resolve().parents[2]
    target = Target.load(Path(args.conf) if args.conf else root / "targets" / f"{args.module}.conf")
    work, results = Path(args.work), Path(args.results)
    sandbox = Sandbox.for_target(target, work)
    runs = [results / target.name / r for r in args.run_id]
    run = runs[-1] if runs else None
    out = args.out or (run / "bugs" if run else None)
    if out is None:
        raise SystemExit("swefuzz bugs: --run-id or --out")
    steps = [s for s in args.steps.split(",") if s]
    if args.release:
        build = None
    elif args.repo or args.build:
        build = Build.at(target, Path(args.repo), Path(args.build), sandbox)
    else:
        build = Build(target, work, sandbox)
    o = target.oracle
    checking = (GivenChecking(args.checking, env=o.env, args=o.args, args_at=o.args_at, commit=target.commit)
                if args.checking else CheckingBuild(target, sandbox, work / target.name / "checking", jobs=args.jobs,
                                                    venv=Path(build.venv_python).parent.parent if build else None))
    found_suites, found_transcripts = run_inputs(runs, work / target.name / "repo")
    suites = args.suite or found_suites
    transcripts = args.transcript or found_transcripts
    creds = job_credentials(args.backend, args.dotenv) if {"mine", "triage"} & set(steps) else None
    f = BugFinder(target, build, checking, sandbox, out, args.backend, release=args.release, corpus=args.corpus,
                  known=args.known, template=args.template, jobs=args.jobs, parallel=args.parallel, creds=creds)
    try:
        f.run(steps, suites, transcripts)
    except (RuntimeError, ValueError) as e:
        print(f"swefuzz bugs: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    from swefuzz.cli import main as cli_main
    sys.exit(cli_main(["bugs", *sys.argv[1:]]))
