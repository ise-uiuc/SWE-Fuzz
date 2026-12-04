import os
import random
import resource
import struct
import subprocess
import zlib

import pytest

from test_r1_pack_cli import Repo, chunks, digest, make_pack, object_header
from test_r1_formats import rehash, replace_chunk


def overwrite(path, content):
    path.chmod(0o600)
    path.write_bytes(content)


def test_large_blobs_pack_splitting_and_window_eviction(tmp_path):
    r = Repo(tmp_path / "repo")
    rng = random.Random(120)
    payloads = [rng.randbytes(280000) for _ in range(8)]
    oids = [r.blob(data) for data in payloads]
    prefix = r.path / "split"
    hashes = r.text("-c", "core.bigFileThreshold=1", "pack-objects", "--window=0",
                    "--max-pack-size=1m", str(prefix), data="\n".join(oids) + "\n").splitlines()
    assert len(hashes) == 3
    for h in hashes:
        pack = r.path / f"split-{h}.pack"
        assert r.text("verify-pack", "-v", pack).endswith(f"{pack}: ok")
        r.git("index-pack", "--stdin", "--strict", data=pack.read_bytes())
    r.git("prune-packed")
    args = ["-c", "core.packedGitWindowSize=4k", "-c", "core.packedGitLimit=8k",
            "-c", "core.bigFileThreshold=1"]
    for oid, data in zip(oids, payloads):
        assert r.git(*args, "cat-file", "blob", oid) == data
    out = r.git(*args, "fsck", "--full")
    assert set(out.decode().splitlines()) == {"dangling blob " + oid for oid in oids}
    # Repack already-packed blobs through streaming and reuse branches.
    for reuse in ("--no-reuse-object", "--no-reuse-delta"):
        transfer = r.git(*args, "pack-objects", "--stdout", reuse,
                         data="\n".join(oids) + "\n")
        assert struct.unpack_from(">I", transfer, 8)[0] == 8
        assert transfer[-20:] == digest(transfer[:-20])


def test_pack_descriptor_lru_with_low_fd_limit(tmp_path):
    r = Repo(tmp_path / "repo")
    rng = random.Random(301)
    payloads = [rng.randbytes(12288) for _ in range(36)]
    oids = []
    for data in payloads:
        oid = r.blob(data)
        oids.append(oid)
        r.pack([oid])
    r.git("prune-packed")

    def limit_fds():
        resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))

    p = subprocess.run(["git", "-c", "core.packedGitWindowSize=4k",
                        "-c", "core.packedGitLimit=128k", "cat-file", "--batch"],
                       cwd=r.path, env=r.env, input=("\n".join(oids * 2) + "\n").encode(),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
                       preexec_fn=limit_fds)
    assert p.returncode == 0, p.stderr
    expected = b"".join(f"{oid} blob {len(data)}\n".encode() + data + b"\n"
                        for oid, data in zip(oids, payloads))
    assert p.stdout == expected * 2


def test_promisor_import_repacks_local_links(tmp_path):
    r = Repo(tmp_path / "repo")
    blob = r.blob(b"local blob linked from remote tree\n")
    missing = "12" * 20
    subtree = r.text("mktree", data=f"100644 blob {blob}\tcontent\n")
    tree = r.text("mktree", "--missing", data=f"040000 tree {subtree}\tlocal\n040000 tree {missing}\tremote\n")
    transfer = r.git("pack-objects", "--stdout", data=tree + "\n")
    result = r.git("index-pack", "--stdin", "--promisor=promised", "--fsck-objects", data=transfer)
    checksum = transfer[-20:].hex()
    assert result == f"pack\t{checksum}\n".encode()
    assert len(list(r.packs.glob("*.promisor"))) == 2
    assert r.git("cat-file", "blob", blob) == b"local blob linked from remote tree\n"
    r.git("config", "remote.origin.promisor", "true")
    r.git("update-ref", "refs/tags/tree", tree)
    # Promisor references may point at absent objects without an fsck failure.
    assert r.run("fsck", "--full").returncode == 0
    output = r.git("pack-objects", "--all", "--stdout", "--exclude-promisor-objects")
    assert struct.unpack_from(">I", output, 8)[0] == 0
    p = r.run("pack-objects", "--stdin-packs", "--exclude-promisor-objects", str(r.path / "rejected"),
              data=f"pack-{checksum}.pack\n")
    assert p.returncode == 128
    assert b"is a promisor but --exclude-promisor-objects was given" in p.stderr


