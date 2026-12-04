import struct
import zlib

import pytest

from test_r1_pack_cli import Repo, make_pack, blob_entry, object_header, digest
from test_r1_edges import varint
from test_r1_formats import rehash
from test_r1_advanced import overwrite


def chain_pack(length):
    value = b"a" * 1024
    entries = [blob_entry(value)]
    values = [value]
    oids = [digest(b"blob 1024\0" + value).hex()]
    for i in range(length):
        delta = varint(len(value)) + varint(len(value)+1) + b"\xb0" + struct.pack("<H", len(value)) + b"\x01" + bytes([i % 251])
        entries.append(object_header(7, len(delta)) + bytes.fromhex(oids[-1]) + zlib.compress(delta))
        value += bytes([i % 251])
        values.append(value)
        oids.append(digest(b"blob " + str(len(value)).encode() + b"\0" + value).hex())
    return make_pack(entries), oids, values


@pytest.mark.parametrize("depth", [0, 2, 10])
def test_deep_delta_stacks_and_cutting_reused_chains(tmp_path, depth):
    r = Repo(tmp_path / "repo")
    data, oids, values = chain_pack(180)
    r.git("index-pack", "--stdin", "--threads=1", data=data)
    assert r.text("cat-file", "-t", oids[-1]) == "blob"
    assert r.git("-c", "core.deltaBaseCacheLimit=1", "cat-file", "blob", oids[-1]) == values[-1]
    pack = r.pack(oids, f"--depth={depth}", "--window=0")
    listing = r.text("verify-pack", "-v", pack).splitlines()
    objects = [line.split() for line in listing if line.split()[0] in set(oids)]
    assert len(objects) == 181
    assert all(len(row) == 5 or int(row[5]) <= depth for row in objects)
    assert {row[0] for row in objects} == set(oids)
    assert r.git("cat-file", "blob", oids[100]) == values[100]


@pytest.mark.parametrize("case,message", [
    ("base-inflate", b"failed to read delta base object"),
    ("delta-inflate", b"failed to unpack compressed delta"),
    ("base-header", b"bad object header"),
    ("base-type", b"unknown object type 5"),
    ("reference", b"failed to validate delta base reference"),
])
@pytest.mark.parametrize("fallback", [False, True])
def test_bad_delta_pack_and_loose_recovery(tmp_path, case, message, fallback):
    r = Repo(tmp_path / "repo")
    data, oids, values = chain_pack(2)
    r.git("index-pack", "--stdin", data=data)
    if fallback:
        # hash-object avoids writing duplicates of packed objects, so create
        # a loose-format copy directly to exercise corruption recovery.
        for i in ([0, 1] if case == "reference" else [0]):
            loose = r.path / ".git/objects" / oids[i][:2] / oids[i][2:]
            loose.parent.mkdir(exist_ok=True)
            loose.write_bytes(zlib.compress(b"blob " + str(len(values[i])).encode() + b"\0" + values[i]))
    pack = r.packs / f"pack-{data[-20:].hex()}.pack"
    raw = bytearray(data)
    base_end = 12 + len(blob_entry(values[0]))
    header_size = len(object_header(7, 9))
    if case == "base-inflate":
        raw[14:18] = b"\0" * 4
    elif case == "delta-inflate":
        raw[base_end+header_size+20:base_end+header_size+24] = b"\0" * 4
    elif case == "base-header":
        raw[12:24] = b"\xff" * 12
    elif case == "base-type":
        raw[12] = (raw[12] & 0x8f) | 0x50
    else:
        raw[base_end+header_size:base_end+header_size+20] = b"\xff" * 20
    overwrite(pack, raw)
    checked = r.run("fsck", "--full")
    assert checked.returncode == 1
    assert message in checked.stderr
    p = r.run("cat-file", "--batch", data=oids[-1] + "\n")
    if fallback and case in ("base-inflate", "base-header", "reference"):
        assert p.returncode == 0, p.stderr
        assert p.stdout == f"{oids[-1]} blob {len(values[-1])}\n".encode() + values[-1] + b"\n"
    elif case in ("base-header", "base-type", "reference"):
        assert p.returncode == 0
        assert p.stdout == f"{oids[-1]} missing\n".encode()
    else:
        assert p.returncode == 128
        assert f"packed object {oids[-1]}".encode() in p.stderr
        assert b"is corrupt" in p.stderr
    if case in ("base-header", "base-type", "reference"):
        p = r.run("cat-file", "--batch-check=%(objecttype)", data=oids[-1] + "\n")
        assert p.returncode == 0
        assert p.stdout == (b"blob\n" if fallback and case != "base-type" else f"{oids[-1]} missing\n".encode())


def test_thin_reuses_delta_with_base_in_an_excluded_pack(tmp_path):
    r = Repo(tmp_path / "repo")
    data, oids, values = chain_pack(5)
    r.git("index-pack", "--stdin", data=data)
    # Incoming object list names one included delta and its excluded base.
    transfer = r.git("pack-objects", "--stdout", "--thin", "--revs", "--no-path-walk",
                     data=f"{oids[-1]}\n^{oids[-2]}\n")
    assert struct.unpack_from(">I", transfer, 8)[0] == 1
    target = Repo(tmp_path / "target")
    assert target.blob(values[-2]) == oids[-2]
    target.git("index-pack", "--stdin", "--fix-thin", "--strict", data=transfer)
    assert target.git("cat-file", "blob", oids[-1]) == values[-1]
