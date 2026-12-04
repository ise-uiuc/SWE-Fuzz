"""Corrupted sidecar files must report the relevant format validation error."""
import struct

import pytest

from test_r1_pack_cli import Repo, blob_entry, chunks, digest, make_pack, object_header


def rehash(raw):
    return bytes(raw[:-20]) + digest(raw[:-20])


def replace_chunk(raw, name, payload, header=8):
    parts = chunks(raw, header)
    items = [(key, payload if key == name else raw[a:b])
             for key, (a, b) in parts.items()]
    offset = header + 12 * (len(items) + 1)
    table = bytearray(raw[:header])
    body = bytearray()
    for key, data in items:
        table += struct.pack(">4sQ", key, offset)
        body += data
        offset += len(data)
    table += struct.pack(">4sQ", b"\0" * 4, offset)
    data = bytes(table + body)
    return data + digest(data)


@pytest.mark.parametrize("case,message", [
    ("short", "is too small"), ("version", "version 3 and is not supported"),
    ("fanout", "non-monotonic index"), ("size", "wrong index v2 file size"),
    ("hash", "hash mismatch"), ("crc", "index CRC mismatch for object"),
    ("pack_hash", "does not match index"), ("v1size", "wrong index v1 file size"),
])
def test_bad_pack_index(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"index content\n")
    pack = r.pack([oid], "--index-version=1" if case == "v1size" else "--index-version=2")
    index = pack.with_suffix(".idx")
    raw = bytearray(index.read_bytes())
    if case == "short":
        raw = raw[:40]
    elif case == "version":
        struct.pack_into(">I", raw, 4, 3)
    elif case == "fanout":
        struct.pack_into(">I", raw, 8, 100)
    elif case in ("size", "v1size"):
        raw += b"\0" * 4
    elif case == "hash":
        raw[-1] ^= 1
    elif case == "crc":
        raw[8 + 1024 + 20] ^= 1
        raw = rehash(raw)
    elif case == "pack_hash":
        raw[-40] ^= 1
        raw = rehash(raw)
    index.chmod(0o600)
    index.write_bytes(raw)
    p = r.run("fsck", "--full")
    assert p.returncode == 1
    assert message.encode() in p.stderr


@pytest.mark.parametrize("case,message", [
    ("short", "far too short to be a packfile"),
    ("signature", "not a GIT packfile"), ("version", "version 4 and not"),
    ("count", "claims to have 2 objects"),
    ("trailer", "does not match index"),
    ("checksum", "pack checksum mismatch"),
    ("compressed", "cannot unpack"),
    ("type", "unknown object type 5"),
])
def test_bad_pack_reading(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"blob to corrupt\n")
    pack = r.pack([oid])
    raw = bytearray(pack.read_bytes())
    if case == "short":
        raw = raw[:10]
    elif case == "signature":
        raw[:4] = b"FAIL"
    elif case == "version":
        struct.pack_into(">I", raw, 4, 4)
    elif case == "count":
        struct.pack_into(">I", raw, 8, 2)
    elif case == "trailer":
        raw[-1] ^= 1
    elif case == "checksum":
        raw[15] ^= 1
    elif case == "compressed":
        raw[14:18] = b"\0" * 4
    elif case == "type":
        raw[12] = (raw[12] & 0x8f) | 0x50
    pack.chmod(0o600)
    pack.write_bytes(raw)
    p = r.run("fsck", "--full")
    assert p.returncode == 1
    assert message.encode() in p.stderr


