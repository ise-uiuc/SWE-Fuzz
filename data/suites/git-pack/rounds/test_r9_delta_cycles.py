"""Broken reusable delta chains must recover from intact loose copies."""
import struct
import zlib

import pytest

from test_r1_pack_cli import Repo, blob_entry, chunks, digest, object_header
from test_r1_edges import varint
from test_r1_formats import rehash
from test_r1_advanced import overwrite
from test_r3_delta_recovery import install_indexed_pack


@pytest.mark.parametrize("length", [2, 3])
def test_repack_breaks_cyclic_ref_delta_chain(tmp_path, length):
    r = Repo(tmp_path / "repo")
    values = [b"a" * 1024 + bytes([65 + i]) for i in range(length)]
    oids = [r.blob(value) for value in values]
    packs = []
    offsets = []
    for i in range(length):
        delta = varint(1025) + varint(1025) + b"\xb0\x00\x04\x01" + values[i][-1:]
        base = blob_entry(values[(i + 1) % length])
        entry = object_header(7, len(delta)) + bytes.fromhex(oids[(i + 1) % length]) + zlib.compress(delta)
        packs.append(install_indexed_pack(r, [oids[(i + 1) % length], oids[i]], [base, entry]))
        offsets.append(12 + len(base))
    # Each pack is valid and acyclic. Selecting one delta from each pack
    # creates a cycle in the proposed output, which the writer must break.
    r.git("multi-pack-index", "write")
    midx = r.packs / "multi-pack-index"
    raw = bytearray(midx.read_bytes())
    table = chunks(raw, 12)
    names = raw[slice(*table[b"PNAM"])].rstrip(b"\0").split(b"\0")
    for i, oid in enumerate(sorted(oids)):
        source = oids.index(oid)
        pack_id = names.index(packs[source].with_suffix(".idx").name.encode())
        struct.pack_into(">II", raw, table[b"OOFF"][0] + 8*i, pack_id, offsets[source])
    overwrite(midx, rehash(raw))
    assert r.git("multi-pack-index", "verify") == b""
    p = r.run("pack-objects", "--stdout", "--window=0", data="\n".join(oids) + "\n")
    assert p.returncode == 0, p.stderr
    assert struct.unpack_from(">I", p.stdout, 8)[0] == length
    assert p.stdout[-20:] == digest(p.stdout[:-20])
    dest = Repo(tmp_path / "dest")
    dest.git("index-pack", "--stdin", "--strict", data=p.stdout)
    for oid, value in zip(oids, values):
        assert dest.git("cat-file", "blob", oid) == value
    report = dest.text("verify-pack", "-v", next(dest.packs.glob("*.pack")))
    assert f"non delta: 1 object" in report


@pytest.mark.parametrize("base", [b"\x00", b"\x01", b"\xff" * 12 + b"\x00"])
def test_repack_invalid_ofs_delta_recovers_loose_copy(tmp_path, base):
    r = Repo(tmp_path / "repo")
    value = b"safe copy of an invalid offset delta\n" * 40
    oid = r.blob(value)
    delta = varint(len(value)) + varint(len(value)) + b"\xb0" + struct.pack("<H", len(value))
    install_indexed_pack(r, [oid], [object_header(6, len(delta)) + base + zlib.compress(delta)])
    p = r.run("pack-objects", "--stdout", "--window=0", data=oid + "\n")
    assert p.returncode == 0, p.stderr
    assert struct.unpack_from(">I", p.stdout, 8)[0] == 1
    dest = Repo(tmp_path / "dest")
    dest.git("index-pack", "--stdin", "--strict", data=p.stdout)
    assert dest.git("cat-file", "blob", oid) == value
    assert "non delta: 1 object" in dest.text("verify-pack", "-v", next(dest.packs.glob("*.pack")))
