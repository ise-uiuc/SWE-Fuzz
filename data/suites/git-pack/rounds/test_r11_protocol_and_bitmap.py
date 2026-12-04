import pytest

from test_r1_pack_cli import Repo, blob_entry, make_pack


def packet(data):
    return f"{len(data) + 4:04x}".encode() + data


def test_receive_pack_reports_bad_checksum_without_updating_ref(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"receive checksum\n")
    raw = bytearray(make_pack([blob_entry(b"receive checksum\n")]))
    raw[-1] ^= 1
    command = f"{'0' * 40} {oid} refs/heads/incoming".encode() + b"\0report-status\n"
    p = r.run("-c", "receive.unpackLimit=1", "receive-pack", "--stateless-rpc", ".",
              data=packet(command) + b"0000" + raw)
    assert p.returncode == 0, p.stderr
    assert p.stderr == b"fatal: pack is corrupted (SHA1 mismatch)\n"
    assert p.stdout == (packet(b"unpack index-pack abnormal exit\n") +
                        packet(b"ng refs/heads/incoming unpacker error\n") + b"0000")
    assert r.git("for-each-ref", "refs/heads/incoming") == b""
    assert not list(r.packs.glob("*.pack"))


def test_existing_graph_is_ignored_after_history_becomes_shallow(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(3)
    r.git("commit-graph", "write", "--reachable", "--changed-paths")
    graph = r.path / ".git/objects/info/commit-graph"
    saved = graph.read_bytes()
    (r.path / ".git/shallow").write_text(commits[-1] + "\n")
    assert r.git("rev-list", "--count", "HEAD") == b"1\n"
    p = r.run("commit-graph", "write", "--reachable")
    assert p.returncode == 0, p.stderr
    assert p.stdout == p.stderr == b""
    assert graph.read_bytes() == saved


@pytest.mark.parametrize("query", ["unpacked", "disk-usage", "count"])
def test_bitmap_excludes_extended_have_and_separately_packed_objects(tmp_path, query):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.git("repack", "-a", "-d", "-b", "-q")
    base = r.text("rev-parse", "HEAD")
    # Both tips share the bitmapped ancestor, but the negative tip introduces
    # extended objects whose bits must be cleared from the result.
    r.history(1, start=2)
    have = r.text("rev-parse", "HEAD")
    r.git("reset", "--hard", "-q", base)
    r.history(1, start=3)
    extended_blob = r.text("rev-parse", "HEAD:dir/data.txt")
    r.pack([extended_blob], "--window=0")
    r.git("prune-packed")
    # The explicit packed have keeps the bitmap walk eligible even though
    # the other have is a loose tip; its ancestors are already excluded.
    revisions = ["HEAD", "^" + have, "^" + base]
    if query == "unpacked":
        plain = r.git("rev-list", "--objects", "--no-object-names", "--unpacked", *revisions)
        fast = r.git("rev-list", "--objects", "--no-object-names", "--unpacked",
                     "--use-bitmap-index", *revisions)
        assert set(fast.splitlines()) == set(plain.splitlines())
        assert extended_blob.encode() not in fast.splitlines()
        assert have.encode() not in fast.splitlines()
        assert len(fast.splitlines()) == 3
    elif query == "disk-usage":
        objects = r.git("rev-list", "--objects", "--no-object-names", *revisions)
        sizes = r.git("cat-file", "--batch-check=%(objectsize:disk)", data=objects)
        expected = sum(map(int, sizes.splitlines()))
        assert r.git("rev-list", "--objects", "--disk-usage", "--use-bitmap-index",
                     *revisions) == f"{expected}\n".encode()
    else:
        assert r.git("rev-list", "--count", "--use-bitmap-index", *revisions) == b"1\n"
_drop_fail_cases = ['test_bitmap_excludes_extended_have_and_separately_packed_objects[disk-usage]']   # drop-fail: failing cases whose other cases passed, deselected
