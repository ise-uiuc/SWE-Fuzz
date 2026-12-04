"""Targeted sessions: Algorithm SWE-Fuzz lines 6-8 (paper Section 3.3).

The arms the rounds missed are gathered into items, one per function (`suite.items.gather_items`; spans
split at inlined functions, at most 100 arms an item, F-50; or an explicit arm list, F-54). `Partition.next_unit`
makes one session's unit: an item of unit_min (40) arms or more goes alone; a smaller one is bundled with the same
file's small items, nearest lines first (proximity), at most 12 members, until the unit has unit_min arms (F-51,
F-57: the paper's values).

Per unit one session with a round's budget (F-39), then the verdict: the unit's temp file run alone on the instrumented
build (`suite.items.target_check`). By default the verdict comes after drop-fail (Accept as in the paper's Algorithm,
F-58); `--credit-failing` takes it before, crediting arms that only failing tests took.
Every arm the unit's tests took is credited (taken.json): later items lose those arms, an item left with none is
`hit-incidental` without a session (F-52). Outcomes per item (F-55): hit, partial, miss-with-reason, miss-gave-up,
miss-no-reason, provider, not-run (not recorded; skipped in this pass, three in a row stop), hit-incidental. The unit's
tests are then merged into test_r0.py (rolled back if the merged file fails). A binary whose compiled-in .gcda path is
not under this build is refused (F-56, `Build.check_gcda_path`); unit ids too long for a file name are cut and
hashed (F-53, `suite.items.target_file_id`). The arm kinds the task shows come from the build's developer-test ceiling
(`Build.developer_dir/upstream.coverage.json`).
"""
from __future__ import annotations

import collections
import json
import os
import re
import shutil
import time
from pathlib import Path

from swefuzz import prompts
from swefuzz.agents import registry
from swefuzz.rounds import Round, RoundResult, RoundRunner, RunStopped
from swefuzz.records import Summary
from swefuzz.suite.items import target_file_id

TEMP_FILE = "test_r0_temp.py"
REASONS = "unreachable.md"


def next_unit_block(items: list[dict], done: set[str], taken: set, skip: set[str], only: list[str] = (),
                    MIN: int = 40, MAX_MEMBERS: int = 12, PROX: bool = True) -> tuple[dict | None, list[dict], str]:
    """The next unit: (the unit, the incidental records to append, the info line). Its inputs are arguments and its
    outputs returned."""
    if only:                                          # these items only, in this order (--retry-provider-ended)
        order = {k: i for i, k in enumerate(only)}
        items = sorted((it for it in items if it["id"] in order), key=lambda it: order[it["id"]])
    pending, incidental = [], []
    for it in items:
        if it["id"] in done or it["id"] in skip:
            continue
        already = [b for b in it["branches"] if (it["file"], int(b[0]), int(b[1])) in taken]
        left = [b for b in it["branches"] if (it["file"], int(b[0]), int(b[1])) not in taken]
        if not left:                              # an earlier unit's tests took all of it
            incidental.append({"id": it["id"], "file": it["file"], "function": it["function"], "targets": len(already),
                               "hit": already, "miss": [], "outcome": "hit-incidental", "reasons": [], "tests_file": None,
                               "bundle": None, "model": None, "turns": 0, "cost_from_usage": 0.0})
            continue
        it = dict(it); it["branches"] = left; it["already_taken"] = already
        pending.append(it)
    if not pending:
        return None, incidental, ""
    unit = [pending[0]]
    if len(pending[0]["branches"]) < MIN:
        rest = pending[1:]
        if PROX:                                     # the same file's small items, nearest lines first after this one
            rest = sorted((it for it in rest if it["file"] == pending[0]["file"] and len(it["branches"]) < MIN),
                          key=lambda it: abs((it.get("start") or 0) - (pending[0].get("start") or 0)))
        for it in rest:
            if it["file"] != pending[0]["file"] or len(unit) >= MAX_MEMBERS:
                continue
            unit.append(it)
            if sum(len(x["branches"]) for x in unit) >= MIN:
                break
    u = dict(unit[0])
    u["members"] = [{"id": it["id"], "function": it["function"], "start": it["start"], "end": it["end"],
                     "branches": it["branches"], "already_taken": it.get("already_taken", [])} for it in unit]
    u["branches"] = [b for it in unit for b in it["branches"]]
    u["line_text"] = {k: v for it in unit for k, v in (it.get("line_text") or {}).items()}
    if any("line_executed" in it for it in unit):      # an item without it: the prompt omits the note
        u["line_executed"] = {k: v for it in unit for k, v in (it.get("line_executed") or {}).items()}
    if len(unit) > 1:
        u["id"] = f"{unit[0]['id']}_and{len(unit) - 1}"
    return u, incidental, f"{u['id']}\t{len(unit)}\t{len(u['branches'])}\t{len(pending)}"


