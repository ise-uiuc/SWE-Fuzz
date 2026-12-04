"""Read and import intentionally damaged packs through public Git commands."""
import struct
import zlib

import pytest

from test_r1_pack_cli import Repo, blob_entry, digest, make_pack, object_header
from test_r1_advanced import overwrite
from test_r1_formats import rehash


@pytest.mark.parametrize("case,message", [
    ("short", b"far too short to be a packfile"),
    ("signature", b"not a GIT packfile"),
    ("version", b"version 4 and not supported"),
    ("count", b"claims to have 2 objects while index indicates 1 objects"),
    ("trailer", b"does not match index"),
])
def test_packed_lookup_validates_pack_header(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"header lookup\n")
    pack = r.pack([oid])
    r.git("prune-packed")
    raw = bytearray(pack.read_bytes())
    if case == "short":
        raw = raw[:10]
    elif case == "signature":
        raw[:4] = b"FAIL"
    elif case == "version":
        struct.pack_into(">I", raw, 4, 4)
    elif case == "count":
        struct.pack_into(">I", raw, 8, 2)
    else:
        raw[-1] ^= 1
    overwrite(pack, raw)
    p = r.run("cat-file", "--batch", data=oid + "\n")
    assert p.returncode == 0
    assert p.stdout == f"{oid} missing\n".encode()
    assert message in p.stderr
    p = r.run("pack-objects", "--stdin-packs", "--stdout", data=pack.name + "\n")
    assert p.returncode == 128
    assert f"packfile .git/objects/pack/{pack.name} cannot be accessed".encode() in p.stderr


@pytest.mark.parametrize("kind,body,message", [
    (4, b"garbage\n", b"invalid tag"),
    (2, b"garbage\n", b"fsck error in packed object"),
])
def test_strict_import_invalid_nonblob_objects(tmp_path, kind, body, message):
    r = Repo(tmp_path / "repo")
    data = make_pack([object_header(kind, len(body)) + zlib.compress(body)])
    p = r.run("index-pack", "--stdin", "--strict", data=data)
    assert p.returncode == 128
    assert message in p.stderr


@pytest.mark.parametrize("size,status", [(2, -5), (4, 1)])
def test_import_rejects_inflated_size_mismatch(tmp_path, size, status):
    r = Repo(tmp_path / "repo")
    data = make_pack([object_header(3, size) + zlib.compress(b"abc")])
    p = r.run("index-pack", "--stdin", data=data)
    assert p.returncode == 128
    assert f"pack has bad object at offset 12: inflate returned {status}".encode() in p.stderr


@pytest.mark.parametrize("version", [0, 1])
def test_index_signature_with_unsupported_low_version(tmp_path, version):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"index version\n")
    pack = r.pack([oid])
    r.git("prune-packed")
    raw = bytearray(pack.with_suffix(".idx").read_bytes())
    struct.pack_into(">I", raw, 4, version)
    overwrite(pack.with_suffix(".idx"), raw)
    p = r.run("cat-file", "--batch-check", data=oid + "\n")
    assert p.returncode == 0
    assert p.stdout == f"{oid} missing\n".encode()
    assert f"version {version} and is not supported by this binary".encode() in p.stderr


@pytest.mark.parametrize("case", ["past-end", "unsigned-overflow"])
def test_lookup_rejects_invalid_index_offsets(tmp_path, case):
    r = Repo(tmp_path / "repo")
    oids = sorted([r.blob(b"one\n"), r.blob(b"two\n")])
    pack = r.pack(oids)
    r.git("prune-packed")
    raw = bytearray(pack.with_suffix(".idx").read_bytes())
    offset_table = 8 + 1024 + len(oids) * 24
    if case == "past-end":
        struct.pack_into(">I", raw, offset_table, 100000)
        message = b"offset beyond end of packfile (truncated pack?)"
    else:
        struct.pack_into(">I", raw, offset_table, 0x80000000)
        raw[-40:-40] = struct.pack(">Q", 0xffffffffffffffff)
        # The bounds comparison also rejects offsets outside signed off_t.
        message = b"offset beyond end of packfile (truncated pack?)"
    overwrite(pack.with_suffix(".idx"), rehash(raw))
    p = r.run("cat-file", "blob", oids[0])
    assert p.returncode == 128
    assert message in p.stderr


def test_object_list_edges_duplicate_and_unavailable_bases(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(2)
    oid = r.text("rev-parse", "HEAD:dir/data.txt")
    tree = r.text("rev-parse", f"{commits[0]}^{{tree}}")
    # Raw object-list input supports '-' edge records, unlike --revs input.
    # Duplicate trees and a blob edge exercise unavailable/duplicate bases.
    edges = [commits[0], commits[0], tree, oid, "12" * 20, commits[-1]]
    data = "".join("-" + edge + "\n" for edge in edges) + oid + " dir/data.txt\n"
    transfer = r.git("pack-objects", "--stdout", "--window=4", data=data)
    assert struct.unpack_from(">I", transfer, 8)[0] == 1
    assert transfer[-20:] == digest(transfer[:-20])
    target = Repo(tmp_path / "target")
    base = r.git("show", f"{commits[0]}:dir/data.txt")
    target.blob(base)
    target.git("index-pack", "--stdin", "--fix-thin", data=transfer)
    assert target.git("cat-file", "blob", oid) == (r.path / "dir/data.txt").read_bytes()


def test_malformed_edge_record_is_reported(tmp_path):
    r = Repo(tmp_path / "repo")
    p = r.run("pack-objects", "--stdout", data="-not-an-object\n")
    assert p.returncode == 128
    assert b"expected edge object ID, got garbage:\n -not-an-object" in p.stderr


@pytest.mark.parametrize("key,value,message", [
    ("pack.threads", "-2", b"invalid number of threads specified (-2)"),
    ("pack.indexVersion", "3", b"bad pack.indexVersion=3"),
])
def test_packing_invalid_config_values(tmp_path, key, value, message):
    r = Repo(tmp_path / "repo")
    p = r.run("-c", f"{key}={value}", "pack-objects", "--stdout")
    assert p.returncode == 128
    assert message in p.stderr
