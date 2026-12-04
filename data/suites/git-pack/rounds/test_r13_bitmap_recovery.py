"""Pack verification and bitmap consumers with damaged metadata."""
import struct

import pytest

from test_r1_pack_cli import Repo, digest
from test_r1_advanced import overwrite


def test_fsck_stream_threshold_equal_to_packed_blob_size(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    value = b"stream threshold boundary\n"
    oid = r.blob(value)
    pack = r.pack([oid], "--window=0")
    r.git("prune-packed")
    p = r.run("-c", f"core.bigFileThreshold={len(value)}", "fsck", "--full", "--no-dangling")
    assert p.returncode == 1
    assert p.stdout == b""
    assert p.stderr == f"error: packed {oid} from .git/objects/pack/{pack.name} is corrupt\n".encode()
    assert r.git("-c", f"core.bigFileThreshold={len(value) - 1}", "fsck", "--full", "--no-dangling") == b""
    assert r.git("cat-file", "blob", oid) == value


@pytest.mark.parametrize("damage", ["missing-index", "missing-pack"])
def test_bitmap_pack_reuse_skips_unavailable_redundant_pack(tmp_path, damage):
    r = Repo(tmp_path / "repo")
    r.history(2)
    redundant = r.pack(None, "--window=0", "--compression=0")
    preferred = r.pack(None, "--window=0", "--compression=9", "--no-reuse-object")
    expected = set(r.text("rev-list", "--objects", "--no-object-names", "HEAD").splitlines())
    r.git("multi-pack-index", "write", "--bitmap", f"--preferred-pack={preferred.name}")
    r.git("prune-packed")
    if damage == "missing-index":
        redundant.with_suffix(".idx").unlink()
    else:
        redundant.unlink()
    p = r.run("-c", "pack.allowPackReuse=multi", "pack-objects", "--revs", "--stdout",
              "--use-bitmap-index", data="HEAD\n")
    assert p.returncode == 0, p.stderr
    assert p.stderr == (f"warning: could not open pack {redundant.with_suffix('.idx').name}\n".encode()
                        if damage == "missing-pack" else b"")
    assert struct.unpack_from(">4sII", p.stdout) == (b"PACK", 2, len(expected))
    assert p.stdout[-20:] == digest(p.stdout[:-20])
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", "--strict", data=p.stdout)
    assert set(target.text("cat-file", "--batch-all-objects", "--batch-check=%(objectname)").splitlines()) == expected


def test_bitmap_filter_reports_unreadable_packed_blob_size(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    pack = r.pack(None, "--write-bitmap-index", "--window=0")
    r.git("prune-packed")
    index = pack.with_suffix(".idx").read_bytes()
    n = struct.unpack_from(">I", index, 1028)[0]
    oid = r.text("rev-parse", "HEAD:dir/data.txt")
    position = index[1032:1032 + 20 * n].find(bytes.fromhex(oid)) // 20
    offset = struct.unpack_from(">I", index, 1032 + 24 * n + 4 * position)[0]
    raw = bytearray(pack.read_bytes())
    # A REF_DELTA whose base is absent makes the size lookup fail, while
    # preserving the pack trailer and the separately stored bitmap.
    raw[offset:offset + 21] = b"\x73" + b"\x11" * 20
    overwrite(pack, raw)
    p = r.run("rev-list", "--objects", "--use-bitmap-index", "--filter=blob:limit=1", "HEAD")
    assert p.returncode == 128
    assert f"fatal: unable to get size of {oid}\n".encode() in p.stderr
