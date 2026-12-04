import os
import random
import resource
import struct
import subprocess
import zlib

import pytest

from test_r1_pack_cli import Repo, digest, chunks, object_header, make_pack, blob_entry
from test_r1_formats import rehash
from test_r1_advanced import overwrite


def loose_copy(r, oid, value, mtime):
    file = r.path / ".git/objects" / oid[:2] / oid[2:]
    file.parent.mkdir(exist_ok=True)
    if file.exists():
        file.chmod(0o600)
    file.write_bytes(zlib.compress(b"blob " + str(len(value)).encode() + b"\0" + value))
    os.utime(file, (mtime, mtime))


@pytest.mark.parametrize("candidate_mtime", [1500000000, 1800000000])
@pytest.mark.parametrize("broken_mtimes", [False, True])
def test_retained_cruft_duplicate_mtime_selection(tmp_path, candidate_mtime, broken_mtimes):
    r = Repo(tmp_path / "repo")
    r.history(1)
    value = b"retained cruft duplicate\n"
    oid = r.blob(value)
    os.utime(r.path / ".git/objects" / oid[:2] / oid[2:], (1600000000, 1600000000))
    r.git("repack", "-a", "-d", "--cruft", "-q")
    mtimes = next(r.packs.glob("*.mtimes"))
    cruft = mtimes.with_suffix(".pack")
    os.utime(cruft, (1700000000, 1700000000))
    if broken_mtimes:
        overwrite(mtimes, b"invalid")
    other = r.blob(b"another candidate\n")
    candidate = r.pack([oid, other])
    os.utime(candidate, (candidate_mtime, candidate_mtime))
    r.git("prune-packed")
    # Preserve one cruft pack and reconsider objects from another pack.
    prefix = r.path / "selected"
    p = r.run("pack-objects", "--cruft", str(prefix), data=f"{cruft.name}\n-{candidate.name}\n")
    assert p.returncode == 0, p.stderr
    result = r.path / f"selected-{p.stdout.decode().strip()}.pack"
    listing = r.text("verify-pack", "-v", result)
    objects = {line.split()[0] for line in listing.splitlines() if len(line.split()[0]) == 40}
    assert objects == ({oid, other} if candidate_mtime == 1800000000 else {other})
    raw = result.with_suffix(".mtimes").read_bytes()
    assert raw[-20:] == digest(raw[:-20])
    assert [struct.unpack_from(">I", raw, 12+4*i)[0] for i in range(len(objects))] == [candidate_mtime] * len(objects)
    if broken_mtimes:
        assert b"mtimes" in p.stderr and b"too small" in p.stderr


