import os
import random
import struct

import pytest

from test_r1_pack_cli import Repo
from test_r2_deltas import chain_pack


@pytest.mark.parametrize("all_refs", [False, True])
def test_include_tag_handles_objects_already_reused_from_bitmap(tmp_path, all_refs):
    r = Repo(tmp_path / "repo")
    head = r.history(3)[-1]
    r.git("tag", "-a", "inner", "-m", "inner", head)
    r.git("tag", "-a", "outer", "-m", "outer", "inner")
    tags = [r.text("rev-parse", name) for name in ["inner", "outer"]]
    r.git("repack", "-a", "-d", "-b", "-q")
    raw = r.git("-c", "pack.allowPackReuse=single", "pack-objects", "--stdout",
                "--all" if all_refs else "--revs", "--include-tag", "--use-bitmap-index",
                data="" if all_refs else "HEAD\n")
    dest = Repo(tmp_path / "dest")
    dest.git("index-pack", "--stdin", "--strict", data=raw)
    assert dest.git("rev-list", "--count", head) == b"3\n"
    for tag in tags:
        assert dest.git("cat-file", "-t", tag) == b"tag\n"
        assert dest.text("rev-parse", tag + "^{}") == head
    expected = set(r.text("rev-list", "--objects", "--no-object-names", "--all").splitlines())
    assert set(dest.text("cat-file", "--batch-all-objects", "--batch-check=%(objectname)").splitlines()) == expected


def test_fast_import_clears_packed_delta_cache_and_reports_pack_use(tmp_path):
    r = Repo(tmp_path / "repo")
    raw, oids, values = chain_pack(2)
    r.git("index-pack", "--stdin", "--threads=1", data=raw)
    p = r.run("-c", "core.packedGitWindowSize=4096", "-c", "core.packedGitLimit=1048576",
              "fast-import", data=f"cat-blob {oids[-1]}\ndone\n")
    assert p.returncode == 0, p.stderr
    assert p.stdout == f"{oids[-1]} blob {len(values[-1])}\n".encode() + values[-1] + b"\n"
    assert f"pack_report: getpagesize()            = {os.sysconf('SC_PAGESIZE'):10d}\n".encode() in p.stderr
    page_pair = 2 * os.sysconf("SC_PAGESIZE")
    window_size = ((4096 + page_pair - 1) // page_pair) * page_pair
    assert f"pack_report: core.packedGitWindowSize = {window_size:10d}\n".encode() in p.stderr
    assert b"pack_report: core.packedGitLimit      =    1048576\n" in p.stderr
    assert r.git("cat-file", "blob", oids[-1]) == values[-1]


def test_fast_import_reads_blobs_from_pack_still_being_written(tmp_path):
    r = Repo(tmp_path / "repo")
    values = [random.Random(1203).randbytes(200000) + b"a",
              random.Random(1203).randbytes(200000) + b"bb"]
    data = bytearray()
    expected = bytearray()
    from test_r1_pack_cli import digest
    for i, value in enumerate(values, 1):
        data += f"blob\nmark :{i}\ndata {len(value)}\n".encode() + value + b"\n"
        data += f"cat-blob :{i}\n".encode()
        oid = digest(b"blob " + str(len(value)).encode() + b"\0" + value).hex()
        expected += f"{oid} blob {len(value)}\n".encode() + value + b"\n"
    data += (b"commit refs/heads/main\ncommitter Pack Tester <pack@example.com> 1700000000 +0000\n"
             b"data 5\nroot\nM 100644 :2 file\n\ndone\n")
    p = r.run("-c", "core.packedGitWindowSize=4096", "fast-import", data=data)
    assert p.returncode == 0, p.stderr
    assert p.stdout == bytes(expected)
    assert r.git("show", "HEAD:file") == values[-1]
    assert r.git("rev-list", "--count", "HEAD") == b"1\n"


@pytest.mark.parametrize("packed", [False, True])
def test_streamed_pack_writer_reports_corrupt_blob_data(tmp_path, packed):
    from test_r1_advanced import overwrite
    r = Repo(tmp_path / "repo")
    value = random.Random(1492).randbytes(180000)
    oid = r.blob(value)
    if packed:
        file = r.pack([oid], "--window=0")
        r.git("prune-packed")
        raw = bytearray(file.read_bytes())
        raw[-21] ^= 1  # zlib checksum immediately before pack trailer
    else:
        file = r.path / ".git/objects" / oid[:2] / oid[2:]
        raw = bytearray(file.read_bytes())
        raw[-1] ^= 1
    overwrite(file, raw)
    p = r.run("-c", "core.bigFileThreshold=1", "pack-objects", "--stdout",
              "--no-reuse-object", "--window=0", data=oid + "\n")
    assert p.returncode == 128
    assert p.stderr.endswith(f"fatal: unable to read {oid}\n".encode())
