import os
import struct
import subprocess
import zlib

import pytest

from test_r1_pack_cli import Repo, blob_entry, chunks, digest, make_pack, object_header
from test_r1_advanced import overwrite
from test_r1_formats import rehash, replace_chunk


def varint(value):
    out = bytearray()
    while value >= 128:
        out.append((value & 127) | 128)
        value >>= 7
    out.append(value)
    return bytes(out)


@pytest.mark.parametrize("threads", [1, 3])
def test_delta_cache_eviction_and_reconstruction(tmp_path, threads):
    r = Repo(tmp_path / "repo")
    bases = [bytes([65+i])*4096 for i in range(4)]
    entries = [blob_entry(base) for base in bases]
    expected = list(bases)
    frontier = list(bases)
    for depth in range(12):
        next_frontier = []
        for i, base in enumerate(frontier):
            for suffix in (bytes([depth+1, i]), bytes([depth+1, i+100])):
                result = base + suffix
                delta = varint(len(base)) + varint(len(result)) + b"\xb0" + struct.pack("<H", len(base)) + bytes([len(suffix)]) + suffix
                oid = digest(b"blob " + str(len(base)).encode() + b"\0" + base)
                entries.append(object_header(7, len(delta)) + oid + zlib.compress(delta))
                expected.append(result)
                if suffix[-1] < 100:
                    next_frontier.append(result)
        frontier = next_frontier
    pack = make_pack(entries)
    output = r.git("-c", "core.deltaBaseCacheLimit=1", "index-pack", "--stdin", "--strict",
                   f"--threads={threads}", data=pack)
    assert output == f"pack\t{pack[-20:].hex()}\n".encode()
    oids = [digest(b"blob " + str(len(data)).encode() + b"\0" + data).hex() for data in expected]
    result = r.git("-c", "core.deltaBaseCacheLimit=1", "cat-file", "--batch",
                   data="\n".join(reversed(oids)) + "\n")
    assert result == b"".join(f"{oid} blob {len(data)}\n".encode() + data + b"\n"
                              for oid, data in reversed(list(zip(oids, expected))))


@pytest.mark.parametrize("offset", [0x80000010, 0x100000010])
def test_sparse_pack_large_index_offsets(tmp_path, offset):
    r = Repo(tmp_path / "repo")
    values = [b"first\n", b"large offset\n"]
    entries = [blob_entry(v) for v in values]
    oids = [digest(b"blob " + str(len(v)).encode() + b"\0" + v) for v in values]
    checksum = digest(b"sparse offset fixture")
    pack = r.packs / f"pack-{checksum.hex()}.pack"
    with pack.open("wb") as f:
        f.write(b"PACK" + struct.pack(">II", 2, 2) + entries[0])
        f.seek(offset)
        f.write(entries[1] + checksum)
    # A sparse, deliberately non-canonical pack tests lookup without hashing
    # gigabytes of padding. Its index and trailer agree on the pack identity.
    sorted_ids = sorted(range(2), key=lambda i: oids[i])
    idx = b"\xfftOc" + struct.pack(">I", 2)
    idx += b"".join(struct.pack(">I", sum(oid[0] <= i for oid in oids)) for i in range(256))
    idx += b"".join(oids[i] for i in sorted_ids)
    idx += b"".join(struct.pack(">I", zlib.crc32(entries[i])) for i in sorted_ids)
    idx += b"".join(struct.pack(">I", 12 if i == 0 else 0x80000000) for i in sorted_ids)
    idx += struct.pack(">Q", offset) + checksum
    pack.with_suffix(".idx").write_bytes(idx + digest(idx))
    r.git("multi-pack-index", "write")
    midx = (r.packs / "multi-pack-index").read_bytes()
    assert (b"LOFF" in chunks(midx, 12)) == (offset > 0xffffffff)
    r.git("multi-pack-index", "verify")
    for i, (oid, value) in enumerate(zip(oids, values)):
        assert r.git("cat-file", "blob", oid.hex()) == value
    actual = r.git("cat-file", "--batch-check=%(objectname) %(objecttype) %(objectsize) %(objectsize:disk) %(deltabase)",
                   data="\n".join(oid.hex() for oid in oids) + "\n")
    expected = (f"{oids[0].hex()} blob 6 {offset-12} {'0'*40}\n"
                f"{oids[1].hex()} blob 13 {len(entries[1])} {'0'*40}\n").encode()
    assert actual == expected


