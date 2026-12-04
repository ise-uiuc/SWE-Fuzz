"""Triage (Algorithm FindBugs): one HeadlessJob per batch file of the pretriage queue (prompts/triage-job.md wrapping
the batch, which prompts/triage-batch.md made), 25 clusters per batch; verdicts merged into triage/verdicts.json.

A batch whose job stopped at the turn limit runs again as two halves, down to one item, which runs once more with
1.5x the turns (MORE_TURNS) and is then parked for a person; an item that had ceil(log2(size of its first batch)) + 2
runs is parked too (the spend bound). A batch whose job ended FILTERED or REFUSED is given up (its rows get no
verdict, the other batches go on); with a failure besides (a credential value in its output, a link in out/) it is
held for a person. A person's <job dir>/person/verdicts.json (and person/<queue dir>/) stands for the job's out/.

    triage/<batch>/          the job dir of queue/<batch>.md
    triage/runs.jsonl        every job started ({"job", "items", "max_turns", "at"}): the spend bound counts them
    triage/<queue dir>/      the verdict's files (reduced input, cmd.txt, notes.md, ...), from the job's out/
    triage/verdicts.json     every item's verdict, with job_dir, model and cost
"""
from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path
from typing import TYPE_CHECKING, Sequence

from swefuzz.bugs.failsite import root_key
from swefuzz.bugs.jobs import HeadlessJob, job_end, job_ok, move_aside, read_json, run_all
from swefuzz.bugs.mining import PROMPTS, merging, one_per_signature, project, unmatched
from swefuzz.bugs.oracle import oracle_run

if TYPE_CHECKING:
    from swefuzz.sandbox import Sandbox

BATCH_MAX = 25                              # items per triage batch file (pretriage's and the traj findings')
TRIAGE_TURNS, MORE_TURNS = 150, 225         # a job's turns, and 1.5x for a one-item batch at the limit
# a batch file's cluster row: pretriage's "| <rank> | `<queue dir>` |", the traj batch's "| `<queue dir>` |"
ROW_RE = re.compile(r"\| (?:\d+ \| )?`([^`]+)`")
# triage/<cluster>/ names a job's out/ may not bring in (a job dir's own meta.json; the host's check files)
HOST_OWNED = re.compile(r"check\.json|dupcheck\.txt|dup_review\.json|latest\.json|latest\.txt|latest-build\.log"
                        r"|meta\.json|open_prs\.json|open_prs_judge\.json|open_prs_judge|open_prs_override\.json")


def fill(text: str, var: dict) -> str:
    for k, v in var.items():
        text = text.replace("{{" + k + "}}", v)
    return text


def md_cell(x) -> str:
    """A model's text in a table cell never starts a line of its own, so it cannot add a cluster row (ROW_RE)."""
    return str(x).replace("|", "\\|").replace("\n", " ")


def last_batch(Q: Path) -> int:
    """The highest NN of Q's batch-NN* files, split ones (.split) included."""
    return max([int(m.group(1)) for b in Q.glob("batch-*") if (m := re.match(r"batch-(\d+)", b.name))] or [0])


def batch_ids(b: Path) -> dict[int, str]:
    """Batch file b's cluster rows: line index -> queue dir name; only rows that name a dir of b's queue."""
    return {i: n for i, x in enumerate(b.read_text().splitlines())
            if (m := ROW_RE.match(x)) and (n := Path(m.group(1)).name) != ".." and (b.parent / n).is_dir()}


def queue_batches(Q: Path) -> dict[Path, list[str]]:
    """Queue Q's batch files and their rows: the rows triage owes a verdict."""
    return {b: list(batch_ids(b).values()) for b in sorted(Q.glob("batch-*.md"))}


def subset_batch(b: Path, keep: list[int], to: Path) -> Path:
    """Every line of b minus the cluster rows not in keep (batch_ids' line indexes) -> to."""
    ids = batch_ids(b)
    to.write_text("".join(x for i, x in enumerate(b.read_text().splitlines(keepends=True)) if i not in ids or i in keep))
    return to


