import os
import random
import resource
import struct
import subprocess
from test_r1_pack_cli import Repo, digest
from test_r2_deltas import chain_pack


def test_index_pack_delta_resolution_requires_seekable_named_input(tmp_path):
    r = Repo(tmp_path / "repo")
    raw, _, _ = chain_pack(1)
    fifo = r.path / "input.pack"
    os.mkfifo(fifo)
    p = subprocess.Popen(["git", "index-pack", "--threads=1", str(fifo)],
                         cwd=r.path, env=r.env, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE)
    try:
        with fifo.open("wb", buffering=0) as writer:
            writer.write(raw)
        out, err = p.communicate(timeout=30)
        assert p.returncode == 128
        assert out == b""
        assert err == b"fatal: cannot pread pack file: Illegal seek\n"
    finally:
        if p.poll() is None:
            p.kill()
        p.wait(timeout=30)


def test_path_delta_worker_creation_reports_address_space_limit(tmp_path):
    r = Repo(tmp_path / "repo")
    for i in range(80):
        (r.path / f"file-{i:03d}").write_bytes(f"delta worker path {i}\n".encode() * 20)
    r.git("add", ".")
    r.git("commit", "-q", "-m", "many independent paths")

    def limit_memory():
        resource.setrlimit(resource.RLIMIT_AS, (64 * 1024 * 1024, 64 * 1024 * 1024))

    p = subprocess.run(["git", "pack-objects", "--all", "--stdout", "--path-walk",
                        "--no-use-bitmap-index", "--threads=32", "--window=1"],
                       cwd=r.path, env=r.env, capture_output=True,
                       timeout=30, preexec_fn=limit_memory)
    assert p.returncode == 128
    assert p.stderr == b"fatal: unable to create thread: Resource temporarily unavailable\n"


def test_path_delta_workers_redistribute_uneven_regions(tmp_path):
    r = Repo(tmp_path / "repo")
    base = random.Random(1051).randbytes(1024 * 1024)
    data = bytearray()
    for version in range(20):
        heavy = base + f"heavy version {version}\n".encode()
        message = f"snapshot {version}\n".encode()
        data += (f"commit refs/heads/main\n"
                 f"committer Pack Tester <pack@example.com> {1700000000 + version} +0000\n"
                 f"data {len(message)}\n").encode() + message
        data += f"M 100644 inline 000-heavy\ndata {len(heavy)}\n".encode() + heavy + b"\n"
        for i in range(160):
            small = f"small path {i:03d} variant {version % 2}\n".encode() * 3
            data += f"M 100644 inline small-{i:03d}\ndata {len(small)}\n".encode() + small + b"\n"
        data += b"\n"
    assert r.git("fast-import", "--quiet", data=data) == b""
    expected = set(r.text("rev-list", "--objects", "--no-object-names", "HEAD").splitlines())
    raw = r.git("pack-objects", "--all", "--stdout", "--path-walk", "--threads=2",
                "--window=1", "--no-reuse-object", "--no-reuse-delta", "--no-use-bitmap-index")
    assert struct.unpack_from(">4sII", raw) == (b"PACK", 2, len(expected))
    assert raw[-20:] == digest(raw[:-20])
    target = Repo(tmp_path / "target")
    assert target.git("index-pack", "--stdin", "--strict", data=raw) == f"pack\t{raw[-20:].hex()}\n".encode()
    assert set(target.text("cat-file", "--batch-all-objects", "--batch-check=%(objectname)").splitlines()) == expected
    head = r.text("rev-parse", "HEAD")
    assert target.git("show", f"{head}:000-heavy") == base + b"heavy version 19\n"
