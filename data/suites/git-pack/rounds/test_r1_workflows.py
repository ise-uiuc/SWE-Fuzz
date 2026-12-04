"""Packing workflows involving multiple packs, boundaries and commit graphs."""
import os
import random
import struct
import zlib

import pytest

from test_r1_pack_cli import Repo, blob_entry, chunks, digest, make_pack, object_header


@pytest.mark.parametrize("path_walk,threads", [(False, 3), (True, 1), (True, 4)])
def test_threaded_delta_search_and_path_walk(tmp_path, path_walk, threads):
    r = Repo(tmp_path / "repo")
    commits = r.history(24)
    r.git("config", "pack.deltaCacheSize", "1")
    r.git("config", "pack.deltaCacheLimit", "0")
    r.git("config", "core.bigFileThreshold", "20k")
    r.git("-c", "pack.windowMemory=8k", "repack", "-a", "-d", "-f", "--window=4", "--depth=3",
          f"--threads={threads}", "--path-walk" if path_walk else "--no-path-walk", "--name-hash-version=2", "-q")
    assert r.text("rev-list", "--count", "HEAD") == "24"
    pack = next(r.packs.glob("*.pack"))
    assert r.text("verify-pack", "-v", pack).endswith(f"{pack}: ok")
    r.git("fsck", "--full")
    transfer = r.git("pack-objects", "--revs", "--stdout", "--thin", "--window=4",
                     "--path-walk" if path_walk else "--no-path-walk",
                     data=f"HEAD\n^{commits[15]}\n")
    target = Repo(tmp_path / "target")
    base = r.git("pack-objects", "--revs", "--stdout", data=commits[15] + "\n")
    target.git("index-pack", "--stdin", data=base)
    target.git("index-pack", "--stdin", "--fix-thin", "--strict", data=transfer)
    assert target.text("rev-list", "--count", commits[-1]) == "24"
    assert target.git("show", f"{commits[-1]}:dir/data.txt") == r.git("show", "HEAD:dir/data.txt")


@pytest.mark.parametrize("bitmap", [False, True])
@pytest.mark.parametrize("incremental_compact", [False, True])
def test_incremental_midx_and_compaction(tmp_path, bitmap, incremental_compact):
    r = Repo(tmp_path / "repo")
    flags = ["--bitmap"] if bitmap else []
    chain = r.packs / "multi-pack-index.d/multi-pack-index-chain"
    for i in range(3):
        r.history(3, i*3)
        r.pack(None, "--unpacked")
        r.git("prune-packed")
        r.git("multi-pack-index", "write", "--incremental", *flags)
        assert len(chain.read_text().splitlines()) == i+1
        assert r.text("rev-list", "--use-bitmap-index", "--count", "HEAD") == str(3*(i+1))
        r.git("multi-pack-index", "verify")
    hashes = chain.read_text().splitlines()
    for command in ("expire", "repack"):
        p = r.run("multi-pack-index", command)
        assert p.returncode == 128
        message = (b"cannot expire packs from an incremental multi-pack-index" if command == "expire"
                   else b"cannot repack an incremental multi-pack-index")
        assert message in p.stderr
    compact_flags = ["--incremental"] if incremental_compact else []
    r.git("multi-pack-index", "compact", *compact_flags, *flags, hashes[0], hashes[-1])
    if incremental_compact:
        layers = chain.read_text().splitlines()
        assert len(layers) == 1
        midx = r.packs / f"multi-pack-index.d/multi-pack-index-{layers[0]}.midx"
    else:
        assert not chain.exists()
        midx = r.packs / "multi-pack-index"
    assert midx.read_bytes()[:5] == b"MIDX\2"
    r.git("multi-pack-index", "verify")
    assert r.text("rev-list", "--use-bitmap-index", "--count", "HEAD") == "9"
    if bitmap:
        assert b"OK!" in r.run("rev-list", "--test-bitmap", "HEAD").stderr
    assert r.git("fsck", "--full") == b""


