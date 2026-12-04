import os
import struct
import subprocess
import zlib

import pytest

from test_r1_pack_cli import Repo, blob_entry, chunks, digest, make_pack, object_header
from test_r1_advanced import overwrite
from test_r1_formats import rehash, replace_chunk


def test_packing_size_spill_arrays(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(10)
    r.git("repack", "-a", "-d", "-q")
    env = {"GIT_TEST_FULL_IN_PACK_ARRAY": "1", "GIT_TEST_OE_SIZE": "1", "GIT_TEST_OE_DELTA_SIZE": "1"}
    for reuse in ("-f", "-F"):
        r.git("repack", "-a", "-d", "-q", reuse, env=env)
        assert r.text("rev-list", "--count", "HEAD") == "10"
        assert r.text("show", "HEAD:other.txt") == "other 0"
        assert r.git("fsck", "--full") == b""
    # The same representation is used by cruft and delta-island packing data.
    orphan = r.blob(b"spill-array cruft\n")
    r.git("repack", "-a", "-d", "--cruft", "-q", env=env)
    assert r.git("cat-file", "blob", orphan) == b"spill-array cruft\n"
    assert next(r.packs.glob("*.mtimes")).read_bytes()[:4] == b"MTME"


def test_sha256_cruft_mtimes(tmp_path):
    r = Repo(tmp_path / "repo", "sha256")
    r.history(1)
    orphan = r.blob(b"sha256 unreachable\n")
    loose = r.path / ".git/objects" / orphan[:2] / orphan[2:]
    os.utime(loose, (1600000000, 1600000000))
    r.git("repack", "-a", "-d", "--cruft", "-q")
    file = next(r.packs.glob("*.mtimes"))
    raw = file.read_bytes()
    assert raw[:16] == struct.pack(">IIII", 0x4d544d45, 1, 2, 1600000000)
    assert len(raw) == 80
    assert raw[-32:] == digest(raw[:-32], "sha256")
    r.git("repack", "-a", "-d", "--cruft", "-q")
    assert r.git("cat-file", "blob", orphan) == b"sha256 unreachable\n"
    assert next(r.packs.glob("*.mtimes")).read_bytes() == raw


def test_queued_gitmodules_checks_in_and_outside_repository(tmp_path):
    r = Repo(tmp_path / "repo")
    payload = b"[broken config\n"
    blob_oid = digest(b"blob " + str(len(payload)).encode() + b"\0" + payload)
    tree = b"100644 .gitmodules\0" + blob_oid
    data = make_pack([blob_entry(payload), object_header(2, len(tree)) + zlib.compress(tree)])
    p = r.run("index-pack", "--stdin", "--fsck-objects=gitmodulesParse=error", data=data)
    assert p.returncode == 128
    assert b"could not parse gitmodules blob" in p.stderr
    assert b"fsck error in pack objects" in p.stderr
    outside = tmp_path / "outside"
    outside.mkdir()
    file = outside / "modules.pack"
    file.write_bytes(data)
    p = subprocess.run(["git", "index-pack", "--fsck-objects", str(file)], cwd=outside,
                       env=r.env, capture_output=True, timeout=30)
    assert p.returncode == 128
    assert b"cannot perform queued object checks outside of a repository" in p.stderr


def test_strict_index_pack_child_type_mismatch(tmp_path):
    r = Repo(tmp_path / "repo")
    empty_tree = r.text("mktree")
    tree = b"100644 pretend-blob\0" + bytes.fromhex(empty_tree)
    data = make_pack([object_header(2, len(tree)) + zlib.compress(tree)])
    p = r.run("index-pack", "--stdin", "--strict", data=data)
    assert p.returncode == 128
    assert f"object {empty_tree}: expected type blob, found tree".encode() in p.stderr


@pytest.mark.parametrize("case,message", [
    ("name_end", b"multi-pack-index pack-name chunk is too short"),
    ("name_order", b"multi-pack-index pack names out of order"),
    ("missing_pack", b"failed to load pack in position"),
    ("large_offset", b"multi-pack-index large offset out of bounds"),
])
def test_midx_pack_names_and_large_offset_validation(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    r.history(2)
    first = r.pack()
    r.history(1, 2)
    r.pack()
    r.git("multi-pack-index", "write")
    file = r.packs / "multi-pack-index"
    raw = bytearray(file.read_bytes())
    table = chunks(raw, 12)
    a, b = table[b"PNAM"]
    if case == "name_end":
        raw[a:b] = raw[a:b].replace(b"\0", b"x")
    elif case == "name_order":
        n = raw[a:b].index(0) + 1
        raw[a+n:a+2*n] = raw[a:a+n]
    elif case == "missing_pack":
        first.unlink()
        first.with_suffix(".idx").unlink()
        first.with_suffix(".rev").unlink()
    else:
        # Add a LOFF chunk and deliberately reference a nonexistent entry.
        n = raw[6]
        names = [(key, bytes(raw[start:end])) for key, (start, end) in table.items()]
        names.append((b"LOFF", struct.pack(">Q", 12)))
        header = bytearray(raw[:12])
        header[6] = n+1
        offset = 12 + (n+2)*12
        body = b""
        for key, value in names:
            if key == b"OOFF":
                value = value[:4] + struct.pack(">I", 0x80000009) + value[8:]
            header += struct.pack(">4sQ", key, offset)
            body += value
            offset += len(value)
        header += struct.pack(">4sQ", bytes(4), offset)
        raw = bytes(header) + body + bytes(20)
    overwrite(file, rehash(raw))
    p = r.run("multi-pack-index", "verify")
    assert p.returncode == (1 if case == "missing_pack" else 128)
    assert message in p.stderr


@pytest.mark.parametrize("case,message", [
    ("missing", b"commit-graph requires overflow generation data but has none"),
    ("size", b"commit-graph overflow generation data is too small"),
])
def test_commit_graph_overflow_validation(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    tree = r.text("mktree")
    root = r.text("commit-tree", tree, data="future\n",
                  env={"GIT_AUTHOR_DATE": "@4102444800 +0000", "GIT_COMMITTER_DATE": "@4102444800 +0000"})
    child = r.text("commit-tree", tree, "-p", root, data="past\n")
    r.git("update-ref", "refs/heads/main", child)
    r.git("commit-graph", "write", "--reachable")
    file = r.path / ".git/objects/info/commit-graph"
    raw = bytearray(file.read_bytes())
    assert b"GDO2" in chunks(raw)
    if case == "missing":
        pos = raw.index(b"GDO2", 8, 8+(raw[6]+1)*12)
        raw[pos:pos+4] = b"JUNK"
    else:
        raw = replace_chunk(raw, b"GDO2", b"")
    overwrite(file, rehash(raw))
    p = r.run("commit-graph", "verify")
    assert p.returncode == 128
    assert message in p.stderr


@pytest.mark.parametrize("case,message", [
    ("tiny_header", b"too short to fit pseudo-merge table header"),
    ("too_big", b"too short to fit pseudo-merge table)"),
    ("table_size", b"pseudo-merge table too short"),
])
def test_bitmap_pseudo_merge_extension_validation(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.git("-c", "pack.writeBitmapHashCache=false", "-c", "pack.writeBitmapLookupTable=false",
          "repack", "-a", "-d", "-b", "-q")
    file = next(r.packs.glob("*.bitmap"))
    raw = bytearray(file.read_bytes())
    struct.pack_into(">H", raw, 6, 0x21)
    if case == "tiny_header":
        raw = raw[:32] + bytearray(20)
    elif case == "too_big":
        struct.pack_into(">Q", raw, len(raw)-28, 0xffffffff)
    else:
        struct.pack_into(">Q", raw, len(raw)-28, 16)
        struct.pack_into(">I", raw, len(raw)-44, 0)
    overwrite(file, raw)
    p = r.run("rev-list", "--test-bitmap", "HEAD")
    assert p.returncode == 128
    assert message in p.stderr
