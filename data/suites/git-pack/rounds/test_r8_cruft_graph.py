import json
import os
import struct

import pytest

from test_r1_pack_cli import Repo, chunks


def test_commit_graph_upgrades_ascii_path_bloom_filters(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(3)
    r.git("-c", "commitGraph.changedPathsVersion=1", "commit-graph", "write", "--reachable", "--changed-paths")
    file = r.path / ".git/objects/info/commit-graph"
    before = file.read_bytes()
    old_filters = before[slice(*chunks(before)[b"BDAT"])][12:]
    trace = r.path / "trace.json"
    r.git("-c", "commitGraph.changedPathsVersion=2", "commit-graph", "write", "--reachable", "--changed-paths",
          env={"GIT_TRACE2_EVENT": str(trace)})
    raw = file.read_bytes()
    filters = raw[slice(*chunks(raw)[b"BDAT"])]
    assert struct.unpack_from(">III", filters)[0] == 2
    assert filters[12:] == old_filters
    events = [json.loads(line) for line in trace.read_text().splitlines()]
    statistics = {event["key"]: event.get("value") for event in events if event.get("event") == "data"}
    assert statistics["filter-upgraded"] == "3"
    assert r.git("commit-graph", "verify") == b""
    assert r.git("-c", "commitGraph.changedPathsVersion=2", "log", "--format=%H", "--", "dir/data.txt") == (
        "\n".join(reversed(commits)) + "\n").encode()


@pytest.mark.parametrize("alternate", [False, True])
@pytest.mark.parametrize("expiration", [False, True])
def test_cruft_skips_missing_and_alternate_blobs(tmp_path, alternate, expiration):
    r = Repo(tmp_path / "repo")
    value = b"available only from alternate storage\n"
    if alternate:
        base = Repo(tmp_path / "base")
        oid = base.blob(value)
        base.pack([oid])
        base.git("prune-packed")
        (r.path / ".git/objects/info/alternates").write_text(str(base.path / ".git/objects") + "\n")
    else:
        oid = "12" * 20
    tree = r.text("mktree", "--missing", data=f"100644 blob {oid}\tfile\n")
    commit = r.text("commit-tree", tree, data="recent unreachable commit\n")
    for obj in [tree, commit]:
        os.utime(r.path / ".git/objects" / obj[:2] / obj[2:], (1800000000, 1800000000))
    options = ["--cruft-expiration=1700000000"] if expiration else []
    p = r.run("pack-objects", "--cruft", *options, r.path / "cruft")
    assert p.returncode == 0, p.stderr
    assert p.stderr == b""
    pack = r.path / f"cruft-{p.stdout.decode().strip()}.pack"
    raw = pack.with_suffix(".idx").read_bytes()
    count = struct.unpack_from(">I", raw, 1028)[0]
    packed = {raw[1032+20*i:1052+20*i].hex() for i in range(count)}
    assert packed == {tree, commit}
    assert r.git("verify-pack", pack) == b""
    if alternate:
        assert r.git("cat-file", "blob", oid) == value
