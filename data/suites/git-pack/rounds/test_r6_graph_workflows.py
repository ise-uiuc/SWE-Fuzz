import os
import struct

import pytest

from test_r1_pack_cli import Repo, chunks
from test_r1_formats import rehash
from test_r1_advanced import overwrite


def test_recent_unreachable_commit_keeps_its_old_packed_ancestors(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    blob = r.blob(b"old unreachable parent data\n")
    tree = r.text("mktree", data=f"100644 blob {blob}\told\n")
    root = r.text("commit-tree", tree, data="old unreachable root\n")
    old = r.pack([blob, tree, root])
    os.utime(old, (1600000000, 1600000000))
    r.git("prune-packed")
    tip = r.text("commit-tree", tree, "-p", root, data="recent unreachable tip\n")
    os.utime(r.path / ".git/objects" / tip[:2] / tip[2:], (1800000000, 1800000000))
    output = r.pack(None, "--reflog", "--indexed-objects", "--unpack-unreachable=1700000000")
    for oid in [blob, tree, root]:
        assert (r.path / ".git/objects" / oid[:2] / oid[2:]).is_file()
    old.unlink()
    old.with_suffix(".idx").unlink()
    old.with_suffix(".rev").unlink()
    assert r.text("rev-list", "--count", tip) == "2"
    assert r.git("show", f"{tip}:old") == b"old unreachable parent data\n"
    assert r.git("verify-pack", output) == b""


def test_writing_generation_v2_over_a_mixed_generation_chain(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.git("-c", "commitGraph.generationVersion=1", "commit-graph", "write", "--reachable", "--split=no-merge")
    r.history(2, 2)
    r.git("commit-graph", "write", "--reachable", "--split=no-merge")
    r.history(1, 4)
    r.git("commit-graph", "write", "--reachable", "--split=replace")
    directory = r.path / ".git/objects/info/commit-graphs"
    layer = (directory / "commit-graph-chain").read_text().strip()
    raw = (directory / f"graph-{layer}.graph").read_bytes()
    table = chunks(raw)
    assert raw[slice(*table[b"GDA2"])] == struct.pack(">IIIII", 0, 0, 0, 0, 0)
    assert len(raw[slice(*table[b"OIDL"])]) == 100
    assert r.git("commit-graph", "verify") == b""
    assert r.text("rev-list", "--count", "HEAD") == "5"


def test_graph_duplicate_object_ids_are_reported(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.git("commit-graph", "write", "--reachable")
    file = r.path / ".git/objects/info/commit-graph"
    raw = bytearray(file.read_bytes())
    table = chunks(raw)
    at = table[b"OIDL"][0]
    oid = bytes(raw[at:at+20])
    raw[at+20:at+40] = oid
    for bucket in range(256):
        struct.pack_into(">I", raw, table[b"OIDF"][0] + bucket * 4, 0 if bucket < oid[0] else 2)
    overwrite(file, rehash(raw))
    p = r.run("commit-graph", "verify")
    assert p.returncode == 1
    assert p.stderr == f"commit-graph has incorrect OID order: {oid.hex()} then {oid.hex()}\n".encode()
