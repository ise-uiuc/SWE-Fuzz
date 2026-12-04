"""Metadata readers and writers report errors caused by conflicting paths."""
import struct

import pytest

from test_r1_pack_cli import Repo
from test_r1_advanced import overwrite


@pytest.mark.parametrize("kind", ["empty", "short"])
def test_small_midx_chain_falls_back_to_packs(tmp_path, kind):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.pack()
    r.git("prune-packed")
    directory = r.packs / "multi-pack-index.d"
    directory.mkdir()
    (directory / "multi-pack-index-chain").write_bytes(b"" if kind == "empty" else b"short\n")
    p = r.run("rev-list", "--count", "HEAD")
    assert p.returncode == 0
    assert p.stdout == b"2\n"
    if kind == "short":
        assert b"multi-pack-index chain file too small" in p.stderr
    else:
        assert p.stderr == b""


def test_existing_midx_preferred_pack_index_becomes_unreadable(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    pack = r.pack()
    r.git("multi-pack-index", "write")
    overwrite(pack.with_suffix(".idx"), b"short")
    p = r.run("multi-pack-index", "write", "--bitmap", f"--preferred-pack={pack.name}")
    assert p.returncode == 128
    assert f"failed to open preferred pack {pack.with_suffix('.idx').name}".encode() in p.stderr


def test_incremental_midx_cannot_replace_directory_with_layer(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.pack()
    options = ["multi-pack-index", "write", "--incremental", "--no-write-chain-file", "--base=none"]
    checksum = r.text(*options)
    destination = r.packs / f"multi-pack-index.d/multi-pack-index-{checksum}.midx"
    destination.unlink()
    destination.mkdir()
    p = r.run(*options)
    assert p.returncode == 255
    assert b"unable to rename new multi-pack-index layer" in p.stderr
    assert destination.is_dir()
    assert not (destination.parent / "multi-pack-index-chain").exists()


def test_midx_conversion_reports_conflicting_base_link(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.pack()
    r.git("prune-packed")
    r.git("multi-pack-index", "write")
    monolithic = r.packs / "multi-pack-index"
    original = monolithic.read_bytes()
    directory = r.packs / "multi-pack-index.d"
    directory.mkdir()
    conflict = directory / f"multi-pack-index-{original[-20:].hex()}.midx"
    conflict.mkdir()
    r.history(1, 2)
    r.pack(None, "--unpacked")
    p = r.run("multi-pack-index", "write", "--incremental")
    assert p.returncode == 255
    assert b"unable to link" in p.stderr
    assert str(conflict).encode() in p.stderr or conflict.name.encode() in p.stderr
    assert monolithic.read_bytes() == original


def test_split_commit_graph_cannot_replace_directory_with_layer(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    options = ["commit-graph", "write", "--reachable", "--split=no-merge"]
    r.git(*options)
    directory = r.path / ".git/objects/info/commit-graphs"
    chain = directory / "commit-graph-chain"
    checksum = chain.read_text().strip()
    layer = directory / f"graph-{checksum}.graph"
    layer.unlink()
    chain.unlink()
    layer.mkdir()
    p = r.run(*options)
    assert p.returncode == 1
    assert b"failed to rename temporary commit-graph file" in p.stderr
    assert not chain.exists()


def test_commit_graph_conversion_reports_conflicting_base_rename(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(3)
    r.git("commit-graph", "write", "--reachable")
    monolithic = r.path / ".git/objects/info/commit-graph"
    original = monolithic.read_bytes()
    directory = monolithic.parent / "commit-graphs"
    directory.mkdir()
    (directory / f"graph-{original[-20:].hex()}.graph").mkdir()
    r.history(1, 3)
    p = r.run("commit-graph", "write", "--reachable", "--split=no-merge")
    assert p.returncode == 1
    assert b"failed to rename base commit-graph file" in p.stderr
    assert monolithic.read_bytes() == original


def test_commit_graph_stdin_pack_with_invalid_index(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    pack = r.pack()
    overwrite(pack.with_suffix(".idx"), b"short")
    p = r.run("commit-graph", "write", "--stdin-packs", "--progress", data=pack.with_suffix(".idx").name + "\n")
    assert p.returncode == 1
    assert b"error opening index for" in p.stderr
    assert pack.with_suffix(".idx").name.encode() in p.stderr


def test_commit_graph_expiration_ignores_broken_symlink(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.git("commit-graph", "write", "--reachable", "--split")
    directory = r.path / ".git/objects/info/commit-graphs"
    dangling = directory / "dangling.graph"
    dangling.symlink_to("missing.graph")
    r.history(1, 2)
    r.git("commit-graph", "write", "--reachable", "--split=replace", "--expire-time=1900000000")
    assert dangling.is_symlink()
    hashes = (directory / "commit-graph-chain").read_text().splitlines()
    assert len(hashes) == 1
    raw = (directory / f"graph-{hashes[0]}.graph").read_bytes()
    assert raw[7] == 0
    r.git("commit-graph", "verify")
    assert r.text("rev-list", "--count", "HEAD") == "3"
