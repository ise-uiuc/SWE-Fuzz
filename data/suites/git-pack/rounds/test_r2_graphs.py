import struct

import pytest

from test_r1_pack_cli import Repo, chunks, digest
from test_r1_formats import rehash, replace_chunk
from test_r1_advanced import overwrite


def graph_path(r):
    return r.path / ".git/objects/info/commit-graph"


def test_split_graph_merge_with_parents_in_base_and_bloom_upgrade(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(5)
    r.git("-c", "commitGraph.changedPathsVersion=1", "-c", "commitGraph.generationVersion=1",
          "commit-graph", "write", "--reachable", "--split=no-merge", "--changed-paths")
    tree = r.text("rev-parse", "HEAD^{tree}")
    pair = r.text("commit-tree", tree, "-p", commits[-1], "-p", commits[1], data="merge\n")
    octopus = r.text("commit-tree", tree, "-p", pair, "-p", commits[2], "-p", commits[0], data="octopus\n")
    r.git("update-ref", "refs/heads/main", octopus)
    r.git("-c", "commitGraph.changedPathsVersion=2", "commit-graph", "write", "--reachable",
          "--split=no-merge", "--changed-paths", "--progress")
    directory = r.path / ".git/objects/info/commit-graphs"
    chain = directory / "commit-graph-chain"
    assert len(chain.read_text().splitlines()) == 2
    p = r.run("commit-graph", "verify", "--progress")
    assert p.returncode == 0, p.stderr
    assert b"disabling Bloom filters" in p.stderr and b"incompatible settings" in p.stderr
    assert r.text("rev-list", "--count", "HEAD") == "7"
    r.git("-c", "commitGraph.changedPathsVersion=2", "commit-graph", "write", "--reachable",
          "--split=replace", "--changed-paths")
    assert len(chain.read_text().splitlines()) == 1
    r.git("commit-graph", "verify")
    r.git("commit-graph", "write", "--reachable", "--no-changed-paths")
    assert b"BIDX" not in chunks(graph_path(r).read_bytes())


def test_commit_graph_bloom_limits_and_empty_changes(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    r.git("commit", "--allow-empty", "-q", "-m", "empty change")
    for i in range(30):
        (r.path / f"file{i:02d}").write_text(str(i))
    r.git("add", ".")
    r.git("commit", "-q", "-m", "many paths")
    r.git("commit-graph", "write", "--reachable", "--changed-paths",
          env={"GIT_TEST_BLOOM_SETTINGS_MAX_CHANGED_PATHS": "10"})
    raw = graph_path(r).read_bytes()
    start, end = chunks(raw)[b"BDAT"]
    assert struct.unpack_from(">III", raw, start) == (1, 7, 10)
    # The empty and over-limit changes use one-byte filters.
    indexes = raw[slice(*chunks(raw)[b"BIDX"])]
    ends = list(struct.unpack(">III", indexes))
    lens = [ends[0], ends[1]-ends[0], ends[2]-ends[1]]
    assert lens.count(1) == 2
    r.git("commit-graph", "verify")
    r.git("commit-graph", "write", "--reachable", "--changed-paths", "--max-new-filters=0")
    assert r.text("rev-list", "--count", "HEAD") == "3"


@pytest.mark.parametrize("mode", ["replace", "graft"])
def test_commit_graph_disabled_by_replaced_history(tmp_path, mode):
    r = Repo(tmp_path / "repo")
    commits = r.history(3)
    if mode == "replace":
        r.git("replace", commits[-1], commits[0])
    else:
        (r.path / ".git/info").mkdir(exist_ok=True)
        (r.path / ".git/info/grafts").write_text(commits[-1] + "\n")
    r.git("commit-graph", "write", "--reachable")
    assert graph_path(r).exists() == (mode == "replace")
    assert r.text("rev-list", "--count", "HEAD") == "1"


@pytest.mark.parametrize("case,message", [
    ("no-base", b"commit-graph has no base graphs chunk"),
    ("small-base", b"commit-graph base graphs chunk is too small"),
    ("wrong-base", b"commit-graph chain does not match"),
])
def test_bad_graph_chain_base_falls_back(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.git("commit-graph", "write", "--reachable", "--split=no-merge")
    r.history(1, 2)
    r.git("commit-graph", "write", "--reachable", "--split=no-merge")
    directory = r.path / ".git/objects/info/commit-graphs"
    chain = directory / "commit-graph-chain"
    ids = chain.read_text().splitlines()
    top = directory / f"graph-{ids[-1]}.graph"
    raw = bytearray(top.read_bytes())
    if case == "no-base":
        at = raw.index(b"BASE", 8, 8+12*raw[6])
        raw[at:at+4] = b"JUNK"
    elif case == "small-base":
        raw = replace_chunk(raw, b"BASE", b"")
    else:
        raw[chunks(raw)[b"BASE"][0]] ^= 1
    raw = rehash(raw)
    new = raw[-20:].hex()
    (directory / f"graph-{new}.graph").write_bytes(raw)
    overwrite(chain, (ids[0] + "\n" + new + "\n").encode())
    p = r.run("rev-list", "--count", "HEAD")
    assert p.returncode == 0
    assert p.stdout == b"3\n"
    assert message in p.stderr
    assert b"unable to find all commit-graph files" in p.stderr


@pytest.mark.parametrize("case,message", [
    ("tree", b"root tree OID for commit"),
    ("date", b"commit date for commit"),
    ("missing", b"failed to parse commit"),
    ("max-generation", b"commit-graph generation for commit"),
])
def test_graph_verifier_object_database_and_max_generation(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    commits = r.history(3)
    r.git("-c", "commitGraph.generationVersion=1", "commit-graph", "write", "--reachable")
    file = graph_path(r)
    raw = bytearray(file.read_bytes())
    parts = chunks(raw)
    ids = [raw[parts[b"OIDL"][0]+20*i:parts[b"OIDL"][0]+20*(i+1)].hex() for i in range(3)]
    offset = parts[b"CDAT"][0] + 36*ids.index(commits[-1])
    if case == "tree":
        raw[offset] ^= 1
    elif case == "date":
        struct.pack_into(">I", raw, offset+32, 1234567890)
    elif case == "missing":
        (r.path / ".git/objects" / commits[1][:2] / commits[1][2:]).unlink()
    else:
        parent = parts[b"CDAT"][0] + 36*ids.index(commits[1])
        struct.pack_into(">I", raw, parent+28, 0xfffffffc)
    overwrite(file, rehash(raw))
    p = r.run("commit-graph", "verify", "--progress")
    assert p.returncode == 1
    assert message in p.stderr


@pytest.mark.parametrize("directory", [False, True])
def test_commit_graph_chain_open_failures(tmp_path, directory):
    r = Repo(tmp_path / "repo")
    r.history(1)
    chain = r.path / ".git/objects/info/commit-graphs/commit-graph-chain"
    chain.parent.mkdir()
    if directory:
        chain.mkdir()
        expected = b""
    else:
        chain.write_text("tiny\n")
        expected = b"too small"
    p = r.run("rev-list", "--count", "HEAD")
    assert p.returncode == 0
    assert p.stdout == b"1\n"
    if directory:
        assert p.stderr == expected
    else:
        assert expected in p.stderr
