"""Exercise expiration boundaries and structurally valid anomalous indexes."""
import os
import struct
import zlib

from test_r1_pack_cli import Repo, make_pack, object_header
from test_r1_advanced import overwrite
from test_r1_formats import rehash


def test_split_graph_expiration_keeps_unreferenced_graph_newer_than_cutoff(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    r.git("commit-graph", "write", "--reachable", "--split")
    directory = r.path / ".git/objects/info/commit-graphs"
    original = next(directory.glob("*.graph")).read_bytes()
    stale = directory / ("graph-" + "1" * 40 + ".graph")
    future = directory / ("graph-" + "2" * 40 + ".graph")
    stale.write_bytes(original)
    future.write_bytes(original)
    os.utime(stale, (1600000000, 1600000000))
    os.utime(future, (1900000000, 1900000000))
    r.history(1, start=1)
    assert r.git("commit-graph", "write", "--reachable", "--split=replace",
                 "--expire-time=1700000000") == b""
    assert not stale.exists()
    assert future.read_bytes() == original
    assert future.stat().st_mtime == 1900000000
    assert r.git("commit-graph", "verify") == b""
    assert r.git("rev-list", "--count", "HEAD") == b"2\n"


def test_index_pack_verify_rejects_index_with_real_64_bit_offset(tmp_path):
    r = Repo(tmp_path / "repo")
    oids = [r.blob(b"first offset\n"), r.blob(b"second offset\n")]
    pack = r.pack(oids, "--window=0")
    idx = pack.with_suffix(".idx")
    raw = bytearray(idx.read_bytes())
    struct.pack_into(">I", raw, 1032 + 24 * 2, 0x80000000)
    raw[-40:-40] = struct.pack(">Q", 0x100000123)
    damaged = rehash(raw)
    overwrite(idx, damaged)
    p = r.run("index-pack", "--verify", pack)
    assert p.returncode == 128
    assert p.stdout == b""
    assert p.stderr == b"fatal: offset beyond end of packfile (truncated pack?)\n"
    assert idx.read_bytes() == damaged


def test_promisor_import_leaves_missing_subtree_as_outgoing_promise(tmp_path):
    r = Repo(tmp_path / "repo")
    subtree = "3" * 40
    tree = b"40000 absent\0" + bytes.fromhex(subtree)
    raw = make_pack([object_header(2, len(tree)) + zlib.compress(tree)])
    p = r.run("index-pack", "--stdin", "--promisor=missing subtree", data=raw)
    assert p.returncode == 0, p.stderr
    assert p.stdout == f"pack\t{raw[-20:].hex()}\n".encode()
    assert p.stderr == b""
    assert list(r.packs.glob("*.promisor"))[0].read_bytes() == b"missing subtree\n"
    assert len(list(r.packs.glob("*.pack"))) == 1
    assert r.git("cat-file", "--batch-check", data=subtree + "\n") == f"{subtree} missing\n".encode()