def test_pseudo_merge_bitmaps_with_many_reference_tips(tmp_path):
    r = Repo(tmp_path / "repo")
    root = r.history(1)[0]
    tree = r.text("rev-parse", "HEAD^{tree}")
    tips = []
    for i in range(24):
        tip = r.text("commit-tree", tree, "-p", root, data=f"branch {i}\n")
        r.git("update-ref", f"refs/heads/topic/{i:02d}", tip)
        tips.append(tip)
    for key, value in [("pattern", "refs/heads/topic/"), ("stableSize", "4"),
                       ("stableThreshold", "1800000000"), ("threshold", "1900000000"),
                       ("sampleRate", "1"), ("maxMerges", "4")]:
        r.git("config", f"bitmapPseudoMerge.topics.{key}", value)
    r.git("repack", "-a", "-d", "-b", "-q")
    bitmap = next(r.packs.glob("*.bitmap"))
    assert struct.unpack_from(">H", bitmap.read_bytes(), 6)[0] & 0x20 == 0x20
    assert r.text("rev-list", "--use-bitmap-index", "--all", "--count") == "25"
    expected = set(r.text("rev-list", "--objects", "--no-object-names", "--all").splitlines())
    assert set(r.text("rev-list", "--use-bitmap-index", "--objects", "--no-object-names", "--all").splitlines()) == expected
    for boundary in ("true", "false"):
        result = r.text("-c", f"pack.useBitmapBoundaryTraversal={boundary}", "rev-list",
                        "--use-bitmap-index", "--count", "--all", f"^{tips[3]}")
        assert result == "23"
    r.git("repack", "-a", "-d", "-b", "-q")
    assert r.text("rev-list", "--use-bitmap-index", "--all", "--count") == "25"
    assert r.git("fsck", "--full") == b""


@pytest.mark.parametrize("follow", [False, True])
def test_stdin_packs_exclude_and_follow(tmp_path, follow):
    r = Repo(tmp_path / "repo")
    commits = r.history(4)
    first = r.pack()
    r.git("prune-packed")
    r.history(3, 4)
    second = r.pack(None, "--unpacked")
    r.git("prune-packed")
    prefix = r.path / "result"
    mode = "--stdin-packs=follow" if follow else "--stdin-packs"
    exclusion = "!" if follow else "^"
    checksum = r.text("pack-objects", mode, str(prefix),
                      data=f"\n{second.name}\n{second.name}\n{exclusion}{first.name}\n")
    result = r.path / f"result-{checksum}.pack"
    assert r.text("verify-pack", "-v", result).endswith(f"{result}: ok")
    actual = {s.split()[0] for s in r.text("verify-pack", "-v", result).splitlines() if len(s.split()[0]) == 40}
    expected = {s.split()[0] for s in r.text("verify-pack", "-v", second).splitlines() if len(s.split()[0]) == 40}
    assert actual == expected
    assert commits[-1] not in actual
    p = r.run("pack-objects", mode, str(prefix), data="missing.pack\n")
    assert p.returncode == 128
    assert b"could not find pack 'missing.pack'" in p.stderr


