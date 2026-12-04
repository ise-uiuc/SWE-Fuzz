"""Bitmap boundary conditions through rev-list, cat-file and pack-objects."""
import struct

import pytest

from test_r1_pack_cli import Repo, blob_entry, digest, make_pack
from test_r1_advanced import overwrite
from test_r1_formats import rehash
from test_r2_deltas import chain_pack


def bulk_blobs(r, n=2400):
    values = [f"bitmap boundary blob {i:04d}\n".encode() for i in range(n)]
    oids = [digest(b"blob " + str(len(value)).encode() + b"\0" + value).hex() for value in values]
    r.git("index-pack", "--stdin", data=make_pack([blob_entry(value) for value in values]))
    return oids


@pytest.mark.parametrize("filter_spec", ["blob:none", "blob:limit=1", "tree:0"])
def test_large_bitmap_filter_preserves_explicit_packed_blob(tmp_path, filter_spec):
    r = Repo(tmp_path / "repo")
    oids = bulk_blobs(r)
    tree = r.text("mktree", data="".join(f"100644 blob {oid}\tfile{i:04d}\n" for i, oid in enumerate(oids)))
    commit = r.text("commit-tree", tree, data="large bitmap closure\n")
    r.git("update-ref", "refs/heads/main", commit)
    r.git("repack", "-a", "-d", "-b", "--window=0", "-q")
    # The first physical blob keeps the explicit-tip bitmap small while
    # the selected commit's bitmap extends beyond 2048 bits.
    report = r.text("verify-pack", "-v", next(r.packs.glob("*.pack")))
    blobs = [line.split() for line in report.splitlines() if len(line.split()) == 5 and line.split()[1] == "blob"]
    tip = min(blobs, key=lambda row: int(row[4]))[0]
    p = r.run("rev-list", "--objects", "--no-object-names", "--use-bitmap-index",
              f"--filter={filter_spec}", "HEAD", tip)
    assert p.returncode == 0, p.stderr
    assert p.stderr == b""
    expected = {commit, tip} if filter_spec == "tree:0" else {commit, tree, tip}
    assert set(p.stdout.decode().splitlines()) == expected


def test_unpacked_bitmap_result_shorter_than_large_pack(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    reachable = r.text("rev-list", "--objects", "--no-object-names", "HEAD").splitlines()
    extra = bulk_blobs(r)
    # Prescribe a physical order with the small reachable closure first.
    r.pack(reachable + extra, "--window=0")
    for pack in list(r.packs.glob("*.pack")):
        raw = pack.read_bytes()
        if struct.unpack_from(">I", raw, 8)[0] == len(extra):
            pack.with_suffix(".idx").unlink()
            pack.with_suffix(".rev").unlink()
            pack.unlink()
    r.git("prune-packed")
    r.git("multi-pack-index", "write", "--bitmap")
    p = r.run("rev-list", "--objects", "--no-object-names", "--use-bitmap-index", "--unpacked", "HEAD")
    assert p.returncode == 0, p.stderr
    assert p.stdout == p.stderr == b""


def test_delta_blob_stream_falls_back_to_delta_resolution(tmp_path):
    r = Repo(tmp_path / "repo")
    raw, oids, values = chain_pack(3)
    r.git("index-pack", "--stdin", data=raw)
    p = r.run("-c", "core.bigFileThreshold=1", "cat-file", "blob", oids[-1])
    assert p.returncode == 0, p.stderr
    assert p.stdout == values[-1]
    assert p.stderr == b""


@pytest.mark.parametrize("command", ["rev-list", "pack-objects"])
def test_bitmap_walk_falls_back_after_corrupt_type_bitmap(tmp_path, command):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.git("-c", "pack.writeBitmapLookupTable=false", "repack", "-a", "-d", "-b", "-q")
    bitmap = next(r.packs.glob("*.bitmap"))
    raw = bytearray(bitmap.read_bytes())
    struct.pack_into(">I", raw, 36, 0x7fffffff)
    overwrite(bitmap, rehash(raw))
    if command == "rev-list":
        p = r.run("rev-list", "--use-bitmap-index", "--count", "HEAD")
        assert p.stdout == b"2\n"
    else:
        p = r.run("pack-objects", "--revs", "--stdout", "--use-bitmap-index", data="HEAD\n")
        assert struct.unpack_from(">4sII", p.stdout) == (b"PACK", 2, 10)
        target = Repo(tmp_path / "target")
        target.git("index-pack", "--stdin", "--strict", data=p.stdout)
        assert target.git("rev-list", "--count", r.text("rev-parse", "HEAD")) == b"2\n"
    assert p.returncode == 0, p.stderr
    assert b"error: failed to load bitmap index (corrupted?)\n" in p.stderr


def test_stdin_pack_reader_reports_invalid_object_type(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"invalid stdin pack type\n")
    pack = r.pack([oid])
    raw = bytearray(pack.read_bytes())
    raw[12] = (raw[12] & 0x8f) | 0x50
    overwrite(pack, raw)
    p = r.run("pack-objects", "--stdin-packs", "--stdout", data=pack.name + "\n")
    assert p.returncode == 128
    assert p.stdout == b""
    assert p.stderr.endswith(f"fatal: could not get type of object {oid} in pack .git/objects/pack/{pack.name}\n".encode())
