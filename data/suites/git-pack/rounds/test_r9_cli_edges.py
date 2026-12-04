import struct
import zlib

import pytest

from test_r1_pack_cli import Repo, blob_entry, digest, make_pack, object_header
from test_r3_delta_recovery import install_indexed_pack
from test_r1_advanced import overwrite
from test_r1_formats import rehash
from test_r5_object_validation import typed_entry


@pytest.mark.parametrize("midx", [False, True])
def test_bitmap_symlink_loop_warns_and_falls_back(tmp_path, midx):
    r = Repo(tmp_path / "repo")
    commits = r.history(3)
    r.git("repack", "-a", "-d", "-b", "-q")
    if midx:
        r.git("multi-pack-index", "write", "--bitmap")
        next(r.packs.glob("pack-*.bitmap")).unlink()
    bitmap = next(r.packs.glob("*.bitmap"))
    bitmap.unlink()
    bitmap.symlink_to(bitmap.name)
    p = r.run("rev-list", "--use-bitmap-index", "--count", commits[-1])
    assert p.returncode == 0, p.stderr
    assert p.stdout == b"3\n"
    relative = ".git/objects/pack/" + bitmap.name
    assert p.stderr == f"warning: cannot open '{relative}': Too many levels of symbolic links\n".encode() * 2


@pytest.mark.parametrize("keep", [False, True])
def test_index_pack_stdin_writes_explicit_pack_path(tmp_path, keep):
    r = Repo(tmp_path / "repo")
    value = b"explicit output pack from stdin\n"
    raw = make_pack([blob_entry(value)])
    pack = r.path / "input.pack"
    args = ["--keep=explicit"] if keep else []
    p = r.run("index-pack", "--stdin", "--strict", *args, pack, data=raw)
    assert p.returncode == 0, p.stderr
    assert p.stderr == b""
    assert p.stdout == ("keep" if keep else "pack").encode() + b"\t" + raw[-20:].hex().encode() + b"\n"
    assert pack.read_bytes() == raw
    assert pack.with_suffix(".idx").read_bytes()[-40:-20] == raw[-20:]
    assert pack.with_suffix(".rev").read_bytes()[:12] == struct.pack(">III", 0x52494458, 1, 1)
    if keep:
        assert pack.with_suffix(".keep").read_bytes() == b"explicit\n"
    assert r.git("verify-pack", pack) == b""


def test_promisor_local_link_repack_child_failure_is_reported(tmp_path):
    r = Repo(tmp_path / "repo")
    value = b"a corrupt locally linked blob\n" * 60
    oid = r.blob(value)
    pack = install_indexed_pack(r, [oid], [object_header(3, len(value)) + b"\0" * 40])
    index = pack.with_suffix(".idx")
    bad = bytearray(index.read_bytes())
    bad[1052] ^= 1
    overwrite(index, rehash(bad))
    (r.path / ".git/objects" / oid[:2] / oid[2:]).unlink()
    tag = (f"object {oid}\ntype blob\ntag broken\n"
           "tagger Pack Tester <pack@example.com> 1700000000 +0000\n\nlocal link\n").encode()
    raw = make_pack([typed_entry(4, tag)])
    p = r.run("index-pack", "--stdin", "--promisor", data=raw)
    assert p.returncode == 128
    assert f"fatal: packed object {oid} (stored in .git/objects/pack/{pack.name}) is corrupt\n".encode() in p.stderr
    assert p.stderr.endswith(b"fatal: could not finish pack-objects to repack local links\n")


def test_commit_graph_scan_rejects_unreadable_packed_type(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = digest(b"blob 3\0abc").hex()
    pack = install_indexed_pack(r, [oid], [object_header(7, 3) + b"\x12" * 20 + zlib.compress(b"abc")])
    p = r.run("commit-graph", "write", "--stdin-packs", data=pack.with_suffix(".idx").name + "\n")
    assert p.returncode == 128
    assert p.stderr.endswith(f"fatal: unable to get type of object {oid}\n".encode())
