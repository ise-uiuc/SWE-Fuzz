"""Exercise pack formats using the same git commands available to users."""
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import zlib

import pytest


class Repo:
    def __init__(self, path, fmt="sha1"):
        self.path = path
        path.mkdir(parents=True)
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith("GIT_")}
        self.env.update(HOME=str(path), XDG_CONFIG_HOME=str(path),
                        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_AUTHOR_NAME="Pack Tester", GIT_AUTHOR_EMAIL="pack@example.com",
                        GIT_COMMITTER_NAME="Pack Tester", GIT_COMMITTER_EMAIL="pack@example.com",
                        GIT_AUTHOR_DATE="1700000000 +0000", GIT_COMMITTER_DATE="1700000000 +0000",
                        LC_ALL="C", TZ="UTC")
        self.fmt = fmt
        self.git("init", "-q", "--initial-branch=main", f"--object-format={fmt}")
        self.git("config", "gc.auto", "0")
        self.git("config", "pack.threads", "1")

    def run(self, *args, data=b"", env=None):
        if isinstance(data, str):
            data = data.encode()
        return subprocess.run(["git", *map(str, args)], cwd=self.path,
                              env=dict(self.env, **(env or {})), input=data,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=30)

    def git(self, *args, data=b"", env=None):
        p = self.run(*args, data=data, env=env)
        assert p.returncode == 0, (args, p.stdout, p.stderr)
        return p.stdout

    def text(self, *args, **kwargs):
        return self.git(*args, **kwargs).decode().strip()

    def blob(self, data):
        return self.text("hash-object", "-w", "--stdin", data=data)

    def history(self, n=10, start=0):
        commits = []
        for i in range(start, start + n):
            (self.path / "dir").mkdir(exist_ok=True)
            content = "".join(f"line {j:04d}: abcdefghijklmnopqrstuvwxyz\n" for j in range(240))
            (self.path / "dir/data.txt").write_text(content + f"version {i}\n")
            (self.path / "other.txt").write_text(f"other {i % 3}\n")
            self.git("add", ".")
            self.git("commit", "-q", "-m", f"revision {i}",
                     env={"GIT_AUTHOR_DATE": f"{1700000000+i} +0000",
                          "GIT_COMMITTER_DATE": f"{1700000000+i} +0000"})
            commits.append(self.text("rev-parse", "HEAD"))
        return commits

    @property
    def packs(self):
        return self.path / ".git/objects/pack"

    def pack(self, objects=None, *options):
        prefix = self.packs / "pack"
        args = ["pack-objects", "--threads=1", *options, str(prefix)]
        if objects is None:
            args.insert(1, "--all")
            data = b""
        else:
            data = "".join(x + "\n" for x in objects)
        h = self.text(*args, data=data)
        assert len(h) == (40 if self.fmt == "sha1" else 64)
        return self.packs / f"pack-{h}.pack"


def digest(data, fmt="sha1"):
    return hashlib.new(fmt, data).digest()


def object_header(kind, size):
    result = bytearray([(kind << 4) | (size & 15)])
    size >>= 4
    while size:
        result[-1] |= 128
        result.append(size & 127)
        size >>= 7
    return bytes(result)


def make_pack(entries, fmt="sha1", version=2):
    data = b"PACK" + struct.pack(">II", version, len(entries)) + b"".join(entries)
    return data + digest(data, fmt)


def blob_entry(data):
    return object_header(3, len(data)) + zlib.compress(data)


def chunks(data, header=8):
    n = data[6]
    table = [struct.unpack_from(">4sQ", data, header + 12*i) for i in range(n+1)]
    return {name: (offset, table[i+1][1]) for i, (name, offset) in enumerate(table[:-1])}


@pytest.mark.parametrize("fmt", ["sha1", "sha256"])
@pytest.mark.parametrize("ofs,index_version", [(False, 1), (True, 2), (True, "2,100")])
def test_delta_pack_roundtrip(tmp_path, fmt, ofs, index_version):
    r = Repo(tmp_path / "repo", fmt)
    commits = r.history(12)
    r.git("tag", "-a", "v1", "-m", "release", commits[4])
    objects = r.text("rev-list", "--objects", "--all").splitlines()
    pack = r.pack(None, "--window=20", "--depth=8", "--no-reuse-object",
                  f"--index-version={index_version}",
                  "--delta-base-offset" if ofs else "--no-delta-base-offset")
    index = pack.with_suffix(".idx")
    result = r.text("verify-pack", "-v", index)
    assert result.endswith(f"{pack}: ok")
    assert "chain length =" in result
    assert len([line for line in result.splitlines() if line[:40] in {s[:40] for s in objects}]) == len(objects)
    r.git("index-pack", "--verify", "--strict", "--threads=1", pack)
    r.git("prune-packed")
    assert r.text("rev-list", "--count", "HEAD") == "12"
    assert r.text("show", "HEAD:other.txt") == "other 2"
    assert r.git("fsck", "--full", "--strict") == b""
    # Exercise streaming verification, in-memory reverse indexes, and packed lookup.
    r.git("-c", "core.bigFileThreshold=1", "verify-pack", index)
    r.git("-c", "pack.readReverseIndex=false", "repack", "-a", "-d", "-q", "-f")
    assert r.text("rev-list", "--count", "v1..HEAD") == "7"


