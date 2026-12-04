import struct

import pytest

from test_r1_pack_cli import Repo
from test_r1_advanced import overwrite
from test_r1_formats import rehash
from test_r2_bitmaps import bitmap_parts


@pytest.mark.parametrize("mode", ["xor-header", "xor-ewah", "cycle"])
def test_bitmap_lookup_table_corrupt_xor_ancestor(tmp_path, mode):
    r = Repo(tmp_path / "repo")
    commits = r.history(4)
    r.git("-c", "pack.writeBitmapLookupTable=true", "-c", "pack.writeBitmapHashCache=false",
          "repack", "-a", "-d", "-b", "-q")
    file = next(r.packs.glob("*.bitmap"))
    raw = bytearray(file.read_bytes())
    count = struct.unpack_from(">I", raw, 8)[0]
    assert count == 4
    table = len(raw) - 20 - count * 16
    index = file.with_suffix(".idx").read_bytes()
    nr = struct.unpack_from(">I", index, 1028)[0]
    ids = [index[1032+20*i:1052+20*i].hex() for i in range(nr)]
    rows = [struct.unpack_from(">IQI", raw, table + 16*i) for i in range(count)]
    target_row = next(i for i, row in enumerate(rows) if ids[row[0]] == commits[-1])
    ancestor_row = (target_row + 1) % count
    struct.pack_into(">I", raw, table + target_row*16 + 12, ancestor_row)
    if mode == "cycle":
        struct.pack_into(">I", raw, table + ancestor_row*16 + 12, target_row)
        message = b"corrupt bitmap lookup table: xor chain exceeds entry count"
    else:
        struct.pack_into(">I", raw, table + ancestor_row*16 + 12, 0xffffffff)
        at = len(raw) - 5 if mode == "xor-header" else rows[ancestor_row][1]
        struct.pack_into(">Q", raw, table + ancestor_row*16 + 4, at)
        if mode == "xor-header":
            message = (f'corrupt ewah bitmap: truncated header for bitmap of commit "{ids[rows[ancestor_row][0]]}"').encode()
        else:
            struct.pack_into(">I", raw, at + 10, 0xffffffff)
            message = b"corrupt ewah bitmap"
    overwrite(file, rehash(raw))
    p = r.run("rev-list", "--use-bitmap-index", "--count", "HEAD")
    assert p.returncode == 0, p.stderr
    assert p.stdout == b"4\n"
    assert message in p.stderr


@pytest.mark.parametrize("offset", [1, 161])
def test_sequential_bitmap_invalid_xor_offset(tmp_path, offset):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.git("-c", "pack.writeBitmapLookupTable=false", "-c", "pack.writeBitmapHashCache=false",
          "repack", "-a", "-d", "-b", "-q")
    file = next(r.packs.glob("*.bitmap"))
    raw = bytearray(file.read_bytes())
    _, entries = bitmap_parts(raw)
    raw[entries + 4] = offset
    overwrite(file, rehash(raw))
    p = r.run("rev-list", "--test-bitmap", "HEAD")
    assert p.returncode == 128
    assert p.stderr == b"error: corrupted bitmap pack index\nfatal: failed to load bitmap indexes\n"
