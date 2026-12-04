"""Synchronize pack changes using index-pack's first-pass completion output."""
import random
import resource
import struct
import subprocess
import zlib

import pytest

from test_r1_pack_cli import Repo, blob_entry, digest, make_pack, object_header
from test_r1_edges import varint


@pytest.mark.parametrize("damage", ["inflate-error", "short-body", "thin-checksum"])
def test_index_pack_detects_changed_compressed_data_between_passes(tmp_path, damage):
    r = Repo(tmp_path / "repo")
    base = random.Random(13031).randbytes(100000)
    oid = digest(b"blob 100000\0" + base)
    # Copy the entire base in two instructions, then append one byte.
    delta = (varint(len(base)) + varint(len(base) + 1) + b"\xa0\x01" +
             b"\xb4\x01" + struct.pack("<H", len(base) - 65536) + b"\x01!")
    options = []
    if damage == "thin-checksum":
        external = b"external thin base\n" * 100
        oid = bytes.fromhex(r.blob(external))
        delta = (varint(len(external)) + varint(len(external) + 1) + b"\xb0" +
                 struct.pack("<H", len(external)) + b"\x01!")
        options = ["--fix-thin"]
    raw = make_pack([blob_entry(base), object_header(7, len(delta)) + oid + zlib.compress(delta)])
    pack = r.path / "changing.pack"
    p = subprocess.Popen(["git", "index-pack", "--stdin", "--threads=1", "-v", *options, str(pack)],
                         cwd=r.path, env=r.env, stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        p.stdin.write(raw[:-20])
        p.stdin.flush()
        progress = p.stderr.readline()
        assert b"Receiving objects: 100% (2/2)" in progress
        assert progress.endswith(b", done.\n"), progress
        # Earlier input buffers are already on disk. The child is waiting
        # for the trailer, so it cannot start reading the base yet.
        with pack.open("r+b") as f:
            f.seek(12 + len(object_header(3, len(base))))
            assert f.read(2) == b"x\x9c"
            f.seek(12 + len(object_header(3, len(base))))
            f.write(zlib.compress(b"tiny") if damage == "short-body" else b"\0\0")
        out, err = p.communicate(raw[-20:], timeout=30)
        assert p.returncode == 128
        assert out == b""
        if damage == "thin-checksum":
            assert err.endswith(f"fatal: Unexpected checksum for {pack} (disk corruption?)\n".encode())
        else:
            assert err.endswith(b"fatal: serious inflate inconsistency\n")
    finally:
        if p.poll() is None:
            p.kill()
        p.wait(timeout=30)
        for pipe in (p.stdin, p.stdout, p.stderr):
            pipe.close()


def test_index_pack_streaming_collision_check_reads_multiple_compressed_buffers(tmp_path):
    r = Repo(tmp_path / "repo")
    value = random.Random(13147).randbytes(200000)
    oid = r.blob(value)
    raw = make_pack([blob_entry(value)])
    p = r.run("-c", "core.bigFileThreshold=1", "index-pack", "--stdin", "--strict", data=raw)
    assert p.returncode == 0, p.stderr
    assert p.stdout == f"pack\t{raw[-20:].hex()}\n".encode()
    assert p.stderr == b""
    r.git("prune-packed")
    assert r.git("cat-file", "blob", oid) == value


def test_non_path_delta_search_reports_worker_creation_failure(tmp_path):
    r = Repo(tmp_path / "repo")
    values = [f"delta search worker {i:03d}\n".encode() * 100 for i in range(200)]
    oids = [digest(b"blob " + str(len(value)).encode() + b"\0" + value).hex() for value in values]
    r.git("index-pack", "--stdin", data=make_pack([blob_entry(value) for value in values]))

    def limit_memory():
        resource.setrlimit(resource.RLIMIT_AS, (64 * 1024 * 1024, 64 * 1024 * 1024))

    p = subprocess.run(["git", "pack-objects", "--stdout", "--threads=32", "--window=1",
                        "--no-reuse-object", "--no-reuse-delta"], cwd=r.path, env=r.env,
                       input="".join(f"{oid} file{i:03d}\n" for i, oid in enumerate(oids)).encode(),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
                       preexec_fn=limit_memory)
    assert p.returncode == 128
    assert p.stdout == b""
    assert p.stderr == b"fatal: unable to create thread: Resource temporarily unavailable\n"
