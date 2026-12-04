def test_local_link_repack_rejects_trace_line_with_wrong_hash_length(tmp_path):
    r = Repo(tmp_path / "repo")
    raw, subtrees, _ = local_link_pack(r)
    original = r.pack(subtrees, "--window=0")
    pack = r.packs / "local-tree-data.pack"
    original.rename(pack)
    original.with_suffix(".idx").rename(pack.with_suffix(".idx"))
    if original.with_suffix(".rev").exists():
        original.with_suffix(".rev").rename(pack.with_suffix(".rev"))
    r.git("prune-packed")
    # Bare pack-access tracing prints a path, space, and offset. This first
    # packed tree is at offset 12, making its trace 41 characters rather than the required 40.
    trace_line = b".git/objects/pack/local-tree-data.pack 12"
    assert len(trace_line) == 41
    result = r.run("index-pack", "--stdin", "--promisor", data=raw,
                   env={"GIT_TRACE_PACK_ACCESS": "/dev/stdout", "GIT_TRACE_BARE": "1"})
    assert result.returncode == 128, result.stderr
    assert result.stderr.endswith(b"fatal: index-pack: Expecting full hex object ID lines only from pack-objects.\n")
    assert result.stdout == f"pack\t{raw[-20:].hex()}\n".encode()
"""Index-pack branches exercised through Git's command-line interface."""
import os
from pathlib import Path
import random
import resource
import signal
import struct
import subprocess
import time
import zlib

import pytest

from test_r1_pack_cli import Repo, blob_entry, digest, make_pack, object_header
from test_r1_edges import varint
from test_r2_deltas import chain_pack


def wait_config_descriptor(process, config, deadline, opened):
    """Keep separate FIFO readers from consuming the same config delivery."""
    while True:
        assert time.monotonic() < deadline
        assert process.poll() is None
        try:
            current = os.readlink(f"/proc/{process.pid}/fd/3")
        except FileNotFoundError:
            current = ""
        if (current == str(config)) == opened:
            return
        time.sleep(0.001)


def local_link_pack(r, count=1):
    # A remote root tree points at existing, locally owned subtrees.
    blob = r.blob(b"retained local content\n")
    subtrees = [r.text("mktree", data=f"100644 blob {blob}\tfile{i}\n")
                for i in range(count)]
    body = b"".join(b"40000 " + f"dir{i:06d}".encode() + b"\0" + bytes.fromhex(oid)
                    for i, oid in enumerate(subtrees))
    return make_pack([object_header(2, len(body)) + zlib.compress(body)]), subtrees, blob


def test_promisor_import_preserves_locally_linked_trees(tmp_path):
    r = Repo(tmp_path / "repo")
    raw, subtrees, blob = local_link_pack(r)
    result = r.run("index-pack", "--stdin", "--promisor=remote trees", data=raw)
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"pack\t{raw[-20:].hex()}\n".encode()
    assert len(list(r.packs.glob("*.promisor"))) == 2
    r.git("prune-packed")
    assert r.git("cat-file", "blob", blob) == b"retained local content\n"
    assert r.text("cat-file", "-t", subtrees[0]) == "tree"


def test_thin_pack_repair_compresses_large_local_base(tmp_path):
    r = Repo(tmp_path / "repo")
    base = random.Random(9127).randbytes(180000)
    oid = r.blob(base)
    delta = (varint(len(base)) + varint(len(base) + 1) + b"\x80" + b"\x84\x01" +
             b"\xb4\x02" + struct.pack("<H", len(base) - 131072) + b"\x01!")
    raw = make_pack([object_header(7, len(delta)) + bytes.fromhex(oid) + zlib.compress(delta)])
    result = r.run("index-pack", "--stdin", "--fix-thin", "--threads=1", data=raw)
    assert result.returncode == 0, result.stderr
    pack = r.packs / ("pack-" + result.stdout.decode().strip().split("\t")[1] + ".pack")
    assert struct.unpack_from(">I", pack.read_bytes(), 8)[0] == 2
    wanted = digest(b"blob 180001\0" + base + b"!").hex()
    assert r.git("cat-file", "blob", wanted) == base + b"!"
    assert r.git("verify-pack", pack) == b""


def test_anomalous_index_offsets_and_delta_statistics(tmp_path):
    r = Repo(tmp_path / "repo")
    raw, _, _ = chain_pack(35)
    pack = r.path / "anomalous.pack"
    pack.write_bytes(raw)
    assert r.git("index-pack", "--index-version=2,12", "--threads=1", pack) == raw[-20:].hex().encode() + b"\n"
    result = r.run("index-pack", "--verify-stat-only", "--threads=1", pack)
    assert result.returncode == 0, result.stderr
    assert result.stdout == b"non delta: 1 object\n" + b"".join(
        f"chain length = {depth}: 1 object\n".encode() for depth in range(1, 36))


