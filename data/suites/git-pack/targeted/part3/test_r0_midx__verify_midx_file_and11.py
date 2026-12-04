"""MIDX branches exercised through public Git commands."""
import struct

from test_r1_pack_cli import Repo, blob_entry, digest, make_pack, object_header
from test_r1_formats import rehash
from test_r1_advanced import overwrite


def test_verify_sparse_progress(tmp_path):
    r = Repo(tmp_path / "repo")
    raw = make_pack([blob_entry(f"sparse progress {i}\n".encode()) for i in range(4097)])
    r.git("index-pack", "--stdin", data=raw)
    r.git("multi-pack-index", "write")
    p = r.run("multi-pack-index", "verify", "--progress")
    assert p.returncode == 0, p.stderr
    assert p.stdout == b""
    assert b"Verifying OID order in multi-pack-index" in p.stderr
    assert b"Verifying object offsets" in p.stderr


def test_verify_missing_pack_at_pack_boundary(tmp_path):
    r = Repo(tmp_path / "repo")
    packs = [r.pack([r.blob(f"boundary object {i}\n".encode())]) for i in range(2)]
    r.git("multi-pack-index", "write")
    # Verification sorts pack IDs in descending order. The failed owner is
    # visited first, then checked again when switching to the surviving pack.
    missing = max(packs)
    missing.unlink()
    p = r.run("multi-pack-index", "verify")
    assert p.returncode == 1
    assert b"failed to load pack in position 1" in p.stderr
    assert b"failed to load pack entry for oid[" in p.stderr


def test_disable_midx_for_object_lookup(tmp_path):
    r = Repo(tmp_path / "repo")
    value = b"lookup with midx disabled\n"
    oid = r.blob(value)
    r.pack([oid])
    r.git("multi-pack-index", "write")
    r.git("prune-packed")
    assert r.git("-c", "core.multiPackIndex=false", "cat-file", "blob", oid) == value


def test_clear_midx_without_cached_alternate_index(tmp_path):
    r = Repo(tmp_path / "repo")
    alternate = Repo(tmp_path / "alternate")
    (r.path / ".git/objects/info/alternates").write_text(str(alternate.path / ".git/objects") + "\n")
    r.history(2)
    r.pack(None, "--window=0", "--compression=0")
    r.git("multi-pack-index", "write")
    r.git("repack", "-a", "-d", "-q", "-f")
    assert not (r.packs / "multi-pack-index").exists()
    assert r.git("rev-list", "--count", "HEAD") == b"2\n"


