"""Malformed object databases and OS inputs through public Git commands."""
import pytest

from test_r1_pack_cli import Repo


@pytest.mark.parametrize("missing", ["commit", "object"])
def test_bitmap_verifier_detects_replacement_outside_pack(tmp_path, missing):
    r = Repo(tmp_path / "repo")
    head = r.history(3)[-1]
    r.git("repack", "-a", "-d", "-b", "-q")
    tree = r.text("rev-parse", "HEAD^{tree}")
    if missing == "commit":
        extra = r.text("commit-tree", tree, data="unpacked replacement parent\n")
        replacement = r.text("commit-tree", tree, "-p", extra, data="replacement\n")
    else:
        extra = r.blob(b"unpacked replacement file\n")
        other_tree = r.text("mktree", data=f"100644 blob {extra}\tnew-file\n")
        extra = other_tree
        replacement = r.text("commit-tree", other_tree, data="replacement\n")
    r.git("replace", head, replacement)
    p = r.run("rev-list", "--test-bitmap", head)
    assert p.returncode == 128
    assert p.stdout == b""
    assert f"fatal: object not in bitmap: '{extra}'\n".encode() in p.stderr