def split_batch(b: Path, names: list[str]) -> list[Path]:
    """b's cluster rows in len(names) parts in order, each part every line of b minus the other parts' rows; b itself
    -> <b>.md.split, out of the batch-*.md glob."""
    rows, k = list(batch_ids(b)), len(names)
    out = [subset_batch(b, rows[len(rows) * j // k:len(rows) * (j + 1) // k], b.with_name(name))
           for j, name in enumerate(names)]
    b.rename(b.with_name(b.name + ".split"))
    return out


def at_limit(jd: Path, rows: int) -> str | None:
    """What the next run does with a batch of `rows` rows whose job stopped at the turn limit: "split" in halves;
    one item: "more turns" once, then "parked". None: the job did not stop at the turn limit."""
    m = read_json(jd / "meta.json") or {}
    if m.get("stop") != "error_max_turns":
        return None
    return "split" if rows > 1 else "more turns" if (m.get("max_turns") or TRIAGE_TURNS) < MORE_TURNS else "parked"


def runs(T: Path) -> list[dict]:
    f = T / "runs.jsonl"
    return [json.loads(x) for x in f.read_text().splitlines() if x.strip()] if f.exists() else []


def parked(jd: Path, ids: list[str], R: list[dict]) -> bool:
    """A batch not triaged runs no more: its one item stopped at the limit with MORE_TURNS, or an item has had its
    ceil(log2(size of the first batch it ran in)) + 2 runs."""
    def spent(c):
        n = [len(r["items"]) for r in R if c in r["items"]]
        return bool(n) and len(n) >= (n[0] - 1).bit_length() + 2
    return at_limit(jd, len(ids)) == "parked" or any(map(spent, ids))


def person_out(jd: Path) -> Path | None:
    """<job dir>/person/: a person's verdicts.json and <queue dir>/ dirs, read in place of the job's out/."""
    p = jd / "person"
    return p if (p / "verdicts.json").exists() else None


def triaged(jd: Path, ids: list[str]) -> bool:
    """A person's verdicts, or an ok job whose verdicts.json has every row."""
    v = read_json(jd / "out" / "verdicts.json")
    got = [x.get("id") for x in v if isinstance(x, dict)] if isinstance(v, list) else []
    return person_out(jd) is not None or job_ok(jd, "verdicts.json") and all(c in got for c in ids)


def blocked(jd: Path) -> str | None:
    """"given up" (FILTERED or REFUSED, nothing besides), "held" (with a failure besides), None."""
    end, besides = job_end(jd)
    return None if not end else "held" if besides else "given up"


def host_owned(top: Path):
    return lambda dp, names: {n for n in names if Path(dp) == top and HOST_OWNED.fullmatch(n)}


def clear_cluster(c: Path) -> None:
    for f in c.iterdir() if c.is_dir() else ():
        if not HOST_OWNED.fullmatch(f.name):
            shutil.rmtree(f) if f.is_dir() and not f.is_symlink() else f.unlink()


def merge(jobs: dict[Path, list[str]], T: Path) -> tuple[list[dict], list[str]]:
    """Every job's out/verdicts.json (or person/'s) -> one list (job_dir, cost and the model that decided per item; a
    later job's verdict for an item replaces the earlier one's), out/<cluster>/ -> T/<cluster>/. jobs: job dir -> the
    queue dir names of its batch file's rows. Returns (items, problems)."""
    items, problems, seen = [], [], {}
    for jd, ids in jobs.items():
        m = read_json(jd / "meta.json")
        out, step = person_out(jd), at_limit(jd, len(ids))
        by = "person" if out else (m or {}).get("model")
        if not out and (not m or not m.get("ok")):
            why = "no meta.json" if not m else "rc " + str(m.get("rc"))
            if step:
                why = ("turn limit: the rerun splits its batch in two" if step == "split"
                       else f"turn limit: the rerun gives its one item {MORE_TURNS} turns")
            problems.append(f"{jd}: job not ok ({why})")
            continue
        out = out or jd / "out"
        v = read_json(out / "verdicts.json")
        if not isinstance(v, list):
            problems.append(f"{jd}: no {out.name}/verdicts.json list")
            continue
        cost = (m or {}).get("cost_usd")
        for it in v:
            if not isinstance(it, dict) or not it.get("id"):
                problems.append(f"{jd}: verdict without id: {str(it)[:80]}")
                continue
            # its own batch's rows only (queue dir names): an id naming another dir must not write over it
            if it["id"] not in ids:
                problems.append(f"{jd}: refused verdict id {str(it['id'])[:80]!r} (not a row of its batch file)")
                continue
            it = dict(it, job_dir=str(jd), job_cost_usd=cost, model=by,
                      cost_usd=round(cost / len(v), 4) if isinstance(cost, (int, float)) else None)
            if it["id"] in seen:
                problems.append(f"{it['id']}: in {seen[it['id']]} and {jd}; kept the later")
                old = next(x for x in items if x["id"] == it["id"])
                it["replaces"] = {"verdict": old.get("verdict"), "model": old.get("model")}
                items = [x for x in items if x["id"] != it["id"]]
                clear_cluster(T / it["id"])
            seen[it["id"]] = str(jd)
            items.append(it)
            src = out / it["id"]
            if src.is_dir():                                    # no link followed
                shutil.copytree(src, T / it["id"], dirs_exist_ok=True, symlinks=True, ignore=host_owned(src))
        got = [it.get("id") for it in v if isinstance(it, dict)]
        miss = [c for c in ids if c not in got]
        if miss:
            problems.append(f"{jd}: no verdict for {', '.join(miss)} (rows of its batch file)")
    return items, problems


def cluster_roots(results: Path, Q: Path, clusters: list[dict]) -> list[str]:
    """The root key of each cluster's first representative replay row's failure, in clusters' order ("" when none
    names a place); the reps of the clusters.jsonl row itself, else of its queue dir's meta.json."""
    recs = {}
    for i, c in enumerate(clusters):
        reps = c.get("reps")
        if not reps and c.get("dir"):
            reps = (read_json(Q / c["dir"] / "meta.json") or {}).get("reps")
        if reps and reps[0].get("rec"):
            recs.setdefault(str(reps[0]["rec"]), []).append(i)
    out = [""] * len(clusters)
    if results.exists():
        with open(results, "rb") as fh:
            for line in fh:
                m = re.search(rb'"rec": "((?:[^"\\]|\\.)*)"', line)
                if m and (at := recs.get(json.loads(b'"' + m.group(1) + b'"'))):
                    for i in at:
                        out[i] = merging(root_key(json.loads(line).get("site") or {}))
    return out


class Triage:
    """Triage of one pretriage queue. T: the triage dir; checking: CheckingBuild.spec(); release, release_tree: the
    release binary and its tree; corpus: the capture's corpus dirs (mounted read-only for the reruns)."""

    def __init__(self, T: Path, queue: Path, results: Path, *, url: str, checking: dict, release: Path,
                 release_tree: Path, corpus: Sequence[Path] = (), sandbox: Sandbox, backend: str = "subscription",
                 parallel: int = 4, creds=None):
        self.T, self.Q, self.results = Path(T), Path(queue), Path(results)
        self.url, self.o, self.release, self.release_tree = url, checking, release, release_tree
        self.corpus, self.sandbox, self.backend, self.parallel, self.creds = list(corpus), sandbox, backend, parallel, creds

    def var(self) -> dict[str, str]:
        o = self.o
        return {"PROJECT": project(self.url), "RELEASE": str(self.release), "ORACLE_RUN": oracle_run(o),
                "SOURCE": o["tree"], "COMMIT": o.get("commit") or "", "ORACLE": o["bin"]}

    def batches(self, findings: Sequence[dict] = ()) -> list[Path]:
        """Fill the placeholders of pretriage's batch files; the mining findings that reproduce and match no replay
        cluster go into the queue (traj-<job>-<dir>/) and into batch files of their own, BATCH_MAX rows each."""
        Q, var = self.Q, self.var()
        files = sorted(Q.glob("batch-*.md"))
        for b in files:
            b.write_text(fill(b.read_text(), var))
        clusters = [json.loads(x) for x in (Q / "clusters.jsonl").read_text().splitlines() if x.strip()] \
            if (Q / "clusters.jsonl").exists() else []
        new = one_per_signature(unmatched(list(findings), clusters, cluster_roots(self.results, Q, clusters)))
        rows = []
        for f in new:
            src, qd = Path(f.pop("_dir")), Q / f.pop("_qname")
            shutil.copytree(src, qd, dirs_exist_ok=True, symlinks=True)   # the job removed links; never follow one
            (qd / "finding.json").write_text(json.dumps(f, indent=1) + "\n")
            rows.append(f"| `{qd}` | {md_cell(f.get('kind'))} | {md_cell(str(f.get('signature'))[:100])} | "
                        f"{md_cell(f.get('options') or '-')} | {md_cell(str(f.get('release'))[:60])} |")
        n = last_batch(Q)
        tpl = re.sub(r"<!--.*?-->\n*", "", (PROMPTS / "triage-batch.md").read_text(), flags=re.S)
        for i in range(0, len(rows), BATCH_MAX):
            chunk = rows[i:i + BATCH_MAX]
            ctx = (f"This batch comes from the session transcripts (mining jobs under {self.T.parent / 'traj'}), not "
                   f"from the replay: {len(chunk)} of the {len(rows)} findings that match no replay cluster. Each queue "
                   "dir holds the mining job's files: the input, cmd.txt (the arguments, with INPUT standing for the "
                   "input file), repro_release.txt, repro_oracle.txt, source.txt (session and tool call) and "
                   "finding.json; there is no meta.json.")
            table = "\n".join(["| queue dir | kind | signature | options | release |", "|---|---|---|---|---|", *chunk])
            n += 1
            name = Q / f"batch-{n:02d}.md"
            name.write_text(fill(tpl, dict(var, CONTEXT=ctx, CLUSTERS=table, OUTDIR=str(Q / "<queue dir>" / "triage"))))
            files.append(name)
        return files

    def jobs(self) -> list[HeadlessJob]:
        """One job per batch file not triaged yet (not blocked, not parked); a batch at the turn limit split or given
        more turns first. Each job is recorded in runs.jsonl."""
        Q, T, o = self.Q, self.T, self.o
        T.mkdir(parents=True, exist_ok=True)
        rows = {b: ids for b in sorted(Q.glob("batch-*.md")) if not triaged(T / b.stem, ids := [*batch_ids(b).values()])}
        R, todo, n = runs(T), {}, last_batch(Q)
        for b, ids in rows.items():
            jd = T / b.stem
            if blocked(jd) or parked(jd, ids, R):
                continue
            k, step = -(-len(ids) // BATCH_MAX), at_limit(jd, len(ids))
            move_aside(jd)
            if k > 1:                               # a batch over BATCH_MAX rows: new batches of at most 25
                todo |= dict.fromkeys(split_batch(b, [f"batch-{n + j:02d}.md" for j in range(1, k + 1)]), TRIAGE_TURNS)
                n += k
            elif step == "split":
                todo |= dict.fromkeys(split_batch(b, [f"{b.stem}-1.md", f"{b.stem}-2.md"]), TRIAGE_TURNS)
            else:
                todo[b] = MORE_TURNS if step == "more turns" else TRIAGE_TURNS
        jobs, stamp = [], time.strftime("%Y%m%d-%H%M%S")
        ro = [str(Q), o["tree"], str(self.release_tree), *(str(c) for c in self.corpus if Path(c).is_dir())]
        for b, turns in todo.items():
            for cid in batch_ids(b).values():       # an earlier run's files must not mix with this run's
                if (T / cid).exists():
                    old, n = T / f"{cid}.old-{stamp}", 1
                    while old.exists():
                        n += 1
                        old = T / f"{cid}.old-{stamp}-{n}"
                    (T / cid).rename(old)
            jobs.append(HeadlessJob(T / b.stem, PROMPTS / "triage-job.md", {"BATCH": b.read_text(), "JOBS": "8"},
                                    sandbox=self.sandbox, backend=self.backend, kind="triage", cpus=8,
                                    max_turns=turns, ro=ro, path=[str(Path(o["bin"]).parent)], creds=self.creds))
        with open(T / "runs.jsonl", "a") as f:
            f.writelines(json.dumps({"job": b.stem, "items": [*batch_ids(b).values()], "max_turns": t, "at": stamp})
                         + "\n" for b, t in todo.items())
        return jobs

    def run(self) -> dict:
        """Jobs until none is left to start (splits and retries included), then merge(). A pass whose every job
        raised before its session (no credentials, a model outside the registry) stops the loop."""
        while jobs := self.jobs():
            metas = run_all(jobs, self.parallel)
            if all("error" in m for m in metas):
                break
        return self.merge()

    def merge(self) -> dict:
        """triage/verdicts.json from every batch's job (or person/). Returns {"status": "done" | "parked" | "held" |
        "failed", "items", "problems", "given_up", "held", "parked"}; verdicts.json is written only when done."""
        Q, T = self.Q, self.T
        jds = {T / b.stem: ids for b, ids in queue_batches(Q).items()}
        R = runs(T)
        ends = {jd: blocked(jd) for jd, ids in jds.items() if not triaged(jd, ids)}
        stopped = {jd for jd, e in ends.items() if e}
        stuck = {jd: ids for jd, ids in jds.items() if jd in ends and jd not in stopped and parked(jd, ids, R)}
        items, problems = merge({jd: ids for jd, ids in jds.items() if jd not in stuck and jd not in stopped}, T)
        hard = [p for p in problems if "kept the later" not in p]
        res = {"items": items, "problems": problems,
               "given_up": [str(jd) for jd in stopped if ends[jd] == "given up"],
               "held": [str(jd) for jd in stopped if ends[jd] == "held"],
               "parked": [{"id": c, "batch": str(Q / f"{jd.name}.md"), "person": str(jd / "person" / "verdicts.json"),
                           "runs": sum(c in r["items"] for r in R)} for jd, ids in stuck.items() for c in ids]}
        if res["parked"]:
            (T / "parked.json").write_text(json.dumps(res["parked"], indent=1) + "\n")
            return res | {"status": "parked"}
        (T / "parked.json").unlink(missing_ok=True)
        if res["held"] or hard:
            return res | {"status": "held" if res["held"] else "failed"}
        (T / "verdicts.json").write_text(json.dumps(items, indent=1) + "\n")
        return res | {"status": "done"}
