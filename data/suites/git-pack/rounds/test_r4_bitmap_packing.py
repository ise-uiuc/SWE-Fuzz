import struct

import pytest

from test_r1_pack_cli import Repo, digest, make_pack


def object_ids(r):
    return {line.split()[0] for line in r.text("rev-list", "--objects", "HEAD").splitlines()}


def assert_transfer(tmp_path, data, expected):
    assert data[:4] == b"PACK"
    assert struct.unpack_from(">I", data, 8)[0] == len(expected)
    assert data[-20:] == digest(data[:-20])
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", "--fsck-objects", data=data)
    assert set(target.text("cat-file", "--batch-all-objects", "--batch-check=%(objectname)").splitlines()) == expected


@pytest.mark.parametrize("mode", ["honor", "keep", "incremental", "disk"])
def test_bitmap_packing_respects_kept_and_already_packed_objects(tmp_path, mode):
    r = Repo(tmp_path / "repo")
    r.history(3)
    old_ids = object_ids(r)
    old_pack = r.pack()
    r.git("prune-packed")
    r.history(1, 3)
    all_ids = object_ids(r)
    r.pack(None, "--write-bitmap-index")
    r.git("prune-packed")
    old_pack.with_suffix(".keep").write_text("keep the old history\n")
    opts = {"honor": ["--honor-pack-keep"], "keep": [f"--keep-pack={old_pack.name}"],
            "incremental": ["--incremental"], "disk": []}[mode]
    args = ["pack-objects", "--all", "--use-bitmap-index", *opts]
    if mode == "disk":
        prefix = r.path / "output"
        checksum = r.text(*args, prefix)
        data = (r.path / f"output-{checksum}.pack").read_bytes()
        expected = all_ids
    else:
        data = r.git(*args, "--stdout")
        expected = set() if mode == "incremental" else all_ids - old_ids
    assert_transfer(tmp_path, data, expected)


@pytest.mark.parametrize("packed_alternate", [False, True])
@pytest.mark.parametrize("bitmap", [False, True])
def test_local_packing_excludes_duplicate_objects_in_alternate(tmp_path, packed_alternate, bitmap):
    base = Repo(tmp_path / "base")
    commits = base.history(3)
    base_ids = object_ids(base)
    if packed_alternate:
        base.git("repack", "-a", "-d", "-b", "-q")
    r = Repo(tmp_path / "repo")
    (r.path / ".git/objects/info/alternates").write_text(str(base.path / ".git/objects") + "\n")
    r.git("update-ref", "refs/heads/main", commits[-1])
    r.history(2, 3)
    all_ids = object_ids(r)
    # Pack reuse checks for nonlocal packs; loose alternates do not disable it.
    expected = all_ids if bitmap and not packed_alternate else all_ids - base_ids
    r.pack(None, *(["--write-bitmap-index"] if bitmap else []))
    r.git("prune-packed")
    data = r.git("pack-objects", "--all", "--stdout", "--local",
                 "--use-bitmap-index" if bitmap else "--no-use-bitmap-index")
    assert_transfer(tmp_path, data, expected)


@pytest.mark.parametrize("mode", ["shallow", "not", "blank"])
def test_pack_objects_revision_input_control_records(tmp_path, mode):
    r = Repo(tmp_path / "repo")
    commits = r.history(3)
    if mode == "shallow":
        data = f"--shallow {commits[-1]}\nHEAD\n"
        transfer = r.git("pack-objects", "--revs", "--stdout", data=data)
        target = Repo(tmp_path / "target")
        target.git("index-pack", "--stdin", data=transfer)
        assert target.git("show", f"{commits[-1]}:other.txt") == b"other 2\n"
        assert struct.unpack_from(">I", transfer, 8)[0] == 5
    else:
        data = "HEAD\n--not\nHEAD\n--not\n" if mode == "not" else "\nnot-a-revision\n"
        assert r.git("pack-objects", "--revs", "--stdout", data=data) == make_pack([])


def test_default_path_walk_when_bitmaps_are_disabled(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    expected = object_ids(r)
    data = r.git("-c", "pack.usePathWalk=true", "pack-objects", "--all", "--stdout", "--no-use-bitmap-index")
    assert_transfer(tmp_path, data, expected)
