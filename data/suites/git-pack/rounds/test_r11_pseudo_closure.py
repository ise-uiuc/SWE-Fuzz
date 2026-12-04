import struct

import pytest

from test_r1_pack_cli import Repo


@pytest.mark.parametrize("missing", ["tip", "ancestor", "tree"])
def test_pseudo_merge_bitmap_requires_its_own_full_closure(tmp_path, missing):
    r = Repo(tmp_path / "repo")
    root = r.history(1)[0]
    tree = r.text("rev-parse", "HEAD^{tree}")
    intermediate = r.text("commit-tree", tree, "-p", root, data="pseudo merge ancestor\n")
    tips = []
    for i in range(3):
        tip = r.text("commit-tree", tree, "-p", intermediate, data=f"pseudo tip {i}\n")
        r.git("update-ref", f"refs/heads/topic/{i}", tip)
        tips.append(tip)
    omit = {"tip": tips[0], "ancestor": intermediate, "tree": tree}[missing]
    objects = r.text("rev-list", "--objects", "--no-object-names", "--all").splitlines()
    r.pack([oid for oid in objects if oid != omit], "--window=0")
    for key, value in [("pattern", "refs/heads/topic/"), ("stableThreshold", "1800000000"),
                       ("threshold", "1900000000"), ("stableSize", "3")]:
        r.git("config", f"bitmapPseudoMerge.group.{key}", value)
    # No ordinary selected commits; only pseudo-merges require this closure.
    snapshot = r.path / "snapshot"
    snapshot.write_bytes(b"")
    p = r.run("multi-pack-index", "write", "--bitmap", f"--refs-snapshot={snapshot}")
    if missing == "tip":
        # Unpacked tips are excluded from pseudo-merge selection, and can
        # still be walked as extended objects when requested by a reader.
        assert p.returncode == 0, p.stderr
        assert p.stdout == p.stderr == b""
        bitmap = next(r.packs.glob("multi-pack-index-*.bitmap")).read_bytes()
        assert struct.unpack_from(">H", bitmap, 6)[0] & 0x20
        assert r.git("rev-list", "--use-bitmap-index", "--all", "--count") == b"5\n"
        return
    assert p.returncode == 255
    assert p.stdout == b""
    assert (f"warning: Failed to write bitmap index. Packfile doesn't have full closure "
            f"(object {omit} is missing)\n").encode() in p.stderr
    assert p.stderr.endswith(b"error: could not write multi-pack bitmap\n")
    assert not (r.packs / "multi-pack-index").exists()
    assert not list(r.packs.glob("multi-pack-index-*.bitmap"))


def test_bitmap_selection_prefers_merge_in_old_history_window(tmp_path):
    r = Repo(tmp_path / "repo")
    data = bytearray()
    for i in range(250):
        message = f"bitmap merge preference {i}\n".encode()
        data += (f"commit refs/heads/main\nmark :{i + 1}\n"
                 f"committer Pack Tester <pack@example.com> {1700000000 + i} +0000\n"
                 f"data {len(message)}\n").encode() + message
        if i:
            data += f"from :{i}\n".encode()
        if i == 130:
            data += b"merge :1\n"
        data += b"\n"
    r.git("fast-import", "--quiet", data=data)
    merge = r.text("rev-parse", "HEAD~119")
    r.git("-c", "pack.writeBitmapLookupTable=true", "repack", "-a", "-d", "-b", "-q")
    p = r.run("rev-list", "--test-bitmap", merge)
    assert p.returncode == 0, p.stderr
    assert p.stdout == b""
    assert p.stderr.endswith(b"OK!\n")
    assert r.git("rev-list", "--use-bitmap-index", "--count", merge) == b"131\n"
    assert struct.unpack_from(">I", next(r.packs.glob("*.bitmap")).read_bytes(), 8)[0] == 107
