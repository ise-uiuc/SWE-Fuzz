import struct

import pytest

from test_r1_pack_cli import Repo, make_pack
from test_r4_bitmap_packing import assert_transfer, object_ids


@pytest.mark.parametrize("incremental", [False, True])
def test_midx_bitmap_lookup_table_and_idempotent_write(tmp_path, incremental):
    r = Repo(tmp_path / "repo")
    r.history(4)
    r.pack()
    r.git("prune-packed")
    options = ["--incremental"] if incremental else []
    args = ["-c", "pack.writeBitmapLookupTable=true", "-c", "pack.writeBitmapHashCache=false",
            "multi-pack-index", "write", "--bitmap", *options]
    assert r.git(*args) == b""
    directory = r.packs / "multi-pack-index.d" if incremental else r.packs
    bitmap = next(directory.glob("multi-pack-index-*.bitmap"))
    raw = bitmap.read_bytes()
    flags = struct.unpack_from(">H", raw, 6)[0]
    assert flags & 0x10
    assert not flags & 0x4
    assert struct.unpack_from(">I", raw, 8)[0] == 4
    p = r.run("rev-list", "--test-bitmap", "HEAD")
    assert p.returncode == 0, p.stderr
    assert b"Bitmap v1 test (4 entries, 4 total)\n" in p.stderr
    assert p.stderr.endswith(b"OK!\n")
    assert r.git(*args) == b""
    assert bitmap.read_bytes() == raw
    assert r.git("multi-pack-index", "verify") == b""
    assert r.git("rev-list", "--use-bitmap-index", "--count", "HEAD") == b"4\n"


@pytest.mark.parametrize("chunk", ["BTMP", "RIDX"])
def test_midx_bitmap_optional_chunk_reading_can_be_disabled(tmp_path, chunk):
    r = Repo(tmp_path / "repo")
    r.history(3)
    r.pack()
    r.git("multi-pack-index", "write", "--bitmap")
    expected = object_ids(r)
    env = {f"GIT_TEST_MIDX_READ_{chunk}": "0"}
    p = r.run("-c", "pack.allowPackReuse=multi", "pack-objects", "--all", "--stdout", "--use-bitmap-index", env=env)
    assert p.returncode == 0, p.stderr
    if chunk == "BTMP":
        assert p.stderr == b""
    else:
        assert b"warning: multi-pack bitmap is missing required reverse index\n" in p.stderr
    assert_transfer(tmp_path, p.stdout, expected)


def test_midx_batch_repack_skips_empty_pack(tmp_path):
    r = Repo(tmp_path / "repo")
    values = [b"first nonempty pack\n", b"second nonempty pack\n"]
    oids = [r.blob(value) for value in values]
    for oid in oids:
        r.pack([oid])
    empty = make_pack([])
    assert r.git("index-pack", "--stdin", data=empty) == f"pack\t{empty[-20:].hex()}\n".encode()
    r.git("prune-packed")
    assert len(list(r.packs.glob("*.pack"))) == 3
    r.git("multi-pack-index", "write")
    assert r.git("multi-pack-index", "repack", "--batch-size=100000") == b""
    assert len(list(r.packs.glob("*.pack"))) == 4
    assert r.git("multi-pack-index", "expire") == b""
    assert len(list(r.packs.glob("*.pack"))) == 1
    assert r.git("multi-pack-index", "verify") == b""
    for oid, value in zip(oids, values):
        assert r.git("cat-file", "blob", oid) == value


def test_incremental_bitmap_test_walk_checks_base_layer_object_types(tmp_path):
    r = Repo(tmp_path / "repo")
    for layer in range(2):
        r.history(2, 2*layer)
        r.pack(None, "--unpacked")
        r.git("prune-packed")
        r.git("multi-pack-index", "write", "--incremental", "--bitmap")
    p = r.run("rev-list", "--test-bitmap", "HEAD")
    assert p.returncode == 0, p.stderr
    assert p.stdout == b""
    assert b"Bitmap v1 test (2 entries loaded, 4 total)\n" in p.stderr
    assert p.stderr.endswith(b"OK!\n")
    assert r.git("rev-list", "--use-bitmap-index", "--count", "HEAD") == b"4\n"
