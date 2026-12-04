"""Public git commands exercising less common packing workflows."""
import os
import struct
import zlib

import pytest

from test_r1_pack_cli import Repo, digest, make_pack, blob_entry, object_header, chunks


@pytest.mark.parametrize("command", ["pack-objects", "index-pack"])
@pytest.mark.parametrize("key,value,message", [
    ("pack.threads", "-1", "invalid number of threads specified (-1)"),
    ("pack.indexVersion", "3", "bad pack.indexVersion=3"),
])
def test_bad_pack_configuration(tmp_path, command, key, value, message):
    r = Repo(tmp_path / "repo")
    p = r.run("-c", f"{key}={value}", command, "--stdout" if command == "pack-objects" else "--stdin")
    assert p.returncode == 128
    assert message.encode() in p.stderr


@pytest.mark.parametrize("value", ["nonsense", "2"])
def test_bad_pack_reuse_setting(tmp_path, value):
    r = Repo(tmp_path / "repo")
    p = r.run("-c", f"pack.allowPackReuse={value}", "pack-objects", "--stdout")
    assert p.returncode == 128
    assert f"invalid pack.allowPackReuse value: '{value}'".encode() in p.stderr


@pytest.mark.parametrize("protocol,excluded", [("https", True), ("http", False), ("ssh", False)])
def test_packfile_uri_exclusion(tmp_path, protocol, excluded):
    r = Repo(tmp_path / "repo")
    first = r.blob(b"external blob\n")
    second = r.blob(b"ordinary blob\n")
    pack_hash = "ab" * 20
    uri = "https://example.invalid/objects.pack"
    r.git("config", "uploadpack.blobPackfileUri", f"{first} {pack_hash} {uri}")
    result = r.git("pack-objects", "--stdout", f"--uri-protocol={protocol}", data=f"{first}\n{second}\n")
    prefix = f"{pack_hash} {uri}\n".encode() if excluded else b""
    assert result.startswith(prefix + b"PACK")
    pack = result[len(prefix):]
    assert struct.unpack_from(">I", pack, 8)[0] == (1 if excluded else 2)
    assert pack[-20:] == digest(pack[:-20])


def test_packfile_uri_configuration_errors(tmp_path):
    r = Repo(tmp_path / "repo")
    p = r.run("-c", "uploadpack.blobPackfileUri=invalid", "pack-objects", "--stdout")
    assert p.returncode == 128
    assert b"must be of the form '<object-hash> <pack-hash> <uri>'" in p.stderr
    value = f"{'12'*20} {'34'*20} https://example.invalid/pack"
    p = r.run("-c", f"uploadpack.blobPackfileUri={value}", "-c", f"uploadpack.blobPackfileUri={value}",
              "pack-objects", "--stdout")
    assert p.returncode == 128
    assert b"object already configured in another uploadpack.blobpackfileuri" in p.stderr


@pytest.mark.parametrize("rev", [False, True])
def test_pack_configuration_and_index_version_one(tmp_path, rev):
    r = Repo(tmp_path / "repo")
    r.history(8)
    for key, value in [("pack.window", "5"), ("pack.windowMemory", "20k"), ("pack.depth", "2"),
                       ("pack.deltaCacheSize", "0"), ("pack.useBitmaps", "false"),
                       ("pack.indexVersion", "1"), ("pack.writeReverseIndex", str(rev).lower()),
                       ("pack.allowPackReuse", "single")]:
        r.git("config", key, value)
    pack = r.pack(None, "--no-reuse-object")
    idx = pack.with_suffix(".idx").read_bytes()
    assert not idx.startswith(b"\xfftOc")
    assert idx[-20:] == digest(idx[:-20])
    assert pack.with_suffix(".rev").exists() == rev
    r.git("index-pack", "--verify", pack)
    assert r.git("fsck", "--full") == b""


