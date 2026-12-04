import os
import resource
import struct
import subprocess

import pytest

from test_r1_pack_cli import Repo
from test_r1_advanced import overwrite
from test_r1_formats import rehash


def bad_large_offset_index(r, oid, value):
    pack = r.pack([oid, r.blob(b"second index object\n")], "--window=0")
    r.git("prune-packed")
    idx = pack.with_suffix(".idx")
    raw = bytearray(idx.read_bytes())
    ids = [raw[1032 + 20*i:1052 + 20*i].hex() for i in range(2)]
    struct.pack_into(">I", raw, 1032 + 48 + 4*ids.index(oid), 0x80000000)
    raw[-40:-40] = struct.pack(">Q", value)
    overwrite(idx, rehash(raw))
    return pack, idx


@pytest.mark.parametrize("offset", [0xffffffffffffffff, 0x8000000000000000])
def test_pack_lookup_rejects_overflowing_large_offsets(tmp_path, offset):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"negative large offset\n")
    bad_large_offset_index(r, oid, offset)
    p = r.run("cat-file", "blob", oid)
    assert p.returncode == 128
    assert p.stderr == b"fatal: offset beyond end of packfile (truncated pack?)\n"


def test_pack_lookup_rejects_large_offset_table_past_index(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"invalid large offset table entry\n")
    pack, idx = bad_large_offset_index(r, oid, 12)
    raw = bytearray(idx.read_bytes())
    ids = [raw[1032 + 20*i:1052 + 20*i].hex() for i in range(2)]
    struct.pack_into(">I", raw, 1032 + 48 + 4*ids.index(oid), 0xffffffff)
    overwrite(idx, rehash(raw))
    p = r.run("cat-file", "blob", oid)
    assert p.returncode == 128
    assert p.stderr == (f"fatal: offset beyond end of pack index for .git/objects/pack/{pack.name} "
                        "(truncated index?)\n").encode()


def test_many_pack_readers_evict_file_descriptors(tmp_path):
    r = Repo(tmp_path / "repo")
    oids, values = [], []
    for i in range(18):
        value = bytes([i]) * 12000 + f"pack {i}\n".encode()
        values.append(value)
        oids.append(r.blob(value))
        pack = r.pack([oids[-1]], "--compression=0", "--window=0")
        os.utime(pack, (1700000000 + i, 1700000000 + i))
    r.git("prune-packed")

    def limit_fds():
        resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))

    # Small windows keep pack descriptors open while subsequent packs are read.
    request = "".join(oid + "\n" for oid in oids + list(reversed(oids)))
    p = subprocess.run(["git", "-c", "core.packedGitWindowSize=8k", "-c",
                        "core.packedGitLimit=64k", "cat-file", "--batch"],
                       cwd=r.path, env=r.env, input=request.encode(), preexec_fn=limit_fds,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    assert p.returncode == 0, p.stderr
    expected = b"".join(f"{oid} blob {len(value)}\n".encode() + value + b"\n"
                        for oid, value in list(zip(oids, values)) + list(reversed(list(zip(oids, values)))))
    assert p.stdout == expected
    assert p.stderr == b""
