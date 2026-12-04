"""HeadlessJob: one model job of the bug stage (transcript mining, triage) as a sandboxed `claude -p`.

One job = one directory D:
  D/task.txt      the rendered prompt (prompts/<template> with {{KEY}} filled, {{OUT}} = D/out, the files rule after)
  D/out/          the only path the agent can write besides its private /tmp (D/tmp); inputs are mounted read-only
  D/run/          Claude Code settings (read-only in the container)
  D/traj.jsonl    the stream-json trajectory of every session; D/meta.json: model, effort, backend, turns, cost,
                  stop, status, ok, and what post-processing found

After the container: links and special files in out/ are removed and fail the job (host code reads out/); every
credential value (and any cut piece of 16+ characters of one) in the trajectory and out/ is redacted in place and
fails the job; the scratch is emptied. A session that ends on a model API error (5xx, 429 or none; not a refusal) is
resumed once after RESUME_WAIT s with the turns left. ok needs a result event with subtype success.
The paper's jobs ran on Claude Code with Sonnet 5.5, effort high (MODEL, EFFORT), on any Claude backend.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Sequence

from swefuzz import auth
from swefuzz.agents.redact import cut_values, redact, values, walk_files
from swefuzz.agents.registry import MODELS

if TYPE_CHECKING:
    from swefuzz.sandbox import Sandbox

MODEL, EFFORT = "claude-sonnet-5-5", "high"         # mining and triage jobs (Sonnet 5.5, effort high)
MAX_TURNS = 150
MEMORY_GB = {"triage": 12, "traj": 8}                # the container's cap: max(this, cpus) GB
RESUME_WAIT = 60
RESUME_MSG = "The model API failed; continue the task where you stopped."
FILES_RULE = ("Files: put only the deliverables under {out}, as regular files and directories; a symlink, FIFO or "
              "device there is deleted and fails the job. Scratch work (builds, test runs, pytest --basetemp, copies) "
              "goes under /tmp, which is private to this job. Nobody answers questions: finish the task without asking.")
CLAUDE = "/usr/local/bin/claude"
CONFIG_DIR = "/tmp/claude-config"     # the CLI's session store, in the job's /tmp (D/tmp): kept for --resume
API_STATUS = re.compile(r"(?<![\w/-])(?<!\d[.:])([45]\d\d)(?![\w/-])(?!\.\d)")
API_REFUSAL = re.compile(r"Usage Policy|unable to respond to this request|safeguards flagged|legal/aup", re.I)
API_FINAL = re.compile(API_REFUSAL.pattern + r"|output token maximum", re.I)
FILTERED = re.compile(r"content[_ ]?filter(?:ed|ing)?\b|Claude Code can['’]t respond to your last message", re.I)
USAGE_LIMIT = re.compile(r"You['’]ve hit your [^.\n]{0,40}?limit|Claude AI usage limit reached", re.I)


def render(template: str, var: dict[str, str]) -> str:
    """{{KEY}} -> var[KEY]; a key the template needs and var lacks stops the job."""
    def sub(m):
        if m.group(1) not in var:
            raise ValueError(f"prompt needs {{{{{m.group(1)}}}}}")
        return var[m.group(1)]
    return re.sub(r"\{\{([A-Z0-9_]+)\}\}", sub, template)


def model_key(model: str) -> str:
    """The registry key of a model id or key; an id outside the registry, or a model Claude Code does not run,
    stops the job (the jobs are `claude -p`)."""
    for key, spec in MODELS.items():
        if model == key or model in spec.ids.values():
            if spec.cli != "claude-code":
                raise ValueError(f"model {model!r} runs on {spec.cli}, not Claude Code: a job needs a Claude Code row")
            return key
    raise ValueError(f"model {model!r} is not in the registry (swefuzz/agents/registry.py)")


def job_credentials(backend: str, dotenv: Path | None = None, model: str = MODEL) -> auth.Credentials:
    """A job's credentials by the rule the rounds use: auth.resolve(<the model's registry key>, <a Claude Code
    backend>) (the paper's jobs: sonnet on subscription)."""
    return auth.resolve(model_key(model), backend, dotenv)


def model_arg(model: str, backend: str) -> str:
    ids = MODELS[model_key(model)].ids
    return ids.get(backend) or ids.get("anthropic") or next(iter(ids.values()))


# ---------------------------------------------------------------- the trajectory


def session_facts(lines: list[str]) -> dict:
    """One CLI invocation's result: session id, turns, error flag, stop, cost, its end text, message ids."""
    result, synthetic, ids, sid = {}, "", [], None
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict):
            continue
        if e.get("type") == "system" and e.get("subtype") == "init":
            sid = e.get("session_id")
        elif e.get("type") == "result":
            result = e
        elif e.get("type") == "assistant":
            msg = e.get("message") or {}
            # the CLI reports an API failure as a <synthetic> assistant message ("API Error: ...")
            synthetic = ("".join(b.get("text") or "" for b in msg.get("content") or [] if isinstance(b, dict))
                         if msg.get("model") == "<synthetic>" else "")
            if msg.get("id") and msg.get("model") != "<synthetic>":
                ids.append(msg["id"])
    error = (result.get("result") or "") if result.get("is_error") else "" if result else synthetic
    return {"session_id": result.get("session_id") or sid, "turns": result.get("num_turns"),
            "result_event": bool(result), "is_error": result.get("is_error"), "stop": result.get("subtype"),
            "cost_usd": result.get("total_cost_usd"), "result_text": (result.get("result") or "")[-2000:],
            "error_text": error.strip()[:500], "ids": ids}


