import struct
import zlib
import resource
import subprocess

import pytest

from test_r1_pack_cli import Repo, blob_entry, make_pack, object_header
from test_r3_delta_recovery import install_indexed_pack


@pytest.mark.parametrize("corrupt", [0, 1])
def test_delta_search_requires_readable_source_and_target(tmp_path, corrupt):
    r = Repo(tmp_path / "repo")
    values = [b"common text for delta search\n" * 80 + b"aa", b"common text for delta search\n" * 80 + b"b"]
    oids = [r.blob(value) for value in values]
    entries = [blob_entry(value) if i != corrupt else object_header(3, len(value)) + b"\0" * 30
               for i, value in enumerate(values)]
    pack = install_indexed_pack(r, oids, entries)
    r.git("prune-packed")
    p = r.run("pack-objects", "--stdout", "--no-reuse-object", "--window=10",
              data="".join(f"{oid} common\n" for oid in oids))
    assert p.returncode == 128
    assert f"fatal: packed object {oids[corrupt]} (stored in .git/objects/pack/{pack.name}) is corrupt\n".encode() in p.stderr


def test_small_collision_check_requires_readable_existing_data(tmp_path):
    r = Repo(tmp_path / "repo")
    value = b"corrupt compressed existing object\n" * 4
    oid = r.blob(value)
    pack = install_indexed_pack(r, [oid], [object_header(3, len(value)) + b"\0" * 30])
    r.git("prune-packed")
    p = r.run("index-pack", "--stdin", data=make_pack([blob_entry(value)]))
    assert p.returncode == 128
    assert p.stderr.endswith(f"fatal: packed object {oid} (stored in .git/objects/pack/{pack.name}) is corrupt\n".encode())
    assert pack.exists()


def test_loosen_unreachable_object_reports_corrupt_pack_data(tmp_path):
    r = Repo(tmp_path / "repo")
    value = b"corrupt unreachable object\n"
    oid = r.blob(value)
    install_indexed_pack(r, [oid], [object_header(3, len(value)) + b"\0" * 30])
    r.git("prune-packed")
    p = r.run("pack-objects", "--all", "--unpack-unreachable", "--window=0", r.path / "output")
    assert p.returncode == 128
    assert f"error: cannot read object for {oid}\n".encode() in p.stderr
    assert p.stderr.endswith(b"fatal: unable to force loose object\n")


def test_delta_index_allocation_failure_falls_back_to_full_objects(tmp_path):
    r = Repo(tmp_path / "repo")
    values = [b"a" * (8 * 1024 * 1024), b"a" * (8 * 1024 * 1024) + b"!"]
    oids = [r.blob(value) for value in values]

    def limit_address_space():
        resource.setrlimit(resource.RLIMIT_AS, (32 * 1024 * 1024, 32 * 1024 * 1024))

    p = subprocess.run(["git", "-c", "core.bigFileThreshold=32m", "pack-objects", "--stdout",
                        "--window=10", "--threads=1"], cwd=r.path, env=r.env,
                       preexec_fn=limit_address_space,
                       input="".join(f"{oid} same-path\n" for oid in oids).encode(),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    assert p.returncode == 0, p.stderr
    assert p.stderr == b"warning: suboptimal pack - out of memory\n"
    assert struct.unpack_from(">I", p.stdout, 8)[0] == 2
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", data=p.stdout)
    report = target.text("verify-pack", "-v", next(target.packs.glob("*.pack")))
    assert "non delta: 2 objects" in report
    for oid, value in zip(oids, values):
        assert target.git("cat-file", "blob", oid) == value