class Partition:
    """Partition(Missed, u_min, u_max) of the paper: items and the next unit."""

    def __init__(self, unit_min: int = 40, proximity: bool = True, max_members: int = 12, unit_max: int = 100):
        self.unit_min, self.proximity, self.max_members, self.unit_max = unit_min, proximity, max_members, unit_max
        self.incidental: list[dict] = []
        self.info = ""

    def items(self, coverage_json: Path, repo: Path, arms: list | None = None) -> dict:
        from swefuzz.suite.items import gather_items
        return gather_items(repo, coverage_json, arms=arms, max_arms=self.unit_max)

    def next_unit(self, items: list[dict], done: set[str], taken: set[tuple[str, int, int]], skip: set[str],
                  only: list[str] = ()) -> dict | None:
        """The next session's unit, or None when every item has a record; the items an earlier unit's tests took
        whole are left in .incidental (the caller records them as hit-incidental)."""
        u, self.incidental, self.info = next_unit_block(items, done, taken, skip, only, MIN=self.unit_min,
                                                        MAX_MEMBERS=self.max_members, PROX=self.proximity)
        return u


def unit_records(v: dict, it: dict, noted: list[str], *, traj: str, summary: Path | None, status: int, reached: bool,
                 limit_hit: bool, provider: bool, files: str) -> list[dict]:
    """One record per item of the unit (F-55). v: the verdict
    ({hit, miss, audit}); noted: the lines the session appended to unreachable.md."""
    # "— unable: ..." lines are the model giving a branch up (reachable as far as it knows), not an impossibility claim
    unable = [l for l in noted if re.search(r"[—-]\s*unable\s*:", l, re.I)]
    reasons = [l for l in noted if l not in unable]
    s = Summary(summary) if summary else Summary(Path("/nonexistent"))
    turns, cost, model, cost_source = s.turns, s.cost, s.model, s.cost_source
    ended, calls = s.round_end
    hit, miss = v.get("hit", []), v.get("miss", it["branches"])
    audit = v.get("audit") or []
    taken_set = {(int(l), int(i)) for l, i in hit}
    members = it.get("members") or [{"id": it["id"], "function": it["function"], "branches": it["branches"]}]
    bundle = it["id"] if len(members) > 1 else None
    recs = []
    for k, mem in enumerate(members):            # one record per function, whether or not it shared a session
        mhit = [b for b in mem["branches"] if (int(b[0]), int(b[1])) in taken_set]
        mmiss = [b for b in mem["branches"] if (int(b[0]), int(b[1])) not in taken_set]
        mlines = {int(b[0]) for b in mem["branches"]}
        mreasons = [r for r in reasons if (lambda g: g and int(g.group(1)) in mlines)(re.search(r":(\d+)#", r))]
        munable = [r for r in unable if (lambda g: g and int(g.group(1)) in mlines)(re.search(r":(\d+)#", r))]
        if provider and mmiss and (reached or not limit_hit):
                                                 # a usage-limit refusal of the first request stays not-run
            outcome = "provider"                 # the model provider ended the session (before its first call too)
        elif not reached:
            outcome = "not-run"                  # never reached the model (usage limit etc.); retried next time
        elif not mmiss:
            outcome = "hit"
        elif mhit:
            outcome = "partial"
        elif mreasons:
            outcome = "miss-with-reason"
        elif munable:
            outcome = "miss-gave-up"             # the model said it could not manage it, without claiming impossibility
        else:
            outcome = "miss-no-reason"           # turn cap with nothing recorded
        recs.append({"id": mem["id"], "file": it["file"], "function": mem["function"], "targets": len(mem["branches"]),
                     "hit": mhit, "miss": mmiss, "outcome": outcome, "reasons": mreasons, "gave_up": munable,
                     "tests_file": files or None, "bundle": bundle,
                     # turns, cost and the audit belong to the session, so only the first record of a bundle carries them
                     "model": model if k == 0 else None, "turns": turns if k == 0 else None,
                     "calls": calls if k == 0 else None, "ended": ended if k == 0 else None,
                     "cost_from_usage": cost if k == 0 else None, "cost_source": cost_source if k == 0 else None,
                     "audit": audit if k == 0 else [],
                     "run_exit": int(status), "usage_limit": limit_hit, "traj": os.path.basename(traj or "")})
    return recs


