import struct

import pytest

from test_r1_pack_cli import Repo, chunks
from test_r1_advanced import overwrite
from test_r1_formats import rehash


@pytest.mark.parametrize("damage", ["pack-id", "reverse-object-id"])
def test_midx_lookup_rejects_out_of_range_identifiers(tmp_path, damage):
    r = Repo(tmp_path / "repo")
    r.history(3)
    r.pack()
    r.git("multi-pack-index", "write", "--bitmap")
    r.git("prune-packed")
    file = r.packs / "multi-pack-index"
    raw = bytearray(file.read_bytes())
    table = chunks(raw, 12)
    bitmap = next(r.packs.glob("multi-pack-index-*.bitmap"))
    data = bytearray(bitmap.read_bytes())
    if damage == "pack-id":
        struct.pack_into(">I", raw, table[b"OOFF"][0], 1)
        command = ["multi-pack-index", "verify"]
        message = b"fatal: bad pack-int-id: 1 (1 total packs)\n"
    else:
        start, end = table[b"RIDX"]
        for at in range(start, end, 4):
            struct.pack_into(">I", raw, at, 0xffffffff)
        command = ["rev-list", "--test-bitmap", "HEAD"]
        message = b"fatal: invalid MIDX object position, MIDX is likely corrupt\n"
    raw = rehash(raw)
    data[12:32] = raw[-20:]
    overwrite(file, raw)
    bitmap.unlink()
    (r.packs / f"multi-pack-index-{raw[-20:].hex()}.bitmap").write_bytes(rehash(data))
    p = r.run(*command)
    assert p.returncode == 128
    assert p.stderr.endswith(message)


def test_pack_reverse_index_disk_access_can_be_disabled(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"reverse index disk access trap\n")
    r.pack([oid])
    r.git("prune-packed")
    p = r.run("cat-file", "--batch-check=%(objectsize:disk)", data=oid + "\n",
              env={"GIT_TEST_REV_INDEX_DIE_ON_DISK": "1"})
    assert p.returncode == 128
    assert p.stderr == b"fatal: dying as requested by 'GIT_TEST_REV_INDEX_DIE_ON_DISK'\n"


def test_lazy_bitmap_xor_uses_previously_loaded_ancestor(tmp_path):
    from test_r6_bitmaps import linear_import
    r = Repo(tmp_path / "repo")
    linear_import(r, 250)
    r.git("-c", "pack.writeBitmapLookupTable=true", "-c", "pack.writeBitmapHashCache=false",
          "repack", "-a", "-d", "-b", "-q")
    bitmap = next(r.packs.glob("*.bitmap"))
    raw = bitmap.read_bytes()
    count = struct.unpack_from(">I", raw, 8)[0]
    table = len(raw) - 20 - count * 16
    rows = [struct.unpack_from(">IQI", raw, table + 16*i) for i in range(count)]
    index = bitmap.with_suffix(".idx").read_bytes()
    nr = struct.unpack_from(">I", index, 1028)[0]
    ids = [index[1032+20*i:1052+20*i].hex() for i in range(nr)]
    target = next(row for row in rows if row[2] != 0xffffffff)
    ancestor = rows[target[2]]
    target_oid, ancestor_oid = ids[target[0]], ids[ancestor[0]]
    expected = r.git("rev-list", "--count", target_oid, ancestor_oid)
    assert int(expected) >= 2
    for tips in [(target_oid, ancestor_oid), (ancestor_oid, target_oid)]:
        p = r.run("rev-list", "--use-bitmap-index", "--count", *tips)
        assert p.returncode == 0, p.stderr
        assert p.stdout == expected
        assert p.stderr == b""
