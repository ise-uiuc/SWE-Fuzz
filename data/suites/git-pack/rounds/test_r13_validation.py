"""Validation failures reached with public pack and metadata commands."""
import struct
import zlib

from test_r1_pack_cli import Repo, blob_entry, digest, make_pack, object_header, chunks
from test_r1_advanced import overwrite


def test_index_pack_blob_previously_referenced_as_tree(tmp_path):
    r = Repo(tmp_path / "repo")
    value = b"this object is a blob, not a directory\n"
    oid = digest(b"blob " + str(len(value)).encode() + b"\0" + value).hex()
    tree = b"40000 directory\0" + bytes.fromhex(oid)
    raw = make_pack([object_header(2, len(tree)) + zlib.compress(tree), blob_entry(value)])
    p = r.run("index-pack", "--stdin", "--strict", data=raw)
    assert p.returncode == 128
    assert p.stdout == b""
    assert f"fatal: invalid blob object {oid}\n".encode() in p.stderr


def test_midx_preferred_existing_pack_index_is_corrupt(tmp_path):
    r = Repo(tmp_path / "repo")
    pack = r.pack([r.blob(b"existing preferred object\n")])
    r.git("multi-pack-index", "write")
    original = (r.packs / "multi-pack-index").read_bytes()
    r.pack([r.blob(b"new pack forces metadata update\n")])
    overwrite(pack.with_suffix(".idx"), b"short")
    p = r.run("multi-pack-index", "write", f"--preferred-pack={pack.name}")
    assert p.returncode == 128
    assert p.stdout == b""
    assert f"fatal: failed to open preferred pack {pack.with_suffix('.idx').name}\n".encode() in p.stderr
    assert (r.packs / "multi-pack-index").read_bytes() == original


def test_midx_multiple_empty_pack_versions_have_no_preferred_pack(tmp_path):
    r = Repo(tmp_path / "repo")
    names = []
    for version in (2, 3):
        raw = make_pack([], version=version)
        assert r.git("index-pack", "--stdin", data=raw) == f"pack\t{raw[-20:].hex()}\n".encode()
        names.append(f"pack-{raw[-20:].hex()}.idx".encode())
    p = r.run("multi-pack-index", "write", "--bitmap")
    assert p.returncode == 0, p.stderr
    assert p.stdout == b""
    assert p.stderr == b"warning: refusing to write multi-pack .bitmap without any objects\n"
    raw = (r.packs / "multi-pack-index").read_bytes()
    table = chunks(raw, 12)
    assert struct.unpack_from(">I", raw, 8)[0] == 2
    assert raw[slice(*table[b"PNAM"])].rstrip(b"\0").split(b"\0") == sorted(names)
    assert raw[slice(*table[b"OIDL"])] == b""
    assert b"RIDX" not in table and b"BTMP" not in table
    assert not list(r.packs.glob("*.bitmap"))
