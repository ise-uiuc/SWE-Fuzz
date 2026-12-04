import struct

import pytest

from test_r1_pack_cli import Repo, make_pack
from test_r4_bitmap_packing import assert_transfer, object_ids


@pytest.mark.parametrize("arguments", [[], ["--stdout", "output"], ["output", "extra"]])
def test_pack_objects_requires_one_output_mode(tmp_path, arguments):
    r = Repo(tmp_path / "repo")
    p = r.run("pack-objects", *arguments)
    assert p.returncode == 129
    assert p.stdout == b""
    assert p.stderr.startswith(b"usage: git pack-objects [-q | --progress | --all-progress] [--all-progress-implied]\n")


def test_pack_objects_rejects_negative_compression(tmp_path):
    r = Repo(tmp_path / "repo")
    p = r.run("pack-objects", "--stdout", "--compression=-2")
    assert p.returncode == 128
    assert p.stderr == b"fatal: bad pack compression level -2\n"


@pytest.mark.parametrize("sparse", ["0", "1"])
def test_sparse_environment_override_with_implied_all_progress(tmp_path, sparse):
    r = Repo(tmp_path / "repo")
    r.history(2)
    p = r.run("pack-objects", "--all", "--stdout", "--progress", "--all-progress-implied",
              env={"GIT_TEST_PACK_SPARSE": sparse})
    assert p.returncode == 0, p.stderr
    assert b"Writing objects: 100%" in p.stderr
    assert_transfer(tmp_path, p.stdout, object_ids(r))


@pytest.mark.parametrize("quiet", [False, True])
def test_excluding_kept_objects_disables_bitmap_writing(tmp_path, quiet):
    r = Repo(tmp_path / "repo")
    r.history(2)
    old_ids = object_ids(r)
    kept = r.pack()
    kept.with_suffix(".keep").write_text("old objects must remain in their pack\n")
    r.git("prune-packed")
    r.history(1, 2)
    expected = object_ids(r) - old_ids
    prefix = r.path / "output"
    option = "--write-bitmap-index-quiet" if quiet else "--write-bitmap-index"
    p = r.run("pack-objects", "--all", "--honor-pack-keep", option, prefix)
    assert p.returncode == 0, p.stderr
    if quiet:
        assert p.stderr == b""
    else:
        assert p.stderr == b"warning: disabling bitmap writing, as some objects are not being packed\n"
    checksum = p.stdout.decode().strip()
    pack = r.path / f"output-{checksum}.pack"
    assert not pack.with_suffix(".bitmap").exists()
    assert_transfer(tmp_path, pack.read_bytes(), expected)


def test_honor_keep_directly_excludes_the_only_packed_object(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"only a kept pack has this object\n")
    kept = r.pack([oid])
    kept.with_suffix(".keep").write_text("kept\n")
    r.git("prune-packed")
    assert r.git("pack-objects", "--stdout", "--honor-pack-keep", data=oid + "\n") == make_pack([])
    assert r.git("cat-file", "blob", oid) == b"only a kept pack has this object\n"


@pytest.mark.parametrize("contained", [False, True])
def test_pseudo_merge_bitmap_boundary_with_packed_and_loose_haves(tmp_path, contained):
    from test_r6_bitmaps import linear_import
    r = Repo(tmp_path / "repo")
    linear_import(r, 250)
    tip = r.text("rev-parse", "HEAD")
    old = r.text("rev-parse", "HEAD~170")
    root = r.text("rev-parse", "HEAD~249")
    tree = r.text("rev-parse", "HEAD^{tree}")
    for key, value in [("pattern", "refs/heads/"), ("stableThreshold", "1800000000"),
                       ("threshold", "1900000000"), ("stableSize", "2")]:
        r.git("config", f"bitmapPseudoMerge.group.{key}", value)
    r.git("repack", "-a", "-d", "-b", "-q")
    raw = next(r.packs.glob("*.bitmap")).read_bytes()
    assert struct.unpack_from(">H", raw, 6)[0] & 0x20
    side = r.text("commit-tree", tree, "-p", old, data="loose haves tip\n")
    selected = r.text("rev-parse", "HEAD~10") if contained else root
    args = ["--objects", "--no-object-names", tip, "^" + side, "^" + selected]
    # Boundary traversal may include additional shared objects, but with an
    # empty tree all reachable differences here are commits alone.
    expected = {r.text("rev-parse", f"HEAD~{i}") for i in range(10 if contained else 170)}
    p = r.run("-c", "pack.useBitmapBoundaryTraversal=true", "rev-list", "--use-bitmap-index", *args)
    assert p.returncode == 0, p.stderr
    assert set(p.stdout.decode().splitlines()) == expected
    assert p.stderr == b""


def test_preferred_bitmap_noncommit_refs_do_not_become_commit_entries(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    for kind, revision in [("blob", "HEAD:other.txt"), ("tree", "HEAD^{tree}"), ("commit", "HEAD~1")]:
        r.git("tag", "-a", f"preferred/{kind}", r.text("rev-parse", revision), "-m", kind)
    r.git("config", "pack.preferBitmapTips", "refs/tags/preferred")
    pack = r.pack(None, "--write-bitmap-index")
    assert struct.unpack_from(">I", pack.with_suffix(".bitmap").read_bytes(), 8)[0] == 2
    p = r.run("rev-list", "--test-bitmap", "preferred/commit^{commit}")
    assert p.returncode == 0, p.stderr
    assert p.stderr.endswith(b"OK!\n")
