import struct

import pytest

from test_r1_pack_cli import Repo, blob_entry, chunks, digest, make_pack
from test_r1_formats import rehash, replace_chunk
from test_r1_advanced import overwrite


@pytest.mark.parametrize("offset", [0x80000001, 0x100000001])
def test_midx_copies_large_offsets_from_pack_index(tmp_path, offset):
    r = Repo(tmp_path / "repo")
    oids = sorted([r.blob(b"large index offset\n"), r.blob(b"ordinary index offset\n")])
    pack = r.pack(oids, "--window=0")
    index = pack.with_suffix(".idx")
    raw = bytearray(index.read_bytes())
    struct.pack_into(">I", raw, 1032 + 24 * 2, 0x80000000)
    raw[-40:-40] = struct.pack(">Q", offset)
    overwrite(index, rehash(raw))
    assert r.git("multi-pack-index", "write") == b""
    data = (r.packs / "multi-pack-index").read_bytes()
    table = chunks(data, 12)
    start = table[b"OOFF"][0]
    assert struct.unpack_from(">II", data, start) == (0, offset if offset <= 0xffffffff else 0x80000000)
    if offset > 0xffffffff:
        assert data[slice(*table[b"LOFF"])] == struct.pack(">Q", offset)
    else:
        assert b"LOFF" not in table
    assert data[-20:] == digest(data[:-20])
    assert r.git("multi-pack-index", "verify") == b""


@pytest.mark.parametrize("preferred", [False, True])
def test_empty_midx_bitmap_and_preferred_pack(tmp_path, preferred):
    r = Repo(tmp_path / "repo")
    data = make_pack([])
    r.git("index-pack", "--stdin", data=data)
    name = f"pack-{data[-20:].hex()}.pack"
    p = r.run("multi-pack-index", "write", "--bitmap",
              *([f"--preferred-pack={name}"] if preferred else []))
    if preferred:
        assert p.returncode == 255
        assert b"cannot select preferred pack" in p.stderr
        assert b"with no objects" in p.stderr
    else:
        assert p.returncode == 0
        assert b"refusing to write multi-pack .bitmap without any objects" in p.stderr
        assert not list(r.packs.glob("*.bitmap"))
        raw = (r.packs / "multi-pack-index").read_bytes()
        assert struct.unpack_from(">I", raw, 8)[0] == 1
        assert raw[slice(*chunks(raw, 12)[b"OIDL"])] == b""


