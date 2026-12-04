import struct

import pytest

from test_r1_pack_cli import Repo, chunks
from test_r1_formats import rehash
from test_r1_advanced import overwrite


def chain_repo(tmp_path):
    r = Repo(tmp_path / "repo")
    packs = []
    for layer in range(3):
        r.history(1, layer)
        packs.append(r.pack(None, "--unpacked"))
        if layer == 2:
            r.pack([r.blob(b"extra top-layer object\n")])
        r.git("prune-packed")
        r.git("multi-pack-index", "write", "--incremental")
    directory = r.packs / "multi-pack-index.d"
    chain = directory / "multi-pack-index-chain"
    return r, packs, directory, chain


def test_compact_bitmap_needs_reverse_index_in_each_layer(tmp_path):
    r, packs, directory, chain = chain_repo(tmp_path)
    original = chain.read_bytes()
    layers = original.decode().splitlines()
    p = r.run("multi-pack-index", "compact", "--incremental", "--bitmap", layers[0], layers[-1])
    assert p.returncode == 128
    assert b"could not determine preferred pack" in p.stderr
    assert chain.read_bytes() == original


@pytest.mark.parametrize("missing_position", [0, 1])
def test_compaction_missing_top_pack_reports_pack_id(tmp_path, missing_position):
    r, packs, directory, chain = chain_repo(tmp_path)
    layers = chain.read_text().splitlines()
    top = (directory / f"multi-pack-index-{layers[-1]}.midx").read_bytes()
    names = top[slice(*chunks(top, 12)[b"PNAM"])].rstrip(b"\0").split(b"\0")
    file = r.packs / names[missing_position].decode()
    file.unlink()
    file.with_suffix(".pack").unlink()
    p = r.run("multi-pack-index", "compact", "--incremental", layers[0], layers[-1])
    assert f"could not load pack {2 + missing_position}".encode() in p.stderr
    assert p.returncode == 0
    assert chain.read_text().splitlines() == layers


def test_incremental_midx_cannot_rename_layer_over_directory(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.pack()
    args = ["multi-pack-index", "write", "--incremental", "--no-write-chain-file"]
    checksum = r.text(*args)
    directory = r.packs / "multi-pack-index.d"
    file = directory / f"multi-pack-index-{checksum}.midx"
    assert file.read_bytes()[-20:].hex() == checksum
    file.unlink()
    file.mkdir()
    p = r.run(*args)
    assert p.returncode == 255
    assert b"unable to rename new multi-pack-index layer" in p.stderr
    assert file.is_dir()
    assert not (directory / "multi-pack-index-chain").exists()


def test_midx_expire_skips_missing_unreferenced_pack(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    first = r.pack()
    r.history(1, 2)
    second = r.pack()
    r.git("multi-pack-index", "write", f"--preferred-pack={second.name}")
    raw = (r.packs / "multi-pack-index").read_bytes()
    first.with_suffix(".idx").unlink()
    first.unlink()
    assert r.git("multi-pack-index", "expire") == b""
    assert (r.packs / "multi-pack-index").read_bytes() == raw
    assert r.text("rev-list", "--count", "HEAD") == "3"


def test_midx_repack_reports_corrupt_pack_objects(tmp_path):
    r = Repo(tmp_path / "repo")
    oids = [r.blob(b"one repack object\n"), r.blob(b"two repack object\n")]
    packs = [r.pack([oid]) for oid in oids]
    r.git("multi-pack-index", "write")
    r.git("prune-packed")
    raw = bytearray(packs[0].read_bytes())
    raw[12] = (raw[12] & 0x8f) | 0x50
    overwrite(packs[0], raw)
    p = r.run("multi-pack-index", "repack")
    assert p.returncode == 1
    assert b"could not finish pack-objects" in p.stderr
    assert b"unknown object type 5" in p.stderr
