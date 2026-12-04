"""Metadata cleanup and destination collisions through Git's CLI."""
from test_r1_pack_cli import Repo, make_pack, blob_entry


def test_index_pack_reports_conflicting_existing_pack_destination(tmp_path):
    r = Repo(tmp_path / "repo")
    raw = make_pack([blob_entry(b"pack whose final destination collides\n")])
    destination = r.packs / f"pack-{raw[-20:].hex()}.pack"
    original = b"conflicting existing destination\n"
    destination.write_bytes(original)
    p = r.run("index-pack", "--stdin", data=raw)
    assert p.returncode == 128
    assert p.stdout == b""
    assert b"error: files '" in p.stderr and b"' differ in contents\n" in p.stderr
    assert p.stderr.endswith(
        f"fatal: unable to rename temporary '*.pack' file to '.git/objects/pack/{destination.name}'\n".encode())
    assert destination.read_bytes() == original


def test_repack_reports_blocked_incremental_chain_cleanup(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.pack(None, "--window=0", "--compression=0")
    r.git("multi-pack-index", "write")
    chain = r.packs / "multi-pack-index.d/multi-pack-index-chain"
    chain.mkdir(parents=True)
    (chain / "blocked").write_bytes(b"directory must not be removed\n")
    p = r.run("repack", "-a", "-d", "-q", "-f")
    assert p.returncode == 128
    assert p.stdout == b""
    assert p.stderr.endswith(
        b"fatal: failed to clear multi-pack-index chain at .git/objects/pack/multi-pack-index.d/multi-pack-index-chain\n")
    assert (chain / "blocked").read_bytes() == b"directory must not be removed\n"
    assert not (r.packs / "multi-pack-index").exists()
