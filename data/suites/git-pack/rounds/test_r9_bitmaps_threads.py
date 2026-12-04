import json
import os
import struct
import zlib

import pytest

from test_r1_pack_cli import Repo, blob_entry, digest, make_pack, object_header
from test_r1_formats import rehash
from test_r1_advanced import overwrite
from test_r2_bitmaps import bitmap_parts
from test_r2_deltas import chain_pack


def test_trace_reports_extra_pack_bitmap(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(3)
    old = r.pack(None, "--write-bitmap-index", "--compression=1", "--no-reuse-object")
    new = r.pack(None, "--write-bitmap-index", "--compression=9", "--no-reuse-object")
    assert old != new
    os.utime(old, (1700000000, 1700000000))
    os.utime(new, (1700000010, 1700000010))
    trace = r.path / "trace.json"
    p = r.run("rev-list", "--use-bitmap-index", "--count", "HEAD", env={"GIT_TRACE2_EVENT": str(trace)})
    assert p.returncode == 0, p.stderr
    assert p.stdout == b"3\n"
    assert p.stderr == b""
    entries = [json.loads(line) for line in trace.read_text().splitlines()]
    ignored = [event["value"] for event in entries if event.get("key") == "ignoring extra bitmap file"]
    assert ignored == [".git/objects/pack/" + old.name]


def test_trace_reports_extra_alternate_midx_bitmap(tmp_path):
    base = Repo(tmp_path / "base")
    head = base.history(2)[-1]
    base.pack()
    base.git("multi-pack-index", "write", "--bitmap")
    r = Repo(tmp_path / "repo")
    (r.path / ".git/objects/info/alternates").write_text(str(base.path / ".git/objects") + "\n")
    r.git("update-ref", "refs/heads/main", head)
    r.pack()
    r.git("multi-pack-index", "write", "--bitmap")
    trace = r.path / "trace.json"
    p = r.run("rev-list", "--use-bitmap-index", "--count", "HEAD", env={"GIT_TRACE2_EVENT": str(trace)})
    assert p.returncode == 0, p.stderr
    assert p.stdout == b"2\n"
    assert p.stderr == b""
    entries = [json.loads(line) for line in trace.read_text().splitlines()]
    ignored = [event["value"] for event in entries if event.get("key") == "ignoring extra midx bitmap file"]
    assert ignored == [str(base.packs / "multi-pack-index")]


def test_bitmap_type_verification_checks_tag_bits(tmp_path):
    r = Repo(tmp_path / "repo")
    head = r.history(2)[-1]
    r.git("-c", "pack.writeBitmapLookupTable=false", "-c", "pack.writeBitmapHashCache=false",
          "repack", "-a", "-d", "-b", "-q")
    bitmap = next(r.packs.glob("*.bitmap"))
    raw = bitmap.read_bytes()
    parts, end = bitmap_parts(raw)
    parts[3] = parts[0]
    overwrite(bitmap, rehash(raw[:32] + b"".join(parts) + raw[end:]))
    p = r.run("rev-list", "--test-bitmap", "HEAD")
    assert p.returncode == 128
    assert p.stderr.endswith(f"fatal: object '{head}' does not have a unique type\n".encode())


def test_threaded_verify_stat_reports_each_delta_depth(tmp_path):
    r = Repo(tmp_path / "repo")
    raw, oids, values = chain_pack(6)
    r.git("index-pack", "--stdin", "--threads=2", data=raw)
    pack = r.packs / f"pack-{raw[-20:].hex()}.pack"
    p = r.run("index-pack", "--threads=2", "--verify-stat-only", pack)
    assert p.returncode == 0, p.stderr
    assert p.stderr == b""
    assert p.stdout == (b"non delta: 1 object\n" + b"".join(
        f"chain length = {i}: 1 object\n".encode() for i in range(1, 7)))


def test_forced_single_worker_skips_already_resolved_ref_children(tmp_path):
    r = Repo(tmp_path / "repo")
    base = b"abcdefghij"
    oid = digest(b"blob 10\0" + base).hex()
    delta = b"\x0a\x0b\x90\x0a\x01!"
    entry = object_header(7, len(delta)) + bytes.fromhex(oid) + zlib.compress(delta)
    raw = make_pack([blob_entry(base), blob_entry(base), entry])
    p = r.run("index-pack", "--stdin", "--threads=1", "--strict", data=raw,
              env={"GIT_FORCE_THREADS": "1"})
    assert p.returncode == 128
    assert p.stderr == f"fatal: The same object {oid} appears twice in the pack\n".encode()
