"""Pack recovery and delta isolation through public Git commands."""
import struct
import zlib

import pytest

from test_r1_pack_cli import Repo, blob_entry, digest, make_pack, object_header
from test_r1_advanced import overwrite
from test_r1_edges import varint
from test_r3_delta_recovery import install_indexed_pack
from test_r4_bitmap_packing import assert_transfer, object_ids


@pytest.mark.parametrize("kind", ["truncated", "checksum"])
def test_index_pack_rejects_existing_blob_with_corrupt_compressed_body(tmp_path, kind):
    r = Repo(tmp_path / "repo")
    value = b"existing blob whose body cannot be inflated\n" * 100
    oid = r.blob(value)
    pack = r.pack([oid], "--window=0")
    r.git("prune-packed")
    raw = pack.read_bytes()
    if kind == "truncated":
        raw = raw[:-28] + raw[-20:]
    else:
        raw = raw[:-21] + bytes([raw[-21] ^ 1]) + raw[-20:]
    overwrite(pack, raw)
    p = r.run("index-pack", "--stdin", data=make_pack([blob_entry(value)]))
    assert p.returncode == 128
    assert p.stdout == b""
    message = (f"fatal: packed object {oid} (stored in "
               f".git/objects/pack/{pack.name}) is corrupt\n").encode()
    assert p.stderr.endswith(message)


@pytest.mark.parametrize("path_walk", [False, True])
def test_reused_delta_must_not_cross_independent_islands(tmp_path, path_walk):
    r = Repo(tmp_path / "repo")
    values = [b"island content\n" * 300 + bytes([65 + i]) for i in range(2)]
    oids = [r.blob(value) for value in values]
    commits = []
    for i, oid in enumerate(oids):
        tree = r.text("mktree", data=f"100644 blob {oid}\tfile\n")
        commit = r.text("commit-tree", tree, data=f"independent root {i}\n")
        r.git("update-ref", f"refs/heads/island/{i}", commit)
        commits.append(commit)
    original = r.pack(None, "--window=10", "--delta-base-offset")
    assert "chain length = 1:" in r.text("verify-pack", "-v", original)
    r.git("prune-packed")
    r.git("config", "pack.island", "refs/heads/island/(.*)")
    raw = r.git("pack-objects", "--all", "--stdout", "--delta-islands", "--window=0",
                "--path-walk" if path_walk else "--no-path-walk", "--no-use-bitmap-index")
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", "--strict", data=raw)
    report = target.text("verify-pack", "-v", next(target.packs.glob("*.pack")))
    assert "chain length" not in report
    assert "non delta: 6 objects" in report
    for commit, value in zip(commits, values):
        assert target.git("show", f"{commit}:file") == value


@pytest.mark.parametrize("damage", ["overlong-header", "zero-delta-size"])
def test_bitmap_transfer_recovers_unusable_delta_header_from_loose_copy(tmp_path, damage):
    r = Repo(tmp_path / "repo")
    r.history(3)
    expected = object_ids(r)
    pack = r.pack(None, "--write-bitmap-index", "--delta-base-offset")
    report = r.text("verify-pack", "-v", pack)
    rows = [line.split() for line in report.splitlines() if len(line.split()) == 7]
    assert rows
    oid, offset = rows[0][0], int(rows[0][4])
    value = r.git("cat-file", "blob", oid)
    raw = bytearray(pack.read_bytes())
    if damage == "overlong-header":
        raw[offset:offset + 12] = b"\xff" * 12
    else:
        # A valid OFS_DELTA header followed by an empty target delta.
        header_size = len(object_header(6, int(rows[0][2])))
        at = offset + header_size
        while raw[at] & 128:
            at += 1
        at += 1
        replacement = zlib.compress(varint(len(value)) + b"\0")
        raw[at:at + len(replacement)] = replacement
    overwrite(pack, raw)
    reuse = "single" if damage == "overlong-header" else "false"
    p = r.run("-c", f"pack.allowPackReuse={reuse}", "pack-objects", "--all", "--stdout",
              "--use-bitmap-index", "--no-reuse-delta", "--window=0")
    assert p.returncode == 0, p.stderr
    assert_transfer(tmp_path, p.stdout, expected)
    target = Repo(tmp_path / "check")
    target.git("index-pack", "--stdin", "--strict", data=p.stdout)
    assert target.git("cat-file", "blob", oid) == value


def test_preferred_delta_base_with_corrupt_body_reports_corrupt_pack(tmp_path):
    r = Repo(tmp_path / "repo")
    old_value = b"preferred blob\n" * 300
    old = r.blob(old_value)
    new = r.blob(old_value + b"new\n")
    tree = r.text("mktree", data=f"100644 blob {old}\tfile\n")
    edge = r.text("commit-tree", tree, data="preferred base\n")
    pack = r.pack([old], "--window=0")
    (r.path / ".git/objects" / old[:2] / old[2:]).unlink()
    raw = pack.read_bytes()
    overwrite(pack, raw[:-21] + bytes([raw[-21] ^ 1]) + raw[-20:])
    p = r.run("pack-objects", "--stdout", "--window=10",
              data=f"-{edge}\n{new} file\n")
    assert p.returncode == 128
    assert p.stderr == (b"error: inflate: data stream error (incorrect data check)\n" +
                        f"fatal: packed object {old} (stored in "
                        f".git/objects/pack/{pack.name}) is corrupt\n".encode())


def test_single_pack_bitmap_with_forward_ref_delta_sends_resolved_object(tmp_path):
    r = Repo(tmp_path / "repo")
    base = b"forward bitmap base\n" * 60
    base_oid = r.blob(base)
    target_oid = r.blob(base + b"!")
    tree = r.text("mktree", data=f"100644 blob {base_oid}\tbase\n100644 blob {target_oid}\ttarget\n")
    commit = r.text("commit-tree", tree, data="forward dependency\n")
    r.git("update-ref", "refs/heads/main", commit)
    # Write the bitmap without changing the prescribed physical pack order.
    delta = varint(len(base)) + varint(len(base) + 1) + b"\xb0" + struct.pack("<H", len(base)) + b"\x01!"
    entries = [object_header(7, len(delta)) + bytes.fromhex(base_oid) + zlib.compress(delta), blob_entry(base)]
    for kind, oid in [(2, tree), (1, commit)]:
        body = r.git("cat-file", "tree" if kind == 2 else "commit", oid)
        entries.append(object_header(kind, len(body)) + zlib.compress(body))
    pack = install_indexed_pack(r, [target_oid, base_oid, tree, commit], entries)
    r.git("multi-pack-index", "write", "--bitmap")
    bitmap = next(r.packs.glob("multi-pack-index-*.bitmap"))
    raw = bytearray(bitmap.read_bytes())
    raw[12:32] = pack.read_bytes()[-20:]
    # With one pack, MIDX pseudo pack order is the physical pack order.
    raw[-20:] = digest(raw[:-20])
    pack.with_suffix(".bitmap").write_bytes(raw)
    (r.packs / "multi-pack-index").unlink()
    bitmap.unlink()
    r.git("prune-packed")
    p = r.run("pack-objects", "--revs", "--stdout", "--use-bitmap-index", data="HEAD\n")
    assert p.returncode == 0, p.stderr
    assert p.stderr == b""
    assert_transfer(tmp_path, p.stdout, {base_oid, target_oid, tree, commit})
