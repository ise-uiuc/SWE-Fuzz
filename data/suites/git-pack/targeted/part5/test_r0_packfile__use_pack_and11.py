"""Packfile edge cases exercised through Git's command-line interface."""
import os
import random
import resource
import struct
import subprocess
import errno
import time
import signal
import zlib
from pathlib import Path

import pytest

from test_r1_pack_cli import Repo, digest, blob_entry, object_header, make_pack
from test_r1_edges import varint


def run_with_fd_limit(r, args, data=b"", limit=26):
    def limit_fds():
        resource.setrlimit(resource.RLIMIT_NOFILE, (limit, limit))
    return subprocess.run(["git", *map(str, args)], cwd=r.path, env=r.env,
                          input=data, capture_output=True, timeout=30,
                          preexec_fn=limit_fds)


def test_commit_graph_rejects_pack_name_without_idx_suffix(tmp_path):
    r = Repo(tmp_path / "repo")
    p = r.run("commit-graph", "write", "--stdin-packs", data="not-an-index.pack\n")
    assert p.returncode == 1
    assert b"error adding pack" in p.stderr
    assert b"not-an-index.pack" in p.stderr


def test_pack_directory_is_a_regular_file(tmp_path):
    r = Repo(tmp_path / "repo")
    r.packs.rmdir()
    r.packs.write_text("not a directory\n")
    p = r.run("count-objects", "-v")
    assert b"unable to open object pack directory" in p.stderr
    assert b"Not a directory" in p.stderr
    assert b"in-pack: 0\n" in p.stdout


def test_negative_large_index_offset_is_rejected(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"negative index offset\n")
    pack = r.pack([oid, r.blob(b"second offset\n")])
    r.git("prune-packed")
    idx = pack.with_suffix(".idx")
    raw = bytearray(idx.read_bytes())
    ids = [raw[1032 + 20*i:1052 + 20*i].hex() for i in range(2)]
    struct.pack_into(">I", raw, 1032 + 48 + 4*ids.index(oid), 0x80000000)
    raw[-40:-40] = struct.pack(">Q", 0xffffffffffffffff)
    raw[-20:] = digest(raw[:-20])
    idx.chmod(0o600)
    idx.write_bytes(raw)
    p = r.run("cat-file", "-t", oid)
    assert p.returncode == 128
    assert b"offset beyond end of packfile (truncated pack?)" in p.stderr


def test_commit_graph_with_empty_pack_opens_it_lazily(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"empty pack with surviving index\n")
    pack = r.pack([oid])
    pack.chmod(0o600)
    pack.write_bytes(b"")
    p = r.run("commit-graph", "write", "--stdin-packs", data=pack.with_suffix(".idx").name + "\n")
    assert p.returncode == 128
    assert b"far too short to be a packfile" in p.stderr
    assert b"cannot be accessed" in p.stderr


def stop_at_fifo_open(process):
    deadline = time.monotonic() + 10
    while True:
        assert process.poll() is None
        assert time.monotonic() < deadline
        if Path(f"/proc/{process.pid}/wchan").read_text().strip() == "wait_for_partner":
            os.kill(process.pid, signal.SIGSTOP)
            _, status = os.waitpid(process.pid, os.WUNTRACED)
            assert os.WIFSTOPPED(status)
            return
        time.sleep(0.005)


