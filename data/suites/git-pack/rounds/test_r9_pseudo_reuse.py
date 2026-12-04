import struct

import pytest

from test_r1_pack_cli import Repo


@pytest.mark.parametrize("change", ["enable", "regroup", "new-parent"])
def test_pseudo_merge_repacking_builds_groups_unavailable_in_old_bitmap(tmp_path, change):
    r = Repo(tmp_path / "repo")
    root = r.history(1)[0]
    tree = r.text("rev-parse", "HEAD^{tree}")
    tips = []
    for i in range(6):
        tip = r.text("commit-tree", tree, "-p", root, data=f"topic {i}\n")
        r.git("update-ref", f"refs/heads/topic/{i:02d}", tip)
        tips.append(tip)
    for key, value in [("pattern", "refs/heads/topic/"), ("stableThreshold", "1800000000"),
                       ("threshold", "1900000000"), ("stableSize", "2")]:
        r.git("config", f"bitmapPseudoMerge.group.{key}", value)
    if change == "enable":
        r.git("config", "bitmapPseudoMerge.group.pattern", "refs/heads/absent/")
    r.git("repack", "-a", "-d", "-b", "-q")
    old = next(r.packs.glob("*.bitmap")).read_bytes()
    assert bool(struct.unpack_from(">H", old, 6)[0] & 0x20) == (change != "enable")
    r.git("config", "bitmapPseudoMerge.group.pattern", "refs/heads/topic/")
    if change == "regroup":
        r.git("config", "bitmapPseudoMerge.group.stableSize", "3")
    if change == "new-parent":
        tip = r.text("commit-tree", tree, "-p", root, data="a topic absent from the old bitmap\n")
        r.git("update-ref", "refs/heads/topic/06", tip)
        tips.append(tip)
    p = r.run("repack", "-a", "-d", "-b", "-q")
    assert p.returncode == 0, p.stderr
    assert p.stderr == b""
    raw = next(r.packs.glob("*.bitmap")).read_bytes()
    assert struct.unpack_from(">H", raw, 6)[0] & 0x20
    assert r.git("rev-list", "--use-bitmap-index", "--all", "--count") == f"{1 + len(tips)}\n".encode()
    assert r.git("fsck", "--full", "--strict") == b""