def test_automatic_threads_with_empty_pack(tmp_path):
    r = Repo(tmp_path / "repo")
    raw = make_pack([])
    result = r.run("-c", "pack.threads=0", "index-pack", "--stdin", data=raw)
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"pack\t{raw[-20:].hex()}\n".encode()


def test_keep_file_rejects_unwritable_directory(tmp_path):
    r = Repo(tmp_path / "repo")
    raw = make_pack([blob_entry(b"keep file failure\n")])
    directory = r.path / "readonly"
    directory.mkdir()
    pack = directory / "input.pack"
    pack.write_bytes(raw)
    directory.chmod(0o555)
    try:
        result = r.run("index-pack", "--no-rev-index", "--keep=held", "-o", r.path / "input.idx", pack)
        assert result.returncode == 128
        assert b"cannot write keep file" in result.stderr
        assert b"Permission denied" in result.stderr
        assert result.stdout == b""
    finally:
        directory.chmod(0o755)


def test_local_link_repack_reports_process_limit(tmp_path):
    r = Repo(tmp_path / "repo")
    raw, _, _ = local_link_pack(r)

    def prohibit_children():
        resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))

    result = subprocess.run(["git", "index-pack", "--stdin", "--promisor"],
                            cwd=r.path, env=r.env, input=raw, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=30, preexec_fn=prohibit_children)
    assert result.returncode == 128
    assert result.stderr.endswith(b"fatal: could not start pack-objects to repack local links\n")
    assert result.stdout == f"pack\t{raw[-20:].hex()}\n".encode()


@pytest.mark.parametrize("cpus", [2, 4, 8])
def test_automatic_thread_caps_with_exhausted_file_descriptors(tmp_path, cpus):
    r = Repo(tmp_path / "repo")
    config = r.path / ".git/config"
    contents = config.read_bytes().replace(b"threads = 1", b"threads = 0")
    config.unlink()
    os.mkfifo(config)
    pack = r.path / "input.pack"
    pack.write_bytes(make_pack([]))
    subdir = r.path / "cwd"
    subdir.mkdir()
    err_read, err_write = os.pipe()
    os.set_blocking(err_write, False)
    filler = b"x" * 4096
    filled = 0
    try:
        while True:
            filled += os.write(err_write, filler)
    except BlockingIOError:
        pass
    os.set_blocking(err_write, True)

    def set_affinity():
        os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:cpus])

    process = subprocess.Popen(["git", "index-pack", str(pack)], cwd=subdir,
                               env=r.env, stdout=subprocess.PIPE, stderr=err_write,
                               preexec_fn=set_affinity)
    os.close(err_write)
    old_limit = None
    try:
        deadline = time.monotonic() + 10
        config_reads = 0
        while True:
            assert time.monotonic() < deadline
            assert process.poll() is None
            try:
                fd = os.open(config, os.O_WRONLY | os.O_NONBLOCK)
            except OSError as error:
                assert error.errno == 6, error
                time.sleep(0.005)
                continue
            try:
                wait_config_descriptor(process, config, deadline, opened=True)
                config_reads += 1
                last_config = config_reads == 3
                if last_config:
                    # Apply the limit after dynamic loading and repository
                    # discovery. libc falls back to sched_getaffinity().
                    config.unlink()
                    old_limit = resource.prlimit(process.pid, resource.RLIMIT_NOFILE)
                    resource.prlimit(process.pid, resource.RLIMIT_NOFILE, (3, old_limit[1]))
                os.write(fd, contents)
            finally:
                os.close(fd)
            if last_config:
                break
            wait_config_descriptor(process, config, deadline, opened=False)
        # The full stderr pipe holds Git at its open-pack error. Restore the
        # limit before letting it exit, so coverage output can be saved too.
        while Path(f"/proc/{process.pid}/wchan").read_text().strip() != "pipe_write":
            assert time.monotonic() < deadline
            assert process.poll() is None
            time.sleep(0.005)
        resource.prlimit(process.pid, resource.RLIMIT_NOFILE, old_limit)
        old_limit = None
        assert os.read(err_read, filled) == b"x" * filled
        stderr = b""
        while True:
            part = os.read(err_read, 65536)
            if not part:
                break
            stderr += part
        stdout, _ = process.communicate(timeout=10)
        assert process.returncode == 128, stderr
        assert b"Too many open files" in stderr
        assert str(pack).encode() in stderr
        assert stdout == b""
    finally:
        if process.poll() is None:
            if old_limit is not None:
                resource.prlimit(process.pid, resource.RLIMIT_NOFILE, old_limit)
            process.kill()
            process.communicate()
        os.close(err_read)
        if config.exists():
            config.unlink()
        config.write_bytes(contents)


