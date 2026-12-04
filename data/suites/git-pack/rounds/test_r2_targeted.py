import os
import random
import struct
import zlib

import pytest

from test_r1_pack_cli import Repo, digest, make_pack, blob_entry, object_header, chunks
from test_r1_formats import rehash, replace_chunk
from test_r1_advanced import overwrite


def write_object(r, kind, value):
    return r.text("hash-object", "-w", "--stdin", "-t", kind, data=value)


def test_preferred_tree_cache_collisions_and_temporary_entries(tmp_path):
    r = Repo(tmp_path / "repo")
    old_blob = r.blob(b"common content\n" * 300)
    new_blob = r.blob(b"common content\n" * 300 + b"new\n")
    token = r.blob(b"token\n")
    old_tree = write_object(r, "tree", b"100644 leaf\0" + bytes.fromhex(old_blob))
    new_tree = write_object(r, "tree", b"100644 leaf\0" + bytes.fromhex(new_blob))
    for depth in range(16):
        # These trees deliberately occupy the same cache bucket. The
        # recursive preferred-base walk keeps earlier cache entries in use.
        for nonce in range(100000):
            name = f"token{depth:02d}-{nonce:05d}".encode()
            body = b"40000 down\0" + bytes.fromhex(old_tree) + b"100644 " + name + b"\0" + bytes.fromhex(token)
            oid = digest(b"tree " + str(len(body)).encode() + b"\0" + body)
            if oid[0] == 66:
                break
        else:
            raise AssertionError("tree hash search exhausted")
        old_tree = write_object(r, "tree", body)
        body = b"40000 down\0" + bytes.fromhex(new_tree) + b"100644 " + name + b"\0" + bytes.fromhex(token)
        new_tree = write_object(r, "tree", body)
    base = r.text("commit-tree", old_tree, data="cache collision base\n")
    head = r.text("commit-tree", new_tree, "-p", base, data="cache collision change\n")
    r.git("update-ref", "refs/heads/main", head)
    transfer = r.git("pack-objects", "--stdout", "--thin", "--revs", "--no-path-walk", "--window=20",
                     data=f"HEAD\n^{base}\n")
    r.git("index-pack", "--stdin", "--fix-thin", "--strict", data=transfer)
    path = "/".join(["down"]*16 + ["leaf"])
    assert r.git("show", f"HEAD:{path}") == b"common content\n" * 300 + b"new\n"
    assert r.text("rev-list", "--count", "HEAD") == "2"
    assert r.git("fsck", "--full") == b""


@pytest.mark.parametrize("case,message", [
    ("pack-index", b"failed to load pack entry for oid"),
    ("pack-gone", b"failed to load pack in position"),
    ("header", b"multi-pack-index file exists, but failed to parse"),
])
def test_midx_verifier_missing_metadata(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    r.history(2)
    pack = r.pack()
    r.git("multi-pack-index", "write")
    if case == "pack-index":
        overwrite(pack.with_suffix(".idx"), b"short")
    elif case == "pack-gone":
        pack.unlink()
        pack.with_suffix(".idx").unlink()
    else:
        overwrite(r.packs / "multi-pack-index", b"x" * 16)
    p = r.run("multi-pack-index", "verify", "--progress")
    assert p.returncode == 1
    assert message in p.stderr


def test_midx_writer_existing_midx_missing_pack(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    pack = r.pack()
    r.git("multi-pack-index", "write")
    pack.unlink()
    pack.with_suffix(".idx").unlink()
    p = r.run("multi-pack-index", "write")
    assert p.returncode == 255
    assert b"could not load pack 0" in p.stderr


def test_incremental_midx_bitmap_requires_base_reverse_index(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.pack()
    r.git("multi-pack-index", "write", "--incremental")
    r.history(1, 2)
    r.pack(None, "--unpacked")
    p = r.run("multi-pack-index", "write", "--incremental", "--bitmap")
    assert p.returncode == 255
    assert b"could not load reverse index for MIDX" in p.stderr


def test_midx_no_bitmap_preferred_pack_failure_after_compaction(tmp_path):
    r = Repo(tmp_path / "repo")
    for i in range(2):
        r.history(1, i)
        r.pack(None, "--unpacked")
        r.git("prune-packed")
        r.git("multi-pack-index", "write", "--incremental")
    ids = (r.packs / "multi-pack-index.d/multi-pack-index-chain").read_text().splitlines()
    p = r.run("multi-pack-index", "compact", "--bitmap", ids[0], ids[1])
    assert p.returncode == 128
    assert b"could not determine preferred pack" in p.stderr


@pytest.mark.parametrize("case", ["zero", "overflow", "bounds"])
def test_ofs_delta_reader_rejects_invalid_base_distance(tmp_path, case):
    r = Repo(tmp_path / "repo")
    value = b"abc"
    base = blob_entry(value)
    delta = b"\x03\x04\x90\x03\x01!"
    entry = object_header(7, len(delta)) + digest(b"blob 3\0abc") + zlib.compress(delta)
    pack_data = make_pack([base, entry])
    r.git("index-pack", "--stdin", data=pack_data)
    file = r.packs / f"pack-{pack_data[-20:].hex()}.pack"
    raw = bytearray(pack_data)
    start = 12+len(base)
    raw[start] = (raw[start] & 0x8f) | 0x60
    if case == "zero":
        raw[start+1] = 0
    elif case == "bounds":
        raw[start+1] = 127
    else:
        raw[start+1:start+13] = b"\xff"*12
    overwrite(file, raw)
    p = r.run("fsck", "--full")
    assert p.returncode == 1
    assert b"failed to validate delta base reference" in p.stderr
    oid = digest(b"blob 4\0abc!").hex()
    p = r.run("pack-objects", "--stdout", data=oid + "\n")
    assert p.returncode == 128
    assert (b"delta base offset overflow in pack" if case == "overflow" else b"delta base offset out of bound") in p.stderr


def test_index_pack_auto_threads_and_empty_special_files(tmp_path):
    r = Repo(tmp_path / "repo")
    data = make_pack([blob_entry(b"autodetected threads\n")])
    result = r.git("-c", "pack.writeReverseIndex=false", "index-pack", "--stdin", "--threads=0", "--keep", data=data)
    checksum = data[-20:].hex()
    assert result == f"keep\t{checksum}\n".encode()
    assert (r.packs / f"pack-{checksum}.keep").read_bytes() == b""
    assert not (r.packs / f"pack-{checksum}.rev").exists()
    (r.path / "subdir").mkdir()
    p = r.run("-C", "subdir", "index-pack", "--verify", r.packs / f"pack-{checksum}.pack")
    assert p.returncode == 0, p.stderr
    assert p.stdout == b""


def test_pack_delta_search_recomputes_uncached_deltas(tmp_path):
    r = Repo(tmp_path / "repo")
    values = [b"".join(f"row {j:04d} abcdefghijklmnopqrstuvwxyz\n".encode() for j in range(1000)) + f"version {i}\n".encode()
              for i in range(20)]
    oids = [r.blob(value) for value in values]
    p = r.run("-c", "pack.deltaCacheSize=1", "-c", "pack.deltaCacheLimit=0", "pack-objects", "--no-reuse-object",
              "--window=10", "--depth=1", r.path / "uncached", data="".join(oid + " same/path\n" for oid in oids))
    assert p.returncode == 0, p.stderr
    file = r.path / f"uncached-{p.stdout.decode().strip()}.pack"
    report = r.text("verify-pack", "-v", file)
    assert "chain length = 1:" in report
    assert "chain length = 2:" not in report
    assert file.read_bytes()[-20:] == digest(file.read_bytes()[:-20])
