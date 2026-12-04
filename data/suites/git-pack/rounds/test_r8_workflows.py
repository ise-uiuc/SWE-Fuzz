import os
import random
import struct

import pytest

from test_r1_pack_cli import Repo, digest
from test_r4_bitmap_packing import assert_transfer, object_ids


@pytest.mark.parametrize("quiet", [False, True])
def test_pack_splitting_disables_requested_bitmap(tmp_path, quiet):
    r = Repo(tmp_path / "repo")
    rng = random.Random(8801)
    values = [rng.randbytes(600000) for _ in range(3)]
    for i, value in enumerate(values):
        (r.path / f"large-{i}").write_bytes(value)
    r.git("add", ".")
    r.git("commit", "-q", "-m", "large independent blobs")
    prefix = r.path / "split"
    p = r.run("pack-objects", "--all", "--window=0", "--compression=0", "--max-pack-size=1m",
              "--write-bitmap-index-quiet" if quiet else "--write-bitmap-index", prefix)
    assert p.returncode == 0, p.stderr
    assert p.stderr == (b"" if quiet else b"warning: disabling bitmap writing, packs are split due to pack.packSizeLimit\n")
    hashes = p.stdout.decode().splitlines()
    assert len(hashes) == 3
    expected = object_ids(r)
    dest = Repo(tmp_path / "dest")
    for checksum in hashes:
        pack = r.path / f"split-{checksum}.pack"
        assert not pack.with_suffix(".bitmap").exists()
        assert pack.read_bytes()[-20:] == bytes.fromhex(checksum)
        dest.git("index-pack", "--stdin", data=pack.read_bytes())
    assert set(dest.text("cat-file", "--batch-all-objects", "--batch-check=%(objectname)").splitlines()) == expected
    assert dest.git("fsck", "--full", "--strict") == f"dangling commit {r.text('rev-parse', 'HEAD')}\n".encode()
    for i, value in enumerate(values):
        assert dest.git("show", f"{r.text('rev-parse', 'HEAD')}:large-{i}") == value


def test_midx_batch_repack_sorts_distinct_pack_ages(tmp_path):
    r = Repo(tmp_path / "repo")
    values = [f"batch-age-{i}\n".encode() * 100 for i in range(5)]
    oids = [r.blob(value) for value in values]
    packs = [r.pack([oid], "--window=0") for oid in oids]
    # Age ordering differs from index filename ordering.
    by_name = sorted(packs)
    for pack, age in zip(by_name, [1700000040, 1700000010, 1700000030, 1700000000, 1700000020]):
        os.utime(pack, (age, age))
    r.git("prune-packed")
    r.git("multi-pack-index", "write")
    assert r.git("multi-pack-index", "repack", "--batch-size=100000") == b""
    assert len(list(r.packs.glob("*.pack"))) == 6
    assert r.git("multi-pack-index", "expire") == b""
    assert len(list(r.packs.glob("*.pack"))) == 1
    assert r.git("multi-pack-index", "verify") == b""
    for oid, value in zip(oids, values):
        assert r.git("cat-file", "blob", oid) == value


@pytest.mark.parametrize("expiration", [False, True])
def test_cruft_packing_reports_progress_with_and_without_expiration(tmp_path, expiration):
    r = Repo(tmp_path / "repo")
    blob = r.blob(b"cruft progress content\n")
    tree = r.text("mktree", data=f"100644 blob {blob}\tfile\n")
    commit = r.text("commit-tree", tree, data="unreachable recent root\n")
    for oid in [blob, tree, commit]:
        os.utime(r.path / ".git/objects" / oid[:2] / oid[2:], (1800000000, 1800000000))
    options = ["--cruft-expiration=1700000000"] if expiration else []
    p = r.run("pack-objects", "--cruft", "--progress", *options, r.path / "cruft", data="\n")
    assert p.returncode == 0, p.stderr
    assert b"Enumerating cruft objects: 3, done." in p.stderr
    if expiration:
        assert b"Traversing cruft objects: 3, done." in p.stderr
    raw = (r.path / f"cruft-{p.stdout.decode().strip()}.mtimes").read_bytes()
    assert raw[12:-40] == struct.pack(">III", 1800000000, 1800000000, 1800000000)
    assert raw[-20:] == digest(raw[:-20])


def test_path_walk_skips_excluded_boundary_objects_in_complete_pack(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(3)
    expected = object_ids(r) - set(r.text("rev-list", "--objects", "--no-object-names", commits[0]).splitlines())
    p = r.run("-c", "pack.allowPackReuse=true", "pack-objects", "--revs", "--stdout", "--path-walk",
              "--no-sparse", "--no-use-bitmap-index", data=f"HEAD\n^{commits[0]}\n")
    assert p.returncode == 0, p.stderr
    assert p.stderr == b""
    assert_transfer(tmp_path, p.stdout, expected)


def test_path_walk_falls_back_for_noncone_sparse_patterns(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    patterns = r.blob(b"dir/data.txt\n")
    filtered = f"--filter=sparse:oid={patterns}"
    expected = set(r.text("rev-list", "--objects", "--no-object-names", filtered, "HEAD").splitlines())
    p = r.run("pack-objects", "--all", "--stdout", "--path-walk", filtered)
    assert p.returncode == 0, p.stderr
    assert b"warning: sparse filter is not cone-mode compatible\n" in p.stderr
    assert b"warning: failed to pack objects via path-walk\n" in p.stderr
    assert_transfer(tmp_path, p.stdout, expected)


@pytest.mark.parametrize("config", ["12" * 20 + ":" + "34" * 20 + " https://example.invalid/pack",
                                    "12" * 20 + " " + "34" * 20 + ":https://example.invalid/pack"])
def test_pack_uri_configuration_requires_both_spaces(tmp_path, config):
    r = Repo(tmp_path / "repo")
    p = r.run("-c", "uploadpack.blobpackfileuri=" + config, "pack-objects", "--stdout")
    assert p.returncode == 128
    assert p.stderr == ("fatal: value of uploadpack.blobpackfileuri must be of the form "
                        f"'<object-hash> <pack-hash> <uri>' (got '{config}')\n").encode()
