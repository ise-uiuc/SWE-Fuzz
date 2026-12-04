import struct

import pytest

from test_r1_pack_cli import Repo, chunks
from test_r1_advanced import overwrite
from test_r1_formats import rehash
from test_r2_bitmaps import bitmap_parts


def shared_tree_repo(tmp_path):
    r = Repo(tmp_path / "repo")
    blob = r.blob(b"shared subtree contents\n")
    leaf = r.text("mktree", data=f"100644 blob {blob}\tdata\n")
    middle = r.text("mktree", data=f"040000 tree {leaf}\tnested\n")
    root = r.text("mktree", data=(f"040000 tree {middle}\tfirst\n"
                                f"160000 commit {'12'*20}\tgitlink\n"
                                f"040000 tree {middle}\tsecond\n"))
    parent = r.text("commit-tree", root, data="parent with shared subtrees\n")
    commit = r.text("commit-tree", root, "-p", parent, data="child with same tree\n")
    r.git("update-ref", "refs/heads/main", commit)
    return r, {"blob": blob, "leaf": leaf, "middle": middle, "root": root, "parent": parent, "tip": commit}


def test_bitmap_shared_subtrees_and_gitlinks(tmp_path):
    r, objects = shared_tree_repo(tmp_path)
    r.git("repack", "-a", "-d", "-b", "-q")
    expected = set(objects.values())
    actual = set(r.text("rev-list", "--use-bitmap-index", "--objects", "--no-object-names", "HEAD").splitlines())
    assert actual == expected
    assert r.text("rev-list", "--use-bitmap-index", "--objects", "--count", "HEAD") == "6"
    p = r.run("rev-list", "--test-bitmap", "HEAD")
    assert p.returncode == 0, p.stderr
    assert p.stderr.endswith(b"OK!\n")


@pytest.mark.parametrize("missing", ["blob", "leaf", "middle", "root", "parent"])
def test_midx_bitmap_requires_each_part_of_reachable_closure(tmp_path, missing):
    r, objects = shared_tree_repo(tmp_path)
    selected = [oid for kind, oid in objects.items() if kind != missing]
    pack = r.pack(selected, "--window=0")
    r.pack([objects[missing]], "--window=0")
    p = r.run("multi-pack-index", "write", "--stdin-packs", "--bitmap", data=pack.with_suffix(".idx").name + "\n")
    assert p.returncode == 255
    assert b"Packfile doesn't have full closure" in p.stderr
    assert b"could not write multi-pack bitmap" in p.stderr
    assert not (r.packs / "multi-pack-index").exists()


@pytest.mark.parametrize("midx", [False, True])
def test_bitmap_rejects_short_sequential_entry_header(tmp_path, midx):
    r = Repo(tmp_path / "repo")
    r.history(3)
    r.git("config", "pack.writeBitmapLookupTable", "false")
    r.git("config", "pack.writeBitmapHashCache", "false")
    r.git("repack", "-a", "-d", "-b", "-q")
    if midx:
        r.git("multi-pack-index", "write", "--bitmap")
        file = next(r.packs.glob("multi-pack-index-*.bitmap"))
    else:
        file = next(r.packs.glob("pack-*.bitmap"))
    raw = bytearray(file.read_bytes())
    # MIDX writing has its own hash-cache configuration. Clear the flag
    # so the truncated entry is the first check after loading type bitmaps.
    struct.pack_into(">H", raw, 6, 1)
    _, start = bitmap_parts(raw)
    overwrite(file, raw[:start+4])
    p = r.run("rev-list", "--test-bitmap", "HEAD")
    assert p.returncode == 128
    assert b"corrupt ewah bitmap: truncated header for entry 0" in p.stderr
    assert b"failed to load bitmap indexes" in p.stderr


@pytest.mark.parametrize("disabled", ["GIT_TEST_READ_COMMIT_TABLE", "GIT_TEST_USE_PSEUDO_MERGES"])
def test_bitmap_optional_extensions_can_be_disabled(tmp_path, disabled):
    r = Repo(tmp_path / "repo")
    r.history(4)
    for key, value in [("pattern", "refs/heads/"), ("stableThreshold", "1800000000"),
                       ("threshold", "1900000000"), ("stableSize", "2")]:
        r.git("config", f"bitmapPseudoMerge.group.{key}", value)
    r.git("config", "pack.writeBitmapLookupTable", "true")
    r.git("repack", "-a", "-d", "-b", "-q")
    raw = next(r.packs.glob("*.bitmap")).read_bytes()
    assert struct.unpack_from(">H", raw, 6)[0] & 0x30 == 0x30
    p = r.run("rev-list", "--test-bitmap", "HEAD", env={disabled: "0"})
    assert p.returncode == 0, p.stderr
    assert p.stderr.endswith(b"OK!\n")
    assert r.git("rev-list", "--use-bitmap-index", "--count", "HEAD", env={disabled: "0"}) == b"4\n"


def test_preferred_bitmap_prefix_without_trailing_slash(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(3)
    r.git("update-ref", "refs/heads/preferred/topic", commits[1])
    r.git("config", "pack.preferBitmapTips", "refs/heads/preferred")
    r.git("repack", "-a", "-d", "-b", "-q")
    p = r.run("rev-list", "--test-bitmap", "preferred/topic")
    assert p.returncode == 0, p.stderr
    assert p.stderr.endswith(b"OK!\n")
