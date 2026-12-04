import struct

import pytest

from test_r1_pack_cli import Repo, chunks


@pytest.mark.parametrize("new_commits", [0, 1])
def test_incremental_midx_omits_objects_already_in_base(tmp_path, new_commits):
    r = Repo(tmp_path / "repo")
    r.history(2)
    first = r.pack(None, "--compression=1", "--no-reuse-object", "--window=0")
    old_oids = set(r.text("rev-list", "--objects", "--no-object-names", "HEAD").splitlines())
    r.git("multi-pack-index", "write", "--incremental", "--bitmap")
    if new_commits:
        r.history(1, 2)
    second = r.pack(None, "--compression=9", "--no-reuse-object", "--window=0")
    assert first != second
    all_oids = set(r.text("rev-list", "--objects", "--no-object-names", "HEAD").splitlines())
    p = r.run("multi-pack-index", "write", "--incremental", "--bitmap")
    assert p.returncode == 0, p.stderr
    assert p.stdout == b""
    assert p.stderr == (b"" if new_commits else b"warning: refusing to write multi-pack .bitmap without any objects\n")
    directory = r.packs / "multi-pack-index.d"
    layers = (directory / "multi-pack-index-chain").read_text().splitlines()
    assert len(layers) == 2
    raw = (directory / f"multi-pack-index-{layers[-1]}.midx").read_bytes()
    assert struct.unpack_from(">I", raw, 8)[0] == 1
    assert raw[slice(*chunks(raw, 12)[b"OIDL"])] == b"".join(bytes.fromhex(oid) for oid in sorted(all_oids - old_oids))
    assert (b"RIDX" in chunks(raw, 12)) == bool(new_commits)
    assert r.git("rev-list", "--count", "HEAD") == f"{2 + new_commits}\n".encode()


def test_midx_writer_reports_chain_directory_removal_failure(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"pack for a blocked chain cleanup\n")
    r.pack([oid])
    chain = r.packs / "multi-pack-index.d/multi-pack-index-chain"
    chain.mkdir(parents=True)
    p = r.run("multi-pack-index", "write")
    assert p.returncode == 128
    assert p.stderr.endswith(b"fatal: failed to clear multi-pack-index at .git/objects/pack/multi-pack-index.d/multi-pack-index-chain: Is a directory\n")
    raw = (r.packs / "multi-pack-index").read_bytes()
    assert raw[slice(*chunks(raw, 12)[b"OIDL"])] == bytes.fromhex(oid)
