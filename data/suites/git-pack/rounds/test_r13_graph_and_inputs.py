"""Split graph deduplication and stdin pack selection."""
import struct

import pytest

from test_r1_pack_cli import Repo, chunks, make_pack, blob_entry
from test_r1_advanced import overwrite
from test_r1_formats import rehash


def test_split_graph_merge_deduplicates_commit_present_in_two_layers(tmp_path):
    r = Repo(tmp_path / "repo")
    tree = r.text("mktree")
    roots = [r.text("commit-tree", tree, data=f"independent root {i}\n") for i in range(2)]
    for oid in roots:
        r.git("update-ref", "refs/heads/main", oid)
        r.git("commit-graph", "write", "--reachable", "--split=no-merge")
    directory = r.path / ".git/objects/info/commit-graphs"
    chain = directory / "commit-graph-chain"
    layers = chain.read_text().splitlines()
    assert len(layers) == 2
    file = directory / f"graph-{layers[1]}.graph"
    raw = bytearray(file.read_bytes())
    table = chunks(raw)
    raw[slice(*table[b"OIDL"])] = bytes.fromhex(roots[0])
    first = bytes.fromhex(roots[0])[0]
    for bucket in range(256):
        struct.pack_into(">I", raw, table[b"OIDF"][0] + 4 * bucket, int(bucket >= first))
    raw = rehash(raw)
    duplicate_layer = raw[-20:].hex()
    (directory / f"graph-{duplicate_layer}.graph").write_bytes(raw)
    overwrite(chain, f"{layers[0]}\n{duplicate_layer}\n".encode())
    p = r.run("commit-graph", "write", "--reachable", "--split", "--size-multiple=10")
    assert p.returncode == 0, p.stderr
    assert p.stdout == p.stderr == b""
    merged = chain.read_text().splitlines()
    assert len(merged) == 1
    data = (directory / f"graph-{merged[0]}.graph").read_bytes()
    assert data[slice(*chunks(data)[b"OIDL"])] == b"".join(bytes.fromhex(oid) for oid in sorted(roots))
    assert r.git("commit-graph", "verify") == b""


def test_stdin_packs_open_exclusion_prefix_is_literal_without_follow(tmp_path):
    r = Repo(tmp_path / "repo")
    pack = r.pack([r.blob(b"literal open exclusion prefix\n")])
    p = r.run("pack-objects", "--stdin-packs", "--stdout", data="!" + pack.name + "\n")
    assert p.returncode == 128
    assert p.stdout == b""
    assert p.stderr == f"fatal: could not find pack '!{pack.name}'\n".encode()


def test_stdin_packs_promisor_exclusion_allows_normal_pack(tmp_path):
    r = Repo(tmp_path / "repo")
    value = b"normal pack under promisor exclusion\n"
    oid = r.blob(value)
    pack = r.pack([oid], "--window=0")
    p = r.run("pack-objects", "--stdin-packs", "--exclude-promisor-objects", "--stdout",
              data=pack.name + "\n")
    assert p.returncode == 0, p.stderr
    assert p.stderr == b""
    assert p.stdout == make_pack([blob_entry(value)])


@pytest.mark.parametrize("bitmap", [False, True])
def test_plain_midx_write_flattens_incremental_chain_when_new_pack_arrives(tmp_path, bitmap):
    r = Repo(tmp_path / "repo")
    oids = []
    options = ["--bitmap"] if bitmap else []
    for i in range(3):
        oids.append(r.blob(f"incremental chain object {i}\n".encode()))
        r.pack([oids[-1]], "--window=0")
        r.git("multi-pack-index", "write", "--incremental", *options)
    chain = r.packs / "multi-pack-index.d/multi-pack-index-chain"
    assert len(chain.read_text().splitlines()) == 3
    oids.append(r.blob(b"new pack forces a plain MIDX rewrite\n"))
    latest = r.pack([oids[-1]], "--window=0")
    p = r.run("multi-pack-index", "write", *options,
              *([f"--preferred-pack={latest.name}"] if bitmap else []))
    assert p.returncode == 0, p.stderr
    assert p.stdout == p.stderr == b""
    assert not chain.exists()
    data = (r.packs / "multi-pack-index").read_bytes()
    table = chunks(data, 12)
    assert struct.unpack_from(">I", data, 8)[0] == 4
    assert data[slice(*table[b"OIDL"])] == b"".join(bytes.fromhex(oid) for oid in sorted(oids))
    assert (b"RIDX" in table) == bitmap
    assert r.git("multi-pack-index", "verify") == b""
    assert not list((r.packs / "multi-pack-index.d").glob("*.midx"))
