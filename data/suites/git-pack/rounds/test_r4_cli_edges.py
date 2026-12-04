import os
import random
import resource
import subprocess
import zlib

import pytest

from test_r1_pack_cli import Repo, blob_entry, make_pack


@pytest.mark.parametrize("command,message", [
    (["pack-objects", "--stdout"], b"fatal: fgets: Is a directory"),
    (["index-pack", "--stdin"], b"fatal: read error on input: Is a directory"),
])
def test_pack_command_reports_unreadable_stdin(tmp_path, command, message):
    r = Repo(tmp_path / "repo")
    fd = os.open(r.path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        p = subprocess.run(["git", *command], cwd=r.path, env=r.env, stdin=fd,
                           capture_output=True, timeout=30)
    finally:
        os.close(fd)
    assert p.returncode == 128
    assert message in p.stderr


def test_pack_uri_configuration_requires_a_value(tmp_path):
    r = Repo(tmp_path / "repo")
    p = r.run("-c", "uploadpack.blobPackfileUri", "pack-objects", "--stdout")
    assert p.returncode == 128
    assert b"missing value for 'uploadpack.blobpackfileuri'" in p.stderr


@pytest.mark.parametrize("conflict", ["type", "size"])
def test_streamed_index_pack_detects_conflicting_object_header(tmp_path, conflict):
    r = Repo(tmp_path / "repo")
    value = random.Random(1351).randbytes(150000)
    oid = r.blob(value)
    file = r.path / ".git/objects" / oid[:2] / oid[2:]
    file.chmod(0o600)
    header = b"tree 150000\0" if conflict == "type" else b"blob 149999\0"
    file.write_bytes(zlib.compress(header + (value if conflict == "type" else value[:-1])))
    p = r.run("-c", "core.bigFileThreshold=1", "index-pack", "--stdin", data=make_pack([blob_entry(value)]))
    assert p.returncode == 128
    assert f"SHA1 COLLISION FOUND WITH {oid} !".encode() in p.stderr


def test_pack_reader_with_fewer_than_reserved_file_descriptors(tmp_path):
    r = Repo(tmp_path / "repo")
    rng = random.Random(415)
    values = [rng.randbytes(24000) for _ in range(4)]
    oids = [r.blob(value) for value in values]
    for oid in oids:
        r.pack([oid])
    r.git("prune-packed")
    def limit_descriptors():
        resource.setrlimit(resource.RLIMIT_NOFILE, (24, 24))
    p = subprocess.run(["git", "-c", "core.packedGitWindowSize=4k", "cat-file", "--batch"],
                       cwd=r.path, env=r.env, input=("\n".join(oids * 2) + "\n").encode(),
                       capture_output=True, timeout=30, preexec_fn=limit_descriptors)
    assert p.returncode == 0, p.stderr
    expected = b"".join(f"{oid} blob {len(value)}\n".encode() + value + b"\n"
                        for oid, value in zip(oids, values))
    assert p.stdout == expected * 2