def test_repack_retains_incremental_chain(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.pack(None, "--window=0", "--compression=0")
    r.git("multi-pack-index", "write", "--incremental", "--bitmap")
    r.history(1, 2)
    p = r.run("repack", "-d", "-q", "--write-midx=incremental", "-b")
    assert p.returncode == 0, p.stderr
    chain = r.packs / "multi-pack-index.d/multi-pack-index-chain"
    assert chain.is_file()
    assert r.git("multi-pack-index", "verify") == b""
    assert r.git("rev-list", "--count", "HEAD") == b"3\n"


def test_clear_midx_bitmap_reports_directory(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.pack(None, "--window=0", "--compression=0")
    r.git("multi-pack-index", "write")
    blocked = r.packs / ("multi-pack-index-" + "a" * 40 + ".bitmap")
    blocked.mkdir()
    p = r.run("repack", "-a", "-d", "-q", "-f")
    assert p.returncode == 128
    assert b"failed to remove" in p.stderr
    assert b"Is a directory" in p.stderr
    assert blocked.is_dir()




def test_midx_bitmap_out_of_range_commit(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.pack()
    r.git("-c", "pack.writeBitmapLookupTable=false", "multi-pack-index", "write", "--bitmap")
    bitmap = next(r.packs.glob("multi-pack-index-*.bitmap"))
    raw = bytearray(bitmap.read_bytes())
    # Four EWAH type bitmaps precede the first commit entry.
    pos = 32
    for _ in range(4):
        words = struct.unpack_from(">I", raw, pos + 4)[0]
        pos += 12 + 8 * words
    struct.pack_into(">I", raw, pos, 0xffffffff)
    bitmap.chmod(0o600)
    bitmap.write_bytes(rehash(raw))
    p = r.run("rev-list", "--test-bitmap", "HEAD")
    assert p.returncode == 128
    assert b"commit index 4294967295 out of range" in p.stderr


def test_preferred_pack_warns_about_an_unrecognized_extension(tmp_path):
    r = Repo(tmp_path / "repo")
    pack = r.pack([r.blob(b"preferred pack extension\n")])
    p = r.run("multi-pack-index", "write", "--bitmap",
              f"--preferred-pack={pack.stem}.other")
    assert p.returncode == 0
    assert b"warning: unknown preferred pack:" in p.stderr


def test_version_two_pack_membership(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.pack(None, "--window=0", "--compression=0")
    r.pack([r.blob(b"second pack for name sorting\n")])
    r.git("-c", "midx.version=2", "multi-pack-index", "write")
    assert (r.packs / "multi-pack-index").read_bytes()[4] == 2
    r.git("repack", "-a", "-d", "-q", "-f")
    assert not (r.packs / "multi-pack-index").exists()
    assert r.git("rev-list", "--count", "HEAD") == b"2\n"


def test_bad_object_cache_still_allows_another_midx_object(tmp_path):
    r = Repo(tmp_path / "repo")
    values = [b"bad cached object\n", b"good cached object\n"]
    oids = [r.blob(value) for value in values]
    pack = r.pack(oids, "--window=0")
    r.git("multi-pack-index", "write")
    r.git("prune-packed")
    raw = bytearray(pack.read_bytes())
    raw[12] = (raw[12] & 0x8f) | 0x50
    overwrite(pack, raw)
    p = r.run("cat-file", "--batch-check", data="".join(oid + "\n" for oid in [oids[0], oids[1], oids[0]]))
    assert p.returncode == 0, p.stderr
    assert p.stdout == (f"{oids[0]} missing\n{oids[1]} blob {len(values[1])}\n{oids[0]} missing\n").encode()
    assert b"unknown object type 5" in p.stderr


def test_pack_recovers_corrupt_midx_commit_before_selecting_it(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    head = r.text("rev-parse", "HEAD")
    pack = r.pack(None, "--window=0")
    report = r.text("verify-pack", "-v", pack)
    row = next(line.split() for line in report.splitlines() if line.startswith(head + " "))
    offset = int(row[4])
    raw = bytearray(pack.read_bytes())
    pos = offset + len(object_header(1, int(row[2])))
    raw[pos:pos + 2] = b"\0\0"
    overwrite(pack, raw)
    r.git("multi-pack-index", "write")
    p = r.run("pack-objects", "--all", "--stdout", "--window=0", "--no-reuse-object")
    assert p.returncode == 0, p.stderr
    assert b"inflate" in p.stderr
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", "--strict", data=p.stdout)
    assert target.git("cat-file", "commit", head) == r.git("cat-file", "commit", head)


def test_bitmap_rejects_missing_pack_before_reuse(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    main = r.pack()
    spare = r.pack([r.blob(b"unreachable spare for bitmap guard\n")])
    expected = set(r.text("rev-list", "--objects", "--no-object-names", "HEAD").splitlines())
    r.git("multi-pack-index", "write", "--bitmap", f"--preferred-pack={main.name}")
    r.git("prune-packed")
    valid = r.git("-c", "pack.allowPackReuse=multi", "pack-objects", "--all", "--stdout", "--use-bitmap-index")
    assert struct.unpack_from(">4sII", valid) == (b"PACK", 2, len(expected))
    assert valid[-20:] == digest(valid[:-20])
    spare.unlink()
    p = r.run("-c", "pack.allowPackReuse=multi", "pack-objects", "--all", "--stdout", "--use-bitmap-index")
    assert p.returncode == 0, p.stderr
    assert p.stderr == f"warning: could not open pack {spare.with_suffix('.idx').name}\n".encode()
    assert p.stdout[-20:] == digest(p.stdout[:-20])
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", "--strict", data=p.stdout)
    actual = target.text("cat-file", "--batch-all-objects", "--batch-check=%(objectname)")
    assert set(actual.splitlines()) == expected


def test_compaction_stops_after_first_preferred_pack_failure(tmp_path):
    r = Repo(tmp_path / "repo")
    for layer in range(2):
        r.history(1, layer)
        r.pack(None, "--unpacked")
        r.git("prune-packed")
        r.git("multi-pack-index", "write", "--incremental")
    chain = r.packs / "multi-pack-index.d/multi-pack-index-chain"
    original = chain.read_bytes()
    layers = original.decode().splitlines()
    p = r.run("multi-pack-index", "compact", "--incremental", "--bitmap", *layers)
    assert p.returncode == 128
    assert b"fatal: could not determine preferred pack\n" in p.stderr
    assert chain.read_bytes() == original