@pytest.mark.parametrize("case,message", [
    ("short", "is too small"), ("size", "is corrupt"),
    ("signature", "unknown signature"), ("version", "unsupported version 2"),
    ("hash_id", "unsupported hash id 3"),
])
def test_bad_reverse_index_falls_back(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    r.history(3)
    pack = r.pack()
    rev = pack.with_suffix(".rev")
    raw = bytearray(rev.read_bytes())
    if case == "short":
        raw = raw[:8]
    elif case == "size":
        raw += b"\0" * 4
    else:
        position, value = {"signature": (0, 0), "version": (4, 2), "hash_id": (8, 3)}[case]
        struct.pack_into(">I", raw, position, value)
    rev.chmod(0o600)
    rev.write_bytes(raw)
    p = r.run("repack", "-a", "-q", "-f")
    assert p.returncode == 0
    assert b"reverse-index file" in p.stderr
    assert message.encode() in p.stderr
    assert r.text("rev-list", "--count", "HEAD") == "3"


@pytest.mark.parametrize("case,message", [
    ("short", "is too small"), ("size", "is corrupt"),
    ("signature", "unknown signature"), ("version", "unsupported version 2"),
    ("hash_id", "unsupported hash id 3"),
])
def test_bad_cruft_mtimes(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    r.history(1)
    r.blob(b"unreachable\n")
    r.git("repack", "-a", "-d", "--cruft", "-q")
    mtimes = next(r.packs.glob("*.mtimes"))
    raw = bytearray(mtimes.read_bytes())
    if case == "short":
        raw = raw[:8]
    elif case == "size":
        raw += b"\0" * 4
    else:
        position, value = {"signature": (0, 0), "version": (4, 2), "hash_id": (8, 3)}[case]
        struct.pack_into(">I", raw, position, value)
    mtimes.chmod(0o600)
    mtimes.write_bytes(raw)
    p = r.run("repack", "-a", "-d", "--cruft", "-q")
    assert p.returncode == 128
    assert b"mtimes file" in p.stderr
    assert message.encode() in p.stderr
    assert b"could not load .mtimes for cruft pack" in p.stderr


@pytest.mark.parametrize("case,message", [
    ("short", "corrupted bitmap index (too small)"),
    ("signature", "corrupted bitmap index file (wrong header)"),
    ("version", "unsupported version '2' for bitmap index file"),
    ("cache", "too short to fit hash cache"),
    ("table", "too short to fit lookup table"),
    ("ewah", "failed to load bitmap index (corrupted?)"),
])
def test_bad_bitmap_index(tmp_path, case, message):
    r = Repo(tmp_path / "repo")
    r.history(4)
    r.git("repack", "-a", "-d", "-b", "-q")
    bitmap = next(r.packs.glob("*.bitmap"))
    raw = bytearray(bitmap.read_bytes())
    if case == "short":
        raw = raw[:10]
    elif case == "signature":
        raw[:4] = b"FAIL"
    elif case == "version":
        struct.pack_into(">H", raw, 4, 2)
    elif case == "cache":
        struct.pack_into(">H", raw, 6, 5)
        raw = raw[:32] + bytearray(20)
    elif case == "table":
        struct.pack_into(">H", raw, 6, 17)
        struct.pack_into(">I", raw, 8, 0x100000)
    elif case == "ewah":
        struct.pack_into(">I", raw, 36, 0x7fffffff)
    bitmap.chmod(0o600)
    bitmap.write_bytes(raw)
    p = r.run("rev-list", "--test-bitmap", "HEAD")
    assert p.returncode == 128
    assert message.encode() in p.stderr
    assert b"failed to load bitmap indexes" in p.stderr


@pytest.mark.parametrize("case,code,message", [
    ("short", 1, "is too small"),
    ("signature", 128, "multi-pack-index signature 0x00000000"),
    ("version", 128, "multi-pack-index version 3 not recognized"),
    ("hash_id", 1, "multi-pack-index hash version 2 does not match version 1"),
    ("fanout", 128, "oid fanout out of order"),
    ("lookup", 128, "OID lookup chunk is the wrong size"),
    ("offset_size", 128, "object offset chunk is the wrong size"),
    ("missing", 128, "required pack-name chunk missing or corrupted"),
    ("checksum", 1, "incorrect checksum"),
    ("offset", 1, "incorrect object offset for oid"),
    ("oid_order", 1, "oid lookup out of order"),
    ("pack_id", 128, "bad pack-int-id: 99 (1 total packs)"),
])
def test_bad_multi_pack_index(tmp_path, case, code, message):
    r = Repo(tmp_path / "repo")
    r.history(3)
    r.pack()
    r.git("multi-pack-index", "write")
    file = r.packs / "multi-pack-index"
    raw = bytearray(file.read_bytes())
    table = chunks(raw, 12)
    if case == "short":
        raw = raw[:10]
    elif case in ("signature", "version", "hash_id"):
        if case == "signature":
            raw[:4] = bytes(4)
        else:
            raw[4 if case == "version" else 5] = 3 if case == "version" else 2
    elif case == "fanout":
        struct.pack_into(">I", raw, table[b"OIDF"][0], 99)
    elif case in ("lookup", "offset_size"):
        chunk = b"OIDL" if case == "lookup" else b"OOFF"
        a, b = table[chunk]
        raw = replace_chunk(raw, chunk, raw[a:b-4], header=12)
    elif case == "missing":
        raw[12:16] = b"JUNK"
    elif case == "checksum":
        raw[-1] ^= 1
    elif case == "offset":
        struct.pack_into(">I", raw, table[b"OOFF"][0] + 4, 13)
        raw = rehash(raw)
    elif case == "oid_order":
        a = table[b"OIDL"][0]
        raw[a+20:a+40] = raw[a:a+20]
        raw = rehash(raw)
    elif case == "pack_id":
        struct.pack_into(">I", raw, table[b"OOFF"][0], 99)
        raw = rehash(raw)
    file.chmod(0o600)
    file.write_bytes(raw)
    p = r.run("multi-pack-index", "verify")
    assert p.returncode == code
    assert message.encode() in p.stderr


@pytest.mark.parametrize("case,code,message", [
    ("short", 1, "commit-graph file is too small"),
    ("signature", 1, "commit-graph signature 0 does not match signature"),
    ("version", 1, "commit-graph version 2 does not match version 1"),
    ("hash_id", 1, "commit-graph hash version 2 does not match version 1"),
    ("fanout", 1, "commit-graph fanout values out of order"),
    ("lookup", 1, "OID lookup chunk is the wrong size"),
    ("data", 1, "commit data chunk is wrong size"),
    ("missing", 1, "required OID fanout chunk missing or corrupted"),
    ("checksum", 2, "commit-graph file has incorrect checksum"),
    ("tree", 1, "root tree OID for commit"),
    ("date", 1, "commit date for commit"),
    ("oid_order", 1, "commit-graph has incorrect OID order"),
])
def test_bad_commit_graph(tmp_path, case, code, message):
    r = Repo(tmp_path / "repo")
    r.history(3)
    r.git("commit-graph", "write", "--reachable", "--changed-paths")
    file = r.path / ".git/objects/info/commit-graph"
    raw = bytearray(file.read_bytes())
    table = chunks(raw)
    if case == "short":
        raw = raw[:10]
    elif case in ("signature", "version", "hash_id"):
        if case == "signature":
            raw[:4] = bytes(4)
        else:
            raw[4 if case == "version" else 5] = 2
    elif case == "fanout":
        struct.pack_into(">I", raw, table[b"OIDF"][0], 99)
    elif case in ("lookup", "data"):
        key = b"OIDL" if case == "lookup" else b"CDAT"
        a, b = table[key]
        raw = replace_chunk(raw, key, raw[a:b-4])
    elif case == "missing":
        raw[8:12] = b"JUNK"
    elif case == "checksum":
        raw[-1] ^= 1
    elif case == "tree":
        raw[table[b"CDAT"][0]:table[b"CDAT"][0]+20] = bytes(20)
        raw = rehash(raw)
    elif case == "date":
        raw[table[b"CDAT"][0]+35] ^= 1
        raw = rehash(raw)
    elif case == "oid_order":
        a = table[b"OIDL"][0]
        raw[a+20:a+40] = raw[a:a+20]
        raw = rehash(raw)
    file.chmod(0o600)
    file.write_bytes(raw)
    p = r.run("commit-graph", "verify")
    assert p.returncode == code
    assert message.encode() in p.stderr


@pytest.mark.parametrize("args,message", [
    (["--fix-thin", "x.pack"], "the option '--fix-thin' requires '--stdin'"),
    (["--stdin", "--object-format=sha1"], "options '--object-format' and '--stdin' cannot be used together"),
    (["--stdin", "--promisor", "x.pack"], "--promisor cannot be used with a pack name"),
    (["--stdin", "--index-version=3"], "bad --index-version=3"),
    (["--stdin", "--index-version=2,0x80000000"], "bad --index-version=2,0x80000000"),
    (["--stdin", "--object-format=nope"], "unknown hash algorithm 'nope'"),
    (["--stdin", "--pack_header=garbage"], "bad --pack_header: garbage"),
    (["--stdin", "--verify"], "--verify with no packfile name given"),
    (["--stdin", "--max-input-size=12"], "pack exceeds maximum allowed size"),
])
def test_index_pack_option_errors(tmp_path, args, message):
    r = Repo(tmp_path / "repo")
    p = r.run("index-pack", *args, data=make_pack([blob_entry(b"abc")]))
    assert p.returncode == 128
    assert message.encode() in p.stderr


def test_duplicate_objects_rejected_by_strict_index(tmp_path):
    r = Repo(tmp_path / "repo")
    payload = b"duplicate"
    p = r.run("index-pack", "--stdin", "--strict", data=make_pack([blob_entry(payload)] * 2))
    oid = digest(b"blob 9\0" + payload).hex()
    assert p.returncode == 128
    assert f"The same object {oid} appears twice in the pack".encode() in p.stderr


def test_malformed_tree_strict_check(tmp_path):
    r = Repo(tmp_path / "repo")
    payload = b"100644 dangling\0" + bytes.fromhex("12" * 20)
    pack = make_pack([object_header(2, len(payload)) + __import__("zlib").compress(payload)])
    p = r.run("index-pack", "--stdin", "--strict", data=pack)
    assert p.returncode == 128
    assert b"did not receive expected object " + b"12" * 20 in p.stderr
