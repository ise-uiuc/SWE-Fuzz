import struct

import pytest

from test_r1_pack_cli import Repo, chunks


@pytest.mark.parametrize("parents", [2, 4])
def test_split_graph_merge_parents_resolve_positions_in_base(tmp_path, parents):
    r = Repo(tmp_path / "repo")
    commits = r.history(parents)
    r.git("commit-graph", "write", "--reachable", "--split=no-merge")
    tree = r.text("rev-parse", "HEAD^{tree}")
    args = [arg for oid in reversed(commits) for arg in ("-p", oid)]
    merge = r.text("commit-tree", tree, *args, data="merge base-layer parents\n")
    r.git("update-ref", "refs/heads/main", merge)
    r.git("commit-graph", "write", "--reachable", "--split=no-merge")
    directory = r.path / ".git/objects/info/commit-graphs"
    chain = (directory / "commit-graph-chain").read_text().splitlines()
    assert len(chain) == 2
    raw = (directory / f"graph-{chain[-1]}.graph").read_bytes()
    table = chunks(raw)
    assert raw[slice(*table[b"OIDL"])] == bytes.fromhex(merge)
    first, second = struct.unpack_from(">II", raw, table[b"CDAT"][0] + 20)
    assert first == sorted(commits).index(commits[-1])
    if parents == 2:
        assert second == sorted(commits).index(commits[0])
    else:
        assert second == 0x80000000
        expected = [sorted(commits).index(oid) for oid in reversed(commits[:-1])]
        expected[-1] |= 0x80000000
        assert raw[slice(*table[b"EDGE"])] == struct.pack(">III", *expected)
    assert r.git("commit-graph", "verify") == b""
    assert r.git("rev-list", "--count", "HEAD") == f"{parents + 1}\n".encode()


def test_compaction_grows_pack_table_past_initial_allocation(tmp_path):
    r = Repo(tmp_path / "repo")
    oids = [r.blob(f"compaction allocation object {i}\n".encode()) for i in range(20)]
    for i, oid in enumerate(oids):
        r.pack([oid])
        if i in (9, 19):
            r.git("-c", "midx.version=2", "multi-pack-index", "write", "--incremental")
    chain = (r.packs / "multi-pack-index.d/multi-pack-index-chain").read_text().splitlines()
    assert len(chain) == 2
    p = r.run("multi-pack-index", "compact", *chain)
    assert p.returncode == 0, p.stderr
    assert p.stdout == p.stderr == b""
    raw = (r.packs / "multi-pack-index").read_bytes()
    assert raw[4] == 2
    assert struct.unpack_from(">I", raw, 8)[0] == 20
    assert raw[slice(*chunks(raw, 12)[b"OIDL"])] == b"".join(bytes.fromhex(oid) for oid in sorted(oids))
    assert r.git("multi-pack-index", "verify") == b""


def test_empty_pack_midx_without_bitmap_has_no_reverse_chunks(tmp_path):
    r = Repo(tmp_path / "repo")
    r.pack([])
    p = r.run("multi-pack-index", "write")
    assert p.returncode == 0, p.stderr
    assert p.stdout == p.stderr == b""
    raw = (r.packs / "multi-pack-index").read_bytes()
    assert set(chunks(raw, 12)) == {b"PNAM", b"OIDF", b"OIDL", b"OOFF"}
    assert raw[slice(*chunks(raw, 12)[b"OIDL"])] == b""
    p = r.run("multi-pack-index", "verify")
    assert p.returncode == 1
    assert p.stdout == b""
    assert p.stderr == b"the midx contains no oid\n"