def test_return_to_removed_subdirectory_is_reported(tmp_path):
    r = Repo(tmp_path / "repo")
    pack = r.path / "empty.pack"
    pack.write_bytes(make_pack([]))
    subdir = r.path / "removed"
    subdir.mkdir()
    config = r.path / ".git/config"
    contents = config.read_bytes()
    config.unlink()
    os.mkfifo(config)
    process = subprocess.Popen(["git", "index-pack", str(pack)], cwd=subdir,
                               env=r.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    removed = False
    try:
        deadline = time.monotonic() + 10
        while process.poll() is None:
            assert time.monotonic() < deadline
            try:
                fd = os.open(config, os.O_WRONLY | os.O_NONBLOCK)
            except OSError as error:
                assert error.errno == 6, error
                time.sleep(0.005)
                continue
            try:
                wait_config_descriptor(process, config, deadline, opened=True)
                if not removed and os.readlink(f"/proc/{process.pid}/cwd") == str(r.path):
                    subdir.rmdir()
                    removed = True
                os.write(fd, contents)
            finally:
                os.close(fd)
            # Once removed, the next config read may never happen: the
            # command can exit while the current FIFO descriptor closes.
            if not removed:
                wait_config_descriptor(process, config, deadline, opened=False)
            else:
                time.sleep(0.005)
        stdout, stderr = process.communicate(timeout=10)
        assert removed
        assert process.returncode == 128, (stdout, stderr)
        assert stderr.endswith(b"fatal: Cannot come back to cwd\n")
        assert stdout == b""
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
        config.unlink()
        config.write_bytes(contents)


def test_local_link_repack_restores_sigpipe_before_child_pipe_closes(tmp_path):
    r = Repo(tmp_path / "repo")
    entries = []
    for i in range(3000):
        body = f"100644 file{i}\0".encode() + b"\x12" * 20
        loose_body = b"tree " + str(len(body)).encode() + b"\0" + body
        oid = digest(loose_body).hex()
        loose = r.path / ".git/objects" / oid[:2] / oid[2:]
        loose.parent.mkdir(exist_ok=True)
        loose.write_bytes(zlib.compress(loose_body))
        entries.append(b"40000 " + f"d{i:06d}".encode() + b"\0" + bytes.fromhex(oid))
    body = b"".join(entries)
    raw = make_pack([object_header(2, len(body)) + zlib.compress(body)])

    def block_sigpipe():
        signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGPIPE})

    result = subprocess.run(["git", "-c", "pack.windowMemory=invalid", "index-pack",
                             "--stdin", "--promisor"], cwd=r.path, env=r.env,
                            input=raw, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            timeout=30, preexec_fn=block_sigpipe)
    assert result.returncode == -signal.SIGPIPE, result.stderr
    assert b"bad numeric config value 'invalid' for 'pack.windowmemory'" in result.stderr
    assert result.stdout == f"pack\t{raw[-20:].hex()}\n".encode()


def test_thin_pack_detects_corruption_in_appended_base(tmp_path):
    r = Repo(tmp_path / "repo")
    base = random.Random(3147).randbytes(16 * 1024 * 1024)
    oid = r.blob(base)
    delta = varint(len(base)) + b"\x01\x01!"
    prefix = random.Random(3148).randbytes(16 * 1024 * 1024)
    raw = make_pack([blob_entry(prefix), object_header(7, len(delta)) + bytes.fromhex(oid) + zlib.compress(delta)])
    pack = r.path / "changing.pack"
    process = subprocess.Popen(["git", "index-pack", "--stdin", "--fix-thin", "--threads=1", str(pack)],
                               cwd=r.path, env=r.env, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        process.stdin.write(raw)
        process.stdin.flush()
        deadline = time.monotonic() + 20
        while True:
            assert process.poll() is None
            assert time.monotonic() < deadline
            if pack.exists():
                with pack.open("rb") as file:
                    header = file.read(12)
                if len(header) == 12 and struct.unpack_from(">I", header, 8)[0] == 3:
                    break
            time.sleep(0.001)
        # The rewritten object count signals that delta resolution finished.
        # Git is rereading the large original prefix before hashing the tail.
        with pack.open("r+b") as file:
            offset = len(raw) - 20 + 128
            file.seek(offset)
            byte = file.read(1)
            assert len(byte) == 1
            file.seek(offset)
            file.write(bytes([byte[0] ^ 1]))
        stdout, stderr = process.communicate(timeout=30)
        assert process.returncode == 128, stderr
        assert stderr.endswith(f"fatal: Unexpected tail checksum for {pack} (disk corruption?)\n".encode())
        assert stdout == b""
        assert not pack.with_suffix(".idx").exists()
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()


