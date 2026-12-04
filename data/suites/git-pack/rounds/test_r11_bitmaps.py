import struct
import zlib

import pytest

from test_r1_pack_cli import Repo, blob_entry, digest, object_header
from test_r1_advanced import overwrite
from test_r1_formats import rehash
from test_r4_bitmap_packing import assert_transfer, object_ids
from test_r1_edges import varint
from test_r3_delta_recovery import install_indexed_pack


@pytest.mark.parametrize("filter_spec", ["combine:blob:none+tree:0",
                                        "combine:blob:limit=100+object:type=blob"])
def test_bitmap_supported_composed_filters_with_explicit_loose_tips(tmp_path, filter_spec):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.git("repack", "-a", "-d", "-b", "-q")
    r.history(1, 2)
    blob = r.text("rev-parse", "HEAD:dir/data.txt")
    tree = r.text("rev-parse", "HEAD^{tree}")
    r.git("tag", "-a", "new-tag", "-m", "tag")
    revs = ["new-tag", blob, tree]
    args = ["rev-list", "--objects", "--no-object-names", f"--filter={filter_spec}", *revs]
    expected = set(r.text(*args).splitlines())
    p = r.run("rev-list", "--use-bitmap-index", *args[1:])
    assert p.returncode == 0, p.stderr
    assert p.stderr == b""
    assert set(p.stdout.decode().splitlines()) == expected
    assert blob in expected
    assert tree not in expected


@pytest.mark.parametrize("islands", [False, True])
def test_thin_bitmap_delta_base_outside_packing_list(tmp_path, islands):
    r = Repo(tmp_path / "repo")
    base = b"bitmap external delta base\n" * 200
    old_blob, new_blob = [r.blob(value) for value in (base, base + b"!")]
    old_tree = r.text("mktree", data=f"100644 blob {old_blob}\tfile\n")
    new_tree = r.text("mktree", data=f"100644 blob {new_blob}\tfile\n")
    old = r.text("commit-tree", old_tree, data="old root\n")
    new = r.text("commit-tree", new_tree, "-p", old, data="new tip\n")
    r.git("update-ref", "refs/heads/main", new)
    delta = varint(len(base)) + varint(len(base) + 1) + b"\xb0" + struct.pack("<H", len(base)) + b"\x01!"
    entries = [blob_entry(base), object_header(7, len(delta)) + bytes.fromhex(old_blob) + zlib.compress(delta)]
    ids = [old_blob, new_blob]
    for kind, oid in [(2, old_tree), (2, new_tree), (1, old), (1, new)]:
        body = r.git("cat-file", "tree" if kind == 2 else "commit", oid)
        ids.append(oid)
        entries.append(object_header(kind, len(body)) + zlib.compress(body))
    install_indexed_pack(r, ids, entries)
    r.git("multi-pack-index", "write", "--bitmap")
    r.git("prune-packed")
    if islands:
        r.git("config", "pack.island", "refs/heads/(.*)")
    base_pack = r.git("pack-objects", "--stdout", "--revs", data=old + "\n")
    p = r.run("-c", "pack.allowPackReuse=false", "pack-objects", "--stdout", "--revs",
              "--thin", "--use-bitmap-index", "--window=0",
              *(["--delta-islands"] if islands else []), data=f"HEAD\n^{old}\n")
    assert p.returncode == 0, p.stderr
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", "--strict", data=base_pack)
    fixed = target.git("index-pack", "--stdin", "--fix-thin", "--strict", data=p.stdout)
    assert fixed.startswith(b"pack\t")
    assert struct.unpack_from(">I", p.stdout, 8)[0] == 3
    assert target.git("rev-list", "--count", new) == b"2\n"
    assert target.git("show", f"{new}:file") == base + b"!"


def test_bitmap_pack_reuse_with_exactly_one_full_word(tmp_path):
    r = Repo(tmp_path / "repo")
    oids = [r.blob(f"full bitmap word object {i}\n".encode()) for i in range(64)]
    r.git("update-ref", "--stdin", data="".join(f"create refs/tags/blob-{i:02d} {oid}\n"
                                                for i, oid in enumerate(oids)))
    r.pack(oids, "--window=0")
    r.git("multi-pack-index", "write", "--bitmap")
    r.git("prune-packed")
    raw = r.git("-c", "pack.allowPackReuse=multi", "pack-objects", "--all", "--stdout",
                "--use-bitmap-index")
    assert_transfer(tmp_path, raw, set(oids))


def test_bitmap_pack_reader_declines_pack_with_invalid_signature(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    expected = object_ids(r)
    pack = r.pack(None, "--write-bitmap-index")
    raw = pack.read_bytes()
    overwrite(pack, b"FAIL" + raw[4:])
    p = r.run("pack-objects", "--all", "--stdout", "--use-bitmap-index")
    assert p.returncode == 0, p.stderr
    assert b"is not a GIT packfile" in p.stderr
    assert_transfer(tmp_path, p.stdout, expected)


@pytest.mark.parametrize("mode", ["pack-write", "fsck", "read-for-repack"])
def test_reverse_index_without_requested_object_offset(tmp_path, mode):
    r = Repo(tmp_path / "repo")
    values = [b"reverse index first\n" * 100, b"reverse index second\n" * 100]
    oids = [r.blob(value) for value in values]
    pack = r.pack(oids, "--window=0")
    r.git("index-pack", "--rev-index", pack)
    r.git("prune-packed")
    rev = pack.with_suffix(".rev")
    raw = bytearray(rev.read_bytes())
    # Both physical positions resolve to the second object, so a binary
    # search cannot find the first object's offset.
    raw[12:16] = raw[16:20]
    overwrite(rev, rehash(raw))
    if mode == "pack-write":
        p = r.run("pack-objects", "--stdout", "--window=0", data=oids[0] + "\n")
        assert p.returncode == 128
        assert p.stderr == (b"error: bad offset for revindex\n" +
                            f"fatal: write_reuse_object: could not locate {oids[0]}, expected at offset 12 "
                            f"in pack .git/objects/pack/{pack.name}\n".encode())
    elif mode == "read-for-repack":
        p = r.run("pack-objects", "--no-reuse-object", "--window=0", r.path / "output",
                  data=oids[0] + "\n")
        assert p.returncode == 128
        assert b"could not find object at offset 12 in pack" in p.stderr
    else:
        p = r.run("fsck", "--full", "--no-dangling")
        assert p.returncode == 1
        assert p.stderr == (b"error: invalid rev-index position at 0: 1 != 0\n" +
                            f"error: invalid rev-index for pack '.git/objects/pack/{pack.name}'\n".encode() +
                            b"notice: No default references\n")
