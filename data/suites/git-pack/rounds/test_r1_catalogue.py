import struct
import zlib

import pytest

from test_r1_pack_cli import Repo, blob_entry, chunks, digest, make_pack, object_header
from test_r1_advanced import overwrite
from test_r1_formats import rehash


@pytest.mark.parametrize("midx", [False, True])
def test_bitmap_filtered_object_catalogue(tmp_path, midx):
    r = Repo(tmp_path / "repo")
    r.history(18)
    if midx:
        r.pack()
        r.git("prune-packed")
        r.history(4, 18)
        r.pack(None, "--unpacked")
        r.git("multi-pack-index", "write", "--bitmap")
    else:
        r.git("repack", "-a", "-d", "-b", "-q")
    r.git("prune-packed")
    # Include a pack outside of the bitmap, a loose commit and an annotated tag.
    r.history(2, 22)
    r.pack(None, "--unpacked")
    r.git("prune-packed")
    r.history(1, 24)
    r.git("tag", "-a", "new", "-m", "new")
    inventory = r.text("cat-file", "--batch-all-objects", "--batch-check").splitlines()
    entries = [line.split() for line in inventory]
    for spec in ("blob:none", "blob:limit=100", "object:type=commit", "object:type=tree",
                 "object:type=blob", "object:type=tag"):
        if spec == "blob:none":
            expected = {" ".join(e) for e in entries if e[1] != "blob"}
        elif spec == "blob:limit=100":
            expected = {" ".join(e) for e in entries if e[1] != "blob" or int(e[2]) < 100}
        else:
            expected = {" ".join(e) for e in entries if e[1] == spec.split("=")[1]}
        for unordered in ([], ["--unordered"]):
            actual = r.text("cat-file", "--batch-all-objects", "--batch-check", f"--filter={spec}", *unordered).splitlines()
            assert set(actual) == expected
            assert len(actual) == len(expected)
    # Request deltabase and disk size through the packed-object information API.
    metadata = r.text("cat-file", "--batch-all-objects",
                      "--batch-check=%(objectname) %(deltabase) %(objectsize:disk)").splitlines()
    assert {line.split()[0] for line in metadata} == {e[0] for e in entries}
    zeros = "0" * 40
    assert any(line.split()[1] != zeros for line in metadata)