@pytest.mark.parametrize("replacement", ["restore", "directory", "missing"])
def test_pack_changed_after_catalogue_before_first_read(tmp_path, replacement):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"lazy open catalogue snapshot\n")
    pack = r.pack([oid])
    original = pack.read_bytes()
    rev = pack.with_suffix(".rev")
    rev.unlink(missing_ok=True)
    os.mkfifo(rev)
    directory = r.path / "replacement-directory"
    directory.mkdir()
    # The reverse-index open pauses after add_packed_git snapshots the pack.
    pack.chmod(0o600)
    pack.write_bytes(b"" if replacement == "restore" else b"\0" * directory.stat().st_size)
    p = subprocess.Popen(
        ["git", "commit-graph", "write", "--stdin-packs"],
        cwd=r.path, env=r.env, stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        p.stdin.write((pack.with_suffix(".idx").name + "\n").encode())
        p.stdin.close()
        p.stdin = None
        stop_at_fifo_open(p)
        fd = os.open(rev, os.O_RDWR | os.O_NONBLOCK)
        try:
            if replacement == "restore":
                pack.write_bytes(original)
            else:
                pack.unlink()
                if replacement == "directory":
                    pack.symlink_to(directory, target_is_directory=True)
            os.kill(p.pid, signal.SIGCONT)
            out, err = p.communicate(timeout=30)
        finally:
            os.close(fd)
        assert b"reverse-index file" in err and b"is too small" in err
        if replacement == "restore":
            assert p.returncode == 0, (out, err)
        else:
            assert p.returncode == 128, (out, err)
            assert b"cannot be accessed" in err
            if replacement == "directory":
                assert b"Is a directory" in err
    finally:
        if p.poll() is None:
            p.kill()
        p.communicate(timeout=30)


def test_negative_offset_in_header_only_pack(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"negative offset in short pack\n")
    pack = r.pack([oid, r.blob(b"other object\n")])
    idx = pack.with_suffix(".idx")
    raw = bytearray(idx.read_bytes())
    ids = [raw[1032 + 20*i:1052 + 20*i].hex() for i in range(2)]
    struct.pack_into(">I", raw, 1032 + 48 + 4*ids.index(oid), 0x80000000)
    raw[-40:-40] = struct.pack(">Q", 0xfffffffffffffff0)
    raw[-20:] = digest(raw[:-20])
    idx.chmod(0o600)
    idx.write_bytes(raw)
    pack.chmod(0o600)
    pack.write_bytes(pack.read_bytes()[:12])
    p = r.run("commit-graph", "write", "--stdin-packs", data=idx.name + "\n")
    assert p.returncode == 128
    assert b"offset before end of packfile (broken .idx?)" in p.stderr


def test_object_header_continuation_overflows_size_t(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"object header overflow\n")
    pack = r.pack([oid])
    r.git("prune-packed")
    raw = bytearray(pack.read_bytes())
    raw[12:23] = b"\xb0" + b"\x80" * 10
    # Object lookup validates the matching trailers before parsing the header.
    pack.chmod(0o600)
    pack.write_bytes(raw)
    p = r.run("cat-file", "-t", oid)
    assert p.returncode == 128
    assert b"bad object header" in p.stderr
    assert b"could not get object info" in p.stderr


@pytest.mark.parametrize("fd_limit", [26, 32])
def test_lru_with_retained_pack_windows(tmp_path, fd_limit):
    r = Repo(tmp_path / "repo")
    rng = random.Random(6021)
    values = [rng.randbytes(24000 + i) for i in range(12)]
    oids = []
    for i, value in enumerate(values):
        oid = r.blob(value)
        oids.append(oid)
        pack = r.pack([oid], "--window=0")
        os.utime(pack, (1600000000 + i, 1600000000 + i))
    r.git("prune-packed")
    order = list(range(12)) + list(reversed(range(12))) + list(range(12))

    def limit_fds():
        resource.setrlimit(resource.RLIMIT_NOFILE, (fd_limit, fd_limit))

    p = subprocess.run(
        ["git", "-c", "core.packedGitWindowSize=8k", "-c",
         "core.packedGitLimit=8m", "cat-file", "--batch"],
        cwd=r.path, env=r.env,
        input="".join(oids[i] + "\n" for i in order).encode(),
        capture_output=True, timeout=30, preexec_fn=limit_fds)
    assert p.returncode == 0, p.stderr
    assert p.stdout == b"".join(
        f"{oids[i]} blob {len(values[i])}\n".encode() + values[i] + b"\n"
        for i in order)


def test_expire_closes_mapped_cruft_mtimes(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    oid = r.blob(b"expired cruft\n")
    r.git("repack", "-a", "-d", "--cruft", "-q")
    old = next(r.packs.glob("*.mtimes"))
    assert old.read_bytes()[:4] == b"MTME"
    r.git("repack", "-a", "-d", "--cruft", "--cruft-expiration=now", "-q")
    assert not old.exists()
    p = r.run("cat-file", "-e", oid)
    assert p.returncode == 1


@pytest.mark.parametrize("mode", ["single", "preload", "all"])
def test_lru_recovers_delta_base_from_another_pack(tmp_path, mode):
    r = Repo(tmp_path / "repo")
    value = b"a" * 1024
    base_oid = digest(b"blob 1024\0" + value)
    delta = varint(1024) + varint(1025) + b"\xb0\x00\x04\x01!"
    wanted = digest(b"blob 1025\0" + value + b"!").hex()
    rng = random.Random(9451)
    padding = [rng.randbytes(24000) for _ in range(3)]
    entries = [blob_entry(value), object_header(7, len(delta)) + base_oid +
               zlib.compress(delta), blob_entry(padding[0])]
    raw = make_pack(entries)
    r.git("index-pack", "--stdin", data=raw)
    broken = r.packs / f"pack-{raw[-20:].hex()}.pack"
    other = make_pack([blob_entry(value), blob_entry(padding[1])])
    r.git("index-pack", "--stdin", data=other)
    spare = make_pack([blob_entry(padding[2])])
    r.git("index-pack", "--stdin", data=spare)
    os.utime(broken, (1800000000, 1800000000))
    spare_pack = r.packs / f"pack-{spare[-20:].hex()}.pack"
    os.utime(spare_pack, (1900000000, 1900000000))
    damaged = bytearray(raw)
    damaged[14:18] = b"\0" * 4
    broken.chmod(0o600)
    broken.write_bytes(damaged)
    spare_oid = digest(b"blob 24000\0" + padding[2]).hex()
    args = ["-c", "core.packedGitWindowSize=8k", "-c", "core.packedGitLimit=8m", "cat-file"]
    data = b""
    if mode == "single":
        args += ["blob", wanted]
    elif mode == "preload":
        args += ["--batch"]
        data = (spare_oid + "\n" + wanted + "\n").encode()
    else:
        args += ["--batch", "--batch-all-objects", "--unordered"]
    p = run_with_fd_limit(r, args, data=data, limit=26 if mode == "single" else 27)
    assert p.returncode == 0, p.stderr
    if mode == "single":
        assert p.stdout == value + b"!"
    else:
        assert f"{wanted} blob 1025\n".encode() + value + b"!\n" in p.stdout
        assert f"{spare_oid} blob 24000\n".encode() + padding[2] + b"\n" in p.stdout
    assert b"failed to read delta base object" in p.stderr