def test_midx_bitmap_skips_noncommit_and_dangling_refs(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(2)
    r.git("tag", "blob-tag", r.text("rev-parse", "HEAD:other.txt"))
    r.git("tag", "tree-tag", r.text("rev-parse", "HEAD^{tree}"))
    r.git("symbolic-ref", "refs/heads/dangling", "refs/heads/missing")
    r.pack()
    p = r.run("multi-pack-index", "write", "--bitmap")
    assert p.returncode == 0, p.stderr
    bitmap = next(r.packs.glob("multi-pack-index-*.bitmap")).read_bytes()
    assert struct.unpack_from(">I", bitmap, 8)[0] == 2
    assert r.text("rev-list", "--count", "--use-bitmap-index", commits[-1]) == "2"


@pytest.mark.parametrize("generation", [0, 1, 2])
def test_merge_base_with_and_without_graph_generations(tmp_path, generation):
    r = Repo(tmp_path / "repo")
    commits = r.history(4)
    tree = r.text("rev-parse", "HEAD^{tree}")
    side = r.text("commit-tree", tree, "-p", commits[1], data="side branch\n")
    r.git("update-ref", "refs/heads/side", side)
    if generation:
        r.git("-c", f"commitGraph.generationVersion={generation}", "commit-graph", "write", "--reachable")
    assert r.text("merge-base", "HEAD", "side") == commits[1]
    assert r.run("merge-base", "--is-ancestor", side, "HEAD").returncode == 1
    assert r.git("merge-base", "--is-ancestor", commits[1], "HEAD") == b""
    assert r.text("rev-list", "--topo-order", "HEAD") == "\n".join(reversed(commits))


def test_graph_creation_reports_blocked_leading_directory(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    (r.path / ".git/objects/info/commit-graphs").write_text("blocked\n")
    p = r.run("commit-graph", "write", "--reachable", "--split")
    assert p.returncode == 1
    assert b"unable to create leading directories of" in p.stderr
    assert b"info/commit-graphs/tmp_graph_" in p.stderr


def test_split_graph_max_commits_forces_merge_of_large_base(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(8)
    r.git("commit-graph", "write", "--reachable", "--split=no-merge")
    r.history(2, 8)
    r.git("commit-graph", "write", "--reachable", "--split", "--size-multiple=1", "--max-commits=1")
    directory = r.path / ".git/objects/info/commit-graphs"
    layers = (directory / "commit-graph-chain").read_text().splitlines()
    assert len(layers) == 1
    raw = (directory / f"graph-{layers[0]}.graph").read_bytes()
    assert len(raw[slice(*chunks(raw)[b"OIDL"])]) == 200
    assert r.git("commit-graph", "verify") == b""


def test_pack_mtimes_directory_cannot_be_mapped(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"cruft object with mtimes loop\n")
    pack = r.pack([oid])
    mtimes = pack.with_suffix(".mtimes")
    mtimes.mkdir()
    r.git("prune-packed")
    p = r.run("pack-objects", "--cruft", r.path / "cruft", data=f"-{pack.name}\n")
    assert p.returncode == 128
    assert b"mmap failed: No such device" in p.stderr


def test_midx_fanout_allocation_with_thousands_of_objects(tmp_path):
    r = Repo(tmp_path / "repo")
    values = [f"unique fanout entry {i:05d}\n".encode() for i in range(3300)]
    data = make_pack([blob_entry(value) for value in values])
    r.git("index-pack", "--stdin", "--threads=1", data=data)
    assert r.git("multi-pack-index", "write") == b""
    raw = (r.packs / "multi-pack-index").read_bytes()
    table = chunks(raw, 12)
    oids = sorted(digest(b"blob " + str(len(value)).encode() + b"\0" + value) for value in values)
    assert raw[slice(*table[b"OIDL"])] == b"".join(oids)
    expected_fanout = b"".join(struct.pack(">I", sum(oid[0] <= bucket for oid in oids))
                               for bucket in range(256))
    assert raw[slice(*table[b"OIDF"])] == expected_fanout
    assert r.git("multi-pack-index", "verify") == b""


def test_cruft_reader_reports_unreadable_mtimes(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"unreadable cruft timestamps\n")
    pack = r.pack([oid])
    r.git("prune-packed")
    mtimes = pack.with_suffix(".mtimes")
    raw = struct.pack(">IIII", 0x4d544d45, 1, 1, 1600000000) + pack.read_bytes()[-20:]
    mtimes.write_bytes(raw + digest(raw))
    mtimes.chmod(0)
    try:
        p = r.run("pack-objects", "--cruft", r.path / "cruft", data=f"-{pack.name}\n")
    finally:
        mtimes.chmod(0o444)
    assert p.returncode == 128
    assert p.stderr == f"fatal: could not load .mtimes for cruft pack '{pack.name}'\n".encode()


def test_midx_expire_preserves_unreferenced_cruft_pack(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"same object in a cruft and ordinary pack\n" * 200)
    cruft = r.pack([oid], "--compression=1", "--window=0")
    ordinary = r.pack([oid], "--compression=9", "--window=0", "--no-reuse-object")
    assert cruft != ordinary
    raw = struct.pack(">IIII", 0x4d544d45, 1, 1, 1600000000) + cruft.read_bytes()[-20:]
    cruft.with_suffix(".mtimes").write_bytes(raw + digest(raw))
    r.git("multi-pack-index", "write", f"--preferred-pack={ordinary.name}")
    before = (r.packs / "multi-pack-index").read_bytes()
    assert r.git("multi-pack-index", "expire") == b""
    assert (r.packs / "multi-pack-index").read_bytes() == before
    assert cruft.exists()
    assert ordinary.exists()
    assert r.git("multi-pack-index", "verify") == b""
