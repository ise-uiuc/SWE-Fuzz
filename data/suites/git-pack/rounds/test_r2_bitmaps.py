import struct

import pytest

from test_r1_pack_cli import Repo, digest, chunks
from test_r1_formats import rehash
from test_r1_advanced import overwrite
from test_r2_deltas import chain_pack


def bitmap_parts(raw):
    """EWAH serialization is bit-size, word-count, words, RLW position."""
    pos = 32
    parts = []
    for _ in range(4):
        words = struct.unpack_from(">I", raw, pos+4)[0]
        end = pos + 12 + 8*words
        parts.append(bytes(raw[pos:end]))
        pos = end
    return parts, pos


@pytest.mark.parametrize("case,message", [
    ("missing-type", b"not found in type bitmaps"),
    ("duplicate-type", b"does not have a unique type"),
    ("wrong-type", b"real type 'commit', expected: 'tree'"),
    ("commit-index", b"commit index 4294967295 out of range"),
    ("xor-offset", b"corrupted bitmap pack index"),
    ("duplicate-entry", b"duplicate entry in bitmap index"),
])
def test_bitmap_type_and_entry_validation(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    r.history(4)
    r.git("-c", "pack.writeBitmapHashCache=false", "-c", "pack.writeBitmapLookupTable=false",
          "repack", "-a", "-d", "-b", "-q")
    file = next(r.packs.glob("*.bitmap"))
    raw = bytearray(file.read_bytes())
    parts, entries = bitmap_parts(raw)
    if case == "missing-type":
        parts[0] = struct.pack(">IIQI", 0, 1, 0, 0)
    elif case == "duplicate-type":
        parts[1] = parts[0]
    elif case == "wrong-type":
        parts[0], parts[1] = parts[1], parts[0]
    elif case == "commit-index":
        struct.pack_into(">I", raw, entries, 0xffffffff)
    elif case == "xor-offset":
        raw[entries+4] = 1
    else:
        # Two bitmap entries with the same commit position are invalid.
        words = struct.unpack_from(">I", raw, entries+10)[0]
        second = entries + 6 + 12 + 8*words
        raw[second:second+4] = raw[entries:entries+4]
    if case.endswith("type"):
        raw = raw[:32] + b"".join(parts) + raw[entries:]
    overwrite(file, rehash(raw))
    p = r.run("rev-list", "--test-bitmap", "HEAD")
    assert p.returncode == (0 if case == "duplicate-entry" else 128)
    assert message in p.stderr


@pytest.mark.parametrize("case,message", [
    ("xor-row", b"triplet position out of index"),
    ("xor-commit", b"commit index 4294967295 out of range"),
    ("xor-header", b"truncated header for bitmap of commit"),
    ("xor-ewah", b"failed to load bitmap index (corrupted?)"),
    ("ewah", b"failed to load bitmap index (corrupted?)"),
])
def test_lazy_bitmap_xor_lookup_errors_fall_back(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    r.history(8)
    r.git("-c", "pack.writeBitmapHashCache=false", "-c", "pack.writeBitmapLookupTable=true",
          "repack", "-a", "-d", "-b", "-q")
    file = next(r.packs.glob("*.bitmap"))
    raw = bytearray(file.read_bytes())
    count = struct.unpack_from(">I", raw, 8)[0]
    start = len(raw)-20-count*16
    # Find the table row for HEAD, using its position in the pack index.
    index = next(r.packs.glob("*.idx")).read_bytes()
    n = struct.unpack_from(">I", index, 1028)[0]
    ids = [index[1032+20*i:1052+20*i].hex() for i in range(n)]
    head_pos = ids.index(r.text("rev-parse", "HEAD"))
    row = next(i for i in range(count) if struct.unpack_from(">I", raw, start+16*i)[0] == head_pos)
    pos = start+16*row
    if case == "xor-row":
        struct.pack_into(">I", raw, pos+12, count)
    elif case == "ewah":
        offset = struct.unpack_from(">Q", raw, pos+4)[0]
        struct.pack_into(">I", raw, pos+12, 0xffffffff)
        struct.pack_into(">I", raw, offset+10, 0xffffffff)
    else:
        other = (row+1) % count
        opos = start+16*other
        struct.pack_into(">I", raw, pos+12, other)
        struct.pack_into(">I", raw, opos+12, 0xffffffff)
        if case == "xor-commit":
            struct.pack_into(">I", raw, opos, 0xffffffff)
        elif case == "xor-header":
            struct.pack_into(">Q", raw, opos+4, len(raw)-2)
        else:
            offset = struct.unpack_from(">Q", raw, opos+4)[0]
            struct.pack_into(">I", raw, offset+10, 0xffffffff)
    overwrite(file, rehash(raw))
    p = r.run("rev-list", "--use-bitmap-index", "--count", "HEAD")
    assert p.returncode == 0
    assert p.stdout == b"8\n"
    assert message in p.stderr


@pytest.mark.parametrize("incremental", [False, True])
@pytest.mark.parametrize("reuse", ["multi", "single", "false"])
def test_multi_pack_bitmap_transfer_reuse_and_loose_filters(tmp_path, incremental, reuse):
    r = Repo(tmp_path / "repo")
    for layer in range(3):
        r.history(8, layer*8)
        r.pack(None, "--unpacked", "--delta-base-offset")
        r.git("prune-packed")
        if incremental:
            r.git("multi-pack-index", "write", "--incremental", "--bitmap")
    if not incremental:
        # A duplicate pack creates a pack with zero selected bitmap objects.
        r.pack(None, "--window=0", "--no-reuse-delta")
        r.git("multi-pack-index", "write", "--bitmap")
    r.history(2, 24)
    head = r.text("rev-parse", "HEAD")
    for revs in ("HEAD\n", "HEAD\n^HEAD~10\n"):
        transfer = r.git("-c", f"pack.allowPackReuse={reuse}", "pack-objects", "--stdout", "--revs",
                         "--use-bitmap-index", "--delta-base-offset", data=revs)
        assert transfer[-20:] == digest(transfer[:-20])
        target = Repo(tmp_path / ("full" if "^" not in revs else "partial"))
        target.git("index-pack", "--stdin", "--strict" if "^" not in revs else "--fsck-objects", data=transfer)
        assert target.git("show", f"{head}:dir/data.txt") == (r.path / "dir/data.txt").read_bytes()
        if "^" not in revs:
            assert target.text("rev-list", "--count", head) == "26"
    for limit in (1, 100, 20000):
        args = ["rev-list", "--objects", "--no-object-names", f"--filter=blob:limit={limit}", "HEAD"]
        expected = set(r.text(*args).splitlines())
        assert set(r.text("rev-list", "--use-bitmap-index", *args[1:]).splitlines()) == expected
    assert r.text("rev-list", "--use-bitmap-index", "--disk-usage", "HEAD") == r.text("rev-list", "--disk-usage", "HEAD")


def test_bitmap_thin_reuses_external_delta_base(tmp_path):
    r = Repo(tmp_path / "repo")
    data, oids, values = chain_pack(5)
    r.git("index-pack", "--stdin", data=data)
    commits = []
    for i, oid in enumerate(oids):
        tree = r.text("mktree", data=f"100644 blob {oid}\tdata\n")
        parents = ["-p", commits[-1]] if commits else []
        commit = r.text("commit-tree", tree, *parents, data=f"blob version {i}\n")
        commits.append(commit)
    r.git("update-ref", "refs/heads/main", commits[-1])
    r.git("repack", "-a", "-d", "-b", "-q", "--window=0")
    base_transfer = r.git("pack-objects", "--stdout", "--revs", data=commits[-2] + "\n")
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", data=base_transfer)
    transfer = r.git("-c", "pack.allowPackReuse=false", "pack-objects", "--stdout", "--revs", "--thin",
                     "--use-bitmap-index", "--window=0", data=f"HEAD\n^{commits[-2]}\n")
    assert struct.unpack_from(">I", transfer, 8)[0] == 3
    target.git("index-pack", "--stdin", "--fix-thin", "--strict", data=transfer)
    assert target.git("cat-file", "blob", oids[-1]) == values[-1]
    assert target.text("rev-list", "--count", commits[-1]) == "6"


def test_local_partial_clone_writes_promisor_ref_information(tmp_path):
    source = Repo(tmp_path / "source")
    commits = source.history(3)
    source.git("config", "uploadpack.allowFilter", "true")
    target = tmp_path / "clone"
    source.git("clone", "-q", "--no-checkout", "--filter=blob:none", source.path.as_uri(), target)
    promisor = next((target / ".git/objects/pack").glob("*.promisor"))
    lines = set(promisor.read_text().splitlines())
    assert f"{commits[-1]} refs/heads/main" in lines
    assert source.text("-C", target, "rev-list", "--count", "HEAD") == "3"
    assert source.git("-C", target, "show", "HEAD:other.txt") == b"other 2\n"


def test_preferred_bitmap_refs_and_noncommit_refs(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(8)
    r.git("branch", "preferred", commits[1])
    r.git("branch", "unmatched", commits[2])
    r.git("tag", "blob-tip", r.blob(b"standalone tag target\n"))
    r.git("symbolic-ref", "refs/heads/dangling", "refs/heads/missing")
    r.git("config", "pack.preferBitmapTips", "refs/heads/preferred")
    r.git("config", "--add", "pack.preferBitmapTips", "refs/tags/")
    r.pack()
    p = r.run("multi-pack-index", "write", "--bitmap")
    assert p.returncode == 0, p.stderr
    assert p.stdout == b""
    assert b"OK!" in r.run("rev-list", "--test-bitmap", "preferred").stderr
    r.git("symbolic-ref", "--delete", "refs/heads/dangling")
    assert r.text("rev-list", "--count", "--all", "--use-bitmap-index") == "8"