@pytest.mark.parametrize("fmt", ["sha1", "sha256"])
def test_index_stdin_keep_promisor_and_empty(tmp_path, fmt):
    r = Repo(tmp_path / "repo", fmt)
    payload = b"packed blob\n"
    data = make_pack([blob_entry(payload)], fmt)
    checksum = data[-len(digest(b"", fmt)):].hex()
    result = r.git("index-pack", "--stdin", "--strict", "--rev-index", "--keep=held for test", data=data)
    assert result == f"keep\t{checksum}\n".encode()
    p = r.packs / f"pack-{checksum}"
    assert p.with_suffix(".keep").read_bytes() == b"held for test\n"
    assert p.with_suffix(".rev").read_bytes()[:12] == struct.pack(">III", 0x52494458, 1, 1 if fmt == "sha1" else 2)
    oid = digest(b"blob " + str(len(payload)).encode() + b"\0" + payload, fmt).hex()
    assert r.git("cat-file", "blob", oid) == payload
    p.with_suffix(".keep").unlink()
    result = r.git("index-pack", "--stdin", "--promisor=remote data", data=data)
    assert result == f"pack\t{checksum}\n".encode()
    assert p.with_suffix(".promisor").read_bytes() == b"remote data\n"
    empty = make_pack([], fmt, version=3)
    result = r.git("index-pack", "--stdin", "--fix-thin", data=empty)
    assert result == f"pack\t{empty[-len(digest(b'', fmt)):].hex()}\n".encode()
    assert r.git("pack-objects", "--non-empty", str(r.packs / "nothing")) == b""
    assert not list(r.packs.glob("nothing-*"))


def test_fix_thin_ref_delta_and_unresolved(tmp_path):
    r = Repo(tmp_path / "repo")
    base = b"abcdefghij"
    oid = r.blob(base)
    delta = bytes([10, 11, 0x90, 10, 1]) + b"!"
    entry = object_header(7, len(delta)) + bytes.fromhex(oid) + zlib.compress(delta)
    data = make_pack([entry])
    p = r.run("index-pack", "--stdin", data=data)
    assert p.returncode == 128
    assert b"pack has 1 unresolved delta" in p.stderr
    result = r.git("index-pack", "--stdin", "--fix-thin", "--strict", "--threads=2", data=data)
    assert result.startswith(b"pack\t")
    target = digest(b"blob 11\0" + base + b"!").hex()
    assert r.git("cat-file", "blob", target) == base + b"!"
    pack = next(r.packs.glob("*.pack"))
    assert struct.unpack_from(">I", pack.read_bytes(), 8)[0] == 2
    assert "chain length = 1: 1 object" in r.text("verify-pack", "-v", pack)
    missing = make_pack([object_header(7, len(delta)) + b"\x01"*20 + zlib.compress(delta)])
    p = r.run("index-pack", "--stdin", "--fix-thin", data=missing)
    assert p.returncode == 128
    assert b"pack has 1 unresolved delta" in p.stderr


