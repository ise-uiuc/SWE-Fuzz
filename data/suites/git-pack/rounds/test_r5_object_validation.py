import struct
import zlib

import pytest

from test_r1_pack_cli import Repo, blob_entry, digest, make_pack, object_header
from test_r1_advanced import overwrite


def typed_entry(kind, body):
    return object_header(kind, len(body)) + zlib.compress(body)


@pytest.mark.parametrize("blob_first", [False, True])
def test_strict_index_pack_rejects_tree_link_to_blob(tmp_path, blob_first):
    r = Repo(tmp_path / "repo")
    body = b"linked as the wrong type\n"
    # Derive the object ID using the canonical object header.
    oid = digest(b"blob " + str(len(body)).encode() + b"\0" + body).hex()
    tree = b"40000 child\0" + bytes.fromhex(oid)
    entries = [typed_entry(2, tree), blob_entry(body)]
    if blob_first:
        entries.reverse()
    p = r.run("index-pack", "--stdin", "--strict", data=make_pack(entries))
    assert p.returncode == 128
    message = b"Not all child objects of" if blob_first else f"invalid blob object {oid}".encode()
    assert message in p.stderr


@pytest.mark.parametrize("flag", ["--strict", "--fsck-objects"])
def test_index_pack_fscks_gitmodules_blob_after_tree(tmp_path, flag):
    r = Repo(tmp_path / "repo")
    body = b'[submodule "bad"]\n\tpath = --bad\n\turl = ../remote\n'
    oid = digest(b"blob " + str(len(body)).encode() + b"\0" + body)
    tree = b"100644 .gitmodules\0" + oid
    p = r.run("index-pack", "--stdin", flag,
              data=make_pack([typed_entry(2, tree), blob_entry(body)]))
    assert p.returncode == 128
    assert b"gitmodulesPath: disallowed submodule path: --bad" in p.stderr
    assert b"fsck error in packed object" in p.stderr


def test_index_pack_existing_loose_object_has_corrupt_zlib_checksum(tmp_path):
    r = Repo(tmp_path / "repo")
    body = b"header survives but content does not\n"
    oid = r.blob(body)
    file = r.path / ".git/objects" / oid[:2] / oid[2:]
    corrupt = bytearray(zlib.compress(b"blob " + str(len(body)).encode() + b"\0" + body))
    corrupt[-1] ^= 1
    overwrite(file, corrupt)
    p = r.run("index-pack", "--stdin", data=make_pack([blob_entry(body)]))
    assert p.returncode == 128
    assert b"inflate: data stream error (incorrect data check)" in p.stderr
    assert f"loose object {oid} (stored in .git/objects/{oid[:2]}/{oid[2:]}) is corrupt".encode() in p.stderr


@pytest.mark.parametrize("options,message", [
    (["--depth=4096"], b"delta chain depth 4096 is too deep, forcing 4095"),
    (["-c", "pack.deltaCacheLimit=1048576"], b"pack.deltaCacheLimit is too high, forcing 1048575"),
])
def test_pack_objects_clamps_bitfield_limits(tmp_path, options, message):
    r = Repo(tmp_path / "repo")
    config = options if options[0] == "-c" else []
    opts = [] if config else options
    p = r.run(*config, "pack-objects", "--stdout", *opts)
    assert p.returncode == 0
    assert p.stdout == make_pack([])
    assert message in p.stderr


def test_pack_objects_invalid_pack_reuse_config(tmp_path):
    r = Repo(tmp_path / "repo")
    p = r.run("-c", "pack.allowPackReuse=unknown", "pack-objects", "--stdout")
    assert p.returncode == 128
    assert b"invalid pack.allowPackReuse value: 'unknown'" in p.stderr


def test_index_pack_in_subdirectory_indexes_named_file(tmp_path):
    r = Repo(tmp_path / "repo")
    sub = r.path / "nested"
    sub.mkdir()
    data = make_pack([blob_entry(b"subdirectory indexing\n")])
    (sub / "input.pack").write_bytes(data)
    p = r.run("-C", "nested", "index-pack", "--threads=1", "input.pack")
    assert p.returncode == 0, p.stderr
    assert p.stdout == data[-20:].hex().encode() + b"\n"
    assert (sub / "input.idx").read_bytes()[-40:-20] == data[-20:]
    assert (sub / "input.rev").read_bytes()[:12] == struct.pack(">III", 0x52494458, 1, 1)


def test_promisor_import_records_malformed_tree_without_strict_validation(tmp_path):
    r = Repo(tmp_path / "repo")
    body = b"100644 short\0" + b"\x12" * 7
    pack = make_pack([typed_entry(2, body)])
    p = r.run("index-pack", "--stdin", "--promisor", data=pack)
    assert p.returncode == 0
    assert p.stdout == f"pack\t{pack[-20:].hex()}\n".encode()
    assert b"too-short tree object" in p.stderr
    oid = digest(b"tree " + str(len(body)).encode() + b"\0" + body).hex()
    assert r.git("cat-file", "tree", oid) == body