def test_promisor_import_protects_local_parents_trees_and_tag_targets(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(2)
    tree = r.text("rev-parse", "HEAD^{tree}")
    incoming = r.text("commit-tree", tree, "-p", commits[-1], data="incoming remote commit\n")
    r.git("tag", "-a", "incoming-tag", "-m", "remote tag", commits[0])
    tag = r.text("rev-parse", "incoming-tag")
    transfer = r.git("pack-objects", "--stdout", data=f"{incoming}\n{tag}\n")
    r.git("index-pack", "--stdin", "--promisor=remote", data=transfer)
    assert len(list(r.packs.glob("*.promisor"))) == 2
    assert sorted(f.read_bytes() for f in r.packs.glob("*.promisor")) == [b"", b"remote\n"]
    r.git("prune-packed")
    assert r.text("rev-list", "--count", incoming) == "3"
    assert r.text("cat-file", "-t", tree) == "tree"
    assert r.git("fsck", "--full") == f"dangling commit {incoming}\n".encode()


def test_allow_promisor_missing_and_unexpected_missing(tmp_path):
    r = Repo(tmp_path / "repo")
    r.git("config", "remote.origin.promisor", "true")
    commits = r.history(2)
    missing = r.text("rev-parse", "HEAD:dir/data.txt")
    # Import trees and commits as promised, while leaving the blobs loose.
    promised = r.text("rev-list", "--objects", "--no-object-names", "--filter=blob:none", "HEAD").splitlines()
    transfer = r.git("pack-objects", "--stdout", data="\n".join(promised) + "\n")
    r.git("index-pack", "--stdin", "--promisor", data=transfer)
    (r.path / ".git/objects" / missing[:2] / missing[2:]).unlink()
    pack = r.git("pack-objects", "--stdout", "--all", "--missing=allow-promisor")
    all_ids = set(r.text("rev-list", "--objects", "--no-object-names", "--missing=print", "HEAD").splitlines())
    assert struct.unpack_from(">I", pack, 8)[0] == len(all_ids) - 1
    assert f"?{missing}" in all_ids
    assert r.blob((r.path / "dir/data.txt").read_bytes()) == missing
    ordinary = r.blob(b"ordinary missing\n")
    (r.path / "extra").write_text("ordinary missing\n")
    r.git("add", "extra")
    r.git("commit", "-q", "-m", "local")
    (r.path / ".git/objects" / ordinary[:2] / ordinary[2:]).unlink()
    p = r.run("pack-objects", "--stdout", "--all", "--missing=allow-promisor")
    assert p.returncode == 128
    assert f"unable to read {ordinary}".encode() in p.stderr


@pytest.mark.parametrize("midx", [False, True])
def test_bitmap_disk_usage_including_new_objects(tmp_path, midx):
    r = Repo(tmp_path / "repo")
    r.history(4)
    r.git("repack", "-a", "-d", "-b", "-q")
    if midx:
        r.git("multi-pack-index", "write", "--bitmap")
    r.history(2, 4)
    for args in [("HEAD",), ("HEAD", "^HEAD~1")]:
        ids = r.text("rev-list", "--use-bitmap-index", "--objects", "--no-object-names", *args).splitlines()
        sizes = r.text("cat-file", "--batch-check=%(objectsize:disk)", data="\n".join(ids) + "\n")
        expected = sum(map(int, sizes.splitlines()))
        assert r.text("rev-list", "--use-bitmap-index", "--objects", "--disk-usage", *args) == str(expected)


def test_thin_pack_nested_preferred_trees_and_cache_reuse(tmp_path):
    r = Repo(tmp_path / "repo")
    content = "".join(f"unique text {i:04d} abcdefghijklmnopqrstuvwxyz\n" for i in range(200))
    for i in range(18):
        directory = r.path / f"d{i:02d}" / "nested"
        directory.mkdir(parents=True)
        for name in ("first", "second"):
            (directory / name).write_text(content + f"{i} {name} before\n")
    r.git("add", ".")
    r.git("commit", "-q", "-m", "base")
    base = r.text("rev-parse", "HEAD")
    for file in r.path.glob("d*/nested/*"):
        file.write_text(file.read_text() + "after\n")
    r.git("add", ".")
    r.git("commit", "-q", "-m", "change")
    pack = r.git("pack-objects", "--stdout", "--revs", "--thin", "--no-path-walk", "--window=30",
                 data=f"HEAD\n^{base}\n")
    head = r.text("rev-parse", "HEAD")
    r.git("index-pack", "--stdin", "--fix-thin", "--strict", data=pack)
    r.git("prune-packed")
    assert r.text("rev-list", "--count", head) == "2"
    assert r.git("show", "HEAD:d17/nested/second") == (content + "17 second before\nafter\n").encode()
    assert r.git("fsck", "--full") == b""