@pytest.mark.parametrize("case,message", [
    ("short", b"early EOF"), ("signature", b"pack signature mismatch"),
    ("version", b"pack version 4 unsupported"),
    ("checksum", b"pack is corrupted (SHA1 mismatch)"),
    ("junk", b"pack has junk at the end"),
    ("type", b"unknown object type 5"),
    ("inflate", b"inflate returned"),
    ("delta", b"delta base offset is out of bound"),
])
def test_index_pack_bad_inputs(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    data = make_pack([blob_entry(b"abc")])
    if case == "short":
        data = data[:11]
    elif case == "signature":
        data = b"FAIL" + data[4:]
    elif case == "version":
        data = make_pack([], version=4)
    elif case == "checksum":
        data = data[:-1] + bytes([data[-1] ^ 1])
    elif case == "junk":
        data += b"junk"
    elif case == "type":
        data = make_pack([object_header(5, 3) + zlib.compress(b"abc")])
    elif case == "inflate":
        data = make_pack([object_header(3, 3) + b"\0" * 25])
    elif case == "delta":
        data = make_pack([object_header(6, 3) + b"\x7f" + zlib.compress(b"abc")])
    if case == "junk":
        path = r.path / "junk.pack"
        path.write_bytes(data)
        p = r.run("index-pack", path)
    else:
        p = r.run("index-pack", "--stdin", data=data)
    assert p.returncode == 128
    assert message in p.stderr


@pytest.mark.parametrize("lookup,cache", [(False, False), (True, True)])
def test_pack_bitmap_walk_filters_and_reuse(tmp_path, lookup, cache):
    r = Repo(tmp_path / "repo")
    commits = r.history(18)
    r.git("tag", "-a", "release", "-m", "release", commits[8])
    r.git("-c", f"pack.writeBitmapLookupTable={str(lookup).lower()}",
          "-c", f"pack.writeBitmapHashCache={str(cache).lower()}", "repack", "-a", "-d", "-b", "-q")
    bitmap = next(r.packs.glob("*.bitmap"))
    assert bitmap.read_bytes()[:6] == b"BITM\0\1"
    assert r.text("rev-list", "--test-bitmap", "HEAD") == ""
    assert r.text("rev-list", "--use-bitmap-index", "--count", "HEAD") == "18"
    for filters in [[], ["--filter=blob:none"], ["--filter=blob:limit=100"],
                    ["--filter=tree:0"], ["--filter=object:type=commit"],
                    ["--filter=combine:blob:none+tree:1"]]:
        for revs in [["HEAD"], ["HEAD", f"^{commits[5]}"]]:
            args = ["rev-list", "--objects", "--no-object-names", *filters, *revs]
            plain = set(r.text(*args).splitlines())
            if len(revs) > 1:
                # A bitmap excludes the entire negative closure; ordinary
                # traversal may still emit blobs shared with that closure.
                plain -= set(r.text("rev-list", "--objects", "--no-object-names", commits[5]).splitlines())
            fast = set(r.text("rev-list", "--use-bitmap-index", *args[1:]).splitlines())
            assert fast == plain
            assert commits[-1] in fast
    assert int(r.text("rev-list", "--disk-usage", "--objects", "--use-bitmap-index", "HEAD")) > 0
    # Import a transfer pack into an independent repository, checking exact reachability.
    transfer = r.git("pack-objects", "--stdout", "--revs", "--use-bitmap-index", data="HEAD\n")
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", "--strict", data=transfer)
    assert target.text("rev-list", "--count", commits[-1]) == "18"
    r.history(2, 18)
    assert r.text("rev-list", "--use-bitmap-index", "--count", "HEAD") == "20"
    r.git("repack", "-a", "-d", "-b", "-q")
    assert r.text("rev-list", "--test-bitmap", "HEAD") == ""


def test_cruft_mtimes_and_expiration(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(3)
    orphan = r.blob(b"unreachable cruft\n")
    loose = r.path / ".git/objects" / orphan[:2] / orphan[2:]
    os.utime(loose, (1600000000, 1600000000))
    r.git("repack", "-a", "-d", "--cruft", "-q")
    mtimes = next(r.packs.glob("*.mtimes"))
    raw = mtimes.read_bytes()
    assert raw[:12] == struct.pack(">III", 0x4d544d45, 1, 1)
    assert struct.unpack_from(">I", raw, 12)[0] == 1600000000
    assert raw[-20:] == digest(raw[:-20])
    assert r.git("cat-file", "blob", orphan) == b"unreachable cruft\n"
    r.git("repack", "-a", "-d", "--cruft", "-q")
    assert next(r.packs.glob("*.mtimes")).read_bytes() == raw
    r.git("repack", "-a", "-d", "--cruft", "--cruft-expiration=1700000000", "-q")
    p = r.run("cat-file", "-e", orphan)
    assert p.returncode == 1
    assert not list(r.packs.glob("*.mtimes"))
    assert r.git("fsck", "--full") == b""


@pytest.mark.parametrize("fmt", ["sha1", "sha256"])
def test_midx_bitmap_repack_expire(tmp_path, fmt):
    r = Repo(tmp_path / "repo", fmt)
    r.history(4)
    r.pack()
    r.history(3, 4)
    r.pack()
    assert len(list(r.packs.glob("*.pack"))) == 2
    preferred = sorted(r.packs.glob("*.pack"))[0].name
    r.git("multi-pack-index", "write", "--bitmap", f"--preferred-pack={preferred}")
    midx = r.packs / "multi-pack-index"
    raw = midx.read_bytes()
    assert raw[:6] == b"MIDX" + bytes([1, 1 if fmt == "sha1" else 2])
    assert struct.unpack_from(">I", raw, 8)[0] == 2
    assert raw[-len(digest(b"", fmt)):] == digest(raw[:-len(digest(b"", fmt))], fmt)
    r.git("multi-pack-index", "verify")
    assert r.text("rev-list", "--test-bitmap", "HEAD") == ""
    assert r.text("rev-list", "--use-bitmap-index", "--count", "HEAD") == "7"
    r.git("multi-pack-index", "repack", "--batch-size=1")
    r.git("multi-pack-index", "repack", "--batch-size=0")
    r.git("multi-pack-index", "expire")
    r.git("multi-pack-index", "verify")
    assert len(list(r.packs.glob("*.pack"))) == 1
    assert r.text("rev-list", "--count", "HEAD") == "7"
    assert r.git("fsck", "--full") == b""


def test_pack_refs_include_exclude_and_prune(tmp_path):
    r = Repo(tmp_path / "repo")
    head = r.history(1)[0]
    r.git("branch", "keep")
    r.git("branch", "packed")
    r.git("tag", "light")
    r.git("tag", "-a", "annotated", "-m", "tag")
    r.git("pack-refs", "--include=refs/heads/*", "--exclude=refs/heads/keep", "--no-prune")
    raw = (r.path / ".git/packed-refs").read_text()
    assert f"{head} refs/heads/main\n" in raw
    assert "refs/heads/keep" not in raw
    assert (r.path / ".git/refs/heads/main").exists()
    r.git("pack-refs", "--all", "--prune")
    raw = (r.path / ".git/packed-refs").read_text()
    assert f"^{head}\n" in raw
    assert not (r.path / ".git/refs/heads/main").exists()
    assert r.text("show-ref", "--verify", "refs/heads/keep") == f"{head} refs/heads/keep"
    r.git("pack-refs", "--auto")
    r.git("pack-refs", "--no-all")
    assert r.text("rev-parse", "annotated^{}") == head


@pytest.mark.parametrize("fmt,version", [("sha1", 1), ("sha1", 2), ("sha256", 2)])
def test_commit_graph_split_bloom_and_octopus(tmp_path, fmt, version):
    r = Repo(tmp_path / "repo", fmt)
    commits = r.history(5)
    tree = r.text("rev-parse", "HEAD^{tree}")
    sides = [r.text("commit-tree", tree, "-p", commits[0], data=f"side {i}\n") for i in range(3)]
    parents = [a for c in [commits[-1], *sides] for a in ("-p", c)]
    merge = r.text("commit-tree", tree, *parents, data="octopus\n")
    r.git("update-ref", "refs/heads/main", merge)
    r.git("repack", "-a", "-d", "-q")
    r.git("-c", f"commitGraph.generationVersion={version}", "commit-graph", "write",
          "--reachable", "--changed-paths", "--split=no-merge", "--max-new-filters=3")
    chain = r.path / ".git/objects/info/commit-graphs/commit-graph-chain"
    assert len(chain.read_text().splitlines()) == 1
    r.history(3, 5)
    r.git("commit-graph", "write", "--reachable", "--changed-paths", "--split=no-merge")
    assert len(chain.read_text().splitlines()) == 2
    r.git("commit-graph", "verify", "--shallow")
    r.git("commit-graph", "verify")
    assert r.text("rev-list", "--count", "HEAD") == "12"
    expected = r.git("-c", "core.commitGraph=false", "log", "--format=%H", "--", "dir/data.txt")
    assert r.git("log", "--format=%H", "--", "dir/data.txt") == expected
    r.git("commit-graph", "write", "--reachable", "--split=replace", "--changed-paths")
    assert len(chain.read_text().splitlines()) == 1
    r.git("commit-graph", "verify")
    r.git("commit-graph", "write", "--reachable", "--changed-paths")
    graph = r.path / ".git/objects/info/commit-graph"
    raw = graph.read_bytes()
    assert raw[:6] == b"CGPH" + bytes([1, 1 if fmt == "sha1" else 2])
    assert b"EDGE" in chunks(raw)
    r.git("commit-graph", "verify")
    assert r.git("fsck", "--full") == b""
