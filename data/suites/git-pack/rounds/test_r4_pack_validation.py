import struct
import zlib

import pytest

from test_r1_pack_cli import Repo, blob_entry, digest, make_pack, object_header
from test_r1_edges import varint
from test_r3_delta_recovery import install_indexed_pack


@pytest.mark.parametrize("threshold", [1, 512, 513])
def test_verify_pack_rejects_wrong_object_hash_in_index(tmp_path, threshold):
    r = Repo(tmp_path / "repo")
    oid = "12" * 20
    pack = install_indexed_pack(r, [oid], [blob_entry(b"x" * 512)])
    p = r.run("-c", f"core.bigFileThreshold={threshold}", "fsck", "--full")
    assert p.returncode == 1
    assert f"packed {oid} from ".encode() in p.stderr
    assert pack.name.encode() + b" is corrupt" in p.stderr


def test_verify_pack_stream_rejects_invalid_compressed_blob(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = "34" * 20
    entry = object_header(3, 1000) + b"\0" * 32
    pack = install_indexed_pack(r, [oid], [entry])
    p = r.run("-c", "core.bigFileThreshold=1", "fsck", "--full")
    assert p.returncode == 1
    assert f"packed {oid} from ".encode() in p.stderr
    assert pack.name.encode() + b" is corrupt" in p.stderr


@pytest.mark.parametrize("broken", ["zero-size", "inflate", "missing-base", "ofs-zero", "ofs-middle", "ofs-overflow"])
def test_cat_file_delta_metadata_rejects_invalid_representation(tmp_path, broken):
    r = Repo(tmp_path / "repo")
    base = b"abcdefghij"
    base_oid = digest(b"blob 10\0" + base).hex()
    oid = digest(b"blob 11\0" + base + b"!").hex()
    delta = varint(10) + varint(11) + b"\x90\x0a\x01!"
    base_entry = blob_entry(base)
    if broken.startswith("ofs"):
        # The delta starts at 12 + len(base_entry).
        distance = {"ofs-zero": b"\0", "ofs-middle": bytes([len(base_entry)-1]),
                    "ofs-overflow": b"\xff" * 12 + b"\x7f"}[broken]
        entry = object_header(6, len(delta)) + distance + zlib.compress(delta)
        format_string = "%(objectname) %(deltabase)"
    else:
        if broken == "zero-size":
            delta = b"\x0a\0"
        compressed = b"\0" * 30 if broken == "inflate" else zlib.compress(delta)
        base_ref = bytes.fromhex("56" * 20 if broken == "missing-base" else base_oid)
        entry = object_header(7, len(delta)) + base_ref + compressed
        format_string = "%(objectname) %(objectsize)"
    install_indexed_pack(r, [base_oid, oid], [base_entry, entry])
    p = r.run("cat-file", f"--batch-check={format_string}", data=oid + "\n")
    assert p.returncode == 0
    assert p.stdout == f"{oid} missing\n".encode()
    if broken == "inflate":
        assert b"delta data unpack-initial failed" in p.stderr


def test_index_pack_valid_header_but_unreadable_existing_body(tmp_path):
    r = Repo(tmp_path / "repo")
    value = b"matching header with incomplete data\n" * 100
    oid = r.blob(value)
    pack = install_indexed_pack(r, [oid], [object_header(3, len(value)) + b"\0" * 32])
    (r.path / ".git/objects" / oid[:2] / oid[2:]).unlink()
    p = r.run("index-pack", "--stdin", data=make_pack([blob_entry(value)]))
    assert p.returncode == 128
    assert f"packed object {oid} (stored in .git/objects/pack/{pack.name}) is corrupt".encode() in p.stderr


