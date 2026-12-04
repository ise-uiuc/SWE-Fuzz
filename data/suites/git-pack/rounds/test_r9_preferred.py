import struct

import pytest

from test_r1_pack_cli import Repo, chunks, digest
from test_r4_bitmap_packing import assert_transfer


@pytest.mark.parametrize("subtree", ["missing", "blob", "file"])
def test_preferred_base_skips_unusable_subtree(tmp_path, subtree):
    r = Repo(tmp_path / "repo")
    value = b"new data even when old subtree is unavailable\n" * 60
    oid = r.blob(value)
    old = "12" * 20 if subtree == "missing" else r.blob(b"this is a blob, not a subtree\n")
    mode = b"100644" if subtree == "file" else b"40000"
    root = r.text("hash-object", "-w", "--literally", "-t", "tree", "--stdin",
                  data=mode + b" child\0" + bytes.fromhex(old))
    edge = r.text("commit-tree", root, data="preferred edge\n")
    p = r.run("pack-objects", "--stdout", "--window=10", "--depth=0", data=f"-{edge}\n{oid} child/leaf\n")
    assert p.returncode == 0, p.stderr
    assert p.stderr == b""
    assert_transfer(tmp_path, p.stdout, {oid})


def test_preferred_base_excludes_blob_already_in_output_list(tmp_path):
    r = Repo(tmp_path / "repo")
    old = r.blob(b"old content\n" * 100)
    new = r.blob(b"unrelated new content\n" * 100)
    tree = r.text("mktree", data=f"100644 blob {old}\tfile\n")
    edge = r.text("commit-tree", tree, data="old edge\n")
    # The unnamed entry comes first; resolving 'file' subsequently turns it
    # into an excluded preferred base and decreases the output count.
    p = r.run("pack-objects", "--stdout", "--window=10", "--depth=0", data=f"-{edge}\n{old}\n{new} file\n")
    assert p.returncode == 0, p.stderr
    assert p.stderr == b""
    assert_transfer(tmp_path, p.stdout, {new})


@pytest.mark.parametrize("fmt", ["sha1", "sha256"])
def test_midx_fanout_reads_version_one_pack_indexes(tmp_path, fmt):
    r = Repo(tmp_path / "repo", fmt)
    values = [b"legacy fanout alpha\n", b"legacy fanout beta\n", b"legacy fanout gamma\n"]
    oids = [r.blob(value) for value in values]
    r.pack(oids[:2], "--index-version=1", "--window=0")
    r.pack(oids[1:], "--index-version=1", "--window=0")
    r.git("prune-packed")
    assert r.git("multi-pack-index", "write") == b""
    raw = (r.packs / "multi-pack-index").read_bytes()
    table = chunks(raw, 12)
    assert raw[slice(*table[b"OIDL"])] == b"".join(bytes.fromhex(oid) for oid in sorted(oids))
    assert raw[slice(*table[b"OIDF"])] == b"".join(
        struct.pack(">I", sum(bytes.fromhex(oid)[0] <= bucket for oid in oids)) for bucket in range(256))
    assert raw[-len(digest(b"", fmt)):] == digest(raw[:-len(digest(b"", fmt))], fmt)
    assert r.git("multi-pack-index", "verify") == b""
    for oid, value in zip(oids, values):
        assert r.git("cat-file", "blob", oid) == value


def test_preferred_tree_cache_evicts_unused_colliding_trees(tmp_path):
    r = Repo(tmp_path / "repo")
    old = r.blob(b"common old leaf\n" * 100)
    token = r.blob(b"cache bucket token\n")
    roots = []
    for i in range(12):
        for nonce in range(10000):
            body = (b"100644 leaf\0" + bytes.fromhex(old) +
                    f"100644 token{i:02d}-{nonce:05d}".encode() + b"\0" + bytes.fromhex(token))
            if digest(b"tree " + str(len(body)).encode() + b"\0" + body)[0] == 66:
                break
        else:
            raise AssertionError("could not construct colliding tree")
        roots.append(r.text("hash-object", "-w", "-t", "tree", "--stdin", data=body))
    tree = r.text("mktree", data="".join(f"040000 tree {oid}\tdir{i:02d}\n" for i, oid in enumerate(roots)))
    edge = r.text("commit-tree", tree, data="cache eviction edge\n")
    values = [f"new leaf {i}\n".encode() * 100 for i in range(12)]
    oids = [r.blob(value) for value in values]
    data = f"-{edge}\n" + "".join(f"{oid} dir{i:02d}/leaf\n" for i, oid in enumerate(oids))
    p = r.run("pack-objects", "--stdout", "--window=20", "--depth=0", data=data)
    assert p.returncode == 0, p.stderr
    assert p.stderr == b""
    assert_transfer(tmp_path, p.stdout, set(oids))
