"""Pack-size limits must preserve objects and keep delta bases in each pack."""
import random
import struct

import pytest

from test_r1_pack_cli import Repo, digest


@pytest.mark.parametrize("reuse", [False, True])
@pytest.mark.parametrize("ofs", [False, True])
def test_splitting_large_deltas_into_independent_packs(tmp_path, reuse, ofs):
    r = Repo(tmp_path / "repo")
    rng = random.Random(3301)
    common = rng.randbytes(220000)
    values = [common + rng.randbytes(160000) for _ in range(18)]
    oids = [r.blob(value) for value in values]
    object_list = "".join(oid + " same/path\n" for oid in oids)
    delta_option = "--delta-base-offset" if ofs else "--no-delta-base-offset"
    if reuse:
        source_hash = r.text("pack-objects", "--window=20", delta_option, r.packs / "pack", data=object_list)
        source_pack = r.packs / f"pack-{source_hash}.pack"
        assert "chain length =" in r.text("verify-pack", "-v", source_pack)
        r.git("prune-packed")
    hashes = r.text("pack-objects", "--max-pack-size=1m", "--window=20", "--depth=3",
                    delta_option, *( [] if reuse else ["--no-reuse-object"]),
                    r.path / "split", data=object_list).splitlines()
    target = Repo(tmp_path / "target")
    found = []
    delta_count = 0
    for checksum in hashes:
        file = r.path / f"split-{checksum}.pack"
        raw = file.read_bytes()
        assert len(raw) < 1024 * 1024
        assert raw[-20:] == digest(raw[:-20])
        report = r.text("verify-pack", "-v", file)
        assert report.endswith(f"{file}: ok")
        rows = [line.split() for line in report.splitlines() if line.split()[0] in set(oids)]
        found.extend(row[0] for row in rows)
        delta_count += sum(len(row) == 7 for row in rows)
        assert struct.unpack_from(">I", raw, 8)[0] == len(rows)
        # --strict imports each split pack before any later pack is present.
        target.git("index-pack", "--stdin", "--strict", data=raw)
    assert sorted(found) == sorted(oids)
    assert len(hashes) >= 4
    assert delta_count > 0
    assert target.git("cat-file", "--batch", data="\n".join(oids) + "\n") == b"".join(
        f"{oid} blob {len(value)}\n".encode() + value + b"\n" for oid, value in zip(oids, values))


@pytest.mark.parametrize("ofs", [False, True])
def test_repack_split_oversized_base_and_delta(tmp_path, ofs):
    r = Repo(tmp_path / "repo")
    rng = random.Random(303)
    common = rng.randbytes(1100000)
    values = [common + rng.randbytes(100000) for _ in range(4)]
    oids = [r.blob(value) for value in values]
    hashes = r.text("pack-objects", "--max-pack-size=1m", "--window=10",
                    "--delta-base-offset" if ofs else "--no-delta-base-offset",
                    r.path / "oversize", data="".join(oid + " same\n" for oid in oids)).splitlines()
    assert len(hashes) == 4
    for checksum in hashes:
        pack = r.path / f"oversize-{checksum}.pack"
        raw = pack.read_bytes()
        assert struct.unpack_from(">I", raw, 8)[0] == 1
        assert len(raw) > 1024 * 1024
        assert r.text("verify-pack", "-v", pack).endswith(f"{pack}: ok")
        imported = Repo(tmp_path / checksum)
        imported.git("index-pack", "--stdin", "--strict", data=raw)
        assert imported.text("cat-file", "--batch-all-objects", "--batch-check=%(objectsize)") == "1200000"
