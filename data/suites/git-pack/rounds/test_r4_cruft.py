import os
import struct

import pytest

from test_r1_pack_cli import Repo, digest


@pytest.mark.parametrize("packed", [False, True])
def test_cruft_expiration_retains_old_ancestors_of_recent_commit(tmp_path, packed):
    r = Repo(tmp_path / "repo")
    r.history(2)
    old_blob = r.blob(b"old orphan content\n")
    tree = r.text("mktree", data=f"100644 blob {old_blob}\told\n")
    root = r.text("commit-tree", tree, data="orphan root\n")
    recent_blob = r.blob(b"recent orphan content\n")
    recent_tree = r.text("mktree", data=f"100644 blob {recent_blob}\tnew\n")
    tip = r.text("commit-tree", recent_tree, "-p", root, data="recent orphan tip\n")
    expired = r.blob(b"expired unrelated content\n")
    retained = {old_blob, tree, root, recent_blob, recent_tree, tip}
    for oid in retained | {expired}:
        file = r.path / ".git/objects" / oid[:2] / oid[2:]
        mtime = 1800000000 if oid == tip else 1600000000
        os.utime(file, (mtime, mtime))
    if packed:
        pack = r.pack([old_blob, tree, root, recent_blob, recent_tree, expired])
        os.utime(pack, (1600000000, 1600000000))
        r.git("prune-packed")
    r.git("repack", "-a", "-d", "--cruft", "--cruft-expiration=1700000000", "-q")
    mtimes = next(r.packs.glob("*.mtimes"))
    index = mtimes.with_suffix(".idx").read_bytes()
    count = struct.unpack_from(">I", index, 1028)[0]
    oids = [index[1032+20*i:1052+20*i].hex() for i in range(count)]
    assert set(oids) == retained
    raw = mtimes.read_bytes()
    assert raw[-20:] == digest(raw[:-20])
    actual_mtimes = {oid: struct.unpack_from(">I", raw, 12+4*i)[0] for i, oid in enumerate(oids)}
    assert actual_mtimes == {oid: 1800000000 if oid == tip else 1700000000 for oid in retained}
    r.git("prune", "--expire=1700000000")
    assert r.git("cat-file", "--batch-check", data=expired + "\n") == f"{expired} missing\n".encode()
    assert r.text("rev-list", "--count", tip) == "2"
    assert r.git("show", f"{root}:old") == b"old orphan content\n"


def test_cruft_expiration_traverses_annotated_tag(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    oid = r.blob(b"old tagged orphan\n")
    r.git("tag", "-a", "orphan", oid, "-m", "recent tag to old object")
    tag = r.text("rev-parse", "orphan")
    r.git("tag", "-d", "orphan")
    for value, mtime in [(oid, 1600000000), (tag, 1800000000)]:
        os.utime(r.path / ".git/objects" / value[:2] / value[2:], (mtime, mtime))
    r.git("repack", "-a", "-d", "--cruft", "--cruft-expiration=1700000000", "-q")
    index = next(r.packs.glob("*.mtimes")).with_suffix(".idx").read_bytes()
    assert struct.unpack_from(">I", index, 1028)[0] == 2
    assert {index[1032:1052].hex(), index[1052:1072].hex()} == {oid, tag}
    assert r.git("cat-file", "blob", oid) == b"old tagged orphan\n"