def test_index_pack_connected_and_header_options(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(6)
    full = r.git("pack-objects", "--stdout", "--all", "--delta-base-offset")
    checksum = full[-20:].hex()
    p = r.run("index-pack", "--stdin", "--check-self-contained-and-connected", "--report-end-of-input",
              "--progress-title", "Receiving test objects", "--show-resolving-progress", "-v", data=full)
    assert p.returncode == 0
    assert p.stdout == f"pack\t{checksum}\n".encode()
    assert b"\0" in p.stderr
    n = struct.unpack_from(">I", full, 8)[0]
    assert r.git("index-pack", "--stdin", f"--pack_header=2,{n}", "--no-rev-index", data=full[12:]) == f"pack\t{checksum}\n".encode()
    pack = r.packs / f"pack-{checksum}.pack"
    for mode in ("--verify-stat", "--verify-stat-only"):
        assert b"non delta: " in r.git("index-pack", mode, pack)
    blob = r.text("rev-parse", "HEAD:other.txt")
    tree = r.text("mktree", data=f"100644 blob {blob}\tchild\n")
    transfer = r.git("pack-objects", "--stdout", data=tree + "\n")
    p = r.run("index-pack", "--stdin", "--check-self-contained-and-connected", data=transfer)
    assert p.returncode == 1
    assert p.stdout == f"pack\t{transfer[-20:].hex()}\n".encode()


@pytest.mark.parametrize("reuse", ["false", "single", "multi"])
def test_multi_pack_bitmap_transfer_and_new_objects(tmp_path, reuse):
    r = Repo(tmp_path / "repo")
    commits = []
    for i in range(3):
        commits.extend(r.history(5, i*5))
        r.pack(None, "--unpacked", "--delta-base-offset")
        r.git("prune-packed")
    r.git("multi-pack-index", "write", "--bitmap")
    # Extend reachability beyond the bitmap into loose objects.
    r.history(2, 15)
    r.git("tag", "-a", "new", "-m", "tag", "HEAD")
    head = r.text("rev-parse", "HEAD")
    expected = set(r.text("rev-list", "--objects", "--no-object-names", "new").splitlines())
    assert set(r.text("rev-list", "--objects", "--use-bitmap-index", "--no-object-names", "new").splitlines()) == expected
    for filter_arg in ([], ["--filter=blob:limit=100"], ["--filter=object:type=tree"]):
        pack = r.git("-c", f"pack.allowPackReuse={reuse}", "pack-objects", "--stdout", "--revs",
                     "--use-bitmap-index", "--delta-base-offset", *filter_arg, data="new\n")
        assert pack[-20:] == digest(pack[:-20])
        t = Repo(tmp_path / ("target-" + str(len(filter_arg)) + (filter_arg[0].split("=")[-1].replace(":", "-") if filter_arg else "all")))
        t.git("index-pack", "--stdin", data=pack)
        if not filter_arg:
            assert t.text("cat-file", "-t", head) == "commit"
            assert t.text("rev-list", "--count", head) == "17"
        else:
            expected_count = len(set(r.text("rev-list", "--objects", "--no-object-names", *filter_arg, "new").splitlines()))
            assert struct.unpack_from(">I", pack, 8)[0] == expected_count


def test_large_commit_bitmap_selection_and_overlapping_pseudo_merges(tmp_path):
    r = Repo(tmp_path / "repo")
    root = r.history(1)[0]
    tree = r.text("rev-parse", "HEAD^{tree}")
    commits = [root]
    for i in range(1, 180):
        parents = ["-p", commits[-1]]
        if i % 17 == 0:
            parents += ["-p", root]
        oid = r.text("commit-tree", tree, *parents, data=f"linear {i}\n",
                     env={"GIT_AUTHOR_DATE": f"{1700000000+i} +0000", "GIT_COMMITTER_DATE": f"{1700000000+i} +0000"})
        commits.append(oid)
        if i % 5 == 0:
            r.git("update-ref", f"refs/heads/tips/{i}", oid)
    r.git("update-ref", "refs/heads/main", commits[-1])
    for group in ("one", "two"):
        for key, value in [("pattern", "refs/heads/tips/"), ("stableSize", "5"),
                           ("stableThreshold", "1800000000"), ("threshold", "1900000000")]:
            r.git("config", f"bitmapPseudoMerge.{group}.{key}", value)
    r.git("config", "pack.writeBitmapLookupTable", "true")
    r.git("config", "pack.preferBitmapTips", "refs/heads/tips/")
    r.git("repack", "-a", "-d", "-b", "-q")
    raw = next(r.packs.glob("*.bitmap")).read_bytes()
    assert struct.unpack_from(">H", raw, 6)[0] & 0x30 == 0x30
    assert r.text("rev-list", "--count", "--all", "--use-bitmap-index") == "180"
    for tip in (commits[-1], commits[60], commits[100]):
        assert r.text("rev-list", "--count", "--use-bitmap-index", tip) == str(commits.index(tip)+1)
    assert r.git("fsck", "--full") == b""


@pytest.mark.parametrize("case,message", [("offset", b"corrupt ewah bitmap: truncated header"),
                                          ("cycle", b"xor chain exceeds entry count")])
def test_bitmap_lookup_corruption_falls_back(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    r.history(8)
    r.git("-c", "pack.writeBitmapLookupTable=true", "-c", "pack.writeBitmapHashCache=false",
          "repack", "-a", "-d", "-b", "-q")
    file = next(r.packs.glob("*.bitmap"))
    raw = bytearray(file.read_bytes())
    count = struct.unpack_from(">I", raw, 8)[0]
    start = len(raw) - 20 - count*16
    for i in range(count):
        if case == "offset":
            struct.pack_into(">Q", raw, start+16*i+4, len(raw)-2)
            struct.pack_into(">I", raw, start+16*i+12, 0xffffffff)
        else:
            struct.pack_into(">I", raw, start+16*i+12, i)
    overwrite(file, rehash(raw))
    p = r.run("rev-list", "--use-bitmap-index", "--count", "HEAD")
    assert p.returncode == 0
    assert p.stdout == b"8\n"
    assert message in p.stderr


def test_generation_overflow_and_bloom_chunk_warnings(tmp_path):
    r = Repo(tmp_path / "repo")
    tree = r.text("mktree")
    root = r.text("commit-tree", tree, data="far future root\n",
                  env={"GIT_AUTHOR_DATE": "@4102444800 +0000", "GIT_COMMITTER_DATE": "@4102444800 +0000"})
    child = r.text("commit-tree", tree, "-p", root, data="old child\n",
                   env={"GIT_AUTHOR_DATE": "1000000000 +0000", "GIT_COMMITTER_DATE": "1000000000 +0000"})
    r.git("update-ref", "refs/heads/main", child)
    r.git("commit-graph", "write", "--reachable", "--changed-paths")
    graph = r.path / ".git/objects/info/commit-graph"
    raw = graph.read_bytes()
    assert b"GDO2" in chunks(raw)
    r.git("commit-graph", "verify")
    assert r.text("rev-list", "--count", "HEAD") == "2"
    overwrite(graph, replace_chunk(raw, b"BDAT", bytes(8)))
    p = r.run("commit-graph", "verify")
    assert p.returncode == 0
    assert b"ignoring too-small changed-path chunk (8 < 12)" in p.stderr
    overwrite(graph, replace_chunk(raw, b"BIDX", bytes(4)))
    p = r.run("commit-graph", "verify")
    assert p.returncode == 0
    assert b"commit-graph changed-path index chunk is too small" in p.stderr


@pytest.mark.parametrize("config,message", [
    ("pack.threads=-1", "invalid number of threads specified (-1)"),
    ("pack.indexVersion=3", "bad pack.indexVersion=3"),
    ("pack.allowPackReuse=bad", "invalid pack.allowPackReuse value: 'bad'"),
    ("uploadpack.blobpackfileuri=bad", "value of uploadpack.blobpackfileuri must be of the form"),
])
def test_pack_configuration_errors(tmp_path, config, message):
    r = Repo(tmp_path / "repo")
    p = r.run("-c", config, "pack-objects", "--stdout")
    assert p.returncode == 128
    assert message.encode() in p.stderr
