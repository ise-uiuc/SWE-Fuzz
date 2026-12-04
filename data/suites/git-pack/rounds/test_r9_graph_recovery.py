import struct

import pytest

from test_r1_pack_cli import Repo, chunks
from test_r1_advanced import overwrite
from test_r1_formats import rehash


@pytest.mark.parametrize("damage", ["pointer", "terminator"])
def test_graph_reader_falls_back_for_invalid_extra_edges(tmp_path, damage):
    r = Repo(tmp_path / "repo")
    commits = r.history(3)
    tree = r.text("rev-parse", "HEAD^{tree}")
    merge = r.text("commit-tree", tree, "-p", commits[2], "-p", commits[1], "-p", commits[0],
                   data="octopus with redundant ancestors\n")
    r.git("update-ref", "refs/heads/main", merge)
    r.git("commit-graph", "write", "--reachable")
    path = r.path / ".git/objects/info/commit-graph"
    raw = bytearray(path.read_bytes())
    table = chunks(raw)
    ids = raw[slice(*table[b"OIDL"])]
    position = ids.index(bytes.fromhex(merge)) // 20
    if damage == "pointer":
        struct.pack_into(">I", raw, table[b"CDAT"][0] + 36 * position + 24, 0x800000ff)
    else:
        last = table[b"EDGE"][1] - 4
        struct.pack_into(">I", raw, last, struct.unpack_from(">I", raw, last)[0] & 0x7fffffff)
    overwrite(path, rehash(raw))
    p = r.run("rev-list", "--count", "HEAD")
    assert p.returncode == 0, p.stderr
    assert p.stdout == b"4\n"
    assert b"error: commit-graph extra-edges pointer out of bounds\n" in p.stderr
    p = r.run("commit-graph", "verify")
    assert p.returncode == 1
    assert p.stderr == (b"error: commit-graph extra-edges pointer out of bounds\n" +
                        f"failed to parse commit {merge} from commit-graph\n".encode())
