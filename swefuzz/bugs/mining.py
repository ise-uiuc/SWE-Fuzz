"""Recover(S) (Algorithm FindBugs): failures the coverage sessions hit, or could have hit, recovered from their
transcripts by one mining job per session. A session with no failure trace in at most
trace_detect.SMALL tool results gets no job (F-70): an empty, aborted or refused session.

    traj/in/<session>.jsonl          the transcript, copied (mounted read-only into its job)
    traj/s-<session>/                its HeadlessJob (prompts/mine.md); out/findings.json and one dir per reproducer
    traj/skipped.jsonl               the sessions given no job, with their tool-result count and cues

The findings that reproduce on the checking build and match no replay cluster become one more triage batch
(triage.Triage.traj_batches).
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Sequence

from swefuzz.bugs import trace_detect
from swefuzz.bugs.failsite import failure_site, root_key
from swefuzz.bugs.jobs import HeadlessJob, job_end, job_ok, move_aside, read_json, run_all, skipped
from swefuzz.bugs.oracle import oracle_run

if TYPE_CHECKING:
    from swefuzz.sandbox import Sandbox

PROMPTS = Path(__file__).resolve().parents[2] / "prompts"
SKIP = ("clean error messages on invalid input (a non-zero exit with a diagnostic and no crash, assertion or "
        "sanitizer report); failures in the known-signatures file for this target, if one was given")
# A finding's oracle line: words that say the checking build showed no failure (NOT_REPRODUCED), or did not run or
# tell (NOT_RUN); a non-negated "reproduces" beats the second, never the first. "exit 0", "rc=0", "passes" are how a
# wrong result or a UBSan report under halt_on_error=0 reproduces, so they do not count against it.
NOT_REPRODUCED = re.compile(r"not reproduc|n't reproduc|no failure", re.I)
NOT_RUN = re.compile(r"not runnable|cannot (?:run|start)|not testable|untestable|not applicable|not comparable|"
                     r"inconclusive|\bN/A\b", re.I)
REPRODUCED = re.compile(r"(?<!not )(?<!n't )\breproduc(?:es|ed|ible)\b", re.I)


def project(url: str) -> str:
    """owner/repo of the target's URL (the prompts' {{PROJECT}})."""
    return "/".join(url.rstrip("/").removesuffix(".git").split("/")[-2:])


def session_name(f: Path) -> str:
    """A session's job dir name: the last part of a <target>.<runner>.*.<time>.traj.jsonl stem, or the round dir of a
    rounds/rNN/traj.jsonl; only [A-Za-z0-9._-]."""
    if f.name.endswith(".traj.jsonl"):
        last = f.name[: -len(".traj.jsonl")].rsplit(".", 1)[-1]
    else:
        last = f"{f.parent.parent.parent.name}-{f.parent.name}" if f.parent.parent.name == "rounds" else f.parent.name
    return "s-" + re.sub(r"[^A-Za-z0-9._-]", "_", last)


def _norm(s: str | None) -> str:
    """Lower case, numbers and 0x... as n, quotes as spaces, whitespace collapsed (a replay sig's "N" and "0xN" are
    "n" and "0xn" once lower-cased)."""
    s = re.sub(r"0x[0-9a-f]+|0xn\b|\b\d+\b", "n", (s or "").lower())
    return " ".join(re.sub(r"[`'\"‘’“”]", " ", s).split())


def read_regular(p: Path, limit: int = 4 << 20) -> str:
    """A regular file's text (its first `limit` bytes); never through a link or of a special file."""
    if p.is_symlink() or not p.is_file():
        raise OSError(f"{p}: not a regular file")
    with open(p, "rb") as f:
        return f.read(limit).decode(errors="replace")


def merging(key: str) -> str:
    """A root key that names a place, else ""."""
    return key if " @ " in key and not key.endswith(" @ ?") else ""


def finding_root(f: dict) -> str:
    """The root key of a finding's failure as its repro_oracle.txt shows it, "" when none names a place."""
    try:
        return merging(root_key(failure_site(read_regular(Path(f["_dir"]) / "repro_oracle.txt"))))
    except (OSError, KeyError, ValueError, TypeError):
        return ""


def one_per_signature(findings: list[dict]) -> list[dict]:
    """Sessions mined apart find the same failure again: keep the first per kind, signature and failure site
    (finding_root: two failure sites stay two), add the others' sessions to it. Findings without a signature all
    stay."""
    seen: dict[str, dict] = {}
    out = []
    for f in findings:
        sig = _norm(str(f.get("signature") or ""))
        key = f"{f.get('kind')}|{sig}|{finding_root(f)}"
        if sig and key in seen:
            first = seen[key]
            first["sessions"] = [*(first.get("sessions") or []), *(f.get("sessions") or []), f.get("_qname")]
            continue
        f = dict(f)
        seen[key] = f
        out.append(f)
    return out


def reproduced(f: dict) -> bool:
    """A finding the model did not judge invalid (valid true, or null: the miner may leave it open) whose oracle run
    it did not call clean or not run."""
    o = str(f.get("oracle") or "")
    return f.get("valid") is not False and not NOT_REPRODUCED.search(o) and (not NOT_RUN.search(o) or
                                                                             bool(REPRODUCED.search(o)))


def sig_core(sig: str) -> str:
    """'ASSERT: x != y @ foo.c' -> 'x != y': the message part of a replay signature."""
    body = sig.split(": ", 1)[1] if ": " in sig else ""
    return _norm(re.sub(r"\s+@ [^@]*$", "", body))


