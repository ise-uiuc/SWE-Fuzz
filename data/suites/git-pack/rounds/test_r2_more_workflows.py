import os
import random
import struct

import pytest

from test_r1_pack_cli import Repo, chunks, digest, make_pack, blob_entry
from test_r1_advanced import overwrite
from test_r1_formats import rehash


@pytest.mark.parametrize("split_base", [False, True])
@pytest.mark.parametrize("strategy", ["no-merge", "merge"])
def test_graph_chain_with_alternate_object_store(tmp_path, split_base, strategy):
    base = Repo(tmp_path / "base")
    commits = base.history(4)
    base.git("commit-graph", "write", "--reachable", "--changed-paths",
             *(["--split=no-merge"] if split_base else []))
    r = Repo(tmp_path / "borrower")
    (r.path / ".git/objects/info/alternates").write_text(str(base.path / ".git/objects") + "\n")
    tree = base.text("rev-parse", "HEAD^{tree}")
    parent = commits[-1]
    for i in range(2):
        parent = r.text("commit-tree", tree, "-p", parent, data=f"borrower {i}\n")
    r.git("update-ref", "refs/heads/main", parent)
    r.git("commit-graph", "write", "--reachable", "--changed-paths",
          "--split=no-merge" if strategy == "no-merge" else "--split")
    assert r.text("rev-list", "--count", "HEAD") == "6"
    r.git("commit-graph", "verify", "--progress")
    assert r.git("log", "--format=%H", "HEAD") == r.git("-c", "core.commitGraph=false", "log", "--format=%H", "HEAD")
    r.git("commit-graph", "write", "--reachable", "--split=replace", "--changed-paths")
    directory = r.path / ".git/objects/info/commit-graphs"
    chain = directory / "commit-graph-chain"
    ids = chain.read_text().splitlines()
    assert len(ids) == 1
    raw = (directory / f"graph-{ids[0]}.graph").read_bytes()
    assert (chunks(raw)[b"OIDL"][1]-chunks(raw)[b"OIDL"][0]) // 20 == 6
    r.git("commit-graph", "verify")


@pytest.mark.parametrize("bloom", [False, True])
def test_commit_writes_graph_via_environment_setting(tmp_path, bloom):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.git("commit", "--allow-empty", "-q", "-m", "automatic graph",
          env={"GIT_TEST_COMMIT_GRAPH": "1", "GIT_TEST_COMMIT_GRAPH_CHANGED_PATHS": str(int(bloom))})
    raw = (r.path / ".git/objects/info/commit-graph").read_bytes()
    assert (b"BIDX" in chunks(raw)) == bloom
    assert (chunks(raw)[b"OIDL"][1]-chunks(raw)[b"OIDL"][0]) // 20 == 3
    r.git("commit-graph", "verify")


@pytest.mark.parametrize("pack_kept", [False, True])
def test_midx_repack_kept_and_cruft_pack_selection(tmp_path, pack_kept):
    r = Repo(tmp_path / "repo")
    r.history(2)
    orphan = r.blob(b"midx cruft excluded from repack\n")
    r.git("repack", "-a", "-d", "--cruft", "-q")
    cruft = next(r.packs.glob("*.mtimes")).with_suffix(".pack")
    ordinary = next(p for p in r.packs.glob("*.pack") if p != cruft)
    ordinary.with_suffix(".keep").write_text("held\n")
    r.history(2, 2)
    r.pack(None, "--unpacked")
    r.git("prune-packed")
    r.history(2, 4)
    r.pack(None, "--unpacked")
    r.git("multi-pack-index", "write")
    r.git("config", "repack.packKeptObjects", str(pack_kept).lower())
    r.git("config", "repack.useDeltaBaseOffset", "false")
    r.git("config", "repack.useDeltaIslands", "true")
    r.git("multi-pack-index", "repack", "--batch-size=10000000", "--progress")
    r.git("multi-pack-index", "expire", "--progress")
    assert ordinary.exists()
    assert cruft.exists()
    assert len(list(r.packs.glob("*.pack"))) == 3
    assert r.git("cat-file", "blob", orphan) == b"midx cruft excluded from repack\n"
    assert r.text("rev-list", "--count", "HEAD") == "6"
    r.git("multi-pack-index", "verify")


