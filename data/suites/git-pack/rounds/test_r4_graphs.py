import struct

import pytest

from test_r1_pack_cli import Repo, chunks
from test_r1_formats import rehash
from test_r1_advanced import overwrite


@pytest.mark.parametrize("base_split", [False, True])
@pytest.mark.parametrize("strategy", ["no-merge", "merge"])
def test_split_graph_extends_history_from_alternate(tmp_path, base_split, strategy):
    base = Repo(tmp_path / "base")
    commits = base.history(4)
    base.git("commit-graph", "write", "--reachable", "--changed-paths",
             *(["--split=no-merge"] if base_split else []))
    r = Repo(tmp_path / "repo")
    (r.path / ".git/objects/info/alternates").write_text(str(base.path / ".git/objects") + "\n")
    r.git("update-ref", "refs/heads/main", commits[-1])
    r.history(1, 4)
    r.git("commit-graph", "write", "--reachable", "--changed-paths",
          "--split=no-merge" if strategy == "no-merge" else "--split", "--size-multiple=8")
    directory = r.path / ".git/objects/info/commit-graphs"
    layers = (directory / "commit-graph-chain").read_text().splitlines()
    assert len(layers) == (2 if base_split else 1)
    top = (directory / f"graph-{layers[-1]}.graph").read_bytes()
    assert len(top[slice(*chunks(top)[b"OIDL"])]) // 20 == (1 if base_split else 5)
    assert (b"BASE" in chunks(top)) == base_split
    assert r.git("commit-graph", "verify") == b""
    assert r.text("rev-list", "--count", "HEAD") == "5"
    assert len(r.text("log", "--format=%H", "--", "dir/data.txt").splitlines()) == 5


@pytest.mark.parametrize("field,value", [(4, 8), (8, 12)])
def test_split_graph_incompatible_bloom_parameters(tmp_path, field, value):
    r = Repo(tmp_path / "repo")
    r.history(3)
    r.git("commit-graph", "write", "--reachable", "--split=no-merge", "--changed-paths")
    r.history(1, 3)
    r.git("commit-graph", "write", "--reachable", "--split=no-merge", "--changed-paths")
    directory = r.path / ".git/objects/info/commit-graphs"
    chain = directory / "commit-graph-chain"
    layers = chain.read_text().splitlines()
    raw = bytearray((directory / f"graph-{layers[-1]}.graph").read_bytes())
    struct.pack_into(">I", raw, chunks(raw)[b"BDAT"][0] + field, value)
    raw = rehash(raw)
    new_hash = raw[-20:].hex()
    (directory / f"graph-{new_hash}.graph").write_bytes(raw)
    overwrite(chain, f"{layers[0]}\n{new_hash}\n".encode())
    p = r.run("commit-graph", "verify")
    assert p.returncode == 0
    assert f"disabling Bloom filters for commit-graph layer '{layers[0]}' due to incompatible settings".encode() in p.stderr
    assert r.text("rev-list", "--count", "HEAD") == "4"


def test_commit_graph_reachable_ignores_blob_and_tree_tags(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    for kind, rev in [("blob", "HEAD:other.txt"), ("tree", "HEAD^{tree}")]:
        r.git("tag", "-a", kind, r.text("rev-parse", rev), "-m", kind)
    r.git("commit-graph", "write", "--reachable")
    raw = (r.path / ".git/objects/info/commit-graph").read_bytes()
    assert len(raw[slice(*chunks(raw)[b"OIDL"])]) == 40
    assert r.git("commit-graph", "verify") == b""


def test_commit_graph_file_chunk_count_exceeds_size(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    r.git("commit-graph", "write", "--reachable")
    file = r.path / ".git/objects/info/commit-graph"
    raw = bytearray(file.read_bytes())
    raw[6] = 255
    overwrite(file, rehash(raw))
    p = r.run("commit-graph", "verify")
    assert p.returncode == 1
    assert b"commit-graph file is too small to hold 255 chunks" in p.stderr


def test_commit_graph_parse_environment_failure(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.git("commit-graph", "write", "--reachable")
    p = r.run("rev-list", "HEAD", env={"GIT_TEST_COMMIT_GRAPH_DIE_ON_PARSE": "1"})
    assert p.returncode == 128
    assert b"dying as requested by the 'GIT_TEST_COMMIT_GRAPH_DIE_ON_PARSE' variable on commit-graph parse!" in p.stderr
