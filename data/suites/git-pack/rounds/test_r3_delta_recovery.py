import struct
import zlib

import pytest

from test_r1_pack_cli import Repo, blob_entry, digest, make_pack, object_header
from test_r1_formats import rehash
from test_r1_advanced import overwrite
from test_r1_edges import varint


def install_indexed_pack(r, oids, entries):
    """Install a v2 index including the CRC and offset for each entry."""
    data = make_pack(entries)
    offsets = []
    offset = 12
    for entry in entries:
        offsets.append(offset)
        offset += len(entry)
    order = sorted(range(len(oids)), key=lambda i: oids[i])
    hashes = [bytes.fromhex(oid) for oid in oids]
    idx = b"\xfftOc" + struct.pack(">I", 2)
    idx += b"".join(struct.pack(">I", sum(oid[0] <= bucket for oid in hashes)) for bucket in range(256))
    idx += b"".join(hashes[i] for i in order)
    idx += b"".join(struct.pack(">I", zlib.crc32(entries[i])) for i in order)
    idx += b"".join(struct.pack(">I", offsets[i]) for i in order)
    idx += data[-20:]
    pack = r.packs / f"pack-{data[-20:].hex()}.pack"
    pack.write_bytes(data)
    pack.with_suffix(".idx").write_bytes(idx + digest(idx))
    return pack


@pytest.mark.parametrize("depth", [0, 1])
def test_repacking_delta_with_corrupt_base_type_uses_loose_copies(tmp_path, depth):
    r = Repo(tmp_path / "repo")
    values = [b"a" * 1024, b"a" * 1024 + b"!"]
    oids = [r.blob(value) for value in values]
    delta = varint(1024) + varint(1025) + b"\xb0\x00\x04\x01!"
    entries = [object_header(5, 1024) + zlib.compress(values[0]),
               object_header(7, len(delta)) + bytes.fromhex(oids[0]) + zlib.compress(delta)]
    install_indexed_pack(r, oids, entries)
    transfer = r.git("pack-objects", "--stdout", "--window=0", f"--depth={depth}", data="\n".join(oids) + "\n")
    assert struct.unpack_from(">I", transfer, 8)[0] == 2
    assert transfer[-20:] == digest(transfer[:-20])
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", "--strict", data=transfer)
    for oid, value in zip(oids, values):
        assert target.git("cat-file", "blob", oid) == value
    report = target.text("verify-pack", "-v", next(target.packs.glob("*.pack")))
    assert ("chain length = 1:" in report) == (depth == 1)


@pytest.mark.parametrize("version", [1, 2])
def test_repacking_corrupt_reusable_data_recovers_loose_copy(tmp_path, version):
    r = Repo(tmp_path / "repo")
    value = b"recover intact loose copy\n" * 200
    oid = r.blob(value)
    pack = r.pack([oid], f"--index-version={version}")
    if version == 1:
        raw = bytearray(pack.read_bytes())
        pos = 12 + len(object_header(3, len(value)))
        raw[pos:pos+4] = b"\0" * 4
        overwrite(pack, raw)
        message = f"corrupt packed object for {oid}".encode()
    else:
        raw = bytearray(pack.with_suffix(".idx").read_bytes())
        raw[8 + 1024 + 20] ^= 1
        overwrite(pack.with_suffix(".idx"), rehash(raw))
        message = f"bad packed object CRC for {oid}".encode()
    p = r.run("pack-objects", "--window=0", r.path / "recovered", data=oid + "\n")
    assert p.returncode == 0, p.stderr
    assert message in p.stderr
    recovered = r.path / f"recovered-{p.stdout.decode().strip()}.pack"
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", "--strict", data=recovered.read_bytes())
    assert target.git("cat-file", "blob", oid) == value


def test_index_pack_existing_object_with_unreadable_header(tmp_path):
    r = Repo(tmp_path / "repo")
    value = b"existing object unreadable header\n"
    oid = r.blob(value)
    file = r.path / ".git/objects" / oid[:2] / oid[2:]
    overwrite(file, zlib.compress(b"nonsense"))
    p = r.run("index-pack", "--stdin", data=make_pack([blob_entry(value)]))
    assert p.returncode == 128
    assert f"cannot read existing object info {oid}".encode() in p.stderr


def test_index_pack_streamed_collision_read_error(tmp_path):
    r = Repo(tmp_path / "repo")
    value = b"stream collision read error\n" * 9000
    oid = r.blob(value)
    pack = r.pack([oid], "--window=0")
    r.git("prune-packed")
    raw = bytearray(pack.read_bytes())
    pos = 12 + len(object_header(3, len(value)))
    raw[pos:pos+4] = b"\0" * 4
    overwrite(pack, raw)
    p = r.run("-c", "core.bigFileThreshold=1", "index-pack", "--stdin", data=make_pack([blob_entry(value)]))
    assert p.returncode == 128
    assert f"unable to read {oid}".encode() in p.stderr
