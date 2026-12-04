"""`swefuzz doctor`: is this machine ready to reproduce the paper? One line per check, PASS / FAIL / SKIP;
exit 1 on any FAIL. Offline by default; no model call ever.

  1. host: Linux x86-64, cgroup v2, docker reachable by this user, free disk on work/ (>= 100 GB for LLVM-size builds)
  2. image swefuzz-sandbox:e1: present, built from this recipe (label), its fingerprint (env.PROBE run in it)
     equal to docker/env.lock (gcc, gcov, packages, Claude Code)
  3. pinned tools outside the image: the CPython every target venv is made from (PYTHON_VERSION, PYTHON_SHA256),
     codex, node + Kimi Code (patched), Grok Build: sha256 equal to the lock; they are looked for under
     SWEFUZZ_TOOLCHAIN (default <artifact>/toolchain, where `swefuzz setup env` and agents/install.sh put them)
  4. per agent x backend: the credential found (masked, with its source), file modes, no variable that outranks it,
     the ChatGPT token's expiry, the model id in the registry with a price, the egress host resolvable
  5. targets: each conf loads and lints; for a built one, its stamp and its developer-test ceiling
  6. --probe: docker/probe.sh in a session container per backend (firewall, read-only clone, masks, credentials)
  7. --online: a free authenticated call per backend (list models / caller identity)
"""
from __future__ import annotations

import hashlib
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

from swefuzz.agents import registry
from swefuzz.agents.base import lock
from swefuzz.auth import BACKENDS, AuthError, resolve

ROOT = Path(__file__).resolve().parent.parent
MIN_FREE_GB = 100


