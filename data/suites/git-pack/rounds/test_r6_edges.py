import os
import resource
import struct
import subprocess

import pytest

from test_r1_pack_cli import Repo, blob_entry, digest, make_pack


@pytest.mark.parametrize("command,message", [
    (["pack-objects", "--stdout"], b"fatal: fgets: Is a directory\n"),
    (["index-pack", "--stdin"], b"fatal: read error on input: Is a directory\n"),
])
def test_input_redirected_from_directory(tmp_path, command, message):
    r = Repo(tmp_path / "repo")
    fd = os.open(r.path, os.O_RDONLY)
    try:
        p = subprocess.run(["git", *command], cwd=r.path, env=r.env,
                           stdin=fd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    finally:
        os.close(fd)
    assert p.returncode == 128
    assert p.stderr == message


@pytest.mark.parametrize("option", [
    "--no-unpack-unreachable", "--no-cruft-expiration", "--stdin-packs=",
    "--no-quiet", "--progress --no-quiet",
])
def test_negated_and_empty_pack_options(tmp_path, option):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"explicit option defaults\n")
    args = option.split()
    data = oid + "\n"
    if option == "--stdin-packs=":
        data = r.pack([oid]).name + "\n"
    raw = r.git("pack-objects", "--stdout", *args, data=data)
    assert struct.unpack_from(">4sII", raw) == (b"PACK", 2, 1)
    assert raw[-20:] == digest(raw[:-20])
    target = Repo(tmp_path / "target")
    assert target.git("index-pack", "--stdin", data=raw) == f"pack\t{raw[-20:].hex()}\n".encode()
    assert target.git("cat-file", "blob", oid) == b"explicit option defaults\n"


@pytest.mark.parametrize("fd_limit,memory_limit", [(24, 8192), (28, 1048576), (28, 8192)])
def test_small_pack_windows_under_low_descriptor_limit(tmp_path, fd_limit, memory_limit):
    r = Repo(tmp_path / "repo")
    values = [bytes([65 + i]) * (11000 + i) for i in range(16)]
    oids = [r.blob(value) for value in values]
    for i in range(0, len(oids), 2):
        pack = r.pack(oids[i:i+2], "--compression=0", "--window=0")
        os.utime(pack, (1600000000 + i, 1600000000 + i))
    r.git("prune-packed")

    def limit_descriptors():
        resource.setrlimit(resource.RLIMIT_NOFILE, (fd_limit, fd_limit))

    order = list(range(0, 16, 2)) + list(range(1, 16, 2)) + list(reversed(range(16)))
    p = subprocess.run(["git", "-c", "core.packedGitWindowSize=4096",
                        "-c", f"core.packedGitLimit={memory_limit}", "cat-file", "--batch"],
                       cwd=r.path, env=r.env, preexec_fn=limit_descriptors,
                       input="".join(oids[i] + "\n" for i in order).encode(),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    assert p.returncode == 0, p.stderr
    assert p.stderr == b""
    assert p.stdout == b"".join(f"{oids[i]} blob {len(values[i])}\n".encode() + values[i] + b"\n"
                                for i in order)


@pytest.mark.parametrize("header", ["2", "2;1", "2,1x"])
def test_invalid_supplied_pack_header(tmp_path, header):
    r = Repo(tmp_path / "repo")
    p = r.run("index-pack", "--stdin", f"--pack_header={header}")
    assert p.returncode == 128
    assert p.stderr == f"fatal: bad --pack_header: {header}\n".encode()


@pytest.mark.parametrize("header", ["2,", "2,4294967296"])
def test_supplied_pack_header_converts_count_to_uint32(tmp_path, header):
    r = Repo(tmp_path / "repo")
    raw = make_pack([])
    assert r.git("index-pack", "--stdin", f"--pack_header={header}", data=raw[12:]) == (
        f"pack\t{raw[-20:].hex()}\n".encode())
    assert next(r.packs.glob("*.pack")).read_bytes() == raw


@pytest.mark.parametrize("kind", ["commit-graph", "midx"])
def test_empty_metadata_chain_is_treated_as_absent(tmp_path, kind):
    r = Repo(tmp_path / "repo")
    commits = r.history(2)
    if kind == "commit-graph":
        directory = r.path / ".git/objects/info/commit-graphs"
        directory.mkdir()
        (directory / "commit-graph-chain").write_bytes(b"")
        assert r.git("commit-graph", "verify") == b""
    else:
        r.pack()
        directory = r.packs / "multi-pack-index.d"
        directory.mkdir()
        (directory / "multi-pack-index-chain").write_bytes(b"")
        assert r.git("multi-pack-index", "verify") == b""
    assert r.text("rev-list", "HEAD") == "\n".join(reversed(commits))
