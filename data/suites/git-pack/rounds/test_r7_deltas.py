import struct
import zlib

import pytest

from test_r1_pack_cli import Repo, blob_entry, make_pack, object_header
from test_r1_edges import varint
from test_r2_deltas import chain_pack
from test_r3_delta_recovery import install_indexed_pack


@pytest.mark.parametrize("depth", [1, 2, 3])
def test_search_respects_reused_delta_descendants(tmp_path, depth):
    r = Repo(tmp_path / "repo")
    data, oids, values = chain_pack(9)
    r.git("index-pack", "--stdin", data=data)
    pack = r.pack(oids, f"--depth={depth}", "--window=10")
    report = r.text("verify-pack", "-v", pack)
    rows = [line.split() for line in report.splitlines() if line.split()[0] in set(oids)]
    assert {row[0] for row in rows} == set(oids)
    assert all(len(row) == 5 or int(row[5]) <= depth for row in rows)
    assert "chain length = 1:" in report
    for i in [0, 4, 9]:
        assert r.git("cat-file", "blob", oids[i]) == values[i]


def test_delta_search_depth_budget_includes_existing_child(tmp_path):
    r = Repo(tmp_path / "repo")
    values = [b"a" * 3002, b"a" * 3001, b"a" * 3000, b"a" * 3000 + b"!"]
    oids = [r.blob(value) for value in values]
    r.pack([oids[0]], "--window=0")
    r.pack([oids[1]], "--window=0")
    delta = varint(3000) + varint(3001) + b"\xb0" + struct.pack("<H", 3000) + b"\x01!"
    install_indexed_pack(r, oids[2:], [blob_entry(values[2]), object_header(7, len(delta))
                                     + bytes.fromhex(oids[2]) + zlib.compress(delta)])
    data = r.git("pack-objects", "--stdout", "--window=10", "--depth=2",
                 data="".join(f"{oid} shared-path\n" for oid in oids))
    assert struct.unpack_from(">I", data, 8)[0] == 4
    dest = Repo(tmp_path / "dest")
    dest.git("index-pack", "--stdin", "--strict", data=data)
    report = dest.text("verify-pack", "-v", next(dest.packs.glob("*.pack")))
    rows = [line.split() for line in report.splitlines() if line.split()[0] in set(oids)]
    assert len(rows) == 4
    assert all(len(row) == 5 or int(row[5]) <= 2 for row in rows)
    for oid, value in zip(oids, values):
        assert dest.git("cat-file", "blob", oid) == value