def test_retained_normal_pack_and_cruft_pack_avoid_duplicate(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    orphan = r.blob(b"cruft for retained cache\n")
    r.git("repack", "-a", "-d", "--cruft", "-q")
    cruft = next(r.packs.glob("*.mtimes")).with_suffix(".pack")
    blob = r.blob(b"ordinary retained\n")
    retained = r.pack([blob])
    other = r.blob(b"unretained\n")
    candidate = r.pack([blob, other])
    r.git("prune-packed")
    prefix = r.path / "selected"
    h = r.text("pack-objects", "--cruft", str(prefix),
               data=f"{cruft.name}\n{retained.name}\n-{candidate.name}\n")
    result = r.path / f"selected-{h}.pack"
    listing = r.text("verify-pack", "-v", result)
    ids = {line.split()[0] for line in listing.splitlines() if len(line.split()[0]) == 40}
    assert ids == {other}
    assert struct.unpack_from(">I", result.with_suffix(".mtimes").read_bytes(), 12)[0] > 0


@pytest.mark.parametrize("has_loose", [False, True])
def test_unpack_unreachable_respects_expiration_and_kept_duplicates(tmp_path, has_loose):
    r = Repo(tmp_path / "repo")
    r.history(2)
    old_value, recent_value = b"old unreachable\n", b"recent unreachable\n"
    old, recent = r.blob(old_value), r.blob(recent_value)
    old_pack = r.pack([old])
    recent_pack = r.pack([recent])
    os.utime(old_pack, (1600000000, 1600000000))
    os.utime(recent_pack, (1800000000, 1800000000))
    r.git("prune-packed")
    if has_loose:
        loose_copy(r, recent, recent_value, 1800000000)
    r.pack(None, "--reflog", "--indexed-objects", "--unpack-unreachable=1700000000")
    assert not (r.path / ".git/objects" / old[:2] / old[2:]).exists()
    assert (r.path / ".git/objects" / recent[:2] / recent[2:]).exists()
    assert r.git("cat-file", "blob", recent) == recent_value
    recent_pack.with_suffix(".keep").write_text("held\n")
    (r.path / ".git/objects" / recent[:2] / recent[2:]).unlink()
    r.pack(None, "--reflog", "--indexed-objects", "--unpack-unreachable=1700000000")
    assert not (r.path / ".git/objects" / recent[:2] / recent[2:]).exists()


def test_pack_windows_and_lru_under_low_descriptor_limit(tmp_path):
    r = Repo(tmp_path / "repo")
    rng = random.Random(3021)
    values = [rng.randbytes(18000 + i) for i in range(18)]
    oids = [r.blob(value) for value in values]
    for i, oid in enumerate(oids):
        pack = r.pack([oid])
        os.utime(pack, (1600000000+i, 1600000000+i))
    r.git("prune-packed")
    order = list(range(18)) + list(reversed(range(18))) + list(range(0, 18, 2))
    def limit_fds():
        resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
    p = subprocess.run(["git", "-c", "core.packedGitWindowSize=4096", "-c", "core.packedGitLimit=8192",
                        "cat-file", "--batch"], cwd=r.path, env=r.env,
                       input="".join(oids[i] + "\n" for i in order).encode(),
                       capture_output=True, timeout=30, preexec_fn=limit_fds)
    assert p.returncode == 0, p.stderr
    assert p.stdout == b"".join(f"{oids[i]} blob {len(values[i])}\n".encode() + values[i] + b"\n" for i in order)


@pytest.mark.parametrize("version", [1, 2])
def test_large_blob_stream_collision_and_reuse_verification(tmp_path, version):
    r = Repo(tmp_path / "repo")
    value = random.Random(47).randbytes(180000)
    oid = r.blob(value)
    data = make_pack([blob_entry(value)])
    r.git("-c", "core.bigFileThreshold=1", "index-pack", "--stdin", "--strict", data=data)
    r.git("prune-packed")
    # A second import compares streamed content against an existing packed blob.
    r.git("-c", "core.bigFileThreshold=1", "index-pack", "--stdin", "--strict", data=data)
    checksum = r.text("pack-objects", f"--index-version={version}", r.path / "large", data=oid + "\n")
    pack = r.path / f"large-{checksum}.pack"
    r.git("-c", "core.bigFileThreshold=1", "verify-pack", pack)
    assert r.git("cat-file", "blob", oid) == value
    if version == 1:
        # Install the v1 index so the next repack validates reused streams
        # without relying on a CRC table.
        overwrite(next(r.packs.glob("*.idx")), pack.with_suffix(".idx").read_bytes())
    r.git("-c", "core.bigFileThreshold=1", "repack", "-a", "-d", "--keep-unreachable", "-q")
    assert r.git("cat-file", "blob", oid) == value


def test_local_loose_corruption_rejected_as_thin_base(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"abc")
    loose_copy(r, oid, b"def", 1600000000)
    delta = b"\x03\x04\x90\x03\x01!"
    pack = make_pack([object_header(7, len(delta)) + bytes.fromhex(oid) + zlib.compress(delta)])
    p = r.run("index-pack", "--stdin", "--fix-thin", data=pack)
    assert p.returncode == 128
    assert f"local object {oid} is corrupt".encode() in p.stderr
