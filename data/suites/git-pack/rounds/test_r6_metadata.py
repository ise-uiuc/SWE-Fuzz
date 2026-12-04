import resource
import subprocess

import pytest

from test_r1_pack_cli import Repo
from test_r1_advanced import overwrite
from test_r4_midx import chain_repo


def test_compaction_rejects_version_one_writer(tmp_path):
    r, packs, directory, chain = chain_repo(tmp_path)
    layers = chain.read_text().splitlines()
    original = chain.read_bytes()
    p = r.run("-c", "midx.version=1", "multi-pack-index", "compact", "--incremental",
              layers[0], layers[-1])
    assert p.returncode == 128
    assert p.stderr == b"fatal: cannot perform MIDX compaction with v1 format\n"
    assert chain.read_bytes() == original


def test_incremental_bitmap_requires_base_reverse_index(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    r.pack()
    r.git("multi-pack-index", "write", "--incremental")
    directory = r.packs / "multi-pack-index.d"
    chain = directory / "multi-pack-index-chain"
    base = chain.read_text().strip()
    r.history(1, 1)
    r.pack(None, "--unpacked")
    p = r.run("multi-pack-index", "write", "--incremental", "--bitmap")
    assert p.returncode == 255
    assert p.stderr == f"error: could not load reverse index for MIDX {base}\n".encode()
    assert chain.read_text() == base + "\n"


def test_midx_temporary_layer_permission_failure(tmp_path):
    r = Repo(tmp_path / "repo")
    r.pack([r.blob(b"layer creation needs directory permission\n")])
    directory = r.packs / "multi-pack-index.d"
    directory.mkdir(mode=0o555)
    try:
        p = r.run("multi-pack-index", "write", "--incremental", "--no-write-chain-file")
    finally:
        directory.chmod(0o755)
    assert p.returncode == 255
    assert p.stderr == b"error: unable to create temporary MIDX layer\n"
    assert list(directory.iterdir()) == []


@pytest.mark.parametrize("case,message", [
    ("absent", "Cannot open existing pack file"),
    ("invalid-index", "Cannot open existing pack idx file for"),
])
def test_index_verification_needs_existing_valid_index(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    pack = r.path / "absent.pack"
    if case == "invalid-index":
        pack = r.pack([r.blob(b"invalid existing index\n")])
        overwrite(pack.with_suffix(".idx"), b"bad")
    p = r.run("index-pack", "--verify", pack)
    assert p.returncode == 128
    assert f"fatal: {message} '{pack.with_suffix('.idx')}'\n".encode() in p.stderr


def test_pack_mapping_reports_address_space_exhaustion(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"mapping a sparse oversized pack\n")
    pack = r.pack([oid])
    r.git("prune-packed")
    trailer = pack.read_bytes()[-20:]
    pack.chmod(0o644)
    with pack.open("r+b") as stream:
        stream.seek(80 * 1024 * 1024 - 20)
        stream.write(trailer)

    def limit_address_space():
        resource.setrlimit(resource.RLIMIT_AS, (64 * 1024 * 1024, 64 * 1024 * 1024))

    p = subprocess.run(["git", "-c", "core.packedGitWindowSize=128m", "cat-file", "--batch"],
                       cwd=r.path, env=r.env, preexec_fn=limit_address_space,
                       input=(oid + "\n").encode(), stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, timeout=30)
    assert p.returncode == 128
    assert b"cannot be mapped" in p.stderr
    assert pack.name.encode() in p.stderr
    assert b"Cannot allocate memory" in p.stderr


def test_graph_fanout_before_first_object_is_verified(tmp_path):
    import struct
    from test_r1_pack_cli import chunks
    from test_r1_formats import rehash

    r = Repo(tmp_path / "repo")
    commits = r.history(2)
    assert min(bytes.fromhex(oid)[0] for oid in commits) == 0
    r.git("commit-graph", "write", "--reachable")
    file = r.path / ".git/objects/info/commit-graph"
    raw = bytearray(file.read_bytes())
    struct.pack_into(">I", raw, chunks(raw)[b"OIDF"][0], 0)
    overwrite(file, rehash(raw))
    p = r.run("commit-graph", "verify")
    assert p.returncode == 1
    assert b"commit-graph has incorrect fanout value: fanout[0] = 0 != 1\n" in p.stderr
    first = min(commits)
    assert f"failed to parse commit {first} from commit-graph\n".encode() in p.stderr