def sig_cores(c: dict) -> set[str]:
    """What of a replay cluster a finding's text matches: its signatures' message parts and its message, each of 12
    characters or more."""
    cores = {k for x in [c.get("sig") or "", *[s for s, _ in c.get("orig_sigs") or []]] if len(k := sig_core(x)) >= 12}
    return cores | ({_norm(c["msg"])} if len(_norm(c.get("msg") or "")) >= 12 else set())


def finding_text(f: dict) -> str:
    return _norm(f"{f.get('signature') or ''} {f.get('oracle') or ''}")


def unmatched(findings: list[dict], clusters: list[dict], roots: list[str] | None = None) -> list[dict]:
    """Valid findings that reproduce on the checking build and match no replay cluster (any class: an invalid or
    known cluster is not new either). roots (one root key per cluster): a message core matches no cluster whose
    failure site differs from the finding's when both have one."""
    cs = [(sig_cores(c), (roots or [])[i] if i < len(roots or []) else "") for i, c in enumerate(clusters)]
    out = []
    for f in findings:
        if not reproduced(f):
            continue
        text, at = finding_text(f), None
        for cores, ck in cs:
            if any(k in text for k in cores):
                at = finding_root(f) if at is None else at
                if not (ck and at and ck != at):
                    break
        else:
            out.append(f)
    return out


def finding_dir(out: Path, fid: str) -> Path | None:
    if (out / fid).is_dir():
        return out / fid
    hit = sorted(out.glob(f"{fid}-*")) + sorted(out.glob(f"{fid.zfill(2)}-*"))
    return hit[0] if hit else None


class Miner:
    """Mining jobs for a run's session transcripts. checking: CheckingBuild.spec(); release: the release binary;
    release_tree: its source tree (mounted read-only)."""

    def __init__(self, out: Path, *, cli: str, url: str, checking: dict, release: Path, release_tree: Path,
                 sandbox: Sandbox, backend: str = "subscription", parallel: int = 4, creds=None):
        self.T = Path(out)
        self.cli, self.url, self.o, self.release, self.release_tree = cli, url, checking, release, release_tree
        self.sandbox, self.backend, self.parallel, self.creds = sandbox, backend, parallel, creds

    def job_dirs(self, transcripts: Sequence[Path]) -> list[tuple[Path, Path]]:
        """(transcript, job dir) per session; a repeated name gets -2, -3, ..."""
        out, used = [], set()
        for f in map(Path, transcripts):
            name, n = session_name(f), 1
            while (name if n == 1 else f"{name}-{n}") in used:
                n += 1
            used.add(name if n == 1 else f"{name}-{n}")
            out.append((f, self.T / (name if n == 1 else f"{name}-{n}")))
        return out

    def run(self, transcripts: Sequence[Path]) -> dict:
        """One job per session not mined yet (not ok, not SKIPped, not blocked, given a job by trace_detect); the
        counts {"jobs", "mined", "skipped", "given_up", "held", "failed"}."""
        self.T.mkdir(parents=True, exist_ok=True)
        todo, small = [], []
        for f, jd in self.job_dirs(transcripts):
            if job_ok(jd, "findings.json") or skipped(jd) or job_end(jd)[0]:
                continue
            v = trace_detect.verdict(f)
            if v["skip"]:
                small.append({"session": str(f), "job_dir": jd.name, "results": v["results"], "cues": v["cues"]})
                continue
            move_aside(jd)
            dst = self.T / "in" / f"{jd.name}.jsonl"
            dst.parent.mkdir(exist_ok=True)
            shutil.copy2(f, dst)
            todo.append(HeadlessJob(
                jd, PROMPTS / "mine.md", {"CLI": self.cli, "PROJECT": project(self.url), "TRAJ": f"{dst} (1 session)",
                                          "RELEASE": str(self.release), "ORACLE": oracle_run(self.o), "SKIP": SKIP,
                                          "JOBS": "8"},
                sandbox=self.sandbox, backend=self.backend, kind="traj", cpus=8, creds=self.creds,
                ro=[str(dst), self.o["tree"], str(self.release_tree)], path=[str(Path(self.o["bin"]).parent)]))
        (self.T / "skipped.jsonl").write_text("".join(json.dumps(x) + "\n" for x in small))
        run_all(todo, self.parallel)
        return self.status(transcripts) | {"jobs": len(todo), "skipped": len(small)}

    def status(self, transcripts: Sequence[Path]) -> dict:
        ends = {jd: job_end(jd) for _, jd in self.job_dirs(transcripts)}
        return {"mined": sum(job_ok(jd, "findings.json") for jd in ends),
                "given_up": [str(jd) for jd, (e, b) in ends.items() if e and not b],
                "held": [str(jd) for jd, (e, b) in ends.items() if e and b],
                "failed": [str(jd) for jd, (e, _) in ends.items() if (jd / "meta.json").exists() and not e
                           and not job_ok(jd, "findings.json") and not skipped(jd)]}

    def findings(self) -> list[dict]:
        """Every mined session's findings, each with _dir (its reproducer dir) and _qname (its queue dir name)."""
        out = []
        for j in sorted(p for p in self.T.glob("s-*") if p.is_dir() and "." not in p.name):
            if not job_ok(j, "findings.json"):
                continue
            for f in read_json(j / "out" / "findings.json", []) or []:
                if not isinstance(f, dict):
                    continue
                src = finding_dir(j / "out", str(f.get("id")))
                if src is None:
                    continue
                out.append(dict(f, _dir=str(src), _qname=f"traj-{j.name}-{src.name}"))
        return out
