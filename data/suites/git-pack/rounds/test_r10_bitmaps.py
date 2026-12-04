import os
import struct

import pytest

from test_r1_pack_cli import Repo, chunks
from test_r1_formats import rehash
from test_r1_advanced import overwrite
from test_r2_bitmaps import bitmap_parts


@pytest.mark.parametrize("lookup", [False, True])
def test_bitmap_verifier_detects_wrong_reachable_set(tmp_path, lookup):
    r = Repo(tmp_path / "repo")
    r.history(1)
    r.git("-c", f"pack.writeBitmapLookupTable={str(lookup).lower()}",
          "-c", "pack.writeBitmapHashCache=false", "repack", "-a", "-d", "-b", "-q")
    bitmap = next(r.packs.glob("*.bitmap"))
    raw = bitmap.read_bytes()
    _, pos = bitmap_parts(raw)
    assert struct.unpack_from(">I", raw, 8)[0] == 1
    end = pos + 6 + 12 + 8 * struct.unpack_from(">I", raw, pos + 10)[0]
    empty = struct.pack(">IIQI", 0, 1, 0, 0)
    raw = raw[:pos + 6] + empty + raw[end:]
    overwrite(bitmap, rehash(raw))
    p = r.run("rev-list", "--test-bitmap", "HEAD")
    assert p.returncode == 128
    assert p.stdout == b""
    assert p.stderr.endswith(b"fatal: mismatch in bitmap results\n")


def test_unchanged_midx_write_removes_existing_bitmap_when_disabled(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.pack()
    r.git("multi-pack-index", "write", "--bitmap")
    original = (r.packs / "multi-pack-index").read_bytes()
    assert len(list(r.packs.glob("multi-pack-index-*.bitmap"))) == 1
    p = r.run("multi-pack-index", "write", "--no-bitmap")
    assert p.returncode == 0, p.stderr
    assert p.stdout == p.stderr == b""
    assert not list(r.packs.glob("multi-pack-index-*.bitmap"))
    assert (r.packs / "multi-pack-index").read_bytes() == original
    assert r.git("multi-pack-index", "verify") == b""


@pytest.mark.parametrize("include_empty", [False, True])
def test_midx_bitmap_preference_uses_oldest_nonempty_pack(tmp_path, include_empty):
    r = Repo(tmp_path / "repo")
    r.history(2)
    packs = [r.pack(), r.pack([r.blob(b"unreachable oldest object\n")])]
    if include_empty:
        packs.append(r.pack([]))
    # Match the writer's directory scan, making each later candidate older.
    # The pack directory is unchanged between this scan and the MIDX write.
    scan_order = [p.with_suffix(".pack") for p in r.packs.iterdir()
                  if p.suffix == ".idx"]
    assert set(scan_order) == set(packs)
    for i, pack in enumerate(scan_order):
        os.utime(pack, (1700000100 - 10 * i, 1700000100 - 10 * i))
    p = r.run("multi-pack-index", "write", "--bitmap")
    assert p.returncode == 0, p.stderr
    assert p.stdout == p.stderr == b""
    assert r.git("multi-pack-index", "verify") == b""
    assert r.git("rev-list", "--use-bitmap-index", "--count", "HEAD") == b"2\n"
    raw = (r.packs / "multi-pack-index").read_bytes()
    assert struct.unpack_from(">I", raw, 8)[0] == len(packs)
    assert len(raw[slice(*chunks(raw, 12)[b"BTMP"])]) == 8 * len(packs)


@pytest.mark.parametrize("snapshot_empty", [False, True])
def test_pseudo_merge_fills_ancestors_omitted_from_bitmap_snapshot(tmp_path, snapshot_empty):
    r = Repo(tmp_path / "repo")
    root = r.history(1)[0]
    tree = r.text("rev-parse", "HEAD^{tree}")
    for side in range(4):
        parent = root
        for depth in range(5):
            parent = r.text("commit-tree", tree, "-p", parent,
                            data=f"side {side} depth {depth}\n")
        r.git("update-ref", f"refs/heads/topic/{side}", parent)
    for key, value in [("pattern", "refs/heads/topic/"), ("stableThreshold", "1800000000"),
                       ("threshold", "1900000000"), ("stableSize", "2")]:
        r.git("config", f"bitmapPseudoMerge.group.{key}", value)
    r.pack()
    snapshot = r.path / "snapshot"
    snapshot.write_text("" if snapshot_empty else root + "\n")
    p = r.run("multi-pack-index", "write", "--bitmap", f"--refs-snapshot={snapshot}")
    assert p.returncode == 0, p.stderr
    assert p.stdout == p.stderr == b""
    raw = next(r.packs.glob("multi-pack-index-*.bitmap")).read_bytes()
    assert struct.unpack_from(">H", raw, 6)[0] & 0x20
    assert struct.unpack_from(">I", raw, 8)[0] == (0 if snapshot_empty else 1)
    assert r.git("rev-list", "--use-bitmap-index", "--all", "--count") == b"21\n"
    assert r.git("multi-pack-index", "verify") == b""
