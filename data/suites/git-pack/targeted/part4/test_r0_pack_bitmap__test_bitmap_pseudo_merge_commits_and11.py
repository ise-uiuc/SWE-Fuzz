"""Bitmap edge cases exercised by real Git command-line invocations."""
import struct

import pytest

from test_r1_pack_cli import Repo, digest
from test_r2_deltas import chain_pack


def bitmap_repo(tmp_path):
    repo = Repo(tmp_path / "repo")
    repo.history(2)
    repo.git("repack", "-a", "-d", "-b", "-q")
    return repo


def test_bitmap_disk_usage_ignores_filtered_loose_blobs(tmp_path):
    repo = bitmap_repo(tmp_path)
    repo.history(1, 2)
    args = ("--objects", "--filter=blob:none", "--disk-usage", "HEAD")
    expected = repo.git("rev-list", *args)
    actual = repo.git("rev-list", "--use-bitmap-index", *args)
    assert actual == expected
    assert int(actual) > 0
    full = repo.git("rev-list", "--use-bitmap-index", "--objects", "--disk-usage", "HEAD")
    assert int(full) > int(actual)


def test_bitmap_disk_usage_reports_missing_loose_blob(tmp_path):
    repo = bitmap_repo(tmp_path)
    missing = repo.blob(b"a blob removed after its tree was written\n")
    tree = repo.text("mktree", data=f"100644 blob {missing}\tmissing.txt\n")
    tip = repo.text("commit-tree", tree, "-p", "HEAD", data="missing blob tip\n")
    repo.git("update-ref", "refs/heads/main", tip)
    (repo.path / ".git/objects" / missing[:2] / missing[2:]).unlink()
    result = repo.run("rev-list", "--use-bitmap-index", "--objects", "--disk-usage", "HEAD")
    assert result.returncode == 128
    assert result.stdout == b""
    assert result.stderr.endswith(f"fatal: unable to get disk usage of '{missing}'\n".encode())


@pytest.mark.parametrize("boundary", ["false", "true"])
def test_bitmap_disk_usage_excludes_loose_receiver_history(tmp_path, boundary):
    repo = bitmap_repo(tmp_path)
    tree = repo.text("rev-parse", "HEAD^{tree}")
    for i in range(2):
        tip = repo.text("commit-tree", tree, "-p", "HEAD", data=f"unchanged tree {i}\n")
        repo.git("update-ref", "refs/heads/main", tip)
    args = ("--objects", "--disk-usage", "HEAD", "^HEAD~1", "^HEAD~2")
    expected = repo.git("rev-list", *args)
    result = repo.run("-c", f"pack.useBitmapBoundaryTraversal={boundary}",
                      "rev-list", "--use-bitmap-index", *args)
    assert result.returncode == 0, result.stderr
    assert result.stderr == b""
    assert result.stdout == expected
    loose_tip = repo.path / ".git/objects" / tip[:2] / tip[2:]
    assert int(result.stdout) == loose_tip.stat().st_size


@pytest.mark.parametrize("have_other_root", [False, True])
def test_bitmap_thin_pack_expands_delta_base_outside_receiver_history(tmp_path, have_other_root):
    repo = Repo(tmp_path / "repo")
    raw, oids, values = chain_pack(3)
    repo.git("index-pack", "--stdin", data=raw)
    # Only the final blob is reachable. Its packed delta base exists locally,
    # but is neither sent explicitly nor reachable from the receiver's refs.
    tree = repo.text("mktree", data=f"100644 blob {oids[-1]}\tfile\n")
    tip = repo.text("commit-tree", tree, data="wanted history\n")
    repo.git("update-ref", "refs/heads/main", tip)
    empty = repo.text("mktree", data="")
    other = repo.text("commit-tree", empty, data="unrelated receiver history\n")
    repo.git("update-ref", "refs/heads/other", other)
    repo.pack(None, "--window=0")
    repo.git("prune-packed")
    repo.git("multi-pack-index", "write", "--bitmap")
    revisions = f"{tip}\n" + (f"^{other}\n" if have_other_root else "")
    result = repo.run("-c", "pack.allowPackReuse=false", "pack-objects",
                      "--stdout", "--revs", "--thin", "--use-bitmap-index",
                      "--window=0", data=revisions)
    assert result.returncode == 0, result.stderr
    assert result.stderr == b""
    assert struct.unpack_from(">4sII", result.stdout) == (b"PACK", 2, 3)
    assert result.stdout[-20:] == digest(result.stdout[:-20])
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", "--strict", data=result.stdout)
    assert target.git("cat-file", "blob", oids[-1]) == values[-1]
    assert target.git("rev-list", "--count", tip) == b"1\n"
