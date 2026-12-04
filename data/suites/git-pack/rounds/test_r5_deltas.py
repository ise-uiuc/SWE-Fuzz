import struct
import zlib

import pytest

from test_r1_pack_cli import Repo, blob_entry, digest, make_pack, object_header
from test_r1_edges import varint
from test_r3_delta_recovery import install_indexed_pack


def import_and_check(tmp_path, data, oids, values):
    assert struct.unpack_from(">I", data, 8)[0] == len(oids)
    assert data[-20:] == digest(data[:-20])
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", "--strict", "--threads=1", data=data)
    for oid, value in zip(oids, values):
        assert target.git("cat-file", "blob", oid) == value
    return target.text("verify-pack", "-v", next(target.packs.glob("*.pack")))


@pytest.mark.parametrize("broken,message", [
    ("header", None),
    ("ofs-overflow", b"delta base offset overflow in pack for"),
    ("ofs-zero", b"delta base offset out of bound for"),
    ("ofs-middle", b"bad offset for revindex"),
    ("empty-result", None),
])
def test_pack_objects_falls_back_from_invalid_delta_metadata(tmp_path, broken, message):
    r = Repo(tmp_path / "repo")
    values = [b"x" * 512, b"x" * 512 + b"!"]
    oids = [r.blob(value) for value in values]
    first = blob_entry(values[0])
    delta = varint(512) + varint(513) + b"\xb0\0\x02\x01!"
    if broken == "header":
        entry = b"\xb0" + b"\xff" * 12 + b"\0" * 32
    elif broken == "empty-result":
        delta = varint(512) + b"\0"
        entry = object_header(7, len(delta)) + bytes.fromhex(oids[0]) + zlib.compress(delta)
    else:
        distance = {"ofs-overflow": b"\xff" * 12 + b"\x7f", "ofs-zero": b"\0",
                    "ofs-middle": bytes([len(first)-1])}[broken]
        entry = object_header(6, len(delta)) + distance + zlib.compress(delta)
    install_indexed_pack(r, oids, [first, entry])
    opts = ["--no-reuse-delta"] if broken == "empty-result" else []
    p = r.run("pack-objects", "--stdout", "--window=0", *opts,
              data="".join(f"{oid} same-path\n" for oid in oids))
    assert p.returncode == 0, p.stderr
    if message:
        assert message in p.stderr
    report = import_and_check(tmp_path, p.stdout, oids, values)
    assert "non delta: 2 objects" in report


def test_delta_search_does_not_retry_nondeltas_from_same_pack(tmp_path):
    r = Repo(tmp_path / "repo")
    values = [b"repeated line for delta search\n" * 100 + bytes([i]) for i in range(3)]
    oids = [r.blob(value) for value in values]
    r.pack(oids, "--window=0")
    p = r.run("pack-objects", "--stdout", "--window=10", "--depth=3",
              data="".join(f"{oid} same-path\n" for oid in oids))
    assert p.returncode == 0, p.stderr
    report = import_and_check(tmp_path, p.stdout, oids, values)
    assert "non delta: 3 objects" in report


@pytest.mark.parametrize("fmt,values", [
    ("sha256", [b"a" * 63 + b"0", b"a" * 63 + b"1"]),
    ("sha1", [b"x" * 4096, b"x" * 100]),
])
def test_delta_search_size_limits_produce_full_blobs(tmp_path, fmt, values):
    r = Repo(tmp_path / "repo", fmt)
    oids = [r.blob(value) for value in values]
    data = r.git("pack-objects", "--stdout", "--window=10", "--depth=1",
                 data="".join(f"{oid} same-path\n" for oid in oids))
    target = Repo(tmp_path / "target", fmt)
    target.git("index-pack", "--stdin", "--strict", data=data)
    report = target.text("verify-pack", "-v", next(target.packs.glob("*.pack")))
    assert "non delta: 2 objects" in report
    for oid, value in zip(oids, values):
        assert target.git("cat-file", "blob", oid) == value