class UnitSession(Round):
    """One targeted session: the targeted task, target-check, test_r0_temp.py."""

    targeted = True

    def __init__(self, runner: "TargetedRunner", unit: dict, fid: str):
        super().__init__(runner, 0, 0, 0)
        self.unit = unit
        self.dir = runner.tdir / "sessions" / f"{fid}.{time.strftime('%Y%m%d-%H%M%S')}"

    def task_env(self) -> dict[str, str]:
        """The targeted session's TASK_* (one session, not a round; F-52): the unit's item and the arm kinds."""
        b, arms = self.r.budget, self.r.arms_json
        return prompts.task_env(self.r.target, agent_tests=self.r.suite_rel, round_no=0, max_turns=b.calls,
                                cmd_timeout_s=b.cmd_timeout, round_wall_s=b.round_wall, item=self.item_path,
                                arms_json=arms if arms and Path(arms).is_file() else None)

    def task(self) -> str:
        text = self.r.render(prompts.TARGETED, self.task_env()).rstrip("\n")
        violations = self.r.suite / "unit_violations.txt"
        if violations.is_file() and violations.stat().st_size:
            text += ("\n\n## Deleted after the last round: these never started the program\n\n"
                     + violations.read_text().rstrip("\n"))
        return text

    def tool_kwargs(self, run_dir: Path) -> dict:
        self.item_path = run_dir / "target-item.json"
        self.item_path.write_text(json.dumps(self.unit, ensure_ascii=False))
        return {"build": self.r.build, "suite_rel": self.r.suite_rel, "mode": "targeted", "item": self.item_path}

    def start(self) -> Path:
        self.item_path = self.dir / "target-item.json"
        prior = super().start()
        self.item_path.write_text(json.dumps(self.unit, ensure_ascii=False))
        return prior


