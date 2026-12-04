"""Retained cruft packs whose reverse index omits an object's offset."""
import os
import struct

from test_r1_pack_cli import Repo, digest
from test_r1_advanced import overwrite


def test_cruft_mtime_selection_skips_missing_reverse_index_offset(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    oid = r.blob(b"retained cruft object with no reverse index position\n")
    second = r.blob(b"other retained cruft object\n")
    for item in (oid, second):
        os.utime(r.path / ".git/objects" / item[:2] / item[2:],
                 (1600000000, 1600000000))
    r.git("-c", "pack.writeReverseIndex=true", "repack", "-a", "-d", "--cruft", "-q")
    cruft = next(r.packs.glob("*.mtimes")).with_suffix(".pack")
    index = cruft.with_suffix(".idx").read_bytes()
    assert struct.unpack_from(">I", index, 1028)[0] == 2
    ids = [index[1032 + i * 20:1052 + i * 20].hex() for i in range(2)]
    # Repeat the other object's index position, so the sought offset is
    # absent even though both on-disk positions are in range.
    reverse = bytearray(cruft.with_suffix(".rev").read_bytes())
    reverse[12:20] = struct.pack(">II", ids.index(second), ids.index(second))
    reverse[-20:] = digest(reverse[:-20])
    third = r.blob(b"object in the discarded pack only\n")
    candidate = r.pack([oid, third], "--window=0")
    os.utime(candidate, (1500000000, 1500000000))
    r.git("prune-packed")
    overwrite(cruft.with_suffix(".rev"), reverse)
    p = r.run("pack-objects", "--cruft", "--window=0", "--no-reuse-object", r.path / "selected",
              data=f"{cruft.name}\n-{candidate.name}\n")
    assert p.returncode == 0, p.stderr
    offset = struct.unpack_from(">I", index, 1032 + 24 * 2 + 4 * ids.index(oid))[0]
    assert p.stderr == (b"error: bad offset for revindex\n" * 2 +
                        f"error: could not find object at offset {offset} in pack "
                        f".git/objects/pack/{cruft.name}\n".encode())
    selected = r.path / f"selected-{p.stdout.decode().strip()}.pack"
    listing = r.text("verify-pack", "-v", selected)
    actual = {line.split()[0] for line in listing.splitlines()
              if len(line.split()[0]) == 40}
    assert actual == {oid, third}
    mtimes = selected.with_suffix(".mtimes").read_bytes()
    assert mtimes[12:20] == struct.pack(">II", 1500000000, 1500000000)
    assert mtimes[-20:] == digest(mtimes[:-20])
