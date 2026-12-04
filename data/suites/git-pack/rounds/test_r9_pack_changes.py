"""Use a batch reader's response to synchronize changes to its packfile."""
import subprocess

import pytest

from test_r1_pack_cli import Repo
from test_r1_advanced import overwrite


@pytest.mark.parametrize("change", ["grow", "restore", "directory", "short", "trailer"])
def test_batch_reader_reopens_pack_after_filesystem_change(tmp_path, change):
    r = Repo(tmp_path / "repo")
    value = b"data in a pack changed between batch requests\n"
    oid = r.blob(value)
    pack = r.pack([oid])
    r.git("prune-packed")
    original = pack.read_bytes()
    if change != "grow":
        overwrite(pack, b"")
    p = subprocess.Popen(["git", "cat-file", "--batch-check"], cwd=r.path,
                         env=r.env, stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        # An absent-object lookup loads the pack catalogue and index, while
        # leaving the pack descriptor unopened. Its response is the barrier.
        absent = "12" * 20
        p.stdin.write((absent + "\n").encode())
        p.stdin.flush()
        assert p.stdout.readline() == f"{absent} missing\n".encode()
        if change == "grow":
            overwrite(pack, original + b"extra")
            message = f"error: packfile .git/objects/pack/{pack.name} size changed\n".encode()
        elif change == "restore":
            overwrite(pack, original)
            message = b""
        elif change == "directory":
            pack.unlink()
            pack.mkdir()
            message = f"error: packfile .git/objects/pack/{pack.name} not a regular file\n".encode()
        elif change == "short":
            overwrite(pack, b"P")
            message = f"error: file .git/objects/pack/{pack.name} is far too short to be a packfile\n".encode()
        else:
            overwrite(pack, original[:12])
            message = f"error: error reading from .git/objects/pack/{pack.name}: Invalid argument\n".encode()
        out, err = p.communicate((oid + "\n").encode(), timeout=30)
        assert p.returncode == 0, err
        if change == "restore":
            assert out == f"{oid} blob {len(value)}\n".encode()
            assert err == b""
        else:
            assert out == f"{oid} missing\n".encode()
            assert message in err, err
    finally:
        if p.poll() is None:
            p.kill()
        p.wait(timeout=30)