@pytest.mark.parametrize("ofs", [False, True])
def test_bitmap_pack_reuse_converts_offset_delta_for_transfer(tmp_path, ofs):
    r = Repo(tmp_path / "repo")
    commits = r.history(20)
    r.git("repack", "-a", "-d", "-b", "-q")
    for index, revs in enumerate(("HEAD\n", f"HEAD\n^{commits[5]}\n")):
        transfer = r.git("pack-objects", "--stdout", "--revs", "--use-bitmap-index",
                         "--delta-base-offset" if ofs else "--no-delta-base-offset", data=revs)
        target = Repo(tmp_path / f"target{index}")
        target.git("index-pack", "--stdin", "--strict" if index == 0 else "--fsck-objects", data=transfer)
        assert target.git("show", f"{commits[-1]}:dir/data.txt") == (r.path / "dir/data.txt").read_bytes()
        pack = next(target.packs.glob("*.pack"))
        assert "chain length" in target.text("verify-pack", "-v", pack)


def test_pseudo_merges_with_overlapping_groups_and_loose_merge(tmp_path):
    r = Repo(tmp_path / "repo")
    root = r.history(1)[0]
    tree = r.text("rev-parse", "HEAD^{tree}")
    tips = []
    for i in range(16):
        tip = r.text("commit-tree", tree, "-p", root, data=f"topic {i}\n")
        r.git("update-ref", f"refs/heads/topic/{i:02d}", tip)
        r.git("update-ref", f"refs/tags/topic/{i:02d}", tip)
        tips.append(tip)
    for group, pattern in [("heads", "refs/heads/topic/"), ("tags", "refs/tags/topic/")]:
        for key, value in [("pattern", pattern), ("stableSize", "4"), ("stableThreshold", "1800000000"),
                           ("threshold", "1900000000"), ("sampleRate", "1"), ("maxMerges", "4")]:
            r.git("config", f"bitmapPseudoMerge.{group}.{key}", value)
    r.git("repack", "-a", "-d", "-b", "-q")
    raw = next(r.packs.glob("*.bitmap")).read_bytes()
    assert struct.unpack_from(">H", raw, 6)[0] & 0x20
    parents = [arg for tip in tips for arg in ("-p", tip)]
    merge = r.text("commit-tree", tree, *parents, data="merge all topics\n")
    r.git("update-ref", "refs/heads/main", merge)
    assert r.text("rev-list", "--count", "--use-bitmap-index", "HEAD") == "18"
    expected = set(r.text("rev-list", "--objects", "--no-object-names", "HEAD").splitlines())
    assert set(r.text("rev-list", "--objects", "--no-object-names", "--use-bitmap-index", "HEAD").splitlines()) == expected
    r.git("repack", "-a", "-d", "-b", "-q")
    assert r.text("rev-list", "--count", "--all", "--use-bitmap-index") == "18"


@pytest.mark.parametrize("feature", ["pack.usePathWalk=true", "feature.experimental=true"])
def test_default_path_walk_configuration_and_bitmap_name_hash(tmp_path, feature):
    r = Repo(tmp_path / "repo")
    r.history(5)
    r.git("config", "pack.preferBitmapTips", "refs/heads")
    p = r.run("-c", feature, "pack-objects", "--all", "--name-hash-version=2", "--write-bitmap-index",
              "--progress", r.path / "default-path")
    assert p.returncode == 0, p.stderr
    assert b"--write-bitmap-index requires --name-hash-version=1" in p.stderr
    pack = r.path / f"default-path-{p.stdout.decode().strip()}.pack"
    assert pack.with_suffix(".bitmap").read_bytes()[:6] == b"BITM\0\1"
    assert r.text("verify-pack", "-v", pack).endswith(f"{pack}: ok")


@pytest.mark.parametrize("command,message,code", [
    ("midx", b"unable to create leading directories", 128),
    ("graph", b"unable to create leading directories", 1),
])
def test_metadata_write_blocked_by_file_in_directory_path(tmp_path, command, message, code):
    r = Repo(tmp_path / "repo")
    r.history(1)
    r.pack()
    if command == "midx":
        (r.packs / "multi-pack-index.d").write_text("blocking directory\n")
        args = ["multi-pack-index", "write", "--incremental"]
    else:
        (r.path / ".git/objects/info/commit-graphs").write_text("blocking directory\n")
        args = ["commit-graph", "write", "--reachable", "--split"]
    p = r.run(*args)
    assert p.returncode == code
    assert message in p.stderr