class Doctor:
    def __init__(self, out=print, docker: str | None = None, runner=subprocess.run, resolve_host=socket.getaddrinfo):
        self.out, self.fails = out, 0
        self.docker = docker or shutil.which("docker") or "/usr/bin/docker"
        self.runner, self.resolve_host = runner, resolve_host

    def line(self, ok: bool | None, what: str) -> None:
        word = "SKIP" if ok is None else "PASS" if ok else "FAIL"
        self.fails += ok is False
        self.out(f"{word} {what}")

    # 1
    def host(self, work: Path) -> None:
        self.line(platform.system() == "Linux" and platform.machine() in ("x86_64", "AMD64"),
                  f"host {platform.system()} {platform.machine()} (Linux x86-64)")
        self.line(Path("/sys/fs/cgroup/cgroup.controllers").is_file(), "cgroup v2 (scoring runs read memory.events)")
        try:
            r = self.runner([self.docker, "version", "--format", "{{.Server.Version}}"], capture_output=True,
                            text=True, timeout=30)
            self.line(r.returncode == 0, f"docker reachable ({(r.stdout or r.stderr).strip()[:80]})")
        except (OSError, subprocess.TimeoutExpired) as e:
            self.line(False, f"docker reachable ({e})")
        p = work if work.exists() else work.parent
        free = shutil.disk_usage(p).free / 2**30
        self.line(free >= MIN_FREE_GB, f"free disk on {p}: {free:.0f} GB (>= {MIN_FREE_GB} GB for LLVM-size builds)")

    # 2
    def image(self, image: str) -> None:
        try:
            r = self.runner([self.docker, "image", "inspect", "-f", '{{index .Config.Labels "swefuzz.recipe_sha256"}}',
                             image], capture_output=True, text=True)
        except OSError as e:
            self.line(False, f"image {image}: docker did not run ({e})")
            return
        if r.returncode != 0:
            self.line(False, f"image {image}: not present (swefuzz setup env)")
            return
        recipe = hashlib.sha256((ROOT / "docker" / "Dockerfile").read_bytes()
                                + (ROOT / "docker" / "entry.sh").read_bytes()).hexdigest()
        self.line(r.stdout.strip() == recipe, f"image {image}: built from docker/Dockerfile + entry.sh "
                                              f"(label {r.stdout.strip()[:12] or 'none'}, recipe {recipe[:12]})")
        from swefuzz import env                     # the fingerprint computed in the image now (env.PROBE)
        r = self.runner([self.docker, "run", "--rm", "--network", "none", "--entrypoint", "sh", image, "-c", env.PROBE],
                        capture_output=True, text=True)
        got = dict(line.split("=", 1) for line in r.stdout.splitlines() if "=" in line)
        lk = lock()
        for k, lkey in env.CHECKED:
            self.line(bool(got.get(k)) and got.get(k) == lk.get(lkey),
                      f"image fingerprint {k} {got.get(k, '?')[:12]} = env.lock {lkey} {lk.get(lkey, '?')[:12]}")

    # 3
    def pins(self) -> None:
        """Under SWEFUZZ_TOOLCHAIN (default <artifact>/toolchain); a CLI not there at all says `not installed`."""
        from swefuzz import env
        bad = env.python_problems()
        self.line(not bad, bad[0] if bad else f"pinned CPython {lock().get('PYTHON_VERSION')}: {env.pinned_python()}")
        from swefuzz.agents.base import NotInstalled
        from swefuzz.agents.codex import codex_dir
        from swefuzz.agents.grok import grok_dir
        from swefuzz.agents.kimi import kimi_dirs
        for name, f in (("codex", codex_dir), ("node + Kimi Code (patched)", kimi_dirs), ("Grok Build", grok_dir)):
            try:
                got = f()
                self.line(True, f"pinned CLI {name}: {got if isinstance(got, Path) else got[1]}")
            except NotInstalled as e:
                self.line(False, f"pinned CLI {name}: not installed: {e.code}")
            except SystemExit as e:
                self.line(False, f"pinned CLI {name}: {e.code}")

    # 4
    def credentials(self, agents: list[str], backends: list[str] | None, dotenv: Path | None) -> list[tuple]:
        ok = []
        for key in agents:
            spec = registry.get(key)
            for b in backends or list(spec.ids):
                if b not in spec.ids:
                    continue
                what = f"{key} ({spec.cli}) on {b}: "
                try:
                    creds = resolve(key, b, dotenv)
                except AuthError as e:
                    self.line(False, what + str(e.code))
                    continue
                pid = spec.id_for(b)
                if not registry.is_priced(pid):
                    self.line(False, what + f"model {pid} has no price in the registry")
                    continue
                unresolved = [h for h in creds.egress if not self._resolves(h)]
                self.line(not unresolved, what + f"{creds.source}; model {pid}; egress {' '.join(creds.egress)}"
                          + (f" (cannot resolve {' '.join(unresolved)})" if unresolved else ""))
                if not unresolved:
                    ok.append((key, b, creds))
        return ok

    def _resolves(self, host: str) -> bool:
        try:
            self.resolve_host(host, 443)
            return True
        except OSError:
            return False

    # 5
    def targets(self, work: Path) -> None:
        try:
            from swefuzz.target import Target
        except ImportError as e:
            self.line(None, f"targets: not checked ({e})")
            return
        for conf in sorted((ROOT / "targets").glob("*.conf")):
            try:
                t = Target.load(conf)
                problems = t.lint()
            except (Exception, SystemExit) as e:            # noqa: BLE001 -- one line per conf, never a traceback
                self.line(False, f"target {conf.stem}: {e}")
                continue
            self.line(not problems, f"target {conf.stem}: loads" + (f"; {'; '.join(problems)}" if problems else ""))
            from swefuzz import env
            from swefuzz.target import Build
            b = Build(t, work, None)
            developer = b.developer_dir / "upstream.metrics.json"                        # the build's ceiling (F-13)
            if b.build_dir.is_dir():
                bad = env.stamp_problems(b.stamp_file)                           # F-04: the build's environment
                self.line(not bad, f"target {conf.stem}: build stamp " + ("; ".join(bad) if bad else "matches env.lock"))
                self.line(developer.is_file(), f"target {conf.stem}: built; developer-test ceiling {developer}")

    # 6
    def probe(self, ok: list[tuple], module: str | None, work: Path) -> None:
        from swefuzz.sandbox import Sandbox, run_dir_home
        mods = [module] if module else sorted(p.name for p in work.glob("*") if (p / "build").is_dir())
        if not mods:
            self.line(None, "probe: no built module (swefuzz setup <module>)")
            return
        m, done = mods[0], set()
        repo = work / m / "repo"
        for key, b, creds in ok:
            if b in done:
                continue
            done.add(b)
            suite = repo / "agent_tests" / "doctor-probe" / "gcov" / "system"
            suite.mkdir(parents=True, exist_ok=True)
            hide = []
            try:
                from swefuzz.target import Target
                hide = (Target.load(ROOT / "targets" / f"{m}.conf").upstream_tests or "").split()
            except (Exception, SystemExit):                  # noqa: BLE001 -- the probe then checks .git only
                pass
            env = {"PROBE_SUITE": str(suite), "PROBE_HIDE": " ".join(str(repo / h) for h in hide),
                   "PROBE_CRED_NAMES": " ".join(creds.names)}
            # as a round makes them (rounds.Round.session): the run dir outside the host's /tmp, the session's /tmp
            # a fresh empty dir; the probe's output beside the run dir, not mounted
            with tempfile.TemporaryDirectory(prefix="probe.", dir=run_dir_home()) as base, \
                    tempfile.TemporaryDirectory(prefix="swefuzz-sbx.") as tmp:
                run_dir, out = Path(base) / "run", Path(base) / "probe.out"
                run_dir.mkdir()
                outcome = Sandbox(hide=hide).session([], out=out, repo=repo, suite=suite, build=work / m / "build",
                                                     run_dir=run_dir, tmp=Path(tmp), env=env, creds=creds,
                                                     cpus=2, memory="4g", name=f"swefuzz-probe-{b}",
                                                     probe=ROOT / "docker" / "probe.sh")
                text = out.read_text(errors="replace") if out.is_file() else ""
            fails = [ln for ln in text.splitlines() if ln.startswith("FAIL")]
            last = text.strip().splitlines()[-1] if text.strip() else f"rc {outcome.rc}"
            self.line(outcome.rc == 0 and "probe: 0 failed" in text,
                      f"probe {b} on {m}: " + ("; ".join(fails[:5]) if fails else last))

    # 7
    def online(self, ok: list[tuple]) -> None:
        for key, b, creds in ok:
            req = online_request(b, creds)
            if req is None:
                self.line(None, f"online {key} on {b}: no free authenticated call for this backend")
                continue
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    self.line(r.status == 200, f"online {key} on {b}: {req.full_url} {r.status}")
            except urllib.error.HTTPError as e:
                self.line(False, f"online {key} on {b}: {req.full_url} {e.code}")
            except OSError as e:
                self.line(False, f"online {key} on {b}: {req.full_url} {e}")