def end_text(s: dict, rc: int | None) -> str:
    """The text a session ended on when it was not the task's own end: an error result, or (no result event, a
    non-zero exit) the CLI's synthetic message."""
    if s["result_event"]:
        return s["error_text"] if s["is_error"] is True else ""
    return s["error_text"] if rc not in (0, None) else ""


def api_error(s: dict, rc: int | None) -> str | None:
    """The end text when the session ended on the model API (5xx, 429 or no status; not a refusal, nor the output
    token maximum, nor another 4xx), else None."""
    text = end_text(s, rc)
    if not text.startswith("API Error") or API_FINAL.search(text):
        return None
    status = API_STATUS.search(text)
    return None if status and status.group(1).startswith("4") and status.group(1) != "429" else text


def auth_source(ids: list[str]) -> str:
    """The endpoint the message ids name: Bedrock's start with msg_bdrk_, Anthropic's with msg_, a gateway's not."""
    if not ids:
        return "unknown"
    kinds = {"bedrock" if i.startswith("msg_bdrk_") else "anthropic" if i.startswith("msg_") else "gateway"
             for i in ids}
    return kinds.pop() if len(kinds) == 1 else "mixed"


BACKEND_SOURCE = {"bedrock": "bedrock", "anthropic": "anthropic", "subscription": "anthropic", "gateway": "gateway",
                  "zai": "gateway", "minimax": "gateway"}


# ---------------------------------------------------------------- out/ and redaction (the paper's rules)


def sanitize_out(out: Path) -> list[str]:
    """Remove symlinks and special files the model left in out/ (host code reads out/ and must never follow a link
    to a host path); anything unlistable is reported. Returns what was removed or not read."""
    bad = []
    subprocess.run(["chmod", "-R", "u+rwX", str(out)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for dp, dns, fns in os.walk(out, followlinks=False, onerror=lambda e: bad.append(f"unreadable: {e.filename}")):
        for n in dns + fns:
            p = os.path.join(dp, n)
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode) or not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)):
                bad.append(os.path.relpath(p, out))
                os.unlink(p)
        dns[:] = [n for n in dns if os.path.isdir(os.path.join(dp, n)) and not os.path.islink(os.path.join(dp, n))]
    return bad


def files_under(root: Path, errors: list[str]) -> list[Path]:
    return walk_files(root, errors) if root.is_dir() else []


# ---------------------------------------------------------------- the job


