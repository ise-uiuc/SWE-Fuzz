import pytest

from test_r1_pack_cli import Repo


@pytest.mark.parametrize("paranoia", ["0", "1"])
def test_fetch_want_ref_uses_server_and_client_commit_graphs(tmp_path, paranoia):
    source = Repo(tmp_path / "source")
    commits = source.history(3)
    source.git("commit-graph", "write", "--reachable")
    source.git("config", "uploadpack.allowRefInWant", "true")
    target = Repo(tmp_path / "target")
    target.git("-c", "protocol.version=2", "fetch", "--no-tags", source.path.as_uri(), "main",
               env={"GIT_COMMIT_GRAPH_PARANOIA": paranoia})
    target.git("update-ref", "refs/heads/main", commits[-1])
    target.git("commit-graph", "write", "--reachable")
    source.history(2, 3)
    source.git("commit-graph", "write", "--reachable")
    head = source.text("rev-parse", "HEAD")
    target.git("-c", "protocol.version=2", "fetch", "--no-tags", source.path.as_uri(), "main",
               env={"GIT_COMMIT_GRAPH_PARANOIA": paranoia})
    assert target.text("rev-parse", "FETCH_HEAD") == head
    assert target.text("rev-list", "--count", "FETCH_HEAD") == "5"
    assert target.git("show", "FETCH_HEAD:other.txt") == b"other 1\n"
    target.git("update-ref", "refs/heads/main", head)
    assert target.git("fsck", "--full") == b""
