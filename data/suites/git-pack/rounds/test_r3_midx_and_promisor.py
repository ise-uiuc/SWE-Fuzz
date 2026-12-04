import random
import struct
import zlib

import pytest

from test_r1_pack_cli import Repo, chunks, digest, make_pack, object_header
from test_r1_formats import rehash
from test_r1_advanced import overwrite


def rewrite_midx_with_matching_bitmap(r, raw):
    file = r.packs / "multi-pack-index"
    old_checksum = file.read_bytes()[-20:].hex()
    old_bitmap = r.packs / f"multi-pack-index-{old_checksum}.bitmap"
    bitmap = bytearray(old_bitmap.read_bytes())
    data = rehash(raw)
    bitmap[12:32] = data[-20:]
    (r.packs / f"multi-pack-index-{data[-20:].hex()}.bitmap").write_bytes(rehash(bitmap))
    overwrite(file, data)


def test_bitmap_disk_usage_rejects_midx_offset_not_in_pack_index(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(3)
    pack = r.pack()
    r.git("multi-pack-index", "write", "--bitmap")
    raw = bytearray((r.packs / "multi-pack-index").read_bytes())
    table = chunks(raw, 12)
    oids = raw[slice(*table[b"OIDL"])]
    index = [oids[i:i+20].hex() for i in range(0, len(oids), 20)].index(commits[-1])
    at = table[b"OOFF"][0] + 8*index + 4
    offset = struct.unpack_from(">I", raw, at)[0] + 1
    struct.pack_into(">I", raw, at, offset)
    rewrite_midx_with_matching_bitmap(r, raw)
    p = r.run("rev-list", "--use-bitmap-index", "--disk-usage", "HEAD")
    assert p.returncode == 128
    assert f"could not find '{commits[-1]}'".encode() in p.stderr
    assert f"at offset {offset}".encode() in p.stderr
    assert pack.name.encode() in p.stderr


def test_empty_bitmapped_pack_ranges_disable_reuse_without_losing_objects(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(3)
    r.pack()
    r.git("multi-pack-index", "write", "--bitmap")
    expected = {line.split()[0] for line in r.text("rev-list", "--objects", "HEAD").splitlines()}
    raw = bytearray((r.packs / "multi-pack-index").read_bytes())
    start, end = chunks(raw, 12)[b"BTMP"]
    for at in range(start, end, 8):
        struct.pack_into(">I", raw, at+4, 0)
    rewrite_midx_with_matching_bitmap(r, raw)
    transfer = r.git("-c", "pack.allowPackReuse=multi", "pack-objects", "--revs", "--stdout",
                     "--use-bitmap-index", data="HEAD\n")
    assert struct.unpack_from(">I", transfer, 8)[0] == len(expected)
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", "--strict", data=transfer)
    actual = set(target.text("cat-file", "--batch-all-objects", "--batch-check=%(objectname)").splitlines())
    assert actual == expected


@pytest.mark.parametrize("already_local", [False, True])
def test_fix_thin_prefetches_bases_from_local_promisor_remote(tmp_path, already_local):
    source = Repo(tmp_path / "source")
    source.history(1)
    source.git("config", "uploadpack.allowAnySHA1InWant", "true")
    source.git("config", "uploadpack.allowFilter", "true")
    base = b"promisor thin base\n" * 40
    oid = source.blob(base)
    r = Repo(tmp_path / "repo")
    r.git("config", "remote.origin.url", source.path.as_uri())
    r.git("config", "remote.origin.promisor", "true")
    r.git("config", "remote.origin.partialclonefilter", "blob:none")
    if already_local:
        assert r.blob(base) == oid
    # Copy all bytes from the promised base and append '!'.
    size = len(base)
    from test_r1_edges import varint
    delta = varint(size) + varint(size+1) + b"\xb0" + struct.pack("<H", size) + b"\x01!"
    data = make_pack([object_header(7, len(delta)) + bytes.fromhex(oid) + zlib.compress(delta)])
    r.git("index-pack", "--stdin", "--fix-thin", "--strict", data=data)
    target_oid = digest(b"blob " + str(size+1).encode() + b"\0" + base + b"!").hex()
    assert r.git("cat-file", "blob", oid) == base
    assert r.git("cat-file", "blob", target_oid) == base + b"!"
    assert len(list(r.packs.glob("*.promisor"))) == (0 if already_local else 1)
    ordinary = [file for file in r.packs.glob("*.pack") if not file.with_suffix(".promisor").exists()]
    assert len(ordinary) == 1
    assert struct.unpack_from(">I", ordinary[0].read_bytes(), 8)[0] == 2


def test_large_objects_cache_deltas_even_when_small_delta_cache_is_disabled(tmp_path):
    r = Repo(tmp_path / "repo")
    base = random.Random(337).randbytes(1200000)
    values = [base, base + b"!", base + b"!!"]
    oids = [r.blob(value) for value in values]
    transfer = r.git("-c", "pack.deltaCacheLimit=0", "-c", "pack.deltaCacheSize=0", "-c", "core.bigFileThreshold=10m",
                     "pack-objects", "--stdout", "--window=10", data="".join(oid + " same\n" for oid in oids))
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", "--strict", data=transfer)
    report = target.text("verify-pack", "-v", next(target.packs.glob("*.pack")))
    rows = [line.split() for line in report.splitlines() if line.split()[0] in set(oids)]
    assert len(rows) == 3
    assert sum(len(row) == 7 for row in rows) == 2
    for oid, value in zip(oids, values):
        assert target.git("cat-file", "blob", oid) == value


def test_pack_refs_rejects_positional_arguments(tmp_path):
    r = Repo(tmp_path / "repo")
    p = r.run("pack-refs", "unexpected")
    assert p.returncode == 129
    assert b"usage: git pack-refs" in p.stderr
