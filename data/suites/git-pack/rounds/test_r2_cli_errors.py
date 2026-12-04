import os
import random
import struct
import subprocess
import zlib

import pytest

from test_r1_pack_cli import Repo, digest, make_pack, blob_entry
from test_r2_storage import loose_copy


@pytest.mark.parametrize("opts", [
    ["--threads="], ["--threads=nope"], ["--threads=-1"],
    ["--progress-title"], ["--progress-title", "first", "--progress-title", "second"],
    ["-o"], ["-o", "first.idx", "-o", "second.idx"],
    ["first.pack", "second.pack"], ["--no-such-option"],
])
def test_index_pack_usage_errors(tmp_path, opts):
    r = Repo(tmp_path / "repo")
    p = r.run("index-pack", "--stdin", *opts)
    assert p.returncode == 129
    assert b"usage: git index-pack" in p.stderr


@pytest.mark.parametrize("name", ["not-a-pack", "pack"])
def test_index_pack_requires_pack_suffix(tmp_path, name):
    r = Repo(tmp_path / "repo")
    p = r.run("index-pack", name)
    assert p.returncode == 128
    assert f"packfile name '{name}' does not end with '.pack'".encode() in p.stderr


def test_index_pack_requires_idx_suffix_for_reverse_index(tmp_path):
    r = Repo(tmp_path / "repo")
    p = r.run("index-pack", "--stdin", "--rev-index", "-o", "custom.data")
    assert p.returncode == 128
    assert b"packfile name 'custom.data' does not end with '.idx'" in p.stderr


def test_index_pack_stdin_outside_repository(tmp_path):
    r = Repo(tmp_path / "repo")
    outside = tmp_path / "outside"
    outside.mkdir()
    p = subprocess.run(["git", "index-pack", "--stdin"], cwd=outside, env=r.env,
                       capture_output=True, input=make_pack([]), timeout=30)
    assert p.returncode == 128
    assert b"--stdin requires a git repository" in p.stderr


@pytest.mark.parametrize("version", ["2,", "2,junk", "2,0x80000000", "1garbage"])
def test_pack_objects_bad_index_versions(tmp_path, version):
    r = Repo(tmp_path / "repo")
    p = r.run("pack-objects", "--stdout", f"--index-version={version}")
    assert p.returncode == 128
    assert f"bad index version '{version}'".encode() in p.stderr


def test_pack_objects_stdin_mode_and_missing_setting(tmp_path):
    r = Repo(tmp_path / "repo")
    p = r.run("pack-objects", "--stdout", "--stdin-packs=nonsense")
    assert p.returncode == 128
    assert b"invalid value for 'stdin-packs': 'nonsense'" in p.stderr
    oid = r.blob(b"no stdin pack mode\n")
    pack = r.git("pack-objects", "--stdout", "--stdin-packs", "--no-stdin-packs", "--missing=error",
                 "--quiet", "--no-quiet", data=oid + "\n")
    assert struct.unpack_from(">I", pack, 8)[0] == 1
    assert pack[-20:] == digest(pack[:-20])


@pytest.mark.parametrize("suffix", ["keep", "promisor"])
def test_special_pack_file_existing_content_is_preserved(tmp_path, suffix):
    r = Repo(tmp_path / "repo")
    data = make_pack([blob_entry(b"special files\n")])
    checksum = data[-20:].hex()
    first = r.git("index-pack", "--stdin", f"--{suffix}=first", data=data)
    assert first == f"{'keep' if suffix == 'keep' else 'pack'}\t{checksum}\n".encode()
    second = r.git("index-pack", "--stdin", f"--{suffix}=replacement", data=data)
    assert second == f"pack\t{checksum}\n".encode()
    assert (r.packs / f"pack-{checksum}.{suffix}").read_bytes() == b"first\n"


@pytest.mark.parametrize("kind", ["size", "content", "type", "stream-content", "stream-short"])
def test_index_pack_detects_conflicting_loose_copy(tmp_path, kind):
    r = Repo(tmp_path / "repo")
    value = random.Random(12).randbytes(150000) if kind.startswith("stream") else b"abc"
    oid = digest(b"blob " + str(len(value)).encode() + b"\0" + value).hex()
    loose_copy(r, oid, value, 1600000000)
    file = r.path / ".git/objects" / oid[:2] / oid[2:]
    if kind == "size":
        loose_copy(r, oid, b"longer", 1600000000)
    elif kind == "content":
        loose_copy(r, oid, b"xyz", 1600000000)
    elif kind == "type":
        file.write_bytes(zlib.compress(b"tree 3\0abc"))
    elif kind == "stream-content":
        loose_copy(r, oid, bytes([value[0] ^ 1]) + value[1:], 1600000000)
    else:
        file.write_bytes(zlib.compress(b"blob 150000\0" + value[:70000]))
    p = r.run("-c", "core.bigFileThreshold=1" if kind.startswith("stream") else "core.bigFileThreshold=1m",
              "index-pack", "--stdin", "--strict", data=make_pack([blob_entry(value)]))
    assert p.returncode == 128
    assert f"SHA1 COLLISION FOUND WITH {oid} !".encode() in p.stderr


def test_midx_write_ignores_bad_and_missing_pack_indexes(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    good = r.pack()
    missing = r.packs / ("pack-" + "12"*20 + ".idx")
    missing.write_bytes(b"no pack file")
    bad = r.packs / ("pack-" + "34"*20 + ".pack")
    bad.write_bytes(make_pack([]))
    bad.with_suffix(".idx").write_bytes(b"short")
    p = r.run("multi-pack-index", "write")
    assert p.returncode == 0, p.stderr
    assert b"failed to add packfile" in p.stderr
    assert b"failed to open pack-index" in p.stderr
    raw = (r.packs / "multi-pack-index").read_bytes()
    assert struct.unpack_from(">I", raw, 8)[0] == 1
    assert good.with_suffix(".idx").name.encode() in raw
    r.git("multi-pack-index", "verify")
