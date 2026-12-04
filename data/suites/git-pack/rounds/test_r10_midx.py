import struct

from test_r1_pack_cli import Repo, chunks


def test_midx_filter_replaces_one_pack_without_changing_pack_count(tmp_path):
    r = Repo(tmp_path / "repo")
    oids = [r.blob(f"filtered MIDX object {i}\n".encode()) for i in range(3)]
    packs = [r.pack([oid]) for oid in oids]
    r.git("multi-pack-index", "write", "--stdin-packs",
          data="".join(pack.with_suffix(".idx").name + "\n" for pack in packs[:2]))
    file = r.packs / "multi-pack-index"
    original = file.read_bytes()
    p = r.run("multi-pack-index", "write", "--stdin-packs",
              data="".join(pack.with_suffix(".idx").name + "\n" for pack in packs[1:]))
    assert p.returncode == 0, p.stderr
    assert p.stdout == p.stderr == b""
    raw = file.read_bytes()
    assert raw != original
    assert struct.unpack_from(">I", raw, 8)[0] == 2
    assert raw[slice(*chunks(raw, 12)[b"OIDL"])] == b"".join(bytes.fromhex(oid) for oid in sorted(oids[1:]))
    assert r.git("multi-pack-index", "verify") == b""


def test_midx_write_updates_format_with_unchanged_pack_list(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"MIDX format migration object\n")
    r.pack([oid])
    r.git("-c", "midx.version=1", "multi-pack-index", "write")
    file = r.packs / "multi-pack-index"
    assert file.read_bytes()[4] == 1
    p = r.run("-c", "midx.version=2", "multi-pack-index", "write")
    assert p.returncode == 0, p.stderr
    assert p.stdout == p.stderr == b""
    raw = file.read_bytes()
    assert raw[4] == 2
    assert raw[slice(*chunks(raw, 12)[b"OIDL"])] == bytes.fromhex(oid)
    assert r.git("multi-pack-index", "verify") == b""