class TargetedRunner(RoundRunner):
    """All units of one targeted pass (results/<module>/<run-id>/targeted/)."""
    MARKERS = "targeted/sessions/*/build_changed"

    def __init__(self, target, build, agent: str, backend: str, protocol, results: Path, cpus: int, sandbox, *,
                 coverage_json: Path | None = None, arms: Path | None = None, credit_failing: bool = False,
                 retry_provider_ended: bool = False, partition: Partition | None = None, arms_json: Path | None = None,
                 check=None, merge=None, **kw):
        super().__init__(target, build, agent, backend, protocol, results, cpus, sandbox, **kw)
        self.tdir = self.results / "targeted"
        self.items_path, self.results_path = self.tdir / "items.json", self.tdir / "results.jsonl"
        self.taken_path = self.tdir / "taken.json"
        self.coverage_json, self.arms = coverage_json, arms
        self.credit_failing, self.retry_provider_ended = credit_failing, retry_provider_ended
        self.partition = partition or Partition(protocol.unit_min, protocol.proximity, protocol.unit_members,
                                                protocol.unit_max)
        self.arms_json = arms_json or Path(build.developer_dir) / "upstream.coverage.json"   # arm kinds for the task
        self._check, self._merge = check, merge

    # ---------- the verdict and the merge (a test may replace either) ----------
    def check(self, files: list[str], unit: dict):
        if self._check is not None:
            return self._check(files, unit)
        from swefuzz.suite.items import target_check
        return target_check(self.build, self.sandbox, self.suite, files, unit)

    def merge(self, label: str) -> bool:
        if self._merge is not None:
            return self._merge(label)
        from swefuzz.suite.items import merge_r0
        return merge_r0(self.suite, TEMP_FILE, "test_r0.py", label, build=self.build, executor=self.sandbox)

    # ---------- the pass ----------
    def plan(self) -> list[dict]:
        """items.json: gathered once and kept (a resumed pass asks what it asked)."""
        if self.items_path.is_file():
            return json.loads(self.items_path.read_text(encoding="utf-8"))["items"]
        if self.coverage_json is None or not Path(self.coverage_json).is_file():
            raise RunStopped(f"no coverage JSON to gather the missed arms from ({self.coverage_json})")
        arms = None
        if self.arms is not None:
            arms = [tuple(a) for a in json.loads(Path(self.arms).read_text())]
        gathered = self.partition.items(Path(self.coverage_json), self.build.repo, arms)
        self.tdir.mkdir(parents=True, exist_ok=True)
        self.items_path.write_text(json.dumps(gathered, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return gathered["items"]

    def records(self) -> list[dict]:
        if not self.results_path.is_file():
            return []
        return [json.loads(l) for l in self.results_path.read_text(encoding="utf-8").splitlines() if l.strip()]

    def append(self, recs: list[dict]) -> None:
        self.tdir.mkdir(parents=True, exist_ok=True)
        with open(self.results_path, "a", encoding="utf-8") as f:
            for r in recs:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    def taken(self) -> set:
        if not self.taken_path.is_file():
            return set()
        return {(f, int(l), int(i)) for f, l, i in json.loads(self.taken_path.read_text(encoding="utf-8"))}

    def credit(self, now: list) -> None:
        cur = self.taken() | {tuple(x) for x in now}
        self.taken_path.write_text(json.dumps(sorted(cur)))

    def preflight(self) -> None:
        from swefuzz.target import BuildError
        try:
            self.build.check_gcda_path()               # F-56
        except BuildError as e:
            raise RunStopped(str(e)) from None
        m = self.build_changed_marker()
        if m is not None:
            raise RunStopped(f"the measurement build changed during a session ({m}): rebuild it first")

    def run(self, limit: int = 0) -> dict:
        self.preflight()
        items = self.plan()
        want = self.want()
        self.record.check(dict(want, harness="gcov-targeted"), 0, {"cpus": self.cpus, "credentials": self.creds.source,
                                                                   "credit_failing": self.credit_failing})
        recs = self.records()
        only: list[str] = []
        if self.retry_provider_ended:           # units every earlier record of which is a provider end, asked again
            latest = {r["id"]: r["outcome"] for r in recs}
            only = [i for i, o in latest.items() if o == "provider"]
            done = {i for i, o in latest.items() if o != "provider"}
        n, notrun_row, skip = 0, 0, set()
        stem = f"{self.target.name}.{self.run_id}"
        while True:
            if limit and n >= limit:
                self.log(f"==> limit {limit} reached")
                break
            if not self.retry_provider_ended:
                done = {r["id"] for r in self.records()}
            unit = self.partition.next_unit(items, done, self.taken(), skip, only)
            if self.partition.incidental:
                self.append(self.partition.incidental)
                done |= {r["id"] for r in self.partition.incidental}
                self.log(f"==> {len(self.partition.incidental)} item(s) recorded hit-incidental")
            if unit is None:
                if not skip:
                    self.log("==> nothing left to do")
                break
            n += 1
            uid, nmembers, nbranches, npending = self.partition.info.split("\t")
            self.log(f"==> [unit {n}] {uid}: {nmembers} item(s), {nbranches} branches ({npending} items pending)")
            recs = self.one(unit, target_file_id(stem, uid))
            if self.retry_provider_ended:
                done |= {r["id"] for r in recs if r["outcome"] != "provider"}
                only = [i for i in only if i not in {r["id"] for r in recs}]
            res = self.last
            if res.build_changed:
                raise RunStopped(f"{uid}: the measurement build changed during the session; no verdict. Rebuild it")
            if res.usage_limit:
                self.log("==> usage limit reached; stopping (rerun after the window resets: recorded items are "
                         "skipped)")
                break
            if not res.reached and not res.provider_end:     # F-51: not-run units skipped, three in a row stop
                notrun_row += 1
                skip |= {m["id"] for m in unit.get("members") or [unit]}
                with open(str(self.results_path) + ".notrun", "a") as f:
                    f.write(f"{time.strftime('%FT%TZ', time.gmtime())} {uid} {res.traj or 'none'}\n")
                self.log(f"==> {uid}: the session never reached the model; skipped in this pass ({notrun_row} in a "
                         "row)")
                if notrun_row >= 3:
                    self.log("==> three units in a row never reached the model; stopping")
                    break
            else:
                notrun_row = 0
        return self.report()

    def one(self, unit: dict, fid: str) -> list[dict]:
        """One unit: the session, the verdict (after drop-fail unless --credit-failing), the credit, the records,
        the merge into test_r0.py."""
        (self.suite / TEMP_FILE).unlink(missing_ok=True)
        reasons = self.suite / REASONS
        before = reasons.read_text(encoding="utf-8").splitlines() if reasons.is_file() else []
        s = UnitSession(self, unit, fid)
        res = RoundResult(0)
        prior = s.start()
        s.session(res)
        self.last = res
        verdict = None
        if self.credit_failing and not res.build_changed:
            verdict = self.verdict(unit)
        s.accept(prior, res)
        if res.build_changed:
            return []
        if verdict is None:
            verdict = self.verdict(unit)
        if verdict.get("taken_all"):
            self.credit(verdict["taken_all"])
        after = reasons.read_text(encoding="utf-8").splitlines() if reasons.is_file() else []
        noted = [l for l in after[len(before):] if l.strip()] if after[:len(before)] == before else \
            [l for l in after if l not in before and l.strip()]
        files = ",".join(sorted(p.name for p in self.suite.glob("test_r0_temp*.py")))
        s.finish(res)
        recs = unit_records(verdict, unit, noted, traj=str(res.traj or ""), summary=s.dir / "summary.md",
                            status=0, reached=res.reached, limit_hit=res.usage_limit, provider=res.provider_end,
                            files=files)
        if all(r["outcome"] != "not-run" for r in recs):
            self.append(recs)
        hit = sum(len(r["hit"]) for r in recs)
        self.log(f"==> {unit['id']}: {hit}/{len(unit['branches'])} taken"
                 + (f" [{len(recs)} items: " + ", ".join(f"{r['id'].split('__')[-1]}={r['outcome']}" for r in recs)
                    + "]" if len(recs) > 1 else f" [{recs[0]['outcome']}]"))
        if files:
            self.merge(unit["id"])
            self.sync_suite()
        return recs

    def verdict(self, unit: dict) -> dict:
        """target_check on the unit's temp file(s); a missing verdict means the measurement is broken: stop."""
        files = sorted(p.name for p in self.suite.glob("test_r0_temp*.py"))
        v = self.with_test_retry(lambda: self.check(files, unit))
        if v is None:
            raise RunStopped(f"target-check produced no verdict for {unit['id']}: the measurement is broken")
        return v if isinstance(v, dict) else {"hit": v.hit, "miss": v.miss, "taken_all": v.taken_all,
                                              "audit": v.audit, "pytest": v.pytest}

    def report(self) -> dict:
        recs = self.records()
        c = collections.Counter(r["outcome"] for r in recs)
        taken = sum(len(r["hit"]) for r in recs)
        total = sum(r["targets"] for r in recs)
        self.log(f"items recorded: {len(recs)}  branches taken {taken}/{total}  "
                 + "  ".join(f"{k}={v}" for k, v in sorted(c.items())))
        return {"items": len(recs), "taken": taken, "targets": total, "outcomes": dict(c)}


def main(args) -> int:
    """`swefuzz targeted <module> --agent A --backend B [--run-id ID] [--from-run RUN] [--arms F] [--coverage-json F]
    [--credit-failing] [--retry-provider-ended] [--limit N]`; `--plan-only --out items.json`: the items alone."""
    from swefuzz import cli
    ctx = cli.context(args)
    p = ctx.protocol
    part = Partition(p.unit_min, p.proximity, p.unit_members, p.unit_max)
    if args.plan_only:
        arms = [tuple(a) for a in json.loads(Path(args.arms).read_text())] if args.arms else None
        got = part.items(Path(args.coverage_json), ctx.build.repo, arms)
        Path(args.out).write_text(json.dumps(got, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"{len(got['items'])} items -> {args.out}")
        return 0
    run_id = args.run_id or f"{registry.runner_id(registry.get(args.agent))}-tgt"
    results = ctx.results / ctx.target.name / run_id
    suite = ctx.build.repo / f"agent_tests/{run_id}/gcov/system"
    cov = Path(args.coverage_json) if args.coverage_json else None
    if args.from_run:                       # the rounds' suite and their last coverage report are the pass's start
        src = ctx.results / ctx.target.name / args.from_run
        if not suite.exists():
            shutil.copytree(src / "suite", suite, symlinks=True)
        if cov is None:
            reports = sorted(src.glob("rounds/r[0-9]*/coverage.json"))
            cov = reports[-1] if reports else None
    runner = TargetedRunner(ctx.target, ctx.build, args.agent, args.backend, p, results, args.cpus, ctx.sandbox,
                            coverage_json=cov, arms=Path(args.arms) if args.arms else None,
                            credit_failing=args.credit_failing, retry_provider_ended=args.retry_provider_ended,
                            partition=part, scorer=ctx.scorer, acceptor=ctx.acceptor, dotenv=args.dotenv)
    out = runner.run(args.limit)
    print(json.dumps(out))
    return 0
