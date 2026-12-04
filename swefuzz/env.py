"""The pinned environment e1 (F-04): docker/env.lock, the image's fingerprint, and the build stamps.

Builds, developer suites, sessions and scoring run in one image; a build stamp (work/<module>/env.stamp) names the
environment the builds came from, and a measurement refuses a build whose stamp names another (numbers are
comparable only within one ENV_NAME).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCK = ROOT / "docker" / "env.lock"
UV_URL = "https://github.com/astral-sh/uv/releases/download/{v}/uv-x86_64-unknown-linux-gnu.tar.gz"

# Computed inside the image at every check (not read from a file the build wrote): the package set, files that differ
# from their packages, the compiler and gcov behind cc/gcc/gcov, claude, the entrypoint.
PROBE = r"""set -e
echo "pkg_sha256=$(dpkg-query -W -f '${Package}=${Version}\n' | LC_ALL=C sort | sha256sum | cut -d' ' -f1)"
echo "verify_problems=$(dpkg --verify 2>/dev/null | grep -vcE ' (/usr/share/(man|doc|doc-base|info|lintian|locale)/|/var/lib/apt/lists/)' || true)"
echo "gcov_sha256=$(sha256sum "$(readlink -f /usr/bin/gcov)" | cut -d' ' -f1)"
echo "claude_sha256=$(sha256sum /usr/local/bin/claude | cut -d' ' -f1)"
echo "entry_sha256=$(sha256sum /usr/local/sbin/sandbox-entry | cut -d' ' -f1)"
echo "gcc_version=$(gcc -dumpfullversion)"
echo "links_sha256=$(for t in cc c++ gcc g++ cpp gcov gcov-dump gcov-tool make python3 tclsh; do printf '%s %s\n' "$t" "$(readlink -f "$(command -v "$t")")"; done | sha256sum | cut -d' ' -f1)"
"""
CHECKED = (("pkg_sha256", "PKG_SHA256"), ("gcov_sha256", "GCOV_SHA256"), ("links_sha256", "LINKS_SHA256"),
           ("claude_sha256", "CLAUDE_SHA256"), ("gcc_version", "GCC_VERSION"))


def read_lock(path: Path = LOCK) -> dict[str, str]:
    """KEY=VALUE lines of env.lock (comments and blank lines skipped)."""
    out = {}
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def toolchain() -> Path:
    """Where the pinned tools outside the image live: SWEFUZZ_TOOLCHAIN, default <artifact>/toolchain."""
    return Path(os.environ.get("SWEFUZZ_TOOLCHAIN") or ROOT / "toolchain")


def pinned_python(lock: dict[str, str] | None = None, tc: Path | None = None) -> Path:
    """The pinned CPython (env.lock PYTHON_VERSION) as `swefuzz setup env` installs it:
    <toolchain>/python/bin/python3.12. Every target venv is made from it, so the image's containers mount only its own home, never the host's /usr."""
    lock = read_lock() if lock is None else lock
    minor = ".".join(lock["PYTHON_VERSION"].split(".")[:2])
    return (toolchain() if tc is None else Path(tc)) / "python" / "bin" / f"python{minor}"


def python_problems(lock: dict[str, str] | None = None, tc: Path | None = None) -> list[str]:
    """[] when the pinned interpreter is installed and its sha256 is env.lock's PYTHON_SHA256."""
    lock = read_lock() if lock is None else lock
    py = pinned_python(lock, tc)
    if not py.is_file():
        return [f"pinned CPython {lock['PYTHON_VERSION']}: no {py} (swefuzz setup env, or point SWEFUZZ_TOOLCHAIN "
                f"at an install)"]
    got = sha256(py)
    if got != lock["PYTHON_SHA256"]:
        return [f"pinned CPython {lock['PYTHON_VERSION']}: {py} has sha256 {got[:12]}, not PYTHON_SHA256 "
                f"{lock['PYTHON_SHA256'][:12]}"]
    return []


def require_python(lock: dict[str, str] | None = None, tc: Path | None = None) -> Path:
    """The pinned interpreter, or RuntimeError naming what is wrong (builds and contained replays need it)."""
    bad = python_problems(lock, tc)
    if bad:
        raise RuntimeError(bad[0])
    return pinned_python(lock, tc)


