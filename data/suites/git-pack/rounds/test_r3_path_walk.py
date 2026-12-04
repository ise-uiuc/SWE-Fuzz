import struct

import pytest

from test_r1_pack_cli import Repo, make_pack, digest


@pytest.mark.parametrize("setting,threads", [("config", 1), ("environment", 4)])
def test_default_path_walk_packs_many_independent_paths(tmp_path, setting, threads):
    r = Repo(tmp_path / "repo")
    for version in range(6):
        for i in range(48):
            (r.path / f"file{i:03d}.txt").write_text(
                "".join(f"path {i} line {j}: abcdefghijklmnopqrstuvwxyz\n" for j in range(180))
                + f"version {version}\n")
        r.git("add", ".")
        r.git("commit", "-q", "-m", f"paths version {version}")
    args = ["-c", "pack.useBitmaps=false"]
    env = {"GIT_TEST_NO_WRITE_REV_INDEX": "1", "GIT_TEST_NAME_HASH_VERSION": "2"}
    if setting == "config":
        args += ["-c", "pack.usePathWalk=true"]
    else:
        env["GIT_TEST_PACK_PATH_WALK"] = "1"
    p = r.run(*args, "pack-objects", "--revs", "--all", "--window=3", f"--threads={threads}",
              "--progress", "--all-progress", r.packs / "pack", env=env)
    assert p.returncode == 0, p.stderr
    if threads > 1:
        assert b"Path-based delta compression using up to 4 threads" in p.stderr
    pack = r.packs / f"pack-{p.stdout.decode().strip()}.pack"
    assert not pack.with_suffix(".rev").exists()
    assert pack.read_bytes()[-20:] == digest(pack.read_bytes()[:-20])
    r.git("prune-packed")
    assert r.text("rev-list", "--count", "HEAD") == "6"
    assert r.git("show", "HEAD:file047.txt") == (r.path / "file047.txt").read_bytes()
    assert "chain length =" in r.text("verify-pack", "-v", pack)
    assert r.git("fsck", "--full") == b""


@pytest.mark.parametrize("window", [0, 3])
def test_path_walk_empty_revision_range_writes_empty_pack(tmp_path, window):
    r = Repo(tmp_path / "repo")
    r.history(2)
    result = r.git("pack-objects", "--revs", "--path-walk", "--stdout", "--no-use-bitmap-index",
                   "--no-sparse", f"--window={window}", data="HEAD\n^HEAD\n")
    assert result == make_pack([])


def test_path_walk_allow_missing_blob_preserves_available_objects(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(4)
    expected = {line.split()[0] for line in r.text("rev-list", "--objects", "HEAD").splitlines()}
    missing = r.text("rev-parse", "HEAD:dir/data.txt")
    (r.path / ".git/objects" / missing[:2] / missing[2:]).unlink()
    transfer = r.git("pack-objects", "--revs", "--path-walk", "--stdout", "--no-use-bitmap-index",
                     "--missing=allow-any", data="HEAD\n")
    assert struct.unpack_from(">I", transfer, 8)[0] == len(expected) - 1
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", "--fsck-objects", data=transfer)
    actual = set(target.text("cat-file", "--batch-all-objects", "--batch-check=%(objectname)").splitlines())
    assert actual == expected - {missing}
    assert target.text("rev-list", "--count", r.text("rev-parse", "HEAD")) == "4"
    assert target.git("cat-file", "--batch-check", data=missing + "\n") == f"{missing} missing\n".encode()


def test_thin_path_walk_delta_islands_with_boundary_commits(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(6)
    r.git("config", "pack.island", "refs/heads/(.*)")
    transfer = r.git("pack-objects", "--revs", "--thin", "--stdout", "--path-walk", "--no-sparse",
                     "--no-use-bitmap-index", "--delta-islands", data=f"HEAD\n^{commits[2]}\n")
    base = r.git("pack-objects", "--revs", "--stdout", data=commits[2] + "\n")
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", "--strict", data=base)
    target.git("index-pack", "--stdin", "--fix-thin", "--strict", data=transfer)
    assert target.text("rev-list", "--count", commits[-1]) == "6"
    assert target.git("show", f"{commits[-1]}:dir/data.txt") == (r.path / "dir/data.txt").read_bytes()