def online_request(backend: str, creds) -> urllib.request.Request | None:
    """A free authenticated request for a backend: list models, or the caller's identity (Bedrock: STS)."""
    e = creds.env
    if backend == "anthropic":
        return urllib.request.Request("https://api.anthropic.com/v1/models",
                                      headers={"x-api-key": e["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"})
    if backend == "openai":
        return urllib.request.Request("https://api.openai.com/v1/models",
                                      headers={"Authorization": f"Bearer {e['OPENAI_API_KEY']}"})
    if creds.proxy.get("mode") == "bearer":
        return urllib.request.Request(creds.proxy["upstream"] + "/v1/models",
                                      headers={"Authorization": f"Bearer {e['SWEFUZZ_GATEWAY_KEY']}"})
    if backend == "bedrock" and e.get("AWS_ACCESS_KEY_ID"):
        from swefuzz.agents.proxy import Creds, sign
        c = Creds(e["AWS_ACCESS_KEY_ID"], e["AWS_SECRET_ACCESS_KEY"], e.get("AWS_SESSION_TOKEN", ""), "us-east-1")
        q = "Action=GetCallerIdentity&Version=2011-06-15"
        h = sign(c, "GET", "sts.amazonaws.com", "/", q, b"", service="sts")
        return urllib.request.Request(f"https://sts.amazonaws.com/?{q}", headers=h)
    return None


def main(args) -> int:
    d = Doctor()
    work = Path(args.work)
    d.host(work)
    d.image(os.environ.get("SWEFUZZ_IMAGE", "swefuzz-sandbox:e1"))
    d.pins()
    agents = args.agent or list(registry.MODELS)
    for b in args.backend or []:
        if not any(b in v for v in BACKENDS.values()):
            print(f"swefuzz doctor: unknown backend {b!r}", file=sys.stderr)
            return 2
    ok = d.credentials(agents, args.backend, args.dotenv)
    d.targets(work)
    if args.probe:
        d.probe(ok, args.module, work)
    if args.online:
        d.online(ok)
    print(f"doctor: {d.fails} failed")
    return 1 if d.fails else 0