def test_bitmap_unpacked_walk_and_loose_boundary(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(5)
    r.git("repack", "-a", "-d", "-b", "-q")
    tree = r.text("rev-parse", f"{commits[2]}^{{tree}}")
    topic = r.text("commit-tree", tree, "-p", commits[2], data="loose topic\n")
    r.git("update-ref", "refs/heads/topic", topic)
    r.history(2, 5)
    loose = {line.split()[0] for line in r.text("rev-list", "--objects", "--all", "--unpacked").splitlines()}
    fast = set(r.text("rev-list", "--objects", "--no-object-names", "--use-bitmap-index", "--unpacked", "--all").splitlines())
    assert fast == loose
    assert topic in fast
    for boundary in ("true", "false"):
        p = r.run("-c", f"pack.useBitmapBoundaryTraversal={boundary}", "rev-list",
                  "--use-bitmap-index", "--count", "HEAD", f"^{topic}")
        assert p.returncode == 0
        assert p.stdout == b"4\n"
        transfer = r.git("-c", f"pack.useBitmapBoundaryTraversal={boundary}", "pack-objects",
                         "--stdout", "--revs", "--thin", "--use-bitmap-index", data=f"HEAD\n^{topic}\n")
        assert transfer[:4] == b"PACK"
        assert transfer[-20:] == digest(transfer[:-20])


def test_bitmap_midx_checksum_coupling(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(3)
    r.pack()
    r.git("multi-pack-index", "write", "--bitmap")
    file = next(r.packs.glob("multi-pack-index-*.bitmap"))
    raw = bytearray(file.read_bytes())
    raw[12] ^= 1
    overwrite(file, rehash(raw))
    p = r.run("rev-list", "--test-bitmap", "HEAD")
    assert p.returncode == 128
    assert b"checksum doesn't match in MIDX and bitmap" in p.stderr
    assert b"failed to load bitmap indexes" in p.stderr
    assert r.text("rev-list", "--use-bitmap-index", "--count", "HEAD") == "3"


def test_packing_rejects_bad_crc(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"must not copy corrupt objects\n")
    pack = r.pack([oid])
    r.git("prune-packed")
    index = pack.with_suffix(".idx")
    raw = bytearray(index.read_bytes())
    raw[1052] ^= 1
    overwrite(index, rehash(raw))
    p = r.run("pack-objects", "--no-reuse-object", str(r.path / "bad"), data=oid + "\n")
    assert p.returncode == 128
    assert f"bad packed object CRC for {oid}".encode() in p.stderr


@pytest.mark.parametrize("case,message", [
    ("early", b"parent list for commit"),
    ("wrong", b"commit-graph parent for"),
    ("too_long", b"parent list for commit"),
    ("zero", b"commit-graph has both zero and non-zero generations"),
    ("generation", b"commit-graph generation for commit"),
    ("bad_parent", b"invalid parent position"),
])
def test_commit_graph_parent_and_generation_validation(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    commits = r.history(3)
    r.git("-c", "commitGraph.generationVersion=1", "commit-graph", "write", "--reachable")
    file = r.path / ".git/objects/info/commit-graph"
    raw = bytearray(file.read_bytes())
    table = chunks(raw)
    ids = [raw[table[b"OIDL"][0]+i*20:table[b"OIDL"][0]+(i+1)*20].hex() for i in range(3)]
    root_pos = ids.index(commits[0])
    head_pos = ids.index(commits[-1])
    pos = table[b"CDAT"][0] + 36*head_pos
    if case == "early":
        struct.pack_into(">I", raw, pos+20, 0x70000000)
    elif case == "wrong":
        struct.pack_into(">I", raw, pos+20, root_pos)
    elif case == "too_long":
        struct.pack_into(">I", raw, table[b"CDAT"][0]+36*root_pos+20, head_pos)
    elif case in ("zero", "generation"):
        generation = 0 if case == "zero" else 1
        struct.pack_into(">I", raw, pos+28, generation << 2)
    else:
        struct.pack_into(">I", raw, pos+20, 99)
    overwrite(file, rehash(raw))
    p = r.run("commit-graph", "verify")
    assert p.returncode == (128 if case == "bad_parent" else 1)
    assert message in p.stderr


@pytest.mark.parametrize("case,message", [
    ("size_header", b"object size too large for this platform"),
    ("base_overflow", b"offset value overflow for delta base object"),
    ("bad_delta", b"failed to apply delta"),
    ("bad_commit", b"invalid commit"),
    ("bad_tree", b"fsck error in packed object"),
])
def test_index_pack_deep_format_errors(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    if case == "size_header":
        data = make_pack([b"\xb0" + b"\xff"*12])
    elif case == "base_overflow":
        data = make_pack([object_header(6, 1) + b"\xff"*12])
    elif case == "bad_delta":
        base = blob_entry(b"abc")
        delta = b"\x03\x04\x00"
        data = make_pack([base, object_header(7, len(delta)) + digest(b"blob 3\0abc") + zlib.compress(delta)])
    elif case == "bad_commit":
        payload = b"garbage\n"
        data = make_pack([object_header(1, len(payload)) + zlib.compress(payload)])
    else:
        payload = b"100644 .git\0" + bytes.fromhex("12"*20)
        data = make_pack([object_header(2, len(payload)) + zlib.compress(payload)])
    p = r.run("index-pack", "--stdin", "--strict", data=data)
    assert p.returncode == 128
    assert message in p.stderr
