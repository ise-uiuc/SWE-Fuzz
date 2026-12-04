"""Credential values out of a session's files: every value
of 12+ characters and every cut piece of 16+ characters of one (a printed value cut short still names the key) is
replaced by [REDACTED], streaming, in place; a file that cannot be read or rewritten is reported (fail closed).
Sparse files are read by their data extents only."""
from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path


CHUNK = 16 * 2**20
PIECE = 16          # a printed value cut short (env | cut -c1-60) still names the key: its prefixes and suffixes go too


def values(secrets: list[str]) -> list[bytes]:
    """The values to take out: each of 12+ characters, longest first."""
    return sorted({x.encode() for x in secrets if x and len(x) >= 12}, key=len, reverse=True)


def anchors(vals: list[bytes]) -> list[bytes]:
    """What a value or any of its cut pieces must contain: a prefix of PIECE+ characters holds the first PIECE, a
    suffix the last PIECE; a value shorter than PIECE only whole. Two strings per value instead of every prefix and
    suffix (a sign-in token of a few thousand characters would give thousands of pieces to search for)."""
    out = set()
    for x in vals:
        out.update((x[:PIECE], x[-PIECE:]) if len(x) >= PIECE else (x,))
    return sorted(out)


def _match_fwd(buf: bytes, i: int, x: bytes) -> int:
    """How many bytes of buf from i equal the start of x."""
    n, k = min(len(x), len(buf) - i), 0
    while k < n:
        s = min(256, n - k)
        if buf[i + k:i + k + s] == x[k:k + s]:
            k += s
            continue
        while k < n and buf[i + k] == x[k]:
            k += 1
        break
    return k


def _match_back(buf: bytes, e: int, x: bytes) -> int:
    """How many bytes of buf before e equal the end of x."""
    n, k, L = min(len(x), e), 0, len(x)
    while k < n:
        s = min(256, n - k)
        if buf[e - k - s:e - k] == x[L - k - s:L - k]:
            k += s
            continue
        while k < n and buf[e - k - 1] == x[L - k - 1]:
            k += 1
        break
    return k


def cut_values(buf: bytes, vals: list[bytes]) -> bytes:
    """buf with every whole value and every cut piece of PIECE+ characters (a prefix or suffix of a value) replaced by
    [REDACTED]: each anchor hit is extended as far as it matches its value; overlapping spans become one mark. The
    same spans as replacing every piece longest first, without searching for each piece."""
    spans = []
    for x in vals:
        if len(x) < PIECE:
            i = buf.find(x)
            while i != -1:
                spans.append((i, i + len(x)))
                i = buf.find(x, i + 1)
            continue
        a, z = x[:PIECE], x[-PIECE:]
        i = buf.find(a)
        while i != -1:
            spans.append((i, i + _match_fwd(buf, i, x)))
            i = buf.find(a, i + 1)
        j = buf.find(z)
        while j != -1:
            e = j + PIECE
            spans.append((e - _match_back(buf, e, x), e))
            j = buf.find(z, j + 1)
    if not spans:
        return buf
    spans.sort()
    out, pos, cur_s, cur_e = [], 0, *spans[0]
    for s, e in spans[1:]:
        if s < cur_e:                               # overlapping: one span
            cur_e = max(cur_e, e)
            continue
        out += [buf[pos:cur_s], b"[REDACTED]"]
        pos, cur_s, cur_e = cur_e, s, e
    out += [buf[pos:cur_s], b"[REDACTED]", buf[cur_e:]]
    return b"".join(out)


def redact(paths: list[Path], secrets: list[str], unreadable: list[str] | None = None) -> list[str]:
    """Replace credential values in files in place, streaming (any size); returns the files that held one. A file
    that cannot be read or rewritten goes to `unreadable` (the caller fails the job: fail closed)."""
    hit = []
    secrets = values(secrets)                   # whole values, longest first; cut pieces are found via anchors()
    if not secrets:
        return hit
    marks = anchors(secrets)
    keep = max(len(x) for x in secrets) - 1        # a value cut by a chunk edge is completed by the next chunk
    for f in paths:
        dst = None
        try:
            if f.is_symlink() or not f.is_file() or not holds_secret(f, marks, keep):
                continue
            found = False
            with open(f, "rb") as src, tempfile.NamedTemporaryFile(dir=f.parent, prefix=".redact-", delete=False) as dst:
                carry = b""
                while True:
                    chunk = src.read(CHUNK)
                    buf = carry + chunk
                    nb = cut_values(buf, secrets)
                    found = found or nb != buf
                    if not chunk:
                        dst.write(nb)
                        break
                    dst.write(nb[:-keep] if keep else nb)
                    carry = nb[-keep:] if keep else b""
            if found:
                os.chmod(dst.name, stat.S_IMODE(f.stat().st_mode))
                os.replace(dst.name, f)
                hit.append(str(f))
            else:
                os.unlink(dst.name)
        except OSError as e:
            if dst is not None and os.path.lexists(dst.name):
                os.unlink(dst.name)
            if unreadable is not None:
                unreadable.append(f"{f}: {e.strerror or e}")
    return hit


def holds_secret(f: Path, secrets: list[bytes], keep: int) -> bool:
    """Whether f holds one of `secrets` (redact passes the anchors(): a value or any cut piece holds one), reading
    only its data extents: a sparse file's holes are zeros, and redact copies only files that hold one (a sparse file
    such as an ImageMagick pixel cache can be hundreds of GB apparent and nearly empty)."""
    with open(f, "rb") as src:
        fd, pos, end = src.fileno(), 0, os.fstat(src.fileno()).st_size
        while pos < end:
            try:
                pos = os.lseek(fd, pos, os.SEEK_DATA)
            except OSError:                        # ENXIO: only a hole is left
                return False
            stop, carry = os.lseek(fd, pos, os.SEEK_HOLE), b""
            src.seek(pos)
            while pos < stop:
                chunk = src.read(min(CHUNK, stop - pos))
                if not chunk:
                    break
                pos, buf = pos + len(chunk), carry + chunk
                if any(x in buf for x in secrets):
                    return True
                carry = buf[-keep:] if keep else b""
    return False


def walk_files(root: Path, errors: list[str]) -> list[Path]:
    """Every regular file under root without following links; unlistable dirs and over-long paths go to errors
    (Path.rglob raises on them in Python 3.10)."""
    out = []
    if not root.exists():
        return out

    def onerror(e):
        errors.append(f"{e.filename}: {e.strerror or e}")
    for dp, dns, fns in os.walk(root, followlinks=False, onerror=onerror):
        for n in fns:
            out.append(Path(dp) / n)
    return out


def redact_tree(paths: list[Path], secrets: list[str]) -> tuple[list[str], list[str]]:
    """The files (and the files under the dirs) of `paths` redacted: (files that held a value, errors)."""
    errors: list[str] = []
    files = [f for p in paths for f in (walk_files(p, errors) if p.is_dir() else [p])]
    return redact(files, secrets, errors), errors
