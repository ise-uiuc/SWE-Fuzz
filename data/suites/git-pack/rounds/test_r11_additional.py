import random
import resource
import shlex
import struct
import subprocess

import pytest

from test_r1_pack_cli import Repo, blob_entry, digest, make_pack
from test_r1_advanced import overwrite
from test_r1_formats import rehash
from test_r2_bitmaps import bitmap_parts
from test_r6_bitmaps import linear_import


def test_checked_pack_checksum_must_match_index_trailer(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    pack = r.pack()
    r.git("prune-packed")
    index = pack.with_suffix(".idx")
    raw = bytearray(index.read_bytes())
    raw[-40] ^= 1
    overwrite(index, rehash(raw))
    p = r.run("fsck", "--full", "--no-dangling")
    assert p.returncode == 11
    assert f"error: packfile .git/objects/pack/{pack.name} does not match index\n".encode() in p.stderr


def test_reused_nondelta_objects_split_at_pack_size_limit(tmp_path):
    r = Repo(tmp_path / "repo")
    rng = random.Random(12505)
    values = [rng.randbytes(600000) for _ in range(3)]
    oids = [r.blob(value) for value in values]
    r.pack(oids, "--window=0")
    r.git("prune-packed")
    p = r.run("pack-objects", "--window=0", "--max-pack-size=1m", r.path / "split",
              data="\n".join(oids) + "\n")
    assert p.returncode == 0, p.stderr
    assert p.stderr == b""
    checksums = p.stdout.decode().splitlines()
    assert len(checksums) == 3
    target = Repo(tmp_path / "target")
    for checksum in checksums:
        raw = (r.path / f"split-{checksum}.pack").read_bytes()
        assert struct.unpack_from(">4sII", raw) == (b"PACK", 2, 1)
        assert raw[-20:] == digest(raw[:-20]) == bytes.fromhex(checksum)
        target.git("index-pack", "--stdin", "--strict", data=raw)
    for oid, value in zip(oids, values):
        assert target.git("cat-file", "blob", oid) == value


@pytest.mark.parametrize("corruption", ["missing-xor", "ewah"])
def test_sequential_bitmap_entries_reject_invalid_xor_or_ewah(tmp_path, corruption):
    r = Repo(tmp_path / "repo")
    r.history(4)
    r.git("-c", "pack.writeBitmapLookupTable=false", "-c", "pack.writeBitmapHashCache=false",
          "repack", "-a", "-d", "-b", "-q")
    bitmap = next(r.packs.glob("*.bitmap"))
    raw = bytearray(bitmap.read_bytes())
    _, first = bitmap_parts(raw)
    if corruption == "ewah":
        struct.pack_into(">I", raw, first + 10, 0xffffffff)
        message = b"corrupt ewah bitmap: eof in data"
    else:
        second = first + 18 + 8 * struct.unpack_from(">I", raw, first + 10)[0]
        third = second + 18 + 8 * struct.unpack_from(">I", raw, second + 10)[0]
        raw[second:second + 4] = raw[first:first + 4]
        raw[third + 4] = 1
        message = b"invalid XOR offset in bitmap pack index"
    overwrite(bitmap, rehash(raw))
    p = r.run("rev-list", "--test-bitmap", "HEAD")
    assert p.returncode == 128
    assert p.stdout == b""
    assert message in p.stderr
    assert p.stderr.endswith(b"fatal: failed to load bitmap indexes\n")


def test_bitmap_unselected_root_already_covered_by_other_root(tmp_path):
    r = Repo(tmp_path / "repo")
    linear_import(r, 250)
    r.git("repack", "-a", "-d", "-b", "-q")
    old = r.text("rev-parse", "HEAD~125")
    p = r.run("rev-list", "--use-bitmap-index", "--count", "HEAD", old)
    assert p.returncode == 0, p.stderr
    assert p.stdout == b"250\n"
    assert p.stderr == b""


def test_fetch_reports_invalid_index_pack_output_after_bad_pack_checksum(tmp_path):
    source = Repo(tmp_path / "source")
    source.history(1)
    raw = bytearray(make_pack([blob_entry(b"invalid transfer checksum\n")]))
    raw[-1] ^= 1
    bad = tmp_path / "bad.pack"
    bad.write_bytes(raw)
    hook = tmp_path / "pack-hook"
    hook.write_text("#!/bin/sh\ncat " + shlex.quote(str(bad)) + "\n")
    hook.chmod(0o755)
    upload = tmp_path / "upload"
    upload.write_text("#!/bin/sh\nexec git -c " +
                      shlex.quote("uploadpack.packObjectsHook=" + str(hook)) +
                      ' upload-pack "$@"\n')
    upload.chmod(0o755)
    target = Repo(tmp_path / "target")
    p = target.run("-c", "fetch.unpackLimit=1", "fetch", f"--upload-pack={upload}",
                   source.path, "main")
    assert p.returncode == 128
    assert b"fatal: pack is corrupted (SHA1 mismatch)\n" in p.stderr
    assert p.stderr.endswith(b"fatal: fetch-pack: invalid index-pack output\n")
    assert not list(target.packs.glob("*.pack"))


@pytest.mark.parametrize("stdin", [False, True])
def test_index_pack_default_verbose_progress_title(tmp_path, stdin):
    r = Repo(tmp_path / "repo")
    raw = make_pack([blob_entry(b"progress title\n")])
    if stdin:
        p = r.run("index-pack", "-v", "--stdin", data=raw)
        expected = f"pack\t{raw[-20:].hex()}\n".encode()
    else:
        pack = r.path / "input.pack"
        pack.write_bytes(raw)
        p = r.run("index-pack", "-v", pack)
        expected = (raw[-20:].hex() + "\n").encode()
    assert p.returncode == 0, p.stderr
    assert p.stdout == expected
    title = b"Receiving objects" if stdin else b"Indexing objects"
    assert title + b": 100% (1/1), done.\n" in p.stderr


def test_bitmap_header_requires_full_dag_option(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    r.git("repack", "-a", "-d", "-b", "-q")
    bitmap = next(r.packs.glob("*.bitmap"))
    raw = bytearray(bitmap.read_bytes())
    flags = struct.unpack_from(">H", raw, 6)[0]
    struct.pack_into(">H", raw, 6, flags & ~1)
    overwrite(bitmap, rehash(raw))

    def disable_core():
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    p = subprocess.run(["git", "rev-list", "--use-bitmap-index", "--count", "HEAD"],
                       cwd=r.path, env=r.env, capture_output=True, timeout=30,
                       preexec_fn=disable_core)
    assert p.returncode == -6
    assert p.stdout == b""
    assert b"unsupported options for bitmap index file (Git requires BITMAP_OPT_FULL_DAG)\n" in p.stderr


def test_environment_graph_write_failure_is_reported_after_commit(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    info = r.path / ".git/objects/info"
    info.rmdir()
    info.write_bytes(b"blocked graph parent\n")
    p = r.run("commit", "--allow-empty", "-q", "-m", "trigger graph error",
              env={"GIT_TEST_COMMIT_GRAPH": "1"})
    assert p.returncode == 128
    assert b"unable to create leading directories of .git/objects/info/commit-graph\n" in p.stderr
    assert p.stderr.endswith(b"fatal: failed to write commit-graph under GIT_TEST_COMMIT_GRAPH\n")
    assert r.git("rev-list", "--count", "HEAD") == b"2\n"
