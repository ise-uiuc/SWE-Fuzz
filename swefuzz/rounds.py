"""Coverage rounds: Algorithm SWE-Fuzz lines 1-5 (paper Section 3.2):

    RoundRunner.run()   the loop: run.json check (F-36, F-49), developer-test ceiling present and not older than the build
                        (F-13), then per round, in this order: the session changed the build -> suite restored, stop
                        (F-12); the round did not finish -> restored, stop (F-38); the session was killed at its memory
                        cap -> restored, the round again once at twice the cap (F-23); keep-prior/drop-fail/drop-unit
                        held or failed -> restored, stop (F-20, F-29); never reached the model -> the same round number
                        again, two in a row stop (F-38); measure -> curve row; a provider end -> kept and measured but
                        not counted, the cap one higher, two in a row stop (F-37); usage limit -> stop (a rerun
                        resumes); the stop rule in hundredths (F-35); --stop-after K counted rounds (whole programs).
    Round.run()         one session: task (stating the counted round, the cap and the stop rule, F-36) -> tools on
                        PATH -> Sandbox.session(adapter argv) -> convert, redact -> how it ended (calls, wall,
                        provider, agent) -> Acceptor.accept() (keep-prior, conftest, drop-fail, drop-unit) -> events,
                        audit (F-34) -> ROUND -> summary with the list-price cost (F-48).
    StopRule            flat when the branch % rose by less than flat_pp, compared in hundredths; a rise of exactly
                        flat_pp is not flat (F-35); flat_rounds in a row stop.

Results: results/<module>/<run-id>/ (run.json, curve.tsv, rounds/rNN/{task.txt, traj.jsonl, summary.md,
metrics.json, coverage.json, events/, markers}, suite/). The suite itself lives in the clone at
agent_tests/<run-id>/gcov/system/ (the path the task names). The developer-test ceiling is the build's
(`Build.developer_dir`: work/<module>/developer/upstream.metrics.json, written by `swefuzz developer`).
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from swefuzz import prompts
from swefuzz.agents import registry
from swefuzz.agents.base import Adapter, adapter_for
from swefuzz.agents.budget import Budget, by_tool, ended, reason
from swefuzz.auth import Credentials, resolve
from swefuzz.coverage.scorer import MeasureBroken
from swefuzz.curve import Curve, write_metrics
from swefuzz.records import RunRecord, spent, write_summary
from swefuzz.sandbox import BuildChanged, MemoryCapHit

ROOT = Path(__file__).resolve().parent.parent
TOOL_USE = re.compile(r'"type": *"tool_use"')
REJECTED = re.compile(r'"status": *"rejected"')


class RunStopped(SystemExit):
    """The loop stopped on a rule that needs a person (exit 3) or a refusal (exit 2)."""


@dataclass
class StopRule:
    flat_pp: float = 0.5
    flat_rounds: int = 2

    @staticmethod
    def h(x) -> int:
        """A percentage in hundredths: int(x * 100 + 0.5)."""
        return int(float(x) * 100 + 0.5)

    def is_flat(self, prev, cur) -> bool:
        return self.h(cur) - self.h(prev) < self.h(self.flat_pp)

    def flat_run(self, scores: list) -> int:
        """Flat rounds in a row at the end of the curve: a resumed run counts on from there."""
        n = 0
        for p, c in zip(scores, scores[1:]):
            n = n + 1 if self.is_flat(p, c) else 0
        return n

    def stops(self, flat: int) -> bool:
        return self.flat_rounds > 0 and flat >= self.flat_rounds


@dataclass
class RoundResult:
    round: int
    traj: Path | None = None
    reached: bool = False              # the agent made a tool call (F-38)
    ended: str = ""                    # wall, calls, max_turns, provider, agent, error, none
    calls: int = 0
    provider_end: bool = False
    usage_limit: bool = False
    memory_cap: bool = False
    build_changed: bool = False
    broken: str = ""                   # keep-prior / drop-fail / drop-unit held or failed
    conftest_removed: list[str] = field(default_factory=list)


@dataclass
class RunSummary:
    first: int
    last: int
    stop: str
    exit: int = 0
    measured: list[int] = field(default_factory=list)


def _default_tools(bin_dir: Path, **kw) -> None:
    from swefuzz.feedback.tools import write_path_wrappers
    write_path_wrappers(bin_dir, **kw)


class RoundRunner:
    """All rounds of one run: one target, one agent on one backend, one budget (Protocol)."""

    def __init__(self, target, build, agent: str, backend: str, protocol, results: Path, cpus: int, sandbox, *,
                 scorer=None, acceptor=None, adapter: Adapter | None = None, creds: Credentials | None = None,
                 render=prompts.render, tools=_default_tools, dotenv: Path | None = None, developer: Path | None = None,
                 log=None):
        self.target, self.build, self.protocol, self.cpus, self.sandbox = target, build, protocol, cpus, sandbox
        self.spec = registry.get(agent)
        self.agent, self.backend = agent, backend
        self.results = Path(results)
        self.run_id = self.results.name
        self.budget = Budget(protocol.calls, protocol.cmd_timeout, protocol.round_wall)
        self.creds = creds or resolve(agent, backend, dotenv)
        self.adapter = adapter or adapter_for(self.spec.cli, str(build.venv_python), self.creds)
        self.scorer, self.acceptor = scorer, acceptor
        self.render, self.tools = render, tools
        self.suite_rel = f"agent_tests/{self.run_id}/gcov/system"
        self.suite = Path(build.repo) / self.suite_rel
        self.record = RunRecord(self.results / "run.json")
        self.curve = self.results / "curve.tsv"
        self.developer = Path(developer) if developer else None      # F-13: the build's ceiling, or a whole module's own
        self.memory_file = self.results / "memory.json"
        self.log = log or (lambda s: print(s, file=sys.stderr, flush=True))

    # ---------- paths and state on disk ----------
    def round_dir(self, i: int) -> Path:
        return self.results / "rounds" / f"r{i:02d}"

    def next_round(self) -> int:
        """One past the highest round on disk: the suite's ROUND, its test_rN_ files, measured rounds, curve rows."""
        seen = [0]
        rf = self.suite / "ROUND"
        if rf.is_file() and re.match(r"\d+", rf.read_text()):
            seen.append(int(re.match(r"\d+", rf.read_text()).group()))
        for p in self.suite.glob("test_r*_*.py") if self.suite.is_dir() else []:
            m = re.match(r"test_r(\d+)_", p.name)
            if m:
                seen.append(int(m.group(1)))
        for p in (self.results / "rounds").glob("r*/metrics.json"):
            if re.fullmatch(r"r\d+", p.parent.name):
                seen.append(int(p.parent.name[1:]))
        seen += [r for r, _ in self.curve_rows()]
        return max(seen) + 1

    def curve_rows(self) -> list[tuple[int, str]]:
        """(round, branch %) of every scored row of curve.tsv."""
        if not self.curve.is_file():
            return []
        out = []
        for line in self.curve.read_text().splitlines()[1:]:
            f = line.split("\t")
            if f and f[0].isdigit() and len(f) > 4 and f[4] != "":
                out.append((int(f[0]), f[4]))
        return out

    def stop_scores(self, provider: set[int]) -> list[str]:
        """Branch % per measured round for the stop rule, provider rounds left out (F-37)."""
        return [p for r, p in self.curve_rows() if r not in provider]

    MARKERS = "rounds/r*/build_changed"         # the sessions' markers under the results dir (targeted: its own)

    def build_changed_marker(self) -> Path | None:
        """A session's build_changed marker not older than the build's stamp: nothing counts until a rebuild."""
        stamp = Path(self.build.stamp_file)
        for m in sorted(self.results.glob(self.MARKERS)):
            if not stamp.exists() or m.stat().st_mtime >= stamp.stat().st_mtime:
                return m
        return None

    # ---------- memory asks (F-23): the base, doubled once after a kill at it ----------
    def _mem(self) -> dict:
        try:
            return json.loads(self.memory_file.read_text())
        except (OSError, ValueError):
            return {}

    def mem_base(self, kind: str) -> str:
        from swefuzz.sandbox import SESSION_MEMORY, TEST_MEMORY
        if kind == "session":
            return getattr(self.target, "session_memory", "") or SESSION_MEMORY
        return getattr(self.target, "test_memory", "") or TEST_MEMORY

    def mem_ask(self, kind: str) -> str:
        from swefuzz.sandbox import double
        b = self.mem_base(kind)
        return double(b) if self._mem().get(f"{kind}_killed_at") == b else b

    def mem_double(self, kind: str) -> bool:
        """A kill at the base: the next attempt at twice it (True); a kill at twice it: no more (False)."""
        b = self.mem_base(kind)
        if self.mem_ask(kind) != b:
            return False
        m = self._mem()
        m[f"{kind}_killed_at"] = b
        self.memory_file.parent.mkdir(parents=True, exist_ok=True)
        self.memory_file.write_text(json.dumps(m) + "\n")
        return True

    def with_test_retry(self, step):
        """A step that runs scoring containers: killed at its cap, once more at twice the cap (F-23)."""
        while True:
            self.sandbox.test_memory = self.mem_ask("test")
            try:
                return step()
            except MemoryCapHit:
                if not self.mem_double("test"):
                    raise RunStopped(3) from None
                self.log(f"==> MEMORY: a scoring run was killed at its cap; again once with {self.mem_ask('test')}")

    # ---------- the loop ----------
    def preflight(self) -> None:
        from swefuzz.target import CeilingMissing, StampMismatch
        try:
            self.build.check_stamp()                        # F-04: the build's env stamp matches the lock
            self.build.check_ceiling(self.developer)            # F-13: the developer-test ceiling, not older than the build
        except (StampMismatch, CeilingMissing) as e:
            raise RunStopped(str(e)) from None
        m = self.build_changed_marker()
        if m is not None:
            raise RunStopped(f"the measurement build changed during a session ({m}): rebuild it (swefuzz setup "
                             f"{self.target.name}), then `swefuzz developer {self.target.name}`")

    def want(self) -> dict:
        from swefuzz.agents.base import lock
        lk, cli = lock(), registry.CLIS[self.spec.cli]
        sha = {"claude-code": "CLAUDE_SHA256", "codex": "CODEX_SHA256", "kimi": "KIMI_CODE_TREE_PATCHED_SHA256",
               "grok": "GROK_BUILD_TREE_SHA256"}[self.spec.cli]
        return {"target": self.target.name, "runner": self.run_id, "harness": "gcov", "agent": self.agent,
                "model": self.spec.model, "provider_model": self.spec.id_for(self.backend), "backend": self.backend,
                "effort": self.spec.effort, "max_turns": str(self.budget.calls), "scaffold": self.spec.cli,
                "budget": self.budget.id(), "cli_version": lk.get(f"{cli['lock']}_VERSION", cli["version"]),
                "cli_sha256": lk.get(sha, "")}

    def run(self, rounds: int | None = None, stop_after: int | None = None) -> RunSummary:
        """Up to `rounds` more rounds (default the protocol's cap), never past the cap in the run; stop_after: end
        after that many counted rounds (whole programs). Either way the task states the protocol's cap, the one
        run.json records: `rounds` limits this call only."""
        self.preflight()
        max_total = self.protocol.max_rounds
        rounds = rounds or max_total
        start = self.next_round()
        provider = set(self.record.provider_rounds())
        prov_total = len(provider)
        max_rounds = start + rounds - 1
        cap_total = max_total + prov_total if max_total > 0 else 0
        if cap_total and max_rounds > cap_total:
            max_rounds = cap_total
        if start > max_rounds:
            self.log(f"==> round cap reached: the run has {start - 1 - prov_total} counted rounds; nothing to run")
            return RunSummary(start, start - 1, "cap")
        self.record.check(self.want(), start, {"protocol": {
            "max_rounds": max_total, "flat_pp": self.protocol.flat_pp, "flat_rounds": self.protocol.flat_rounds},
            "cpus": self.cpus, "credentials": self.creds.source})
        rule = StopRule(self.protocol.flat_pp, self.protocol.flat_rounds)
        scores = self.stop_scores(provider)
        prev_pct = scores[-1] if scores else None
        flat = rule.flat_run(scores)
        prov_in_row, r = 0, start - 1
        while r in provider:
            prov_in_row, r = prov_in_row + 1, r - 1
        if rule.stops(flat):
            self.log(f"==> branch coverage flat for {flat} rounds in a row already (stop rule); nothing to run")
            return RunSummary(start, start - 1, "flat")
        self.results.mkdir(parents=True, exist_ok=True)
        summary = RunSummary(start, start - 1, "cap")
        no_traj, done_here, i = 0, 0, start
        while i <= max_rounds:
            summary.last = i
            snap = self._snapshot_suite()
            try:
                stated = max_total if max_total > 0 else max_rounds - prov_total
                res = Round(self, i, counted=i - prov_total, cap=stated).run()
            except BuildChanged as e:           # F-12: a scoring run in acceptance saw the build change
                self._restore_suite(snap)
                self.mark_build_changed(i, str(e))
                return self._stop(summary, "build_changed", 3)
            except RunStopped:
                self._restore_suite(snap)
                raise
            except Exception as e:              # F-38: a round that did not finish is no round
                self._restore_suite(snap)
                self.log(f"==> round {i}: not finished ({type(e).__name__}: {e}); not counted, suite restored")
                raise RunStopped(3) from e
            if res.build_changed:
                self._restore_suite(snap)
                self.log(f"==> round {i}: the measurement build changed during the session; not counted, suite "
                         "restored; stopping. Rebuild it, measure the developer tests again, then rerun (round "
                         f"{i} again)")
                return self._stop(summary, "build_changed", 3)
            if res.memory_cap:
                self._restore_suite(snap)
                if not self.mem_double("session"):
                    self.log(f"==> MEMORY: round {i}'s session was killed at its cap again; stopping. Set "
                             "session_memory in the conf higher and rerun")
                    return self._stop(summary, "memory", 3)
                self.log(f"==> MEMORY: round {i}'s session was killed at its cap; round {i} again with "
                         f"{self.mem_ask('session')}")
                if res.usage_limit:
                    return self._stop(summary, "usage_limit", 0)
                continue
            if res.broken and res.reached:
                self._restore_suite(snap)
                self.log(f"==> round {i}: not measured: {res.broken}; not counted, suite restored; stopping")
                return self._stop(summary, "measure_broken", 3)
            if not res.reached:
                shutil.rmtree(snap, ignore_errors=True)
                no_traj += 1
                self.log(f"==> round {i} never reached the model ({no_traj} in a row)")
                if no_traj >= 2:
                    return self._stop(summary, "unreached", 3)
                if res.usage_limit:
                    return self._stop(summary, "usage_limit", 0)
                continue                        # the same round number again (F-38)
            no_traj = 0
            broken = self.measure(i, res)
            if broken:                          # F-12, F-20, F-38: no scored row is no round
                self._restore_suite(snap)
                return self._stop(summary, broken, 3)
            shutil.rmtree(snap, ignore_errors=True)
            summary.measured.append(i)
            if res.provider_end:
                self.record.add_provider_round(i)
                provider.add(i)
                prov_total, prov_in_row = prov_total + 1, prov_in_row + 1
                max_rounds += 1
                if max_total > 0:
                    max_rounds = min(max_rounds, max_total + prov_total)
                self.log(f"==> PROVIDER: round {i} ended by the model provider; kept and measured, counts toward "
                         f"neither the stop rule nor the round cap ({prov_in_row} in a row)")
                if prov_in_row >= 2:
                    return self._stop(summary, "provider", 0)
            else:
                prov_in_row = 0
            if res.usage_limit:
                self.log(f"==> usage limit reached during round {i}; stopping (rerun to resume)")
                return self._stop(summary, "usage_limit", 0)
            if not res.provider_end:
                cur = self.stop_scores(provider)[-1]
                if prev_pct is not None:
                    if rule.is_flat(prev_pct, cur):
                        flat += 1
                        self.log(f"==> round {i} flat: branch {prev_pct} -> {cur} (< {rule.flat_pp:g} pp; {flat} "
                                 "in a row)")
                    else:
                        flat = 0
                prev_pct = cur
                if rule.stops(flat):
                    return self._stop(summary, "flat", 0)
                done_here += 1
                if stop_after and done_here >= stop_after:
                    return self._stop(summary, "stop_after", 0)
            i += 1
        return summary

    def _stop(self, summary: RunSummary, why: str, code: int) -> RunSummary:
        summary.stop, summary.exit = why, code
        self.log(f"==> stopped after round {summary.last} ({why})")
        return summary

    def mark_build_changed(self, i: int, why: str) -> None:
        """The marker preflight reads: nothing runs on this build until it is rebuilt (F-12)."""
        d = self.round_dir(i)
        d.mkdir(parents=True, exist_ok=True)
        (d / "build_changed").write_text(f"measurement build changed during round {i}: {why}\n")
        self.log(f"==> round {i}: the measurement build changed ({why}); not counted, suite restored; stopping. "
                 "Rebuild it, measure the developer tests again, then rerun")

    def _snapshot_suite(self) -> Path:
        snap = Path(tempfile.mkdtemp(prefix="swefuzz-suite."))
        if self.suite.is_dir():
            shutil.copytree(self.suite, snap, dirs_exist_ok=True, symlinks=True)
        return snap

    def _restore_suite(self, snap: Path) -> None:
        shutil.rmtree(self.suite, ignore_errors=True)
        self.suite.mkdir(parents=True, exist_ok=True)
        shutil.copytree(snap, self.suite, dirs_exist_ok=True, symlinks=True)
        shutil.rmtree(snap, ignore_errors=True)
        self.sync_suite()

    def sync_suite(self) -> None:
        """The suite copied out of the clone into results/<module>/<run-id>/suite/ (mirror)."""
        dst = self.results / "suite"
        shutil.rmtree(dst, ignore_errors=True)
        if self.suite.is_dir():
            shutil.copytree(self.suite, dst, symlinks=True,
                            ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))

    # ---------- measurement after a round ----------
    def measure(self, i: int, res: RoundResult) -> str:
        """The suite measured (incremental), metrics.json and coverage.json kept in the round's dir, a curve row
        (F-20, F-21). Returns "" when measured, else why not (the run stops, F-38): build_changed (F-12),
        measure_broken (Scorer's MeasureBroken, F-20), measure_failed."""
        rdir = self.round_dir(i)
        conftest = rdir / "conftest_removed"
        try:
            report, metrics = self.with_test_retry(lambda: self.scorer.measure_suite(
                self.suite, cache=self.results / "measure-cache", prepass=self.results / "prepass", round_id=f"r{i}",
                empty_ok=conftest if conftest.is_file() else None))
        except RunStopped:
            raise
        except BuildChanged as e:
            self.mark_build_changed(i, str(e))
            return "build_changed"
        except MeasureBroken as e:
            (rdir / "measure_broken").write_text(f"measurement broken in round {i}: {e}\n")
            self.log(f"==> round {i}: the measurement is broken ({e}); not counted, suite restored; stopping")
            return "measure_broken"
        except Exception as e:
            self.log(f"==> round {i} measurement failed ({type(e).__name__}: {e}); stopping")
            return "measure_failed"
        branch = ((metrics or {}).get("coverage") or {}).get("branch") or {}
        if branch.get("pct") in (None, ""):
            self.log(f"==> round {i}: the measurement left no branch % ; stopping")
            return "measure_failed"
        report.save(rdir / "coverage.json")
        metrics.setdefault("coverage_json", "coverage.json")          # the next round's cache seed reads it
        write_metrics(rdir / "metrics.json", metrics)
        Curve(self.curve).append(i, metrics, spent(sorted((self.results / "rounds").glob("r*/summary.md"))))
        self.log(f"==> round {i}: branch {branch.get('pct')}% ({branch.get('covered')}/{branch.get('total')})")
        return ""

    def last_metrics(self, before: int) -> Path | None:
        """The metrics.json of the latest measured round before round `before` (coverage-gaps's cache seed)."""
        found = [p for p in (self.results / "rounds").glob("r*/metrics.json")
                 if re.fullmatch(r"r\d+", p.parent.name) and int(p.parent.name[1:]) < before]
        return max(found, key=lambda p: int(p.parent.name[1:])) if found else None


