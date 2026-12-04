import struct

import pytest

from test_r1_pack_cli import Repo, chunks


def linear_import(r, count):
    data = bytearray()
    for i in range(count):
        message = f"linear commit {i}\n".encode()
        data += (f"commit refs/heads/main\n"
                 f"committer Pack Tester <pack@example.com> {1700000000+i} +0000\n"
                 f"data {len(message)}\n").encode() + message + b"\n"
    assert r.git("fast-import", "--quiet", data=data) == b""


def test_bitmap_selection_spans_all_three_commit_age_regions(tmp_path):
    r = Repo(tmp_path / "repo")
    count = 20200
    linear_import(r, count)
    r.git("-c", "pack.writeBitmapLookupTable=true", "repack", "-a", "-d", "-b", "-q")
    raw = next(r.packs.glob("*.bitmap")).read_bytes()
    selected = 0
    i = 0
    while True:
        if i <= 100:
            next_index = 0
        elif i <= 20000:
            next_index = min(i - 100, 100)
        else:
            next_index = max(100, min(i - 20000, 5000))
        if i + next_index >= count:
            break
        selected += 1
        i += next_index + 1
    assert struct.unpack_from(">I", raw, 8)[0] == selected
    assert r.git("rev-list", "--count", "--use-bitmap-index", "HEAD") == b"20200\n"
    # This old packed commit falls between two selected bitmap entries.
    old = r.text("rev-parse", "HEAD~15000")
    assert r.git("rev-list", "--count", "--use-bitmap-index", old) == b"5200\n"
    p = r.run("rev-list", "--test-bitmap", old)
    assert p.returncode == 128
    assert p.stderr.endswith(f"fatal: commit '{old}' doesn't have an indexed bitmap\n".encode())
    assert r.git("commit-graph", "write", "--reachable") == b""
    assert r.git("commit-graph", "verify") == b""


@pytest.mark.parametrize("corrupt", [False, True])
def test_midx_bitmap_without_commit_refs(tmp_path, corrupt):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"bitmap with objects and zero commits\n")
    r.pack([oid])
    assert r.git("multi-pack-index", "write", "--bitmap") == b""
    bitmap = next(r.packs.glob("multi-pack-index-*.bitmap"))
    assert struct.unpack_from(">I", bitmap.read_bytes(), 8)[0] == 0
    if corrupt:
        from test_r1_formats import rehash
        from test_r1_advanced import overwrite
        raw = bytearray((r.packs / "multi-pack-index").read_bytes())
        at = raw.index(b"RIDX", 12, 12 + raw[6] * 12)
        raw[at:at+4] = b"JUNK"
        original = bitmap.read_bytes()
        raw = rehash(raw)
        overwrite(r.packs / "multi-pack-index", raw)
        bitmap.unlink()
        new = bytearray(original)
        new[12:32] = raw[-20:]
        (r.packs / f"multi-pack-index-{raw[-20:].hex()}.bitmap").write_bytes(rehash(new))
    p = r.run("rev-list", "--use-bitmap-index", "--objects", "--no-object-names", oid)
    assert p.returncode == 0
    assert p.stdout == (oid + "\n").encode()
    if corrupt:
        assert b"multi-pack bitmap is missing required reverse index" in p.stderr


@pytest.mark.parametrize("reuse", ["single", "multi"])
def test_bitmap_transfer_delta_base_selected_from_another_pack(tmp_path, reuse):
    import zlib
    from test_r1_pack_cli import blob_entry, object_header
    from test_r1_edges import varint
    from test_r3_delta_recovery import install_indexed_pack

    r = Repo(tmp_path / "repo")
    base = b"cross-pack delta base\n" * 24
    base_oid = r.blob(base)
    target_oid = r.blob(base + b"!")
    preferred = r.pack([base_oid])
    tree = r.text("mktree", data=f"100644 blob {base_oid}\tbase\n100644 blob {target_oid}\ttarget\n")
    commit = r.text("commit-tree", tree, data="forward delta dependency\n")
    r.git("update-ref", "refs/heads/main", commit)
    size = len(base)
    delta = varint(size) + varint(size+1) + b"\xb0" + struct.pack("<H", size) + b"\x01!"
    entries = [object_header(7, len(delta)) + bytes.fromhex(base_oid) + zlib.compress(delta), blob_entry(base)]
    for kind, oid in [(2, tree), (1, commit)]:
        body = r.git("cat-file", "tree" if kind == 2 else "commit", oid)
        entries.append(object_header(kind, len(body)) + zlib.compress(body))
    original = install_indexed_pack(r, [target_oid, base_oid, tree, commit], entries)
    assert "chain length = 1: 1 object" in r.text("verify-pack", "-v", original)
    r.git("prune-packed")
    r.git("multi-pack-index", "write", "--bitmap", f"--preferred-pack={preferred.name}")
    data = r.git("-c", f"pack.allowPackReuse={reuse}", "pack-objects", "--revs", "--stdout",
                 "--use-bitmap-index", data="HEAD\n")
    assert struct.unpack_from(">I", data, 8)[0] == 4
    destination = Repo(tmp_path / "destination")
    destination.git("index-pack", "--stdin", "--strict", data=data)
    assert destination.git("cat-file", "blob", base_oid) == base
    assert destination.git("cat-file", "blob", target_oid) == base + b"!"
    assert destination.text("rev-list", "--count", commit) == "1"
