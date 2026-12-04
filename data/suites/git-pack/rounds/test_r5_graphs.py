import json
import struct

import pytest

from test_r1_pack_cli import Repo, chunks
from test_r1_formats import rehash
from test_r1_advanced import overwrite


def test_split_graph_saturates_topological_generation(tmp_path):
    r = Repo(tmp_path / "repo")
    commit = r.history(1)[0]
    r.git("-c", "commitGraph.generationVersion=1", "commit-graph", "write", "--reachable", "--split=no-merge")
    directory = r.path / ".git/objects/info/commit-graphs"
    chain = directory / "commit-graph-chain"
    layer = directory / f"graph-{chain.read_text().strip()}.graph"
    raw = bytearray(layer.read_bytes())
    start = chunks(raw)[b"CDAT"][0]
    struct.pack_into(">I", raw, start + 28, 0xfffffffc)
    raw = rehash(raw)
    base_hash = raw[-20:].hex()
    (directory / f"graph-{base_hash}.graph").write_bytes(raw)
    overwrite(chain, (base_hash + "\n").encode())
    r.history(1, 1)
    r.git("-c", "commitGraph.generationVersion=1", "commit-graph", "write", "--reachable", "--split=no-merge")
    layers = chain.read_text().splitlines()
    assert len(layers) == 2
    assert layers[0] == base_hash
    top = (directory / f"graph-{layers[-1]}.graph").read_bytes()
    assert struct.unpack_from(">I", top, chunks(top)[b"CDAT"][0] + 28)[0] >> 2 == 0x3fffffff
    assert r.git("commit-graph", "verify") == b""
    assert r.text("merge-base", "HEAD", commit) == commit


@pytest.mark.parametrize("base_parent", [False, True])
def test_split_graph_writes_second_parent_from_base_layer(tmp_path, base_parent):
    r = Repo(tmp_path / "repo")
    commits = r.history(3)
    tree = r.text("rev-parse", "HEAD^{tree}")
    r.git("commit-graph", "write", "--reachable", "--split=no-merge")
    side = r.text("commit-tree", tree, "-p", commits[-1], data="new side\n")
    second = commits[0] if base_parent else side
    merge = r.text("commit-tree", tree, "-p", commits[-1], "-p", second, data="merge for base positions\n")
    r.git("update-ref", "refs/heads/main", merge)
    r.git("commit-graph", "write", "--reachable", "--split=no-merge")
    directory = r.path / ".git/objects/info/commit-graphs"
    layers = (directory / "commit-graph-chain").read_text().splitlines()
    assert len(layers) == 2
    base = (directory / f"graph-{layers[0]}.graph").read_bytes()
    top = (directory / f"graph-{layers[1]}.graph").read_bytes()
    base_ids = base[slice(*chunks(base)[b"OIDL"])]
    top_ids = top[slice(*chunks(top)[b"OIDL"])]
    position = top_ids.index(bytes.fromhex(merge)) // 20
    if base_parent:
        expected_second = base_ids.index(bytes.fromhex(second)) // 20
    else:
        expected_second = 3 + top_ids.index(bytes.fromhex(second)) // 20
    assert struct.unpack_from(">I", top, chunks(top)[b"CDAT"][0] + 36 * position + 24)[0] == expected_second
    assert r.git("commit-graph", "verify") == b""
    assert r.text("rev-list", "--count", "HEAD") == ("4" if base_parent else "5")


@pytest.mark.parametrize("generation", [1, 2])
@pytest.mark.parametrize("write_graph", [False, True])
def test_ahead_behind_computes_missing_generation_numbers(tmp_path, generation, write_graph):
    r = Repo(tmp_path / "repo")
    commits = r.history(4)
    tree = r.text("rev-parse", "HEAD^{tree}")
    side = r.text("commit-tree", tree, "-p", commits[1], data="diverging side\n")
    r.git("update-ref", "refs/heads/side", side)
    if write_graph:
        r.git("-c", f"commitGraph.generationVersion={generation}", "commit-graph", "write", "--reachable")
    result = r.git("-c", f"commitGraph.generationVersion={generation}", "for-each-ref", "--sort=refname",
                   "--format=%(refname:short) %(ahead-behind:main)", "refs/heads/")
    assert result == b"main 0 0\nside 1 2\n"


def test_rev_list_verifies_objects_with_commit_graph_present(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(3)
    r.git("repack", "-a", "-d", "-q")
    r.git("commit-graph", "write", "--reachable")
    expected = {line.split()[0] for line in r.text("rev-list", "--objects", "HEAD").splitlines()}
    p = r.run("rev-list", "--verify-objects", "--no-object-names", "HEAD")
    assert p.returncode == 0, p.stderr
    assert set(p.stdout.decode().splitlines()) == expected
    assert p.stdout.decode().splitlines()[:3] == list(reversed(commits))


def test_changed_path_graph_trace_records_exact_filter_statistics(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(3)
    trace = r.path / "trace.json"
    r.git("commit-graph", "write", "--reachable", "--changed-paths", env={"GIT_TRACE2_EVENT": str(trace)})
    events = [json.loads(line) for line in trace.read_text().splitlines()]
    statistics = {event["key"]: event["value"] for event in events
                  if event.get("category") == "commit-graph" and event.get("key", "").startswith("filter-")}
    assert statistics == {"filter-computed": "3", "filter-not-computed": "0", "filter-trunc-empty": "0",
                          "filter-trunc-large": "0", "filter-upgraded": "0"}
    assert r.git("commit-graph", "verify") == b""
