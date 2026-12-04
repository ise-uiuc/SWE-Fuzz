import random
import struct
import zlib

import pytest

from test_r1_pack_cli import Repo, blob_entry, chunks, digest, make_pack, object_header
from test_r1_advanced import overwrite
from test_r1_formats import rehash


def test_packing_attributes_tag_chains_edges_and_limits(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(6)
    r.git("tag", "-a", "inner", "-m", "inner", "HEAD")
    r.git("tag", "-a", "outer", "-m", "outer", "inner")
    tags = [r.text("rev-parse", tag) for tag in ("inner", "outer")]
    (r.path / ".gitattributes").write_text("dir/data.txt -delta\n")
    r.git("add", ".gitattributes")
    r.git("commit", "-q", "-m", "attributes")
    transfer = r.git("pack-objects", "--stdout", "--revs", "--include-tag", data="HEAD\n")
    t = Repo(tmp_path / "target")
    t.git("index-pack", "--stdin", "--strict", data=transfer)
    assert [t.text("cat-file", "-t", tag) for tag in tags] == ["tag", "tag"]
    blob = r.text("rev-parse", "HEAD:dir/data.txt")
    objects = f"-{commits[2]}\n{blob} dir/data.txt\n{blob} dir/data.txt\n"
    transfer = r.git("pack-objects", "--stdout", "--window=4", data=objects)
    assert struct.unpack_from(">I", transfer, 8)[0] == 1
    p = r.run("-c", "pack.deltaCacheLimit=2000000", "pack-objects", "--depth=5000", "--max-pack-size=10",
              str(r.path / "limited"), data=blob + "\n")
    assert p.returncode == 0
    assert b"delta chain depth 5000 is too deep, forcing 4095" in p.stderr
    assert b"pack.deltaCacheLimit is too high, forcing 1048575" in p.stderr
    assert b"minimum pack size limit is 1 MiB" in p.stderr
    for opts in (["--window=-1", "--depth=-1"], ["--incremental"], ["--keep-pack=" + r.pack().name],
                 ["--honor-pack-keep"]):
        pack = r.git("pack-objects", "--stdout", *opts, data=blob + "\n")
        assert pack[:8] == b"PACK\0\0\0\2"
        assert struct.unpack_from(">I", pack, 8)[0] == (0 if opts[0] == "--incremental" or opts[0].startswith("--keep-pack=") else 1)


@pytest.mark.parametrize("revs,content,message", [
    (False, "garbage\n", "expected object ID, got garbage"),
    (False, "-garbage\n", "expected edge object ID, got garbage"),
    (True, "--bad\n", "not a rev '--bad'"),
    (True, "--shallow nope\n", "not an object name 'nope'"),
    (True, "missing-ref\n", "bad revision 'missing-ref'"),
])
def test_pack_objects_bad_stdin(tmp_path, revs, content, message):
    r = Repo(tmp_path / "repo")
    p = r.run("pack-objects", "--stdout", *(["--revs"] if revs else []), data=content)
    assert p.returncode == 128
    assert message.encode() in p.stderr


def test_revision_toggles_and_explicit_shallow_boundary(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(6)
    pack = r.git("pack-objects", "--stdout", "--revs", data=f"HEAD\n--not\n{commits[2]}\n\n")
    expected = set(r.text("rev-list", "--objects", "--no-object-names", "HEAD", f"^{commits[2]}").splitlines())
    assert struct.unpack_from(">I", pack, 8)[0] == len(expected)
    pack = r.git("pack-objects", "--stdout", "--revs", data=f"--shallow {commits[3]}\nHEAD\n")
    t = Repo(tmp_path / "target")
    t.git("index-pack", "--stdin", data=pack)
    (t.path / ".git/shallow").write_text(commits[3] + "\n")
    assert t.text("rev-list", "--count", commits[-1]) == "3"


@pytest.mark.parametrize("path_walk", [False, True])
def test_delta_islands_and_tree_regions(tmp_path, path_walk):
    r = Repo(tmp_path / "repo")
    commits = r.history(6)
    r.git("branch", "island/one", commits[3])
    r.git("branch", "island/two", commits[-1])
    r.git("config", "pack.island", "refs/heads/island/(.*)")
    r.git("config", "pack.islandCore", "one")
    pack = r.pack(None, "--delta-islands", "--path-walk" if path_walk else "--no-path-walk",
                  "--write-bitmap-index")
    assert r.text("verify-pack", "-v", pack).endswith(f"{pack}: ok")
    assert r.text("rev-list", "--use-bitmap-index", "--all", "--count") == "6"
    r.git("fsck", "--full")
    pack = r.git("pack-objects", "--stdout", "--all", "--path-walk", "--filter=tree:1")
    assert pack[:4] == b"PACK"
    assert struct.unpack_from(">I", pack, 8)[0] == len(set(r.text("rev-list", "--objects", "--no-object-names", "--all", "--filter=tree:1").splitlines()))


def test_missing_blob_modes(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    missing = r.text("rev-parse", "HEAD:dir/data.txt")
    (r.path / ".git/objects" / missing[:2] / missing[2:]).unlink()
    p = r.run("pack-objects", "--stdout", "--all")
    assert p.returncode == 128
    assert f"unable to read {missing}".encode() in p.stderr
    expected = {line for line in r.text("rev-list", "--objects", "--no-object-names", "--missing=print", "--all").splitlines() if not line.startswith("?")}
    for args in (["--missing=allow-any"], ["--exclude-promisor-objects-best-effort"],
                 ["--missing=allow-any", "--path-walk"]):
        pack = r.git("pack-objects", "--stdout", "--all", *args)
        assert struct.unpack_from(">I", pack, 8)[0] == len(expected)


def test_keep_large_cruft_and_newer_duplicate_mtime(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    data = random.Random(15).randbytes(1100000)
    oid = r.blob(data)
    loose = r.path / ".git/objects" / oid[:2] / oid[2:]
    os_module = __import__("os")
    os_module.utime(loose, (1600000000, 1600000000))
    r.git("repack", "-a", "-d", "--cruft", "--max-cruft-size=1m", "-q")
    original = next(r.packs.glob("*.mtimes"))
    assert struct.unpack_from(">I", original.read_bytes(), 12)[0] == 1600000000
    loose.parent.mkdir(exist_ok=True)
    loose.write_bytes(zlib.compress(b"blob " + str(len(data)).encode() + b"\0" + data))
    os_module.utime(loose, (1800000000, 1800000000))
    r.git("repack", "-a", "-d", "--cruft", "--max-cruft-size=1m", "-q")
    assert r.git("cat-file", "blob", oid) == data
    values = [struct.unpack_from(">I", f.read_bytes(), 12)[0] for f in r.packs.glob("*.mtimes")]
    assert 1800000000 in values
    r.git("repack", "-a", "-d", "--cruft", "--combine-cruft-below-size=2m", "-q")
    assert len(list(r.packs.glob("*.mtimes"))) == 1
    assert struct.unpack_from(">I", next(r.packs.glob("*.mtimes")).read_bytes(), 12)[0] == 1800000000


@pytest.mark.parametrize("case,message", [("delta", b"failed to apply delta"),
                                          ("base", b"failed to validate delta base reference")])
def test_pack_reader_broken_delta(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    base = b"abc"
    base_oid = digest(b"blob 3\0abc")
    delta = b"\x03\x04\x90\x03\x01!"
    entry = object_header(7, len(delta)) + base_oid + zlib.compress(delta)
    data = make_pack([blob_entry(base), entry])
    r.git("index-pack", "--stdin", "--no-rev-index", data=data)
    file = r.packs / f"pack-{data[-20:].hex()}.pack"
    offset = 12 + len(blob_entry(base))
    raw = bytearray(data)
    if case == "base":
        raw[offset+1:offset+21] = bytes([0xff])*20
    else:
        bad = b"\x03\x04\x00\x03\x01!"
        compressed = zlib.compress(bad)
        assert len(compressed) == len(zlib.compress(delta))
        raw[offset+21:-20] = compressed
    raw = rehash(raw)
    overwrite(file, raw)
    idx_file = file.with_suffix(".idx")
    idx = bytearray(idx_file.read_bytes())
    idx[-40:-20] = raw[-20:]
    # CRC table follows the two object IDs in a version 2 index.
    target_oid = digest(b"blob 4\0abc!")
    order = sorted([base_oid, target_oid])
    struct.pack_into(">I", idx, 1032 + 40 + 4*order.index(target_oid), zlib.crc32(raw[offset:-20]))
    overwrite(idx_file, rehash(idx))
    p = r.run("fsck", "--full") if case == "base" else r.run("cat-file", "blob", target_oid.hex())
    assert p.returncode == (1 if case == "base" else 128)
    assert message in p.stderr


def test_commit_graph_all_packs_merge_and_bloom_versions(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(4)
    r.pack()
    r.git("commit-graph", "write", "--changed-paths")  # default: enumerate every pack
    r.git("commit-graph", "verify")
    r.git("commit-graph", "write", "--reachable", "--split=no-merge", "--changed-paths")
    directory = r.path / ".git/objects/info/commit-graphs"
    chain = directory / "commit-graph-chain"
    r.history(2, 4)
    r.git("-c", "commitGraph.changedPathsVersion=1", "commit-graph", "write", "--reachable",
          "--split=no-merge", "--changed-paths")
    assert len(chain.read_text().splitlines()) == 2
    r.history(4, 6)
    r.git("commit-graph", "write", "--reachable", "--split", "--changed-paths", "--expire-time=2000000000")
    assert len(chain.read_text().splitlines()) == 1
    r.git("commit-graph", "verify")
    assert r.text("rev-list", "--count", "HEAD") == "10"
    assert r.git("fsck", "--full") == b""
