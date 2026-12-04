import struct

import pytest

from test_r1_pack_cli import Repo, chunks
from test_r1_advanced import overwrite
from test_r1_formats import rehash, replace_chunk
from test_r2_bitmaps import bitmap_parts


def bitmap_repo(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(4)
    r.git("-c", "pack.writeBitmapHashCache=false", "-c", "pack.writeBitmapLookupTable=false",
          "repack", "-a", "-d", "-b", "-q")
    return r


def test_bitmap_diagnostic_requires_single_commit(tmp_path):
    r = bitmap_repo(tmp_path)
    p = r.run("rev-list", "--test-bitmap", "HEAD", "HEAD~1")
    assert p.returncode == 128
    assert b"you must specify exactly one commit to test" in p.stderr


def test_bitmap_diagnostic_reports_unindexed_commit(tmp_path):
    r = bitmap_repo(tmp_path)
    r.history(1, 4)
    head = r.text("rev-parse", "HEAD")
    p = r.run("rev-list", "--test-bitmap", "HEAD")
    assert p.returncode == 128
    assert f"commit '{head}' doesn't have an indexed bitmap".encode() in p.stderr


def test_bitmap_diagnostic_detects_wrong_reachability(tmp_path):
    r = bitmap_repo(tmp_path)
    file = next(r.packs.glob("*.bitmap"))
    raw = file.read_bytes()
    _, entries = bitmap_parts(raw)
    index = file.with_suffix(".idx").read_bytes()
    nr_objects = struct.unpack_from(">I", index, 8 + 255 * 4)[0]
    head = bytes.fromhex(r.text("rev-parse", "HEAD"))
    ids = [index[1032+20*i:1032+20*(i+1)] for i in range(nr_objects)]
    head_pos = ids.index(head)
    for _ in range(struct.unpack_from(">I", raw, 8)[0]):
        words = struct.unpack_from(">I", raw, entries + 10)[0]
        end = entries + 6 + 12 + 8 * words
        if struct.unpack_from(">I", raw, entries)[0] == head_pos:
            break
        entries = end
    else:
        raise AssertionError("HEAD has no bitmap entry")
    empty = struct.pack(">IIQI", 0, 1, 0, 0)
    # Replace HEAD's reachability with a valid empty EWAH and no XOR base.
    header = raw[entries:entries+4] + b"\0" + raw[entries+5:entries+6]
    overwrite(file, rehash(raw[:entries] + header + empty + raw[end:]))
    p = r.run("rev-list", "--test-bitmap", "HEAD")
    assert p.returncode == 128
    assert b"mismatch in bitmap results" in p.stderr


@pytest.mark.parametrize("midx", [False, True])
def test_fsck_verifies_bitmap_checksum(tmp_path, midx):
    r = bitmap_repo(tmp_path)
    if midx:
        r.git("multi-pack-index", "write", "--bitmap")
        file = next(r.packs.glob("multi-pack-index-*.bitmap"))
    else:
        file = next(r.packs.glob("pack-*.bitmap"))
    raw = bytearray(file.read_bytes())
    raw[-1] ^= 1
    overwrite(file, raw)
    p = r.run("fsck", "--full")
    assert p.returncode == 1
    assert file.name.encode() in p.stderr
    assert b"has invalid checksum" in p.stderr


@pytest.mark.parametrize("kind", ["tree", "blob", "tag"])
@pytest.mark.parametrize("provided", [False, True])
def test_bitmap_filtering_explicit_loose_object_tips(tmp_path, kind, provided):
    r = bitmap_repo(tmp_path)
    r.history(1, 4)
    blob = r.text("rev-parse", "HEAD:dir/data.txt")
    tree = r.text("rev-parse", "HEAD^{tree}")
    r.git("tag", "-a", "blob-tag", blob, "-m", "explicit blob tag")
    tag = r.text("rev-parse", "blob-tag")
    tip = {"blob": blob, "tree": tree, "tag": tag}[kind]
    options = ["--objects", "--no-object-names", "--filter=blob:none"]
    if provided:
        options.append("--filter-provided-objects")
    args = [*options, "HEAD", tip]
    plain = set(r.text("rev-list", *args).splitlines())
    actual = set(r.text("rev-list", "--use-bitmap-index", *args).splitlines())
    assert actual == plain
    assert (blob in actual) == (kind in ("blob", "tag") and not provided)
    assert r.text("rev-parse", "HEAD") in actual


def test_midx_wrong_fanout_chunk_length(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.pack()
    r.git("multi-pack-index", "write")
    file = r.packs / "multi-pack-index"
    raw = file.read_bytes()
    payload = raw[slice(*chunks(raw, 12)[b"OIDF"])]
    overwrite(file, replace_chunk(raw, b"OIDF", payload[:-4], header=12))
    p = r.run("multi-pack-index", "verify")
    assert p.returncode == 128
    assert b"multi-pack-index OID fanout is of the wrong size" in p.stderr
