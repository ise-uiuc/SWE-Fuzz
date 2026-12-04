import os
import struct

import pytest

from test_r1_pack_cli import Repo, chunks, digest
from test_r1_formats import replace_chunk, rehash
from test_r1_advanced import overwrite


@pytest.mark.parametrize("bitmap", [False, True])
def test_convert_monolithic_midx_to_chain_and_clear_on_repack(tmp_path, bitmap):
    r = Repo(tmp_path / "repo")
    r.history(3)
    r.pack()
    opts = ["--bitmap"] if bitmap else []
    r.git("multi-pack-index", "write", *opts, env={"GIT_TEST_MIDX_WRITE_REV": "1"})
    midx = r.packs / "multi-pack-index"
    old = midx.read_bytes()
    old_hash = old[-20:].hex()
    r.git("prune-packed")
    r.history(2, 3)
    r.pack(None, "--unpacked")
    r.git("multi-pack-index", "write", "--incremental", *opts, env={"GIT_TEST_MIDX_WRITE_REV": "1"})
    directory = r.packs / "multi-pack-index.d"
    chain = directory / "multi-pack-index-chain"
    layers = chain.read_text().splitlines()
    assert len(layers) == 2 and layers[0] == old_hash
    assert (directory / f"multi-pack-index-{old_hash}.midx").read_bytes() == old
    assert not midx.exists()
    if bitmap:
        assert len(list(directory.glob("*.rev"))) == 2
        assert len(list(directory.glob("*.bitmap"))) == 2
    r.git("multi-pack-index", "verify")
    r.git("repack", "-a", "-d", "-q")
    assert not chain.exists()
    assert not list(directory.glob("*.midx"))
    assert not list(directory.glob("*.bitmap"))
    assert not list(directory.glob("*.rev"))
    assert r.text("rev-list", "--count", "HEAD") == "5"
    assert r.git("fsck", "--full") == b""


@pytest.mark.parametrize("bitmap", [False, True])
def test_compact_middle_layers_with_multiple_packs(tmp_path, bitmap):
    r = Repo(tmp_path / "repo")
    opts = ["--bitmap"] if bitmap else []
    for layer in range(4):
        r.history(1, layer)
        r.pack(None, "--unpacked")
        # A second, disjoint pack in every layer exercises pack permutations.
        orphan = r.blob(f"unreachable layer {layer}\n".encode())
        r.pack([orphan])
        r.git("prune-packed")
        r.git("multi-pack-index", "write", "--incremental", *opts)
    directory = r.packs / "multi-pack-index.d"
    chain = directory / "multi-pack-index-chain"
    old = chain.read_text().splitlines()
    assert len(old) == 4
    r.git("multi-pack-index", "compact", "--incremental", *opts, old[1], old[2])
    new = chain.read_text().splitlines()
    assert len(new) == 3
    assert new[0] == old[0] and new[-1] == old[-1]
    assert new[1] not in old
    compacted = (directory / f"multi-pack-index-{new[1]}.midx").read_bytes()
    assert compacted[4] == 2
    assert struct.unpack_from(">I", compacted, 8)[0] == 4
    r.git("multi-pack-index", "verify")
    assert r.text("rev-list", "--count", "--use-bitmap-index", "HEAD") == "4"
    r.git("multi-pack-index", "compact", *opts, new[0], new[-1])
    assert not chain.exists()
    assert (r.packs / "multi-pack-index").read_bytes()[4] == 2
    r.git("multi-pack-index", "verify")


