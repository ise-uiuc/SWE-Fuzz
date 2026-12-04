import struct

import pytest

from test_r1_pack_cli import Repo, chunks
from test_r1_formats import rehash
from test_r1_advanced import overwrite
from test_r4_bitmap_packing import assert_transfer, object_ids


def test_incremental_reuse_falls_back_when_base_lacks_pack_bitmap_table(tmp_path):
    r = Repo(tmp_path / "repo")
    for layer in range(2):
        r.history(2, 2*layer)
        r.pack(None, "--unpacked")
        r.git("prune-packed")
        r.git("multi-pack-index", "write", "--incremental", "--bitmap")
    expected = object_ids(r)
    directory = r.packs / "multi-pack-index.d"
    chain = directory / "multi-pack-index-chain"
    layers = chain.read_text().splitlines()
    base = directory / f"multi-pack-index-{layers[0]}.midx"
    bitmap = base.with_suffix(".bitmap")
    raw = bytearray(base.read_bytes())
    for at in range(12, 12 + 12*raw[6], 12):
        if raw[at:at+4] == b"BTMP":
            raw[at:at+4] = b"JUNK"
            break
    raw = rehash(raw)
    new_hash = raw[-20:].hex()
    (directory / f"multi-pack-index-{new_hash}.midx").write_bytes(raw)
    bits = bytearray(bitmap.read_bytes())
    bits[12:32] = raw[-20:]
    (directory / f"multi-pack-index-{new_hash}.bitmap").write_bytes(rehash(bits))
    overwrite(chain, f"{new_hash}\n{layers[1]}\n".encode())
    p = r.run("-c", "pack.allowPackReuse=multi", "pack-objects", "--all", "--stdout", "--use-bitmap-index")
    assert p.returncode == 0, p.stderr
    assert b"error: MIDX does not contain the BTMP chunk\n" in p.stderr
    assert b"disabling pack-reuse\n" in p.stderr
    assert_transfer(tmp_path, p.stdout, expected)


@pytest.mark.parametrize("damage", ["signature", "version", "short"])
def test_midx_bitmap_bad_header_falls_back_to_regular_walk(tmp_path, damage):
    r = Repo(tmp_path / "repo")
    r.history(3)
    r.pack()
    r.git("multi-pack-index", "write", "--bitmap")
    bitmap = next(r.packs.glob("multi-pack-index-*.bitmap"))
    raw = bytearray(bitmap.read_bytes())
    if damage == "signature":
        raw[:4] = b"FAIL"
        message = b"error: corrupted bitmap index file (wrong header)\n"
    elif damage == "version":
        struct.pack_into(">H", raw, 4, 7)
        message = b"error: unsupported version '7' for bitmap index file\n"
    else:
        raw = raw[:12]
        message = b"error: corrupted bitmap index (too small)\n"
    overwrite(bitmap, raw)
    p = r.run("rev-list", "--use-bitmap-index", "--count", "HEAD")
    assert p.returncode == 0, p.stderr
    assert p.stdout == b"3\n"
    assert p.stderr == message * 2


def test_bitmap_blob_limit_reports_corrupt_packed_blob_header(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    pack = r.pack(None, "--write-bitmap-index")
    oid = r.text("rev-parse", "HEAD:other.txt")
    r.git("prune-packed")
    report = r.text("verify-pack", "-v", pack)
    row = next(line.split() for line in report.splitlines() if line.startswith(oid + " "))
    offset = int(row[4])
    raw = bytearray(pack.read_bytes())
    raw[offset] = (raw[offset] & 0x8f) | 0x70
    overwrite(pack, raw)
    p = r.run("rev-list", "--use-bitmap-index", "--objects", "--filter=blob:limit=1", "HEAD")
    assert p.returncode == 128
    assert p.stderr.endswith(f"fatal: unable to get size of {oid}\n".encode())