def test_kept_packs_unreachable_loosen_and_geometric(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(3)
    orphan = r.blob(b"unreachable but kept\n")
    first = r.pack([orphan])
    first.with_suffix(".keep").write_text("keep orphan\n")
    r.git("prune-packed")
    r.git("repack", "-a", "-d", "-q")
    assert first.exists()
    assert r.git("cat-file", "blob", orphan) == b"unreachable but kept\n"
    first.with_suffix(".keep").unlink()
    r.git("repack", "-A", "-d", "-q")
    assert not first.exists()
    loose = r.path / ".git/objects" / orphan[:2] / orphan[2:]
    assert loose.exists()
    for i in range(3, 6):
        r.history(1, i)
        r.pack(None, "--unpacked")
        r.git("prune-packed")
    r.git("repack", "--geometric=2", "--write-midx", "-d", "-q")
    r.git("multi-pack-index", "verify")
    assert r.text("rev-list", "--count", "HEAD") == "6"
    assert r.git("cat-file", "blob", orphan) == b"unreachable but kept\n"


def test_alternates_and_shallow_packing(tmp_path):
    base = Repo(tmp_path / "base")
    commits = base.history(8)
    base.git("repack", "-a", "-d", "-b", "-q")
    borrower = Repo(tmp_path / "borrower")
    alternates = borrower.path / ".git/objects/info/alternates"
    alternates.write_text(str(base.path / ".git/objects") + "\n")
    borrower.git("update-ref", "refs/heads/main", commits[-1])
    borrower.git("repack", "-a", "-l", "-q")
    assert list(borrower.packs.glob("*.pack")) == []
    assert borrower.text("rev-list", "--count", "HEAD") == "8"
    borrower.git("commit-graph", "write", "--reachable", "--changed-paths")
    borrower.git("commit-graph", "verify")
    shallow = tmp_path / "shallow"
    base.git("clone", "-q", "--depth=3", base.path.as_uri(), shallow)
    assert base.text("-C", shallow, "rev-list", "--count", "HEAD") == "3"
    base.git("-C", shallow, "repack", "-a", "-d", "--path-walk", "-q")
    assert base.text("-C", shallow, "rev-list", "--count", "HEAD") == "3"
    base.git("-C", shallow, "commit-graph", "write", "--reachable")
    assert not (shallow / ".git/objects/info/commit-graph").exists()
    base.git("-C", shallow, "fsck", "--full")


def test_commit_graph_inputs_append_and_disabled(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(4)
    pack = r.pack()
    r.git("commit-graph", "write", "--stdin-packs", data=pack.with_suffix(".idx").name + "\n")
    r.git("commit-graph", "verify")
    graph = r.path / ".git/objects/info/commit-graph"
    assert graph.read_bytes()[:4] == b"CGPH"
    r.history(2, 4)
    head = r.text("rev-parse", "HEAD")
    r.git("commit-graph", "write", "--append", "--stdin-commits", "--changed-paths", data=f"{head}\n{head}\n")
    r.git("commit-graph", "verify")
    assert r.text("rev-list", "--count", "HEAD") == "6"
    r.git("commit-graph", "write", "--reachable", "--split", "--size-multiple=2", "--max-commits=2")
    r.git("commit-graph", "verify")
    p = r.run("-c", "core.commitGraph=false", "commit-graph", "write", "--reachable")
    assert p.returncode == 0
    assert b"'core.commitGraph' is disabled" in p.stderr
    p = r.run("-c", "commitGraph.changedPathsVersion=3", "commit-graph", "write", "--reachable", "--changed-paths")
    assert p.returncode == 0
    assert b"'commitGraph.changedPathsVersion' (3) is not supported" in p.stderr
    p = r.run("commit-graph", "write", "--stdin-packs", data="missing.idx\n")
    assert p.returncode == 1
    assert b"error adding pack" in p.stderr


@pytest.mark.parametrize("opts,message", [
    (["--stdout", "--max-pack-size=1m"], "--max-pack-size cannot be used to build a pack for transfer"),
    (["--thin", "result"], "--thin cannot be used to build an indexable pack"),
    (["--stdin-packs", "--all", "result"], "cannot use internal rev list with --stdin-packs"),
    (["--cruft", "--all", "result"], "cannot use internal rev list with --cruft"),
    (["--stdout", "--compression=12"], "bad pack compression level 12"),
    (["--stdout", "--name-hash-version=3"], "invalid --name-hash-version option: 3"),
    (["--stdout", "--missing=oops"], "invalid value for '--missing': 'oops'"),
    (["--stdout", "--index-version=3"], "unsupported index version 3"),
])
def test_pack_objects_invalid_options(tmp_path, opts, message):
    r = Repo(tmp_path / "repo")
    p = r.run("pack-objects", *opts)
    assert p.returncode == 128
    assert message.encode() in p.stderr
