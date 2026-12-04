import os
import struct
import zlib

import pytest

from test_r1_pack_cli import Repo, make_pack
from test_r1_advanced import overwrite


@pytest.mark.parametrize("keep", ["disk", "memory", "alternate"])
def test_loosen_unreachable_avoids_duplicates_in_protected_packs(tmp_path, keep):
    r = Repo(tmp_path / "repo")
    values = [b"protected first\n" * 100, b"protected second\n" * 100,
              b"only in disposable pack\n" * 100]
    a, b, c = [r.blob(value) for value in values]
    normal = r.pack([a, b], "--compression=0", "--window=0", "--no-reuse-object")
    other = r.pack([a, c], "--compression=0", "--window=0", "--no-reuse-object")
    protected = r.pack([a, b], "--compression=9", "--window=0", "--no-reuse-object")
    for pack, mtime in [(normal, 1700000300), (other, 1700000200), (protected, 1700000100)]:
        os.utime(pack, (mtime, mtime))
    options = []
    if keep == "disk":
        protected.with_suffix(".keep").write_text("preserve duplicate unreachable objects\n")
    elif keep == "memory":
        options.append(f"--keep-pack={protected.name}")
    else:
        base = Repo(tmp_path / "base")
        for suffix in [".pack", ".idx", ".rev"]:
            protected.with_suffix(suffix).rename(base.packs / protected.with_suffix(suffix).name)
        (r.path / ".git/objects/info/alternates").write_text(str(base.path / ".git/objects") + "\n")
    r.git("prune-packed")
    assert r.git("pack-objects", "--all", "--unpack-unreachable", "--stdout", *options) == make_pack([])
    for oid in [a, b]:
        assert not (r.path / ".git/objects" / oid[:2] / oid[2:]).exists()
    loose = r.path / ".git/objects" / c[:2] / c[2:]
    assert zlib.decompress(loose.read_bytes()) == b"blob " + str(len(values[2])).encode() + b"\0" + values[2]
    assert r.git("cat-file", "blob", c) == values[2]


def test_pack_loose_unreachable_skips_unreadable_loose_header(tmp_path):
    r = Repo(tmp_path / "repo")
    good = r.blob(b"readable unreachable blob\n")
    bad = r.blob(b"bad loose object header\n")
    loose = r.path / ".git/objects" / bad[:2] / bad[2:]
    overwrite(loose, zlib.compress(b"blob invalid\0bad loose object header\n"))
    p = r.run("pack-objects", "--all", "--pack-loose-unreachable", "--stdout")
    assert p.returncode == 0, p.stderr
    assert f"warning: loose object at .git/objects/{bad[:2]}/{bad[2:]} could not be examined\n".encode() in p.stderr
    assert struct.unpack_from(">I", p.stdout, 8)[0] == 1
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", data=p.stdout)
    assert target.git("cat-file", "blob", good) == b"readable unreachable blob\n"
    assert target.git("cat-file", "--batch-check", data=bad + "\n") == (bad + " missing\n").encode()


@pytest.mark.parametrize("size", [63, 64, 65])
def test_sha256_small_object_delta_header_cost(tmp_path, size):
    r = Repo(tmp_path / "repo", "sha256")
    values = [b"a" * (size - 1) + ending for ending in [b"b", b"c"]]
    oids = [r.blob(value) for value in values]
    pack = r.pack(oids, "--window=10", "--depth=1")
    report = r.text("verify-pack", "-v", pack)
    assert ("non delta: 1 object" if size == 63 else "non delta: 2 objects") in report
    if size == 63:
        assert "chain length = 1: 1 object" in report
    else:
        assert "chain length" not in report
    for oid, value in zip(oids, values):
        assert r.git("cat-file", "blob", oid) == value


@pytest.mark.parametrize("config,message", [
    ("pack.allowPackReuse=bogus", b"fatal: invalid pack.allowPackReuse value: 'bogus'\n"),
    ("uploadpack.blobpackfileuri", b"error: missing value for 'uploadpack.blobpackfileuri'\n"),
])
def test_pack_config_requires_valid_reuse_mode_and_uri_value(tmp_path, config, message):
    r = Repo(tmp_path / "repo")
    p = r.run("-c", config, "pack-objects", "--stdout")
    assert p.returncode == 128
    assert p.stderr.startswith(message)