class Round:
    """One coverage round: one session and the acceptance of what it wrote."""

    targeted = False                    # a targeted unit: drop-fail on the unit's file, no prepass or cache

    def __init__(self, runner: RoundRunner, number: int, counted: int, cap: int):
        self.r, self.i, self.counted, self.cap = runner, number, counted, cap
        self.dir = runner.round_dir(number)

    def task_env(self) -> dict[str, str]:
        """The TASK_* variables of this round (prompts.task_env): the counted round and the cap the
        task states (F-36, F-37), and the round whose conftest.py the harness removed (F-32)."""
        p, b = self.r.protocol, self.r.budget
        conftest = None
        prev = self.r.round_dir(self.i - 1) / "conftest_removed"
        if self.i > 1 and prev.is_file():
            m = re.match(r"round \d+, told as round (\d+):", prev.read_text())
            conftest = int(m.group(1)) if m else self.i - 1
        return prompts.task_env(self.r.target, agent_tests=self.r.suite_rel, round_no=self.i,
                                counted_round=self.counted, max_turns=b.calls, max_rounds=self.cap,
                                flat_pp=p.flat_pp, flat_rounds=p.flat_rounds, cmd_timeout_s=b.cmd_timeout,
                                round_wall_s=b.round_wall, conftest_round=conftest)

    def task(self) -> str:
        """The rendered task (no trailing newline), the unit violations of the last round appended (F-26)."""
        text = self.r.render(prompts.ROUND, self.task_env()).rstrip("\n")
        violations = self.r.suite / "unit_violations.txt"            # F-26: the next task lists them
        if violations.is_file() and violations.stat().st_size:
            text += ("\n\n## Deleted after the last round: these never started the program\n\n"
                     + violations.read_text().rstrip("\n"))
        return text

    def session_env(self, run_dir: Path) -> dict[str, str]:
        budget, build, t = self.r.budget, self.r.build, self.r.target
        venv = Path(build.venv_python).parent.parent
        bindir = str(Path(build.plain_binary).parent)
        env = {"PATH": f"{run_dir}/bin:{venv}/bin:{bindir}:/usr/local/bin:/usr/bin:/bin", "VIRTUAL_ENV": str(venv),
               "PYTHONPATH": str(ROOT / "swefuzz" / "suite" / "plugin"), "PYTEST_ADDOPTS": self._pytest_addopts(),
               "PAGER": "cat", "MANPAGER": "cat", "LESS": "-R", "SWEFUZZ_PYTEST_WORKERS": str(self.r.cpus)}
        for kv in (t.cli_env or "").replace("{bindir}", bindir).split():
            k, _, v = kv.partition("=")
            env[k] = v
        env.update({"SWEFUZZ_BINARY": str(build.plain_binary), "SWEFUZZ_CLI_ENV": t.cli_env or "",
                    "SWEFUZZ_ENTRY": t.binary, "SWEFUZZ_LANG": "c",
                    "SWEFUZZ_EVENTS": "/tmp/swefuzz-events",
                    "SWEFUZZ_COV_CACHE": "/tmp/coverage-gaps-cache"})
        env.update(self.r.adapter.session_env(budget))
        return env

    def _pytest_addopts(self) -> str:
        try:
            from swefuzz.suite.runner import agent_pytest_addopts
        except ImportError:
            return ""
        os.environ["SWEFUZZ_PYTEST_WORKERS"] = str(self.r.cpus)
        return agent_pytest_addopts(Path(self.r.build.venv_python))

    def run(self) -> RoundResult:
        res = RoundResult(self.i)
        prior = self.start()
        self.session(res)
        self.accept(prior, res)
        self.finish(res)
        return res

    def start(self) -> Path:
        """The round's dir (an earlier attempt of this round, not counted, kept as rNN.tryK), the workspace swept,
        the suite's conftest.py purged, the prior tests snapshot."""
        r = self.r
        if self.dir.is_dir() and any(self.dir.iterdir()):
            k = 1
            while self.dir.with_name(f"{self.dir.name}.try{k}").exists():
                k += 1
            self.dir.rename(self.dir.with_name(f"{self.dir.name}.try{k}"))
        self.dir.mkdir(parents=True, exist_ok=True)
        sweep = getattr(r.build, "sweep", None)
        if sweep is not None:
            sweep()
        r.suite.mkdir(parents=True, exist_ok=True)
        from swefuzz.suite.accept import purge_conftest
        purge_conftest(r.suite)
        return r.acceptor.snapshot(r.suite)

    def tool_kwargs(self, run_dir: Path) -> dict:
        return {"build": self.r.build, "suite_rel": self.r.suite_rel, "mode": "round"}

    def seed_cache(self, tmp: Path) -> None:
        """coverage-gaps's incremental cache in the session's /tmp, seeded from the last measurement when the suite
        is what it measured (cov-cache-seed; a speed-up only, a failure is ignored)."""
        prev = self.r.last_metrics(self.i)
        if prev is None:
            return
        try:
            from swefuzz.feedback.gap_report import seed_cov_cache
            from swefuzz.suite.runner import c_cov_of
            b = self.r.build
            with contextlib.redirect_stdout(sys.stderr):
                seed_cov_cache(Path(b.repo).resolve(), self.r.suite_rel, prev, tmp / "coverage-gaps-cache",
                               c_cov_of(Path(b.build_dir).resolve(), Path(b.measure_binary).resolve(),
                                        b.target.cov_source, b.target.cov_omit))
        except Exception as e:                  # noqa: BLE001 - a failed seed is ignored
            self.r.log(f"==> cov-cache-seed: {type(e).__name__}: {e} (the first coverage-gaps runs it all)")

    def session(self, res: RoundResult) -> None:
        """Tools, task, the session in its container, then its record converted, kept and redacted."""
        r = self.r
        from swefuzz.sandbox import run_dir_home
        run_dir = Path(tempfile.mkdtemp(prefix="run.", dir=run_dir_home()))
        tmp = Path(tempfile.mkdtemp(prefix="swefuzz-sbx."))
        try:
            (run_dir / "bin").mkdir()
            r.tools(run_dir / "bin", **self.tool_kwargs(run_dir))
            self.seed_cache(tmp)
            text = self.task()
            (self.dir / "task.txt").write_text(text + "\n")
            task = run_dir / "task.txt"
            task.write_text(text)
            r.adapter.prepare(run_dir, r.budget)
            argv = r.adapter.session_argv(task, r.spec, r.backend, r.budget)
            traj = self.dir / "traj.jsonl"
            out = self.dir / r.adapter.raw_suffix if r.adapter.raw_suffix else traj
            res.traj = traj
            r.log(f"==> {r.target.name} r{self.i} (told round {self.counted} of at most {self.cap}): {r.agent} on "
                  f"{r.backend}, {r.budget.calls} calls, {r.cpus} CPUs")
            name = re.sub(r"[^A-Za-z0-9_.-]", "-", f"swefuzz-{r.target.name}-{r.run_id}-r{self.i}-"
                                                   f"{time.strftime('%Y%m%d-%H%M%S')}")[-120:]
            outcome = r.sandbox.session(argv, out=out, repo=r.build.repo, suite=r.suite, build=r.build.build_dir,
                                        run_dir=run_dir, tmp=tmp, env=self.session_env(run_dir), creds=r.creds,
                                        cpus=r.cpus, memory=r.mem_ask("session"), name=name, binds=r.adapter.binds())
            self.after_session(outcome, out, traj, tmp, res)
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)
            subprocess.run(["chmod", "-R", "u+rwX", str(tmp)], capture_output=True)
            shutil.rmtree(tmp, ignore_errors=True)

    def after_session(self, outcome, out: Path, traj: Path, tmp: Path, res: RoundResult) -> None:
        r = self.r
        if out != traj and out.is_file():
            if r.adapter.convert(out, traj) != 0:
                r.log(f"==> the trajectory of {out.name} is incomplete (its cost is unknown)")
        r.adapter.keep(tmp, self.dir / "session")
        events = tmp / "swefuzz-events"
        if events.is_dir():
            shutil.move(str(events), str(self.dir / "events"))
        wall = tmp / Path("/tmp/swefuzz-round-cap.json").name
        if wall.is_file():
            shutil.move(str(wall), str(self.dir / "wall_cap"))
        # the credentials out of everything this round wrote (F-47): the round dir, the suite, the tmp
        leaked = r.adapter.redact([self.dir, r.suite, tmp], r.creds.secrets)
        if leaked:
            (self.dir / "secret_leak").write_text("".join(f"{p}\n" for p in leaked))
            r.log(f"==> a credential value was in {len(leaked)} file(s), replaced; see {self.dir / 'secret_leak'}")
        if outcome.tmp_limit:
            (self.dir / "tmp_limit").write_text("the session's /tmp passed its cap; the session was stopped\n")
        if outcome.build_changed:
            res.build_changed = True
            (self.dir / "build_changed").write_text("measurement build changed during the session:\n"
                                                    + "\n".join(outcome.build_changed[:40]) + "\n")
        res.ended, res.calls = ended(traj, self.dir / "wall_cap")
        if res.ended == "provider":
            res.provider_end = True
            (self.dir / "provider_end").write_text(f"round {self.i} ended by the model provider after {res.calls} "
                                                   f"tool calls ({time.strftime('%FT%T')}): {reason(traj)}\n")
        if outcome.oom:
            res.memory_cap = True
            (self.dir / "memory_cap").write_text(f"session killed at its memory cap in round {self.i}\n")
        text = traj.read_text(errors="replace") if traj.is_file() else ""
        res.reached = bool(TOOL_USE.search(text))
        res.usage_limit = bool(REJECTED.search(text))
        if res.usage_limit:
            (self.dir / "usage_limit").write_text(f"usage limit reached during round {self.i}\n")

    def accept(self, prior: Path, res: RoundResult) -> None:
        """keep-prior, conftest purge, drop-fail, drop-unit (Acceptor); skipped on a changed build (F-12) or a session
        killed at its cap (its tests are restored anyway)."""
        r = self.r
        if res.build_changed or res.memory_cap:
            return
        session = {"round": self.i, "counted": self.counted, "ended": res.ended, "calls": res.calls,
                   "cpus": r.cpus, "agent": r.agent, "backend": r.backend}
        a = r.with_test_retry(lambda: r.acceptor.accept(r.suite, prior, f"r{self.i}", prepass=r.results / "prepass",
                                                        cache=r.results / "measure-cache", session=session,
                                                        targeted=self.targeted))
        (self.dir / "accept.log").write_text(a.log or "")
        if a.conftest_removed:
            res.conftest_removed = list(a.conftest_removed)
            rel = [os.path.relpath(p, r.build.repo) if os.path.isabs(p) else p for p in a.conftest_removed]
            (self.dir / "conftest_removed").write_text(
                f"round {self.i}, told as round {self.counted}: the harness removed the agent-written conftest.py "
                f"after the session ({time.strftime('%FT%T')}); the next round's task says so\n" + "\n".join(rel)
                + "\n")
        if a.status != "ok":
            res.broken = f"acceptance {a.status} (dropped failing {a.dropped_failing}, unit {a.dropped_unit})"
            (self.dir / "measure_broken").write_text(f"{res.broken} in round {self.i} ({time.strftime('%FT%T')})\n"
                                                     + (a.log or ""))

    def finish(self, res: RoundResult) -> None:
        r = self.r
        from swefuzz.feedback import events
        from swefuzz.suite.incremental import _suite_files
        from swefuzz.suite.runner import audit_tests
        if (self.dir / "events").is_dir():              # the in-session record's last lines (events-close)
            tests, support = _suite_files(r.suite) if r.suite.is_dir() else ({}, {})
            now = round(time.time(), 3)
            events.close(self.dir / "events", [
                {"kind": "meta", "t0": now, "round": str(self.i), "target": r.target.name, "runner": r.run_id,
                 "harness": "gcov", "model": r.spec.model, "backend": r.backend, "max_turns": str(r.budget.calls),
                 "scaffold": r.spec.cli, "budget": r.budget.id(), "ended": res.ended, "tool_calls": str(res.calls),
                 "traj": "traj.jsonl", "session_cpus": str(r.cpus)},
                {"kind": "round-end", "t0": now, "tests": tests, "support": support}])
        lines = audit_tests(r.suite) if r.suite.is_dir() else []    # F-34: tests that name coverage internals
        if lines:
            (self.dir / "audit").write_text("\n".join(lines) + "\n")
        if res.reached and not res.build_changed and not res.memory_cap and self.i > 0:
            (r.suite / "ROUND").write_text(f"{self.i}\n")
        r.sync_suite()
        extra = [f"- session_cpus: {r.cpus} (pinned), pytest workers {r.cpus}",
                 f"- memory: session {r.mem_ask('session')}, scoring runs {r.mem_ask('test')}"]
        if res.ended:
            extra.append(f"- round end: {res.ended}, {res.calls} of {r.budget.calls} tool calls (limits: command "
                         f"{r.budget.cmd_timeout}s, round {r.budget.round_wall}s)")
            extra.append("- tool calls by tool: " + (", ".join(f"{k} {v}" for k, v in by_tool(res.traj)) or "none"))
        if res.conftest_removed:
            extra.append("- conftest.py removed by the harness after the session (only test_*.py files are kept; "
                         f"the next round is told): {' '.join(res.conftest_removed)}")
        if res.traj and res.traj.is_file():
            _, priced = write_summary(res.traj, self.dir / "summary.md", extra)
            if not priced:
                r.log(f"==> round {self.i}: cost UNPRICED (see {self.dir / 'summary.md'})")


def main(args) -> int:
    """`swefuzz rounds <module> --agent A --backend B [--rounds N] [--stop-after K] [--cpus N] [--run-id ID]`."""
    from swefuzz import cli
    ctx = cli.context(args)
    runner = RoundRunner(ctx.target, ctx.build, args.agent, args.backend, ctx.protocol,
                         ctx.results / ctx.target.name / (args.run_id or registry.runner_id(registry.get(args.agent))),
                         args.cpus, ctx.sandbox, scorer=ctx.scorer, acceptor=ctx.acceptor, dotenv=args.dotenv)
    s = runner.run(args.rounds, args.stop_after)
    print(f"rounds {s.first}..{s.last}: {s.stop}")
    return s.exit
