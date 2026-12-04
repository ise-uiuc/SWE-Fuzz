import os
import struct

import pytest

from test_r1_pack_cli import Repo, digest
from test_r1_advanced import overwrite
from test_r1_formats import rehash


def test_midx_bitmap_snapshot_rejects_blank_line(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    r.pack()
    snapshot = r.path / "snapshot"
    snapshot.write_bytes(b"\n")
    p = r.run("multi-pack-index", "write", "--bitmap", f"--refs-snapshot={snapshot}")
    assert p.returncode == 128
    assert p.stdout == b""
    assert p.stderr == b"fatal: could not parse line: \n"
    assert not (r.packs / "multi-pack-index").exists()


def test_cruft_expiration_without_value_retains_loose_object(tmp_path):
    r = Repo(tmp_path / "repo")
    value = b"cruft optional expiration argument\n"
    oid = r.blob(value)
    loose = r.path / ".git/objects" / oid[:2] / oid[2:]
    os.utime(loose, (1600000000, 1600000000))
    p = r.run("pack-objects", "--cruft-expiration", r.path / "cruft")
    assert p.returncode == 0, p.stderr
    assert p.stderr == b""
    checksum = p.stdout.decode().strip()
    pack = r.path / f"cruft-{checksum}.pack"
    raw = pack.read_bytes()
    assert struct.unpack_from(">4sII", raw) == (b"PACK", 2, 1)
    assert raw[-20:] == digest(raw[:-20]) == bytes.fromhex(checksum)
    mtimes = pack.with_suffix(".mtimes").read_bytes()
    assert mtimes[:16] == struct.pack(">IIII", 0x4d544d45, 1, 1, 1600000000)
    assert mtimes[-40:-20] == raw[-20:]
    assert mtimes[-20:] == digest(mtimes[:-20])
    assert pack.with_suffix(".idx").read_bytes()[1032:1052] == bytes.fromhex(oid)
    assert r.git("verify-pack", pack) == b""


@pytest.mark.parametrize("bitmap", ["absent", "corrupt"])
def test_filtered_batch_all_objects_uses_pack_scan_when_bitmap_unavailable(tmp_path, bitmap):
    r = Repo(tmp_path / "repo")
    r.history(2)
    blobs = {r.text("rev-parse", f"HEAD{suffix}:{path}") for suffix in ("", "~1")
             for path in ("dir/data.txt", "other.txt")}
    r.git("repack", "-a", "-d", "-b", "-q")
    file = next(r.packs.glob("*.bitmap"))
    if bitmap == "absent":
        file.unlink()
    else:
        raw = bytearray(file.read_bytes())
        struct.pack_into(">I", raw, 36, 0x7fffffff)
        overwrite(file, rehash(raw))
    p = r.run("cat-file", "--batch-all-objects", "--filter=object:type=blob",
              "--batch-check=%(objectname)")
    assert p.returncode == 0, p.stderr
    assert set(p.stdout.decode().splitlines()) == blobs
    if bitmap == "absent":
        assert p.stderr == b""
    else:
        assert b"error: failed to load bitmap index (corrupted?)\n" in p.stderr
