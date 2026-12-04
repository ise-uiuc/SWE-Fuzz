"""Public CLI paths for loose closure traversal and metadata recovery."""
import struct

import pytest

from test_r1_pack_cli import Repo, chunks
from test_r1_advanced import overwrite
from test_r1_formats import rehash


def test_stdin_packs_unpacked_walks_dangling_loose_commit(tmp_path):
    r = Repo(tmp_path / "repo")
    packed_oid = r.blob(b"original packed object\n")
    pack = r.pack([packed_oid], "--window=0")
    r.git("prune-packed")
    loose = r.blob(b"dangling commit content\n")
    tree = r.text("mktree", data=f"100644 blob {loose}\tfile\n")
    commit = r.text("commit-tree", tree, data="dangling loose commit\n")
    raw = r.git("pack-objects", "--stdin-packs", "--unpacked", "--stdout",
                data=pack.name + "\n")
    assert struct.unpack_from(">4sII", raw) == (b"PACK", 2, 4)
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", "--strict", data=raw)
    assert target.git("show", f"{commit}:file") == b"dangling commit content\n"
    assert set(target.text("cat-file", "--batch-all-objects", "--batch-check=%(objectname)").splitlines()) == {
        packed_oid, loose, tree, commit}


def test_split_graph_merge_discards_commit_pruned_since_previous_write(tmp_path):
    r = Repo(tmp_path / "repo")
    main = r.history(1)[0]
    tree = r.text("rev-parse", "HEAD^{tree}")
    pruned = r.text("commit-tree", tree, data="unreachable graph entry\n")
    r.git("update-ref", "refs/heads/temporary", pruned)
    r.git("commit-graph", "write", "--reachable", "--split=no-merge")
    r.git("update-ref", "-d", "refs/heads/temporary")
    (r.path / ".git/objects" / pruned[:2] / pruned[2:]).unlink()
    child = r.text("commit-tree", tree, "-p", main, data="merge remaining graph entries\n")
    r.git("update-ref", "refs/heads/main", child)
    p = r.run("commit-graph", "write", "--reachable", "--split", "--size-multiple=4",
              env={"GIT_COMMIT_GRAPH_PARANOIA": "1"})
    assert p.returncode == 0, p.stderr
    assert p.stdout == p.stderr == b""
    directory = r.path / ".git/objects/info/commit-graphs"
    chain = (directory / "commit-graph-chain").read_text().splitlines()
    assert len(chain) == 1
    raw = (directory / f"graph-{chain[0]}.graph").read_bytes()
    assert raw[slice(*chunks(raw)[b"OIDL"])] == b"".join(bytes.fromhex(oid) for oid in sorted([main, child]))
    assert r.git("commit-graph", "verify") == b""
    assert r.git("rev-list", "--count", "HEAD") == b"2\n"


def test_midx_large_offset_writer_skips_small_object_before_large_object(tmp_path):
    r = Repo(tmp_path / "repo")
    oids = sorted([r.blob(b"small offset first\n"), r.blob(b"large offset last\n")])
    pack = r.pack(oids, "--window=0")
    idx = pack.with_suffix(".idx")
    raw = bytearray(idx.read_bytes())
    large = 0x100000123
    struct.pack_into(">I", raw, 1032 + 24 * 2 + 4, 0x80000000)
    raw[-40:-40] = struct.pack(">Q", large)
    overwrite(idx, rehash(raw))
    assert r.git("multi-pack-index", "write") == b""
    data = (r.packs / "multi-pack-index").read_bytes()
    table = chunks(data, 12)
    assert data[slice(*table[b"LOFF"])] == struct.pack(">Q", large)
    assert struct.unpack_from(">II", data, table[b"OOFF"][0] + 8) == (0, 0x80000000)
    assert r.git("multi-pack-index", "verify") == b""


@pytest.mark.parametrize("damage", ["missing-index", "short-index", "missing-pack"])
@pytest.mark.parametrize("batch", [False, True])
def test_midx_repack_skips_pack_with_unavailable_index(tmp_path, damage, batch):
    r = Repo(tmp_path / "repo")
    oids = [r.blob(f"MIDX repack candidate {i}\n".encode()) for i in range(3)]
    packs = [r.pack([oid], "--window=0") for oid in oids]
    r.git("multi-pack-index", "write")
    original_midx = (r.packs / "multi-pack-index").read_bytes()
    if damage == "missing-pack":
        packs[0].unlink()
    elif damage == "missing-index":
        packs[0].with_suffix(".idx").unlink()
    else:
        overwrite(packs[0].with_suffix(".idx"), b"short")
    p = r.run("multi-pack-index", "repack", *(["--batch-size=1m"] if batch else []))
    if damage == "missing-pack":
        assert p.returncode == 255
        assert p.stdout == b""
        names = sorted(pack.with_suffix(".idx").name for pack in packs)
        assert p.stderr == f"error: could not load pack {names.index(packs[0].with_suffix('.idx').name)}\n".encode()
        assert (r.packs / "multi-pack-index").read_bytes() == original_midx
    else:
        assert p.returncode == 0, p.stderr
        assert p.stdout == b""
    if damage == "short-index":
        assert b" is too small\n" in p.stderr
    new = set(r.packs.glob("*.pack")) - set(packs)
    assert len(new) == 1
    idx = new.pop().with_suffix(".idx").read_bytes()
    assert struct.unpack_from(">I", idx, 1028)[0] == 2
    assert idx[1032:1072] == b"".join(bytes.fromhex(oid) for oid in sorted(oids[1:]))