def install_python(lock: dict[str, str] | None = None, tc: Path | None = None, fetch=urllib.request.urlretrieve,
                   run=subprocess.run) -> Path:
    """`swefuzz setup env`'s first step: uv UV_VERSION (its release tarball, checked against UV_SHA256) installs
    CPython PYTHON_VERSION into <toolchain>/python-dist; <toolchain>/python links to it; the interpreter is checked
    against PYTHON_SHA256. Idempotent."""
    lock = read_lock() if lock is None else lock
    tc = toolchain() if tc is None else Path(tc)
    uvv, pyv = lock["UV_VERSION"], lock["PYTHON_VERSION"]
    uvd = tc / f"uv-{uvv}"
    if not (uvd / "uv").is_file():
        (tc / "cache").mkdir(parents=True, exist_ok=True)
        tgz = tc / "cache" / f"uv-{uvv}.tar.gz"
        if not tgz.is_file() or sha256(tgz) != lock["UV_SHA256"]:
            fetch(UV_URL.format(v=uvv), tgz)
        if sha256(tgz) != lock["UV_SHA256"]:
            raise RuntimeError(f"{tgz}: sha256 is not UV_SHA256 {lock['UV_SHA256'][:12]}")
        part = tc / f"uv-{uvv}.part"
        shutil.rmtree(part, ignore_errors=True)
        part.mkdir(parents=True)
        with tarfile.open(tgz) as tf:
            for m in tf.getmembers():                       # the tarball's top dir dropped (tar --strip-components=1)
                name = m.name.split("/", 1)[1] if "/" in m.name else ""
                if m.isfile() and name and "/" not in name:
                    m.name = name
                    tf.extract(m, part, filter="data")
        part.rename(uvd)
    dist = tc / "python-dist"
    r = run([str(uvd / "uv"), "python", "install", pyv, "--no-bin"],
            env={**os.environ, "UV_PYTHON_INSTALL_DIR": str(dist)})
    if r.returncode:
        raise RuntimeError(f"uv python install {pyv} exited {r.returncode}")
    real = dist / f"cpython-{pyv}-linux-x86_64-gnu"
    if not real.is_dir():
        raise RuntimeError(f"uv did not install {real}")
    link = tc / "python"
    if link.is_symlink() or not link.exists():
        link.unlink(missing_ok=True)
        link.symlink_to(real)
    return require_python(lock, tc)


def image_fingerprint(executor) -> dict[str, str]:
    """PROBE's answers, measured in the image by a tool container (an `error` key when it did not run)."""
    r = executor.tool(["sh", "-c", PROBE], cwd=Path("/tmp"))
    if r.returncode != 0:
        return {"error": ((r.stderr or "").strip().splitlines() or ["the probe failed"])[-1]}
    return dict(line.split("=", 1) for line in (r.stdout or "").splitlines() if "=" in line)


def image_problems(fp: dict[str, str], lock: dict[str, str] | None = None) -> list[str]:
    """What differs between the image's fingerprint and the lock ([] = the pinned image)."""
    lock = read_lock() if lock is None else lock
    if "error" in fp:
        return [f"image: {fp['error']}"]
    bad = [f"image {k} {fp.get(k)} != {lock.get(K)}" for k, K in CHECKED if fp.get(k) != lock.get(K)]
    if fp.get("verify_problems", "0") != "0":
        bad.append(f"image: {fp['verify_problems']} files differ from their packages")
    return bad


def write_stamp(path: Path, fp: dict[str, str], lock: dict[str, str] | None = None) -> None:
    """The build stamp: the environment both builds of a module came from (written after a passing check)."""
    lock = read_lock() if lock is None else lock
    Path(path).write_text(json.dumps({"env_name": lock.get("ENV_NAME"), "pkg_sha256": fp.get("pkg_sha256"),
                                      "image_id": fp.get("image_id")}) + "\n")


def stamp_problems(path: Path, lock: dict[str, str] | None = None) -> list[str]:
    """[] when the stamp names the locked environment."""
    lock = read_lock() if lock is None else lock
    try:
        st = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        st = None
    if not st:
        return [f"no build stamp {path}: the builds predate the pinned environment (rerun swefuzz setup)"]
    if st.get("env_name") != lock.get("ENV_NAME") or st.get("pkg_sha256") != lock.get("PKG_SHA256"):
        return [f"builds of {Path(path).parent.name} are from environment {st.get('env_name')} "
                f"({str(st.get('pkg_sha256'))[:12]}), not {lock.get('ENV_NAME')} (rerun swefuzz setup)"]
    return []
