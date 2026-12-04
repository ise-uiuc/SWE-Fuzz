import struct
import zlib

import pytest

from test_r1_pack_cli import Repo, blob_entry, digest, object_header
from test_r1_formats import rehash
from test_r1_advanced import overwrite
from test_r3_delta_recovery import install_indexed_pack


@pytest.mark.parametrize("large_corrupt", [False, True])
def test_delta_search_rejects_conflicting_packed_and_loose_size(tmp_path, large_corrupt):
    r = Repo(tmp_path / "repo")
    values = [b"prefix for delta size checks\n" * 100 + b"a", b"prefix for delta size checks\n" * 100 + b"bb"]
    oids = [r.blob(value) for value in values]
    corrupt = 1 if large_corrupt else 0
    adjustment = 10 if large_corrupt else -10
    entries = [object_header(3, len(value) + (adjustment if i == corrupt else 0)) + zlib.compress(value)
               for i, value in enumerate(values)]
    install_indexed_pack(r, oids, entries)
    p = r.run("pack-objects", "--stdout", "--window=10", "--depth=10", "--no-reuse-delta",
              data="".join(f"{oid} common-path\n" for oid in oids))
    assert p.returncode == 128
    expected = f"object {oids[corrupt]} inconsistent object length ({len(values[corrupt])} vs {len(values[corrupt])+adjustment})"
    assert expected.encode() in p.stderr


def test_verify_reverse_index_stat_reports_symlink_loop(tmp_path):
    r = Repo(tmp_path / "repo")
    pack = r.pack([r.blob(b"reverse index stat failure\n")])
    reverse = pack.with_suffix(".rev")
    reverse.unlink()
    reverse.symlink_to(reverse.name)
    p = r.run("index-pack", "--verify", pack)
    assert p.returncode == 128
    assert b"could not stat:" in p.stderr
    assert reverse.name.encode() in p.stderr
    assert b"Too many levels of symbolic links" in p.stderr


def test_fsck_duplicate_pack_offsets_are_corrupt(tmp_path):
    r = Repo(tmp_path / "repo")
    oids = sorted([r.blob(b"first duplicate offset\n"), r.blob(b"second duplicate offset\n")])
    pack = r.pack(oids, "--window=0")
    r.git("prune-packed")
    raw = bytearray(pack.with_suffix(".idx").read_bytes())
    start = 1032 + 24 * 2
    raw[start+4:start+8] = raw[start:start+4]
    overwrite(pack.with_suffix(".idx"), rehash(raw))
    p = r.run("fsck", "--full")
    assert p.returncode == 1
    assert b"index CRC mismatch for object" in p.stderr
    assert pack.name.encode() + b" is corrupt" in p.stderr


def test_disk_size_lookup_detects_invalid_reverse_index_order(tmp_path):
    r = Repo(tmp_path / "repo")
    oids = sorted([r.blob(f"bad reverse-index object {i}\n".encode()) for i in range(3)])
    pack = r.pack(oids, "--window=0")
    r.git("prune-packed")
    reverse = pack.with_suffix(".rev")
    raw = bytearray(reverse.read_bytes())
    raw[12:24] = bytes(12)
    overwrite(reverse, rehash(raw))
    p = r.run("cat-file", "--batch-check=%(objectname) %(objectsize:disk)", data=oids[1] + "\n")
    assert p.returncode == 0
    assert p.stdout == f"{oids[1]} missing\n".encode()
    assert b"could not find object at offset" in p.stderr
    assert pack.name.encode() in p.stderr


def test_fsck_pack_reader_reports_permission_denied(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"unreadable pack\n")
    pack = r.pack([oid])
    r.git("prune-packed")
    pack.chmod(0)
    try:
        p = r.run("fsck", "--full")
    finally:
        pack.chmod(0o444)
    assert p.returncode == 1
    assert pack.name.encode() + b" cannot be accessed" in p.stderr