class HeadlessJob:
    """A sandboxed `claude -p` job in job_dir. prompt: a template file; var: its {{KEY}} values (OUT is set here);
    ro: host paths mounted read-only ("SRC" or "SRC:DST"); path: dirs put first on the agent's PATH."""

    def __init__(self, job_dir: Path, prompt: Path, var: dict[str, str], *, sandbox: Sandbox,
                 backend: str = "subscription", kind: str = "job", ro: Sequence[str] = (), path: Sequence[str] = (),
                 model: str = MODEL, effort: str = EFFORT, max_turns: int = MAX_TURNS, cpus: int = 8,
                 creds: auth.Credentials | None = None):
        self.D = Path(job_dir).resolve()
        self.prompt, self.var, self.sandbox, self.backend, self.kind = Path(prompt), dict(var), sandbox, backend, kind
        self.ro, self.path, self.model, self.effort = list(ro), list(path), model, effort
        self.max_turns, self.cpus = max_turns, cpus
        self.creds = creds

    def argv(self, prompt: str, turns: int, resume: str | None = None) -> list[str]:
        return [CLAUDE, "-p", prompt, *(["--resume", resume] if resume else []),
                "--model", model_arg(self.model, self.backend), "--effort", self.effort, "--max-turns", str(turns),
                "--output-format", "stream-json", "--verbose", "--tools", "Bash,Read,Write,Edit,Glob,Grep",
                "--disallowed-tools", "WebFetch,WebSearch,Task,Agent", "--disable-slash-commands",
                "--settings", str(self.D / "run" / "claude_settings.json"), "--dangerously-skip-permissions"]

    def run(self) -> dict:
        """Run the job (at most one resume after an API error), post-process, write and return meta.json."""
        D = self.D
        if (D / "meta.json").exists():
            raise RuntimeError(f"{D} already ran (meta.json): use a new job dir")
        out, run, tmp, work = D / "out", D / "run", D / "tmp", D / "work"
        for p in (out, run, tmp, work):
            p.mkdir(parents=True, exist_ok=True)
        creds = self.creds or job_credentials(self.backend, model=self.model)
        template = self.prompt.read_text()
        task = render(template, {**self.var, "OUT": str(out)}).rstrip() + "\n\n" + FILES_RULE.format(out=out) + "\n"
        task = task.replace("\0", "\\x00")          # a NUL byte (a finding's raw output) cannot pass on argv
        (D / "task.txt").write_text(task)
        (run / "claude_settings.json").write_text(json.dumps({"autoMemoryEnabled": False,
                                                              "disableBundledSkills": True}, indent=2))
        memory = f"{max(MEMORY_GB.get(self.kind, 4), self.cpus)}g"
        name = ("swefuzz-" + re.sub(r"[^A-Za-z0-9_.-]", "-", f"{self.kind}-{D.name}")[-50:] + "-"
                + hashlib.sha256(str(D).encode()).hexdigest()[:10])
        env = {"PATH": ":".join([*map(str, self.path), "/usr/local/bin:/usr/bin:/bin"]), "PAGER": "cat",
               "CLAUDE_CONFIG_DIR": CONFIG_DIR, "CLAUDE_CODE_TMPDIR": "/tmp/cli-tmp",
               "DISABLE_TELEMETRY": "1", "DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
        meta = {"kind": self.kind, "job_dir": str(D), "prompt": str(self.prompt),
                "prompt_sha256": hashlib.sha256(template.encode()).hexdigest()[:16], "vars": self.var,
                "ro": self.ro, "model": self.model, "model_arg": model_arg(self.model, self.backend),
                "effort": self.effort, "max_turns": self.max_turns, "backend": self.backend,
                "credentials": creds.source, "memory": memory, "no_filter_chain": True,
                "started": time.strftime("%Y-%m-%d %H:%M:%S"), "resumes": []}
        sessions, rc, t0 = [], None, time.time()
        cmd = self.argv(task, self.max_turns)
        for attempt in range(2):
            traj = D / f"traj.{attempt}.jsonl"
            r = self.sandbox.session(cmd, out=traj, repo=work, suite=out, build=None, run_dir=run, tmp=tmp,
                                     env=env, creds=creds, cpus=self.cpus, memory=memory, name=name, ro=self.ro)
            rc = r.rc
            text = traj.read_text(errors="replace") if traj.exists() else ""
            sessions.append(session_facts(text.split("\n")))
            meta["oom"] = bool(getattr(r, "oom", False))
            err = api_error(sessions[-1], rc)
            left = self.max_turns - sum(s["turns"] or 0 for s in sessions)
            if attempt or not err or not sessions[-1]["session_id"] or left <= 0:
                meta["api_error"] = err
                break
            meta["resumes"].append({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "error": err, "rc": rc})
            time.sleep(RESUME_WAIT)
            cmd = self.argv(RESUME_MSG, left, resume=sessions[-1]["session_id"])
        meta["minutes"] = round((time.time() - t0) / 60, 2)
        self.post(meta, sessions, rc, creds.secrets)
        return meta

    def post(self, meta: dict, sessions: list[dict], rc: int | None, secrets: Sequence[str]) -> None:
        """Join the trajectories, check out/, redact, empty the scratch, then meta.json."""
        D, errors = self.D, []
        traj = D / "traj.jsonl"
        with open(traj, "wb") as f:
            for p in sorted(D.glob("traj.*.jsonl"), key=lambda p: int(p.name.split(".")[1])):
                f.write(p.read_bytes().rstrip(b"\n") + b"\n")
                p.unlink()
        meta["bad_outputs"] = sanitize_out(D / "out")
        meta["secret_leak"] = redact([traj, *files_under(D / "out", errors)], secrets, errors)
        shutil.rmtree(D / "tmp", ignore_errors=True)        # the scratch (and the CLI's session store) is emptied
        if (D / "tmp").exists():
            errors.append(f"{D / 'tmp'} could not be emptied")
        last = sessions[-1] if sessions else session_facts([])
        costs = [s["cost_usd"] for s in sessions if isinstance(s["cost_usd"], (int, float))]
        end = end_text(last, rc)
        meta.update(rc=rc, ended=time.strftime("%Y-%m-%d %H:%M:%S"), result_event=last["result_event"],
                    is_error=last["is_error"], stop=last["stop"], result_text=last["result_text"],
                    turns=sum(s["turns"] or 0 for s in sessions), cost_usd=round(sum(costs), 4) if costs else None,
                    sessions=[{k: v for k, v in s.items() if k != "ids"} for s in sessions],
                    auth_source=auth_source([i for s in sessions for i in s["ids"]]), unreadable=errors)
        meta["auth_ok"] = meta["auth_source"] == BACKEND_SOURCE.get(self.backend, self.backend)
        status = ("REFUSED" if API_REFUSAL.search(end) else "FILTERED" if FILTERED.search(end)
                  else "USAGE_LIMIT" if USAGE_LIMIT.search(end) else None)
        if status:
            meta["status"] = status
        meta["ok"] = (rc == 0 and meta["result_event"] and meta["is_error"] is False and meta["stop"] == "success"
                      and meta["auth_ok"] and not meta["bad_outputs"] and not meta["secret_leak"] and not errors)
        text = json.dumps(meta, indent=1) + "\n"
        (D / "meta.json").write_text(cut_values(text.encode(), values(list(secrets))).decode())


# ---------------------------------------------------------------- job dirs


def read_json(path: Path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (FileNotFoundError, ValueError):
        return default


def job_ok(jd: Path, need: str) -> bool:
    """The job ended ok and wrote out/<need>."""
    m = read_json(jd / "meta.json")
    return bool(m and m.get("ok") and (jd / "out" / need).exists())


def skipped(jd: Path) -> bool:
    """A person (or a wall-clock cap) wrote <job dir>/SKIP: that unit is given up and counts as done with no
    findings; the other units' results are kept."""
    return (jd / "SKIP").exists()


NOT_ONLY_BLOCKED = ("secret_leak", "bad_outputs", "unreadable")


def job_end(jd: Path) -> tuple[str | None, list[str]]:
    """(end, besides): end "FILTERED" or "REFUSED" when the job ended on the model's content filter or on a refusal
    of its safety layer (meta.json status), else None; besides: the failures meta.json shows besides that end. A
    blocked unit with nothing besides is given up (never rerun; the rest goes on); with a failure besides it is held
    for a person."""
    m = read_json(jd / "meta.json") or {}
    end = m.get("status") if m.get("status") in ("FILTERED", "REFUSED") else None
    besides = [k for k in NOT_ONLY_BLOCKED if m.get(k)] + (["auth_ok false"] if m.get("auth_ok") is False else [])
    return end, besides if end else []


def move_aside(p: Path) -> None:
    """An earlier attempt's job dir -> <name>.failed-<time> (never reused: a new attempt starts empty)."""
    if p.exists():
        q = p.with_name(f"{p.name}.failed-{time.strftime('%Y%m%d-%H%M%S')}")
        n = 1
        while q.exists():
            n += 1
            q = p.with_name(f"{p.name}.failed-{time.strftime('%Y%m%d-%H%M%S')}-{n}")
        p.rename(q)


def run_all(jobs: Sequence[HeadlessJob], parallel: int) -> list[dict]:
    """Run jobs, `parallel` at a time; each one's meta (a job that raised: {"ok": False, "error": ...})."""
    def one(j: HeadlessJob) -> dict:
        try:
            return j.run()
        except (Exception, SystemExit) as e:          # noqa: BLE001 - one job's failure (a missing credential:
            return {"ok": False, "job_dir": str(j.D), "error": f"{type(e).__name__}: {e}"}   # AuthError) stops none
    with ThreadPoolExecutor(max_workers=max(1, parallel)) as ex:
        return list(ex.map(one, jobs))