def test_midx_rewrite_snapshot_and_pack_selection(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(3)
    first = r.pack()
    r.history(2, 3)
    second = r.pack()
    snapshot = r.path / "refs-snapshot"
    snapshot.write_text(f"+{r.text('rev-parse', 'HEAD')}\n{commits[0]}\n")
    r.git("multi-pack-index", "write", "--stdin-packs", data=second.with_suffix(".idx").name + "\n")
    midx = r.packs / "multi-pack-index"
    assert struct.unpack_from(">I", midx.read_bytes(), 8)[0] == 1
    r.git("multi-pack-index", "write", "--bitmap", f"--refs-snapshot={snapshot}")
    assert struct.unpack_from(">I", midx.read_bytes(), 8)[0] == 2
    r.git("multi-pack-index", "write", "--bitmap")  # unchanged: reuse existing bitmap
    assert r.text("rev-list", "--use-bitmap-index", "--count", "HEAD") == "5"
    r.git("multi-pack-index", "write")  # explicitly remove stale bitmap sidecars
    assert not list(r.packs.glob("multi-pack-index-*.bitmap"))
    raw = bytearray(midx.read_bytes())
    raw[-1] ^= 1
    overwrite(midx, raw)
    p = r.run("multi-pack-index", "write")
    assert p.returncode == 0
    assert b"ignoring existing multi-pack-index; checksum mismatch" in p.stderr
    r.git("multi-pack-index", "verify")
    p = r.run("multi-pack-index", "write", "--bitmap", "--preferred-pack=missing.pack")
    assert p.returncode == 0
    assert b"unknown preferred pack: 'missing.pack'" in p.stderr
    r.git("-c", "midx.version=2", "multi-pack-index", "write", "--bitmap")
    assert midx.read_bytes()[4] == 2
    r.git("multi-pack-index", "verify")
    assert r.git("fsck", "--full") == b""


@pytest.mark.parametrize("content,message", [("nope\n", "could not parse line: nope"),
                                             ("suffix", "malformed line:")])
def test_bad_midx_refs_snapshot(tmp_path, content, message):
    r = Repo(tmp_path / "repo")
    head = r.history(1)[0]
    r.pack()
    snapshot = r.path / "snapshot"
    snapshot.write_text(head + "extra\n" if content == "suffix" else content)
    p = r.run("multi-pack-index", "write", "--bitmap", f"--refs-snapshot={snapshot}")
    assert p.returncode == 128
    assert message.encode() in p.stderr


def test_empty_midx_and_empty_preferred_pack(tmp_path):
    r = Repo(tmp_path / "repo")
    assert r.git("multi-pack-index", "verify") == b""
    assert r.git("multi-pack-index", "expire") == b""
    assert r.git("multi-pack-index", "repack") == b""
    p = r.run("multi-pack-index", "write")
    assert p.returncode == 255
    assert b"no pack files to index." in p.stderr
    empty = r.pack([])
    p = r.run("multi-pack-index", "write", "--bitmap")
    assert p.returncode == 0
    assert b"refusing to write multi-pack .bitmap without any objects" in p.stderr
    p = r.run("multi-pack-index", "verify")
    assert p.returncode == 1
    assert b"the midx contains no oid" in p.stderr
    (r.packs / "multi-pack-index").unlink()
    r.history(1)
    r.pack()
    p = r.run("multi-pack-index", "write", "--bitmap", f"--preferred-pack={empty.name}")
    assert p.returncode == 255
    assert b"cannot select preferred pack" in p.stderr and b"with no objects" in p.stderr
    p = r.run("-c", "midx.version=3", "multi-pack-index", "write")
    assert p.returncode == 128
    assert b"unknown MIDX version: 3" in p.stderr


def test_midx_unpublished_layers_and_explicit_base(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.pack()
    r.git("prune-packed")
    r.git("multi-pack-index", "write", "--incremental", "--bitmap")
    directory = r.packs / "multi-pack-index.d"
    chain = directory / "multi-pack-index-chain"
    original = chain.read_bytes()
    r.git("multi-pack-index", "write", "--incremental", "--bitmap")
    assert chain.read_bytes() == original
    r.history(2, 2)
    r.pack(None, "--unpacked")
    r.git("multi-pack-index", "write", "--incremental", "--bitmap", "--no-write-chain-file", "--base=none")
    assert chain.read_bytes() == original
    assert len(list(directory.glob("*.midx"))) == 2
    p = r.run("multi-pack-index", "write", "--incremental", "--no-write-chain-file", "--stdin-packs",
              "--base=" + "12"*20, data="\n".join(p.name for p in sorted(r.packs.glob("*.idx"))) + "\n")
    assert p.returncode == 255
    assert b"could not find base MIDX '" + b"12"*20 + b"'" in p.stderr
    r.git("multi-pack-index", "write", "--incremental", "--bitmap")
    assert len(chain.read_text().splitlines()) == 2
    r.git("multi-pack-index", "verify")


@pytest.mark.parametrize("case,message", [("checksum", b"invalid checksum"),
                                          ("position", b"invalid rev-index position")])
def test_reverse_index_fsck_validation(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    r.history(3)
    pack = r.pack()
    rev = pack.with_suffix(".rev")
    raw = bytearray(rev.read_bytes())
    if case == "checksum":
        raw[-1] ^= 1
    else:
        n = (len(raw)-52)//4
        old = struct.unpack_from(">I", raw, 12)[0]
        struct.pack_into(">I", raw, 12, (old+1) % n)
        raw = rehash(raw)
    overwrite(rev, raw)
    p = r.run("fsck", "--full")
    assert p.returncode == 1
    assert message in p.stderr
    assert b"invalid rev-index for pack" in p.stderr


@pytest.mark.parametrize("case,message", [("invalid", b"invalid commit-graph chain"),
                                          ("missing", b"unable to find all commit-graph files"),
                                          ("base", b"commit-graph chain does not match")])
def test_commit_graph_chain_fallback(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    r.history(3)
    r.git("commit-graph", "write", "--reachable", "--split=no-merge", "--changed-paths")
    r.history(2, 3)
    r.git("commit-graph", "write", "--reachable", "--split=no-merge", "--changed-paths")
    directory = r.path / ".git/objects/info/commit-graphs"
    chain = directory / "commit-graph-chain"
    layers = chain.read_text().splitlines()
    if case == "invalid":
        overwrite(chain, b"x"*40 + b"\n")
    elif case == "missing":
        (directory / f"graph-{layers[-1]}.graph").unlink()
    else:
        graph = directory / f"graph-{layers[-1]}.graph"
        raw = bytearray(graph.read_bytes())
        raw[chunks(raw)[b"BASE"][0]] ^= 1
        overwrite(graph, rehash(raw))
    p = r.run("rev-list", "--count", "HEAD")
    assert p.returncode == 0
    assert p.stdout == b"5\n"
    assert message in p.stderr


@pytest.mark.parametrize("case,message", [("index", b"commit index 999999 out of range"),
                                          ("xor", b"corrupted bitmap pack index"),
                                          ("truncated", b"truncated header for entry")])
def test_bitmap_entry_validation(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    r.history(4)
    r.git("-c", "pack.writeBitmapHashCache=false", "-c", "pack.writeBitmapLookupTable=false",
          "repack", "-a", "-d", "-b", "-q")
    file = next(r.packs.glob("*.bitmap"))
    raw = bytearray(file.read_bytes())
    pos = 32
    for _ in range(4):
        words = struct.unpack_from(">I", raw, pos+4)[0]
        pos += 12 + words*8
    if case == "index":
        struct.pack_into(">I", raw, pos, 999999)
    elif case == "xor":
        raw[pos+4] = 1
    else:
        raw = raw[:pos+2] + bytearray(20)
        # Allow the four type bitmaps, but no bytes for a commit header.
        struct.pack_into(">I", raw, 8, 999999)
    overwrite(file, raw)
    p = r.run("rev-list", "--test-bitmap", "HEAD")
    assert p.returncode == 128
    assert message in p.stderr


def test_index_pack_outside_repository_and_custom_output(tmp_path):
    r = Repo(tmp_path / "repo")
    outside = tmp_path / "outside"
    outside.mkdir()
    p = subprocess.run(["git", "index-pack", "--stdin"], cwd=outside, env=r.env,
                       input=make_pack([]), capture_output=True, timeout=30)
    assert p.returncode == 128
    assert b"--stdin requires a git repository" in p.stderr
    file = outside / "input.pack"
    payload = b"standalone\n"
    data = make_pack([blob_entry(payload)], "sha256")
    file.write_bytes(data)
    p = subprocess.run(["git", "index-pack", "--object-format=sha256", "--strict", "--rev-index",
                        "-o", "custom.idx", str(file)], cwd=outside, env=r.env,
                       capture_output=True, timeout=30)
    assert p.returncode == 0, p.stderr
    assert p.stdout == data[-32:].hex().encode() + b"\n"
    assert (outside / "custom.idx").read_bytes()[-32:] == digest((outside / "custom.idx").read_bytes()[:-32], "sha256")
    assert (outside / "custom.rev").read_bytes()[:12] == struct.pack(">III", 0x52494458, 1, 2)
