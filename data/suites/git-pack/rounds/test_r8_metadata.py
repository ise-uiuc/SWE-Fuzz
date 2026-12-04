import struct

import pytest

from test_r1_pack_cli import Repo, chunks
from test_r1_advanced import overwrite
from test_r1_formats import rehash


@pytest.mark.parametrize("kind", ["graph", "midx"])
@pytest.mark.parametrize("damage", ["early-end", "duplicate", "final-id"])
def test_metadata_rejects_invalid_chunk_directory(tmp_path, kind, damage):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.pack()
    if kind == "graph":
        r.git("commit-graph", "write", "--reachable")
        file = r.path / ".git/objects/info/commit-graph"
        header = 8
        command = ["commit-graph", "verify"]
        code = 1
    else:
        r.git("multi-pack-index", "write")
        file = r.packs / "multi-pack-index"
        header = 12
        command = ["multi-pack-index", "verify"]
        code = 1
    raw = bytearray(file.read_bytes())
    if damage == "early-end":
        raw[header:header+4] = b"\0" * 4
        message = b"error: terminating chunk id appears earlier than expected\n"
    elif damage == "duplicate":
        raw[header+12:header+16] = raw[header:header+4]
        message = f"error: duplicate chunk ID {int.from_bytes(raw[header:header+4], 'big'):x} found\n".encode()
    else:
        raw[header+12*raw[6]:header+12*raw[6]+4] = b"FAIL"
        message = b"error: final chunk has non-zero id 4641494c\n"
    overwrite(file, rehash(raw))
    p = r.run(*command)
    assert p.returncode == code
    assert p.stderr == message + (b"error: multi-pack-index file exists, but failed to parse\n" if kind == "midx" else b"")


@pytest.mark.parametrize("maximum", [0, 1])
def test_split_graph_merges_only_when_maximum_requires_it(tmp_path, maximum):
    r = Repo(tmp_path / "repo")
    commits = r.history(8)
    r.git("commit-graph", "write", "--reachable", "--split=no-merge")
    commits += r.history(2, 8)
    r.git("commit-graph", "write", "--reachable", "--split", "--size-multiple=1",
          f"--max-commits={maximum}")
    directory = r.path / ".git/objects/info/commit-graphs"
    layers = (directory / "commit-graph-chain").read_text().splitlines()
    assert len(layers) == (1 if maximum else 2)
    top = (directory / f"graph-{layers[-1]}.graph").read_bytes()
    assert len(top[slice(*chunks(top)[b"OIDL"])]) == 20 * (10 if maximum else 2)
    assert r.git("commit-graph", "verify") == b""
    assert r.git("rev-list", "HEAD") == ("\n".join(reversed(commits)) + "\n").encode()


def test_empty_stdin_commits_replaces_graph_with_zero_commits(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.git("commit-graph", "write", "--reachable", "--split")
    r.git("commit-graph", "write", "--stdin-commits", "--split=replace", data="")
    directory = r.path / ".git/objects/info/commit-graphs"
    layers = (directory / "commit-graph-chain").read_text().splitlines()
    assert len(layers) == 1
    raw = (directory / f"graph-{layers[0]}.graph").read_bytes()
    assert raw[slice(*chunks(raw)[b"OIDF"])] == b"\0" * 1024
    assert raw[slice(*chunks(raw)[b"OIDL"])] == b""
    assert r.git("commit-graph", "verify") == b""
    assert r.git("rev-list", "--count", "HEAD") == b"2\n"


def test_graph_scans_packed_commits_with_progress_and_disabled_blooms(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(3)
    r.pack()
    r.git("prune-packed")
    p = r.run("commit-graph", "write", "--progress", "--changed-paths")
    assert p.returncode == 0, p.stderr
    assert p.stderr == b""
    raw = (r.path / ".git/objects/info/commit-graph").read_bytes()
    assert raw[slice(*chunks(raw)[b"OIDL"])] == b"".join(bytes.fromhex(oid) for oid in sorted(commits))
    p = r.run("-c", "commitGraph.changedPathsVersion=0", "log", "--format=%H", "--", "dir/data.txt")
    assert p.returncode == 0, p.stderr
    assert p.stdout == ("\n".join(reversed(commits)) + "\n").encode()
    assert p.stderr == b""
