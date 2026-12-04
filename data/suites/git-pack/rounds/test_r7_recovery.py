import struct
import zlib

import pytest

from test_r1_pack_cli import Repo, chunks, object_header
from test_r3_delta_recovery import install_indexed_pack
from test_r4_bitmap_packing import assert_transfer, object_ids
from test_r1_advanced import overwrite
from test_r1_formats import rehash


@pytest.mark.parametrize("corrupt", [0, 1])
def test_delta_search_detects_pack_size_disagreeing_with_loose_copy(tmp_path, corrupt):
    r = Repo(tmp_path / "repo")
    values = [b"common contents for delta search\n" * 100 + b"aa",
              b"common contents for delta search\n" * 100]
    oids = [r.blob(value) for value in values]
    difference = 5 if corrupt == 0 else 1
    entries = [object_header(3, len(value) + (difference if i == corrupt else 0)) + zlib.compress(value)
               for i, value in enumerate(values)]
    install_indexed_pack(r, oids, entries)
    p = r.run("pack-objects", "--stdout", "--no-reuse-object", "--window=10",
              data="".join(f"{oid} common\n" for oid in oids))
    assert p.returncode == 128
    assert p.stderr == (f"fatal: object {oids[corrupt]} inconsistent object length "
                        f"({len(values[corrupt])} vs {len(values[corrupt])+difference})\n").encode()


@pytest.mark.parametrize("damage", ["missing", "invalid", "zero-bitmap-objects"])
def test_bitmap_pack_reuse_recovers_from_unneeded_pack_damage(tmp_path, damage):
    r = Repo(tmp_path / "repo")
    r.history(3)
    expected = object_ids(r)
    main = r.pack()
    spare = r.pack([r.blob(b"unreachable spare pack object\n")])
    r.git("multi-pack-index", "write", "--bitmap", f"--preferred-pack={main.name}")
    if damage == "missing":
        spare.unlink()
        spare.with_suffix(".idx").unlink()
    elif damage == "invalid":
        raw = bytearray(spare.read_bytes())
        raw[:4] = b"FAIL"
        overwrite(spare, raw)
    else:
        file = r.packs / "multi-pack-index"
        raw = bytearray(file.read_bytes())
        start, end = chunks(raw, 12)[b"BTMP"]
        for at in range(start, end, 8):
            struct.pack_into(">I", raw, at + 4, 0)
        bitmap = next(r.packs.glob("multi-pack-index-*.bitmap"))
        data = bytearray(bitmap.read_bytes())
        raw = rehash(raw)
        data[12:32] = raw[-20:]
        overwrite(file, raw)
        bitmap.unlink()
        (r.packs / f"multi-pack-index-{raw[-20:].hex()}.bitmap").write_bytes(rehash(data))
    p = r.run("-c", "pack.allowPackReuse=multi", "pack-objects", "--all", "--stdout", "--use-bitmap-index")
    assert p.returncode == 0, p.stderr
    if damage == "missing":
        assert p.stderr == f"warning: could not open pack {spare.with_suffix('.idx').name}\n".encode()
    elif damage == "invalid":
        assert p.stderr == f"error: file .git/objects/pack/{spare.name} is not a GIT packfile\n".encode()
    else:
        assert p.stderr == b""
    assert_transfer(tmp_path, p.stdout, expected)


@pytest.mark.parametrize("midx", [False, True])
def test_bitmap_selection_honors_old_preferred_ref(tmp_path, midx):
    from test_r6_bitmaps import linear_import
    r = Repo(tmp_path / "repo")
    linear_import(r, 250)
    preferred = r.text("rev-parse", "HEAD~170")
    r.git("update-ref", "refs/heads/preferred/old", preferred)
    r.git("config", "pack.preferBitmapTips", "refs/heads/preferred")
    if midx:
        r.pack()
        r.git("multi-pack-index", "write", "--bitmap")
    else:
        r.git("repack", "-a", "-d", "-b", "-q")
    p = r.run("rev-list", "--test-bitmap", preferred)
    assert p.returncode == 0, p.stderr
    assert p.stderr.endswith(b"OK!\n")
    assert r.git("rev-list", "--use-bitmap-index", "--count", preferred) == b"80\n"


def test_bitmap_walk_with_only_exclusions_and_pathspec(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(4)
    r.git("repack", "-a", "-d", "-b", "-q")
    assert r.git("rev-list", "--use-bitmap-index", "--count", "^HEAD") == b"0\n"
    assert r.git("rev-list", "--use-bitmap-index", "HEAD", "--", "dir/data.txt") == (
        "\n".join(reversed(commits)) + "\n").encode()
    r.git("tag", "-a", "old", commits[1], "-m", "excluded annotated tag")
    r.git("tag", "-a", "nested", "old", "-m", "excluded tag chain")
    assert r.git("rev-list", "--use-bitmap-index", "--count", "HEAD", "^nested") == b"2\n"
