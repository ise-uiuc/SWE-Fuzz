import os
import struct

import pytest

from test_r1_pack_cli import Repo, blob_entry, digest, make_pack


@pytest.mark.parametrize("mode", ["cruft", "islands"])
def test_packing_more_than_initial_object_capacity(tmp_path, mode):
    r = Repo(tmp_path / "repo")
    values = [f"allocation growth object {i:05d}\n".encode() for i in range(1700)]
    oids = [digest(b"blob " + str(len(value)).encode() + b"\0" + value).hex() for value in values]
    raw = make_pack([blob_entry(value) for value in values])
    r.git("index-pack", "--stdin", "--threads=1", data=raw)
    if mode == "cruft":
        old = next(r.packs.glob("*.pack"))
        os.utime(old, (1600000000, 1600000000))
        prefix = r.path / "cruft"
        checksum = r.text("pack-objects", "--cruft", prefix, data="-" + old.name + "\n")
        pack = r.path / f"cruft-{checksum}.pack"
        timestamps = pack.with_suffix(".mtimes").read_bytes()
        assert timestamps[12:-40] == struct.pack(">I", 1600000000) * len(values)
        assert timestamps[-20:] == digest(timestamps[:-20])
    else:
        subtree = r.text("mktree", data="".join(f"100644 blob {oid}\tfile{i:05d}\n" for i, oid in enumerate(oids)))
        tree = r.text("mktree", data=f"040000 tree {subtree}\tnested\n")
        commit = r.text("commit-tree", tree, data="island allocation\n")
        r.git("update-ref", "refs/heads/main", commit)
        r.git("config", "pack.island", "refs/heads/(.*)")
        r.git("config", "pack.islandCore", "main")
        pack = r.pack(None, "--delta-islands", "--path-walk", "--window=0")
        oids.extend([subtree, tree, commit])
    data = pack.read_bytes()
    assert struct.unpack_from(">I", data, 8)[0] == len(oids)
    assert data[-20:] == digest(data[:-20])
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", "--strict", data=data)
    assert set(target.text("cat-file", "--batch-all-objects", "--batch-check=%(objectname)").splitlines()) == set(oids)


def test_pack_mapping_falls_back_when_pack_count_exceeds_10_bits(tmp_path):
    r = Repo(tmp_path / "repo")
    oids = []
    for i in range(1025):
        value = f"separate pack {i}\n".encode()
        data = make_pack([blob_entry(value)])
        r.git("index-pack", "--stdin", "--threads=1", data=data)
        oids.append(digest(b"blob " + str(len(value)).encode() + b"\0" + value).hex())
    assert len(list(r.packs.glob("*.pack"))) == 1025
    packed = r.pack(oids, "--window=0")
    assert struct.unpack_from(">I", packed.read_bytes(), 8)[0] == 1025
    listing = r.text("verify-pack", "-v", packed)
    assert {line.split()[0] for line in listing.splitlines() if line.split()[0] in set(oids)} == set(oids)
    assert "non delta: 1025 objects" in listing


def test_many_path_regions_with_one_large_region(tmp_path):
    r = Repo(tmp_path / "repo")
    # The early path is expensive, while the later independent paths let
    # the other worker exhaust its assignment and request more work.
    for version in range(28):
        (r.path / "000-heavy").write_text("".join(f"line {i}: {i * 37:07d} abcdefghijklmnop\n" for i in range(1500)) + f"revision {version}\n")
        for i in range(110):
            (r.path / f"small{i:03d}").write_text(f"file {i} revision {version % 2}\n")
        r.git("add", ".")
        r.git("commit", "-q", "-m", f"path regions {version}")
    expected = set(r.text("rev-list", "--objects", "--no-object-names", "HEAD").splitlines())
    data = r.git("pack-objects", "--all", "--stdout", "--path-walk", "--threads=2", "--window=1",
                 "--no-use-bitmap-index", "--progress", "--all-progress")
    assert struct.unpack_from(">I", data, 8)[0] == len(expected)
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", "--strict", data=data)
    assert set(target.text("cat-file", "--batch-all-objects", "--batch-check=%(objectname)").splitlines()) == expected
    assert target.git("show", f"{r.text('rev-parse', 'HEAD')}:000-heavy") == (r.path / "000-heavy").read_bytes()
