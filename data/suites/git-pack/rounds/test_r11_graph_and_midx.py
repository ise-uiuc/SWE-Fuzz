import struct

import pytest

from test_r1_pack_cli import Repo, chunks
from test_r1_advanced import overwrite
from test_r1_formats import rehash


def test_graph_writer_rejects_negative_bloom_version(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    p = r.run("-c", "commitGraph.changedPathsVersion=-2", "commit-graph", "write",
              "--reachable", "--changed-paths")
    assert p.returncode == 0
    assert p.stdout == b""
    assert p.stderr == (b"warning: attempting to write a commit-graph, but "
                        b"'commitGraph.changedPathsVersion' (-2) is not supported\n")
    assert not (r.path / ".git/objects/info/commit-graph").exists()


def test_incremental_filtered_midx_skips_packs_already_in_base(tmp_path):
    r = Repo(tmp_path / "repo")
    oids = [r.blob(f"filtered incremental object {i}\n".encode()) for i in range(2)]
    first = r.pack(oids[:1])
    r.git("multi-pack-index", "write", "--incremental")
    second = r.pack(oids[1:])
    p = r.run("multi-pack-index", "write", "--incremental", "--stdin-packs",
              data=first.with_suffix(".idx").name + "\n" + second.with_suffix(".idx").name + "\n")
    assert p.returncode == 0, p.stderr
    assert p.stdout == p.stderr == b""
    directory = r.packs / "multi-pack-index.d"
    chain = (directory / "multi-pack-index-chain").read_text().splitlines()
    assert len(chain) == 2
    raw = (directory / f"multi-pack-index-{chain[-1]}.midx").read_bytes()
    assert struct.unpack_from(">I", raw, 8)[0] == 1
    assert raw[slice(*chunks(raw, 12)[b"OIDL"])] == bytes.fromhex(oids[1])
    assert r.git("multi-pack-index", "verify") == b""


def test_midx_compaction_rewrites_matching_version_two_layers(tmp_path):
    r = Repo(tmp_path / "repo")
    for i in range(2):
        oid = r.blob(f"v2 compaction object {i}\n".encode())
        r.pack([oid])
        r.git("-c", "midx.version=2", "multi-pack-index", "write", "--incremental")
    directory = r.packs / "multi-pack-index.d"
    chain = directory / "multi-pack-index-chain"
    layers = chain.read_text().splitlines()
    p = r.run("multi-pack-index", "compact", layers[0], layers[1])
    assert p.returncode == 0, p.stderr
    assert p.stdout == p.stderr == b""
    assert not chain.exists()
    raw = (r.packs / "multi-pack-index").read_bytes()
    assert raw[4] == 2
    assert struct.unpack_from(">I", raw, 8)[0] == 2
    assert r.git("multi-pack-index", "verify") == b""




def test_split_graph_saturates_topological_generation_from_base(tmp_path):
    r = Repo(tmp_path / "repo")
    head = r.history(1)[0]
    r.git("-c", "commitGraph.generationVersion=1", "commit-graph", "write", "--reachable", "--split=no-merge")
    directory = r.path / ".git/objects/info/commit-graphs"
    chain = directory / "commit-graph-chain"
    base = directory / f"graph-{chain.read_text().strip()}.graph"
    raw = bytearray(base.read_bytes())
    at = chunks(raw)[b"CDAT"][0]
    struct.pack_into(">I", raw, at + 28, 0xfffffffc)
    raw = rehash(raw)
    base.unlink()
    checksum = raw[-20:].hex()
    (directory / f"graph-{checksum}.graph").write_bytes(raw)
    overwrite(chain, (checksum + "\n").encode())
    tree = r.text("rev-parse", "HEAD^{tree}")
    child = r.text("commit-tree", tree, "-p", head, data="saturated child\n")
    r.git("update-ref", "refs/heads/main", child)
    p = r.run("-c", "commitGraph.generationVersion=1", "commit-graph", "write", "--reachable", "--split=no-merge")
    assert p.returncode == 0, p.stderr
    assert p.stdout == p.stderr == b""
    layers = chain.read_text().splitlines()
    assert len(layers) == 2
    raw = (directory / f"graph-{layers[1]}.graph").read_bytes()
    assert struct.unpack_from(">I", raw, chunks(raw)[b"CDAT"][0] + 28)[0] == 0xfffffffc
    assert r.git("rev-list", "--count", "HEAD") == b"2\n"
