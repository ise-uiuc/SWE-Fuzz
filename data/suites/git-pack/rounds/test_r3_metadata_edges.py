import json
import struct

import pytest

from test_r1_pack_cli import Repo, chunks
from test_r1_formats import replace_chunk
from test_r1_advanced import overwrite


@pytest.mark.parametrize("chunk,message", [
    (b"OIDF", b"commit-graph oid fanout chunk is wrong size"),
    (b"GDA2", b"commit-graph generations chunk is wrong size"),
])
def test_graph_invalid_chunk_lengths(tmp_path, chunk, message):
    r = Repo(tmp_path / "repo")
    r.history(3)
    r.git("commit-graph", "write", "--reachable")
    file = r.path / ".git/objects/info/commit-graph"
    raw = file.read_bytes()
    value = raw[slice(*chunks(raw)[chunk])]
    overwrite(file, replace_chunk(raw, chunk, value[:-4]))
    p = r.run("commit-graph", "verify")
    assert p.returncode == (1 if chunk == b"OIDF" else 0)
    assert message in p.stderr


def test_midx_bitmap_missing_pack_falls_back_to_loose_objects(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    first = r.pack()
    r.history(1, 2)
    r.pack(None, "--unpacked")
    r.git("multi-pack-index", "write", "--bitmap")
    first.unlink()
    first.with_suffix(".idx").unlink()
    p = r.run("rev-list", "--use-bitmap-index", "--count", "HEAD")
    assert p.returncode == 0
    assert p.stdout == b"3\n"
    assert b"could not open pack" in p.stderr
    assert first.with_suffix(".idx").name.encode() in p.stderr


def test_incremental_bitmap_requires_readable_base_bitmap(tmp_path):
    r = Repo(tmp_path / "repo")
    for i in range(2):
        r.history(2, 2*i)
        r.pack(None, "--unpacked")
        r.git("prune-packed")
        r.git("multi-pack-index", "write", "--incremental", "--bitmap")
    directory = r.packs / "multi-pack-index.d"
    ids = (directory / "multi-pack-index-chain").read_text().splitlines()
    assert len(ids) == 2
    (directory / f"multi-pack-index-{ids[0]}.bitmap").unlink()
    p = r.run("rev-list", "--test-bitmap", "HEAD")
    assert p.returncode == 128
    assert b"could not open bitmap for base MIDX" in p.stderr
    assert b"failed to load bitmap indexes" in p.stderr


@pytest.mark.parametrize("midx", [False, True])
def test_bitmap_symlink_loop_warns_and_falls_back(tmp_path, midx):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.git("repack", "-a", "-d", "-b", "-q")
    if midx:
        r.git("multi-pack-index", "write", "--bitmap")
        file = next(r.packs.glob("multi-pack-index-*.bitmap"))
    else:
        file = next(r.packs.glob("pack-*.bitmap"))
    file.unlink()
    file.symlink_to(file.name)
    p = r.run("rev-list", "--use-bitmap-index", "--count", "HEAD")
    assert p.returncode == 0
    assert p.stdout == b"2\n"
    assert b"cannot open" in p.stderr
    assert b"Too many levels of symbolic links" in p.stderr
    assert file.name.encode() in p.stderr


@pytest.mark.parametrize("midx", [False, True])
def test_trace_reports_redundant_bitmaps_across_alternates(tmp_path, midx):
    base = Repo(tmp_path / "base")
    base.history(2)
    base.git("repack", "-a", "-d", "-b", "-q")
    r = Repo(tmp_path / "repo")
    (r.path / ".git/objects/info/alternates").write_text(str(base.path / ".git/objects") + "\n")
    r.git("update-ref", "refs/heads/main", base.text("rev-parse", "HEAD"))
    r.pack(None, "--write-bitmap-index")
    if midx:
        base.git("multi-pack-index", "write", "--bitmap")
        r.git("multi-pack-index", "write", "--bitmap")
    trace = r.path / "trace.json"
    assert r.git("rev-list", "--use-bitmap-index", "--count", "HEAD",
                 env={"GIT_TRACE2_EVENT": str(trace)}) == b"2\n"
    events = [json.loads(line) for line in trace.read_text().splitlines()]
    key = "ignoring extra midx bitmap file" if midx else "ignoring extra bitmap file"
    assert any(event.get("category") == "bitmap" and event.get("key") == key for event in events)


def test_midx_reverse_index_conflicting_content_is_rejected(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.pack()
    r.git("multi-pack-index", "write", "--bitmap", env={"GIT_TEST_MIDX_WRITE_REV": "1"})
    file = r.packs / "multi-pack-index"
    original = file.read_bytes()
    reverse = r.packs / f"multi-pack-index-{original[-20:].hex()}.rev"
    overwrite(reverse, b"conflicting reverse index\n")
    file.unlink()
    p = r.run("multi-pack-index", "write", "--bitmap", env={"GIT_TEST_MIDX_WRITE_REV": "1"})
    assert p.returncode == 128
    assert b"cannot store reverse index file" in p.stderr
    assert reverse.read_bytes() == b"conflicting reverse index\n"


@pytest.mark.parametrize("suffix,message", [
    ("bitmap", b"unable to rename temporary bitmap file"),
    ("idx", b"unable to rename temporary file"),
])
def test_pack_metadata_cannot_replace_directory(tmp_path, suffix, message):
    r = Repo(tmp_path / "repo")
    r.history(2)
    prefix = r.path / "candidate"
    opts = ["pack-objects", "--all", "--window=0", "--no-reuse-object"]
    checksum = r.text(*opts, prefix)
    destination = r.path / f"candidate-{checksum}.{suffix}"
    if destination.exists():
        destination.unlink()
    destination.mkdir()
    p = r.run(*opts, *(["--write-bitmap-index"] if suffix == "bitmap" else []), prefix)
    assert p.returncode == 128
    assert message in p.stderr
    assert destination.is_dir()


def test_bitmap_count_counts_all_types_including_loose_tag(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(4)
    r.git("repack", "-a", "-d", "-b", "-q")
    r.history(1, 4)
    r.git("tag", "-a", "new", "-m", "loose tag")
    ids = {line.split()[0] for line in r.text("rev-list", "--objects", "--all").splitlines()}
    assert r.text("rev-list", "--use-bitmap-index", "--objects", "--count", "--all") == str(len(ids))
    assert r.text("rev-list", "--use-bitmap-index", "--count", "--all") == "5"