def test_compaction_explicit_base_without_publishing(tmp_path):
    r = Repo(tmp_path / "repo")
    for layer in range(3):
        r.history(1, layer)
        r.pack(None, "--unpacked")
        r.git("prune-packed")
        r.git("multi-pack-index", "write", "--incremental", "--bitmap")
    directory = r.packs / "multi-pack-index.d"
    chain = directory / "multi-pack-index-chain"
    old = chain.read_bytes()
    layers = old.decode().splitlines()
    p = r.run("multi-pack-index", "compact", "--incremental", "--bitmap", "--no-write-chain-file",
              "--base=none", layers[1], layers[2])
    assert p.returncode == 255
    assert b"Packfile doesn't have full closure" in p.stderr
    assert b"could not write multi-pack bitmap" in p.stderr
    assert chain.read_bytes() == old
    p = r.run("multi-pack-index", "compact", "--incremental", "--no-write-chain-file",
              "--base=none", layers[1], layers[2])
    assert p.returncode == 0, p.stderr
    checksum = p.stdout.decode().strip()
    raw = (directory / f"multi-pack-index-{checksum}.midx").read_bytes()
    assert raw[-20:].hex() == checksum
    assert chain.read_bytes() == old
    assert struct.unpack_from(">I", raw, 8)[0] == 2
    # Explicitly retaining the known base is also accepted.
    p = r.run("multi-pack-index", "compact", "--incremental", "--no-write-chain-file",
              f"--base={layers[0]}", layers[1], layers[2])
    assert p.returncode == 0, p.stderr
    assert chain.read_bytes() == old
    assert len(p.stdout.strip()) == 40
    p = r.run("-c", "midx.version=1", "multi-pack-index", "compact", layers[0], layers[2])
    assert p.returncode == 128
    assert b"cannot perform MIDX compaction with v1 format" in p.stderr
    for cmd, message in [("expire", b"cannot expire packs from an incremental multi-pack-index"),
                         ("repack", b"cannot repack an incremental multi-pack-index")]:
        p = r.run("multi-pack-index", cmd)
        assert p.returncode == 128
        assert message in p.stderr


@pytest.mark.parametrize("split", [False, True])
@pytest.mark.parametrize("case", ["absent", "size", "external"])
def test_midx_external_reverse_index_and_failure(tmp_path, split, case):
    r = Repo(tmp_path / "repo")
    r.history(3)
    r.pack()
    r.git("multi-pack-index", "write", "--bitmap", *(["--incremental"] if split else []),
          env={"GIT_TEST_MIDX_WRITE_REV": "1"})
    directory = r.packs / "multi-pack-index.d" if split else r.packs
    file = next(directory.glob("*.midx")) if split else directory / "multi-pack-index"
    raw = file.read_bytes()
    old_hash = raw[-20:].hex()
    old_rev = directory / f"multi-pack-index-{old_hash}.rev"
    rev_data = old_rev.read_bytes()
    if case == "size":
        raw = replace_chunk(raw, b"RIDX", raw[slice(*chunks(raw, 12)[b"RIDX"])][:-4], 12)
    else:
        raw = bytearray(raw)
        at = raw.index(b"RIDX", 12, 12+raw[6]*12)
        raw[at:at+4] = b"JUNK"
        raw = rehash(raw)
    new_hash = raw[-20:].hex()
    old_bitmap = directory / f"multi-pack-index-{old_hash}.bitmap"
    bitmap_data = bytearray(old_bitmap.read_bytes())
    bitmap_data[12:32] = raw[-20:]
    (directory / f"multi-pack-index-{new_hash}.bitmap").write_bytes(rehash(bitmap_data))
    if split:
        (directory / f"multi-pack-index-{new_hash}.midx").write_bytes(raw)
        (directory / "multi-pack-index-chain").write_text(new_hash + "\n")
    else:
        overwrite(file, raw)
    if case == "external":
        (directory / f"multi-pack-index-{new_hash}.rev").write_bytes(rev_data)
    p = r.run("rev-list", "--test-bitmap", "HEAD")
    if case == "external":
        assert p.returncode == 0, p.stderr
        assert b"OK!" in p.stderr
    else:
        assert p.returncode == 128
        assert b"failed to load bitmap indexes" in p.stderr
        if case == "size":
            assert b"multi-pack-index reverse-index chunk is the wrong size" in p.stderr
    assert r.text("rev-list", "--count", "--use-bitmap-index", "HEAD") == "3"


@pytest.mark.parametrize("case,message", [("hash", b"not a hash"),
                                          ("missing", b"unable to find all multi-pack index files")])
def test_malformed_midx_chain_falls_back(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.pack()
    r.git("multi-pack-index", "write", "--incremental")
    directory = r.packs / "multi-pack-index.d"
    chain = directory / "multi-pack-index-chain"
    old = chain.read_text()
    chain.write_text(old + ("x"*40 if case == "hash" else "12"*20) + "\n")
    p = r.run("rev-list", "--count", "HEAD")
    assert p.returncode == 0
    assert p.stdout == b"2\n"
    assert message in p.stderr
