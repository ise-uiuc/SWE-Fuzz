import struct

import pytest

from test_r1_pack_cli import Repo, digest
from test_r1_formats import rehash
from test_r1_advanced import overwrite


@pytest.mark.parametrize("broken_type", range(4))
def test_bitmap_rejects_corruption_in_each_type_bitmap(tmp_path, broken_type):
    r = Repo(tmp_path / "repo")
    r.history(3)
    r.git("-c", "pack.writeBitmapHashCache=false", "-c", "pack.writeBitmapLookupTable=false",
          "repack", "-a", "-d", "-b", "-q")
    file = next(r.packs.glob("*.bitmap"))
    raw = bytearray(file.read_bytes())
    pos = 32
    for _ in range(broken_type):
        pos += 12 + 8 * struct.unpack_from(">I", raw, pos + 4)[0]
    struct.pack_into(">I", raw, pos + 4, 0x7fffffff)
    overwrite(file, rehash(raw))
    p = r.run("rev-list", "--test-bitmap", "HEAD")
    assert p.returncode == 128
    assert b"failed to load bitmap index (corrupted?)" in p.stderr
    assert b"failed to load bitmap indexes" in p.stderr


def test_incremental_bitmap_rejects_corrupt_base_type_bitmap(tmp_path):
    r = Repo(tmp_path / "repo")
    for layer in range(2):
        r.history(2, layer * 2)
        r.pack(None, "--unpacked")
        r.git("prune-packed")
        r.git("multi-pack-index", "write", "--incremental", "--bitmap")
    directory = r.packs / "multi-pack-index.d"
    base = (directory / "multi-pack-index-chain").read_text().splitlines()[0]
    file = directory / f"multi-pack-index-{base}.bitmap"
    raw = bytearray(file.read_bytes())
    struct.pack_into(">I", raw, 36, 0x7fffffff)
    overwrite(file, rehash(raw))
    p = r.run("rev-list", "--test-bitmap", "HEAD")
    assert p.returncode == 128
    assert b"failed to load bitmap index (corrupted?)" in p.stderr
    assert b"failed to load bitmap indexes" in p.stderr


@pytest.mark.parametrize("midx", [False, True])
@pytest.mark.parametrize("provided", [False, True])
def test_bitmap_blob_limit_filters_loose_extensions_and_explicit_tips(tmp_path, midx, provided):
    r = Repo(tmp_path / "repo")
    r.history(3)
    r.git("repack", "-a", "-d", "-b", "-q")
    if midx:
        r.git("multi-pack-index", "write", "--bitmap")
    r.history(1, 3)
    blob = r.text("rev-parse", "HEAD:dir/data.txt")
    small = r.text("rev-parse", "HEAD:other.txt")
    args = ["--objects", "--no-object-names", "--filter=blob:limit=100"]
    if provided:
        args.append("--filter-provided-objects")
    args += ["HEAD", blob]
    expected = set(r.text("rev-list", *args).splitlines())
    actual = set(r.text("rev-list", "--use-bitmap-index", *args).splitlines())
    assert actual == expected
    assert (blob in actual) == (not provided)
    assert small in actual
    assert r.text("rev-parse", "HEAD") in actual
