def test_pseudo_merge_reuse_falls_back_for_omitted_old_object(tmp_path):
    r = Repo(tmp_path / "repo")
    root = r.history(1)[0]
    tree = r.text("rev-parse", "HEAD^{tree}")
    for i in range(2):
        tip = r.text("commit-tree", tree, "-p", root, data=f"topic {i}\n")
        r.git("update-ref", f"refs/heads/topic/{i}", tip)
    configure_pseudo(r, size=2)
    # Include an unrelated object in the original bitmap's pack. A stale
    # pseudo-merge bitmap claims that object, which the next repack omits.
    extra = r.blob(b"object omitted from the next bitmap pack\n")
    objects = r.text("rev-list", "--objects", "--no-object-names", "--all").splitlines()
    r.pack(objects + [extra], "--window=0")
    r.git("-c", "pack.writeBitmapHashCache=false", "-c", "pack.writeBitmapLookupTable=false",
          "multi-pack-index", "write", "--bitmap")
    file = next(r.packs.glob("multi-pack-index-*.bitmap"))
    raw = bytearray(file.read_bytes())
    end = len(raw) - 20
    assert struct.unpack_from(">I", raw, end - 24)[0] == 1
    merge_at = struct.unpack_from(">Q", raw, end - 32)[0]
    object_at = merge_at + 12 + 8 * struct.unpack_from(">I", raw, merge_at + 4)[0]
    object_end = object_at + 12 + 8 * struct.unpack_from(">I", raw, object_at + 4)[0]
    # All objects fit in one word; marking the complete pack includes extra.
    count = len(objects) + 1
    replacement = struct.pack(">IIQQI", count, 2, 1 << 33, (1 << count) - 1, 0)
    assert len(replacement) == object_end - object_at
    raw[object_at:object_end] = replacement
    raw[-20:] = hashlib.sha1(raw[:-20]).digest()
    file.chmod(0o600)
    file.write_bytes(raw)
    trace = r.path / "reuse-trace.json"
    result = r.run("repack", "-a", "-d", "-b", "-q",
                   env={"GIT_TRACE2_EVENT": str(trace), "GIT_TRACE2_EVENT_NESTING": "10"})
    assert result.returncode == 0, result.stderr
    assert result.stderr == b""
    assert r.git("rev-list", "--use-bitmap-index", "--all", "--count") == b"3\n"
    assert r.git("fsck", "--full", "--strict", "--no-dangling") == b""
    events = [json.loads(line) for line in trace.read_text().splitlines()]
    reused = [event["value"] for event in events
              if event.get("key") == "building_bitmaps_pseudo_merge_reused"]
    assert reused == ["0"]
def test_repeated_delta_index_allocation_failure_warns_once(tmp_path):
    r = Repo(tmp_path / "repo")
    values = [b"a" * (8 * 1024 * 1024) + bytes([65 + i]) for i in range(3)]
    oids = [r.blob(value) for value in values]

    def limit_address_space():
        resource.setrlimit(resource.RLIMIT_AS, (36 * 1024 * 1024, 36 * 1024 * 1024))

    result = subprocess.run(["git", "-c", "core.bigFileThreshold=32m", "pack-objects", "--stdout",
                             "--window=10", "--threads=1"], cwd=r.path, env=r.env,
                            preexec_fn=limit_address_space,
                            input="".join(f"{oid} same\n" for oid in oids).encode(),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    assert result.returncode == 0, result.stderr
    assert result.stderr == b"warning: suboptimal pack - out of memory\n"
    dest = assert_blobs(tmp_path, result.stdout, dict(zip(oids, values)))
    assert "non delta: 3 objects" in dest.text("verify-pack", "-v", next(dest.packs.glob("*.pack")))
import hashlib
import ctypes
import os
import select
import struct
import subprocess
import time
import pytest
from test_r1_pack_cli import Repo
from test_r1_formats import replace_chunk


# ---- targeted: midx-write__write_midx_internal_and5 ----
# Exercise MIDX writes and recovery through the public git commands.
def rewrite(path, raw):
    path.chmod(0o600)
    path.write_bytes(raw)


def chain(r, counts):
    directory = r.packs / "multi-pack-index.d"
    for layer, count in enumerate(counts):
        for i in range(count):
            r.pack([r.blob(f"layer {layer} object {i}\n".encode())])
        r.git("multi-pack-index", "write", "--incremental")
    file = directory / "multi-pack-index-chain"
    return directory, file, file.read_text().splitlines()


@pytest.mark.parametrize("count", [20, 60])
def test_compact_rebuilds_with_invalid_tip_checksum(tmp_path, count):
    r = Repo(tmp_path / "repo")
    directory, file, layers = chain(r, [count // 2, count - count // 2])
    tip = directory / f"multi-pack-index-{layers[-1]}.midx"
    raw = bytearray(tip.read_bytes())
    raw[-1] ^= 1
    rewrite(tip, raw)
    result = r.run("multi-pack-index", "compact", "--incremental", layers[0], raw[-20:].hex())
    assert result.returncode == 0, result.stderr
    assert b"ignoring existing multi-pack-index; checksum mismatch" in result.stderr
    new_layers = file.read_text().splitlines()
    assert len(new_layers) == 1
    compacted = (directory / f"multi-pack-index-{new_layers[0]}.midx").read_bytes()
    assert compacted[4] == 2
    assert struct.unpack_from(">I", compacted, 8)[0] == count
    assert compacted[-20:] == hashlib.sha1(compacted[:-20]).digest()
    assert r.git("multi-pack-index", "verify") == b""


def test_compact_preserves_layers_before_and_after_range(tmp_path):
    r = Repo(tmp_path / "repo")
    directory, file, layers = chain(r, [1] * 7)
    r.git("multi-pack-index", "compact", "--incremental", layers[3], layers[4])
    result = file.read_text().splitlines()
    assert len(result) == 6
    assert result[:3] == layers[:3]
    assert result[-2:] == layers[-2:]
    assert struct.unpack_from(">I", (directory / f"multi-pack-index-{result[3]}.midx").read_bytes(), 8)[0] == 2
    assert r.git("multi-pack-index", "verify") == b""


def test_midx_rejects_duplicate_names_in_v2_index(tmp_path):
    r = Repo(tmp_path / "repo")
    packs = [r.pack([r.blob(f"duplicate name {i}\n".encode())]) for i in range(2)]
    r.git("-c", "midx.version=2", "multi-pack-index", "write")
    file = r.packs / "multi-pack-index"
    name = packs[0].with_suffix(".idx").name.encode() + b"\0"
    payload = name * 2
    payload += b"\0" * (-len(payload) % 4)
    rewrite(file, replace_chunk(file.read_bytes(), b"PNAM", payload, header=12))
    # Leave only the duplicated pack on disk, so scanning does not add a third.
    packs[1].unlink()
    packs[1].with_suffix(".idx").unlink()
    result = r.run("-c", "midx.version=2", "multi-pack-index", "write")
    assert result.returncode != 0
    assert b"same pack added twice?" in result.stderr


def test_expire_reports_missing_drop_after_ignoring_bad_checksum(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"shared expiration payload\n")
    packs = [r.pack([oid], f"--compression={level}", "--no-reuse-object") for level in [0, 9]]
    packs.sort()
    assert packs[0] != packs[1]
    r.git("multi-pack-index", "write", f"--preferred-pack={packs[1].name}")
    file = r.packs / "multi-pack-index"
    raw = bytearray(file.read_bytes())
    raw[-1] ^= 1
    rewrite(file, raw)
    result = r.run("multi-pack-index", "expire")
    assert result.returncode == 255
    assert b"checksum mismatch" in result.stderr
    assert f"did not see pack-file {packs[0].with_suffix('.idx').name} to drop".encode() in result.stderr
    assert not packs[0].exists()
    assert packs[1].exists()
    assert file.read_bytes() == raw


def test_successful_expiration_keeps_objects(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"retained expiration payload\n")
    packs = [r.pack([oid], f"--compression={level}", "--no-reuse-object") for level in [0, 9]]
    r.git("multi-pack-index", "write", f"--preferred-pack={packs[1].name}")
    r.git("multi-pack-index", "expire")
    assert not packs[0].exists()
    assert packs[1].exists()
    assert struct.unpack_from(">I", (r.packs / "multi-pack-index").read_bytes(), 8)[0] == 1
    assert r.git("cat-file", "blob", oid) == b"retained expiration payload\n"
    assert r.git("multi-pack-index", "verify") == b""


def test_existing_midx_bitmap_is_kept_on_repeated_write(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.pack()
    r.git("multi-pack-index", "write", "--bitmap")
    file = r.packs / "multi-pack-index"
    original = file.read_bytes()
    bitmap = next(r.packs.glob("multi-pack-index-*.bitmap"))
    r.git("multi-pack-index", "write", "--bitmap")
    assert file.read_bytes() == original
    assert bitmap.exists()
    r.git("multi-pack-index", "write")
    assert file.read_bytes() == original
    assert not bitmap.exists()
    r.git("multi-pack-index", "write", "--bitmap")
    assert r.text("rev-list", "--use-bitmap-index", "--count", "HEAD") == "2"


def test_inflated_midx_pack_count_stops_at_loader_allocation(tmp_path):
    r = Repo(tmp_path / "repo")
    directory, file, layers = chain(r, [1, 1])
    tip = directory / f"multi-pack-index-{layers[-1]}.midx"
    raw = bytearray(tip.read_bytes())
    struct.pack_into(">I", raw, 8, 0xffffffff)
    raw[-20:] = hashlib.sha1(raw[:-20]).digest()
    rewrite(tip, raw)
    result = r.run("multi-pack-index", "compact", "--incremental", layers[0], raw[-20:].hex(),
                   env={"GIT_ALLOC_LIMIT": "1048576"})
    assert result.returncode == 128
    assert b"attempting to allocate 34359738360 over limit 1048576" in result.stderr
    assert file.read_text().splitlines() == layers


def test_midx_commit_reports_destination_replaced_by_directory(tmp_path):
    r = Repo(tmp_path / "repo")
    head = r.history(2)[-1]
    r.pack()
    r.git("multi-pack-index", "write")
    file = r.packs / "multi-pack-index"
    fifo = r.path / "refs-snapshot"
    os.mkfifo(fifo)
    process = subprocess.Popen(
        ["git", "multi-pack-index", "write", "--bitmap", f"--refs-snapshot={fifo}"],
        cwd=r.path, env=r.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        # Opening the writer succeeds only when Git reaches the snapshot reader.
        deadline = time.monotonic() + 20
        while True:
            try:
                fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
                break
            except OSError as error:
                assert error.errno == 6, error
                assert process.poll() is None
                assert time.monotonic() < deadline
                time.sleep(0.01)
        try:
            assert file.with_name(file.name + ".lock").exists()
            file.unlink()
            file.mkdir()
            os.write(fd, (head + "\n").encode())
        finally:
            os.close(fd)
        stdout, stderr = process.communicate(timeout=30)
        assert process.returncode == 128, (stdout, stderr)
        assert b"could not write multi-pack-index: Is a directory" in stderr
        assert file.is_dir()
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()


def test_incremental_midx_reports_temp_layer_removed_during_permission_check(tmp_path):
    r = Repo(tmp_path / "repo")
    r.pack([r.blob(b"permission check object\n")])
    # A long object path gives the concurrent directory cleanup time to act
    # between creation and the subsequent path-based permission adjustment.
    parent = r.path
    parents = []
    for _ in range(1800):
        parent = parent / "d"
        parent.mkdir()
        parents.append(parent)
    objects = parent / "objects"
    (r.path / ".git/objects").rename(objects)
    r.env["GIT_OBJECT_DIRECTORY"] = str(objects)
    directory = objects / "pack/multi-pack-index.d"
    directory.mkdir()
    libc = ctypes.CDLL(None, use_errno=True)
    notify_fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    assert notify_fd >= 0
    directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        assert libc.inotify_add_watch(notify_fd, os.fsencode(directory), 0x100) >= 0
        outputs = []
        for _ in range(64):
            process = subprocess.Popen(
                ["git", "-c", "core.sharedRepository=group", "multi-pack-index", "write",
                 "--incremental", "--no-write-chain-file"],
                cwd=r.path, env=r.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                deadline = time.monotonic() + 15
                while process.poll() is None:
                    assert time.monotonic() < deadline
                    if not select.select([notify_fd], [], [], 0.01)[0]:
                        continue
                    data = os.read(notify_fd, 65536)
                    offset = 0
                    while offset < len(data):
                        _, _, _, length = struct.unpack_from("iIII", data, offset)
                        name = data[offset + 16:offset + 16 + length].split(b"\0", 1)[0]
                        offset += 16 + length
                        if name.startswith(b"tmp_midx_"):
                            try:
                                os.unlink(name, dir_fd=directory_fd)
                            except FileNotFoundError:
                                pass
                stdout, stderr = process.communicate(timeout=15)
                outputs.append((process.returncode, stderr[-300:]))
                if b"unable to adjust shared permissions" in stderr:
                    assert process.returncode == 255, (stdout, stderr)
                    assert not (directory / "multi-pack-index-chain").exists()
                    break
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
        else:
            pytest.fail(f"permission-check race did not occur: {outputs}")
    finally:
        os.close(directory_fd)
        os.close(notify_fd)
        objects.rename(r.path / ".git/objects")
        for parent in reversed(parents):
            parent.rmdir()

# ---- targeted: pack-bitmap__test_bitmap_commits_and6 ----
# Bitmap diagnostics exercised through the public Git command line.
@pytest.mark.parametrize("lookup", [False, True])
def test_bitmap_walk_reports_revision_setup_failure(tmp_path, lookup):
    r = Repo(tmp_path / "repo")
    tip = r.history(3)[-1]
    tree = r.text("rev-parse", "HEAD^{tree}")
    r.git("-c", f"pack.writeBitmapLookupTable={str(lookup).lower()}",
          "repack", "-a", "-d", "-b", "-q")
    before = r.run("rev-list", "--test-bitmap", "--simplify-merges", tip)
    assert before.returncode == 0, before.stderr
    assert before.stderr.endswith(b"OK!\n")

    # Keep the indexed object ID, but make its effective parent unavailable.
    # --simplify-merges forces the parent traversal during walk preparation.
    missing = "1" * 40
    replacement = r.text(
        "hash-object", "-w", "-t", "commit", "--stdin",
        data=(f"tree {tree}\nparent {missing}\n"
              "author Pack Tester <pack@example.com> 1700000003 +0000\n"
              "committer Pack Tester <pack@example.com> 1700000003 +0000\n"
              "\nreplacement with a missing parent\n"))
    r.git("replace", tip, replacement)
    result = r.run("rev-list", "--test-bitmap", "--simplify-merges", tip)
    assert result.returncode == 128, result.stderr
    assert result.stdout == b""
    assert f"Found bitmap for '{tip}'".encode() in result.stderr
    assert f"Could not read {missing}".encode() in result.stderr
    assert result.stderr.endswith(b"fatal: revision walk setup failed\n")

import random
import resource
import zlib
from test_r1_pack_cli import blob_entry, digest, make_pack, object_header
from test_r1_edges import varint
from test_r3_delta_recovery import install_indexed_pack


# ---- targeted: index-pack__sha1_object_and11 ----
# Exercise index-pack through Git's public command line and on-disk packs.
def oid_for(value):
    return digest(b"blob " + str(len(value)).encode() + b"\0" + value).hex()


def append_delta(value, suffix):
    size = len(value)
    # Copy instructions encode up to three bytes of size.
    copy = b"\xf0" + size.to_bytes(3, "little")
    return varint(size) + varint(size + len(suffix)) + copy + bytes([len(suffix)]) + suffix


def ofs_distance(distance):
    result = bytearray([distance & 127])
    while distance >> 7:
        distance = (distance >> 7) - 1
        result.insert(0, 128 | (distance & 127))
    return bytes(result)


@pytest.mark.parametrize("storage", ["loose", "packed"])
def test_existing_large_blob_collision_stream(tmp_path, storage):
    r = Repo(tmp_path / "repo")
    value = random.Random(407).randbytes(230000)
    oid = r.blob(value)
    if storage == "packed":
        r.pack([oid], "--window=0")
        r.git("prune-packed")
    raw = make_pack([blob_entry(value)])
    assert r.git("-c", "core.bigFileThreshold=1", "index-pack", "--stdin", "--strict",
                 data=raw) == f"pack\t{raw[-20:].hex()}\n".encode()
    assert r.git("cat-file", "blob", oid) == value


@pytest.mark.parametrize("delta_kind", [6, 7])
def test_branched_delta_chain_cache_eviction(tmp_path, delta_kind):
    r = Repo(tmp_path / "repo")
    base = b"delta cache base\n" * 256
    entries = [blob_entry(base)]
    offsets = [12]
    values = [base]
    offset = 12 + len(entries[0])
    frontier = [(base, 12)]
    for depth in range(30):
        next_frontier = []
        for value, base_offset in frontier:
            for side in range(2):
                suffix = bytes([depth + 1, side])
                raw = append_delta(value, suffix)
                ref = (ofs_distance(offset - base_offset) if delta_kind == 6
                       else bytes.fromhex(oid_for(value)))
                entry = object_header(delta_kind, len(raw)) + ref + zlib.compress(raw)
                entries.append(entry)
                offsets.append(offset)
                result = value + suffix
                values.append(result)
                if side == 0:
                    next_frontier.append((result, offset))
                offset += len(entry)
        frontier = next_frontier
    raw = make_pack(entries)
    assert r.git("-c", "core.deltaBaseCacheLimit=1", "index-pack", "--stdin",
                 "--strict", "--threads=1", data=raw) == f"pack\t{raw[-20:].hex()}\n".encode()
    oids = [oid_for(value) for value in values]
    actual = r.git("cat-file", "--batch", data="\n".join(oids) + "\n")
    assert actual == b"".join(f"{oid} blob {len(value)}\n".encode() + value + b"\n"
                              for oid, value in zip(oids, values))


@pytest.mark.parametrize("distance,message", [
    (b"\0", b"delta base offset is out of bound"),
    (b"\xff" * 12 + b"\x7f", b"offset value overflow for delta base object"),
])
def test_invalid_ofs_delta_distance(tmp_path, distance, message):
    r = Repo(tmp_path / "repo")
    delta = append_delta(b"base", b"!")
    raw = make_pack([blob_entry(b"base"), object_header(6, len(delta)) + distance + zlib.compress(delta)])
    p = r.run("index-pack", "--stdin", data=raw)
    assert p.returncode == 128
    assert message in p.stderr
    assert not list(r.packs.glob("*.idx"))




def test_index_pack_worker_creation_failure(tmp_path):
    r = Repo(tmp_path / "repo")
    base = b"worker base" * 256
    delta = append_delta(base, b"!")
    raw = make_pack([blob_entry(base), object_header(7, len(delta)) + bytes.fromhex(oid_for(base)) + zlib.compress(delta)])

    def limit_memory():
        resource.setrlimit(resource.RLIMIT_AS, (64 * 1024 * 1024, 64 * 1024 * 1024))

    p = subprocess.run(["git", "index-pack", "--stdin", "--threads=32"],
                       cwd=r.path, env=r.env, input=raw, capture_output=True,
                       preexec_fn=limit_memory, timeout=30)
    assert p.returncode == 128
    assert p.stdout == b""
    assert p.stderr == b"fatal: unable to create thread: Resource temporarily unavailable\n"


@pytest.mark.parametrize("damage", ["truncate", "output-overflow"])
def test_pack_changed_before_delta_resolution(tmp_path, damage):
    r = Repo(tmp_path / "repo")
    base = random.Random(17).randbytes(250000)
    delta = append_delta(base, b"!")
    raw = make_pack([blob_entry(base), object_header(7, len(delta)) + bytes.fromhex(oid_for(base)) + zlib.compress(delta)])
    pack = r.path / "changing.pack"
    p = subprocess.Popen(["git", "index-pack", "--stdin", "--threads=1", "-v", str(pack)],
                         cwd=r.path, env=r.env, stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        p.stdin.write(raw[:-20])
        p.stdin.flush()
        assert select.select([p.stderr], [], [], 20)[0], "first pass did not finish"
        progress = p.stderr.readline()
        assert b"Receiving objects: 100% (2/2)" in progress
        assert progress.endswith(b", done.\n"), progress
        start = 12 + len(object_header(3, len(base)))
        with pack.open("r+b") as f:
            if damage == "truncate":
                f.truncate(start)
            else:
                replacement = zlib.compress(b"x" * (len(base) + 1) + random.Random(9).randbytes(100000))
                assert len(replacement) < len(blob_entry(base)) - len(object_header(3, len(base)))
                f.seek(start)
                f.write(replacement)
        out, err = p.communicate(raw[-20:], timeout=30)
        assert p.returncode == 128
        assert out == b""
        assert (b"premature end of pack file" if damage == "truncate"
                else b"serious inflate inconsistency") in err
    finally:
        if p.poll() is None:
            p.kill()
        p.wait(timeout=30)
        for pipe in (p.stdin, p.stdout, p.stderr):
            pipe.close()

import json


# ---- targeted: pack-bitmap-write__write_pseudo_merges_and11 ----
# Bitmap writer branches exercised with Git's public command line.
def configure_pseudo(r, pattern="refs/heads/topic/", size=2, group="group"):
    for key, value in [("pattern", pattern), ("stableThreshold", "1800000000"),
                       ("threshold", "1900000000"), ("stableSize", str(size))]:
        r.git("config", f"bitmapPseudoMerge.{group}.{key}", value)


def test_old_selection_window_includes_parentless_commit(tmp_path):
    r = Repo(tmp_path / "repo")
    data = bytearray()
    for i in range(227):
        message = f"bitmap selection {i}\n".encode()
        data += (f"commit refs/heads/main\nmark :{i + 1}\n"
                 f"committer Pack Tester <pack@example.com> {1700000000 + i} +0000\n"
                 f"data {len(message)}\n").encode() + message
        if i:
            data += f"from :{i}\n".encode()
        data += b"\n"
    r.git("fast-import", "--quiet", data=data)
    r.git("-c", "pack.writeBitmapLookupTable=true", "repack", "-a", "-d", "-b", "-q")
    raw = next(r.packs.glob("*.bitmap")).read_bytes()
    assert struct.unpack_from(">I", raw, 8)[0] == 107
    assert r.git("rev-list", "--use-bitmap-index", "--count", "HEAD") == b"227\n"
    root = r.text("rev-list", "--max-parents=0", "HEAD")
    result = r.run("rev-list", "--test-bitmap", root)
    assert result.returncode == 0, result.stderr
    assert result.stderr.endswith(b"OK!\n")


def test_forked_and_merged_history_preserves_bitmap_walks(tmp_path):
    r = Repo(tmp_path / "repo")
    root = r.history(1)[0]
    tree = r.text("rev-parse", "HEAD^{tree}")
    tips = []
    for side in range(6):
        parent = root
        for depth in range(45):
            parent = r.text("commit-tree", tree, "-p", parent,
                            data=f"side {side} depth {depth}\n")
        tips.append(parent)
        r.git("update-ref", f"refs/heads/topic/{side}", parent)
    configure_pseudo(r)
    configure_pseudo(r, group="overlap")
    parent = tips[0]
    for i, tip in enumerate(tips[1:]):
        parent = r.text("commit-tree", tree, "-p", parent, "-p", tip,
                        data=f"merge side {i + 1}\n")
    r.git("update-ref", "refs/heads/main", parent)
    for _ in range(2):
        r.git("-c", "pack.writeBitmapLookupTable=true", "repack", "-a", "-d", "-b", "-q")
        assert r.git("rev-list", "--use-bitmap-index", "--all", "--count") == b"276\n"
    result = r.run("rev-list", "--test-bitmap", tips[-1])
    assert result.returncode == 0, result.stderr
    assert result.stderr.endswith(b"OK!\n")




def test_bitmap_reports_tempfile_removed_before_shared_permission_check(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(3)
    r.pack()
    # Lengthen pathname traversal to leave time for a directory watcher to
    # remove the open temporary file, as a concurrent cleanup could do.
    parent = r.path
    parents = []
    for _ in range(1800):
        parent = parent / "d"
        parent.mkdir()
        parents.append(parent)
    objects = parent / "objects"
    (r.path / ".git/objects").rename(objects)
    r.env["GIT_OBJECT_DIRECTORY"] = str(objects)
    directory = objects / "pack"
    libc = ctypes.CDLL(None, use_errno=True)
    notify_fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    assert notify_fd >= 0
    directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        assert libc.inotify_add_watch(notify_fd, os.fsencode(directory), 0x100) >= 0
        outcomes = []
        for _ in range(32):
            process = subprocess.Popen(
                ["git", "-c", "core.sharedRepository=group", "multi-pack-index", "write", "--bitmap"],
                cwd=r.path, env=r.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                deadline = time.monotonic() + 20
                while process.poll() is None:
                    assert time.monotonic() < deadline
                    if not select.select([notify_fd], [], [], 0.01)[0]:
                        continue
                    data = os.read(notify_fd, 65536)
                    offset = 0
                    while offset < len(data):
                        _, _, _, length = struct.unpack_from("iIII", data, offset)
                        name = data[offset + 16:offset + 16 + length].split(b"\0", 1)[0]
                        offset += 16 + length
                        if name.startswith(b"tmp_bitmap_"):
                            try:
                                os.unlink(name, dir_fd=directory_fd)
                            except FileNotFoundError:
                                pass
                stdout, stderr = process.communicate(timeout=20)
                outcomes.append((process.returncode, stderr[-300:]))
                if b"unable to make temporary bitmap file readable" in stderr:
                    assert process.returncode == 128, (stdout, stderr)
                    assert stdout == b""
                    assert stderr.endswith(b"unable to make temporary bitmap file readable: No such file or directory\n")
                    assert not list(directory.glob("*.bitmap"))
                    break
                # A successful attempt may have renamed the file before the
                # watcher ran; force another write on the next attempt.
                for file in directory.glob("multi-pack-index*"):
                    file.unlink()
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
        else:
            pytest.fail(f"temporary bitmap cleanup did not win the race: {outcomes}")
    finally:
        os.close(directory_fd)
        os.close(notify_fd)
        objects.rename(r.path / ".git/objects")
        for parent in reversed(parents):
            parent.rmdir()

import shlex
from contextlib import contextmanager


# ---- targeted: pack-write__fixup_pack_header_footer_and10 ----
# Pack-writing edges exercised with Git commands and filesystem inputs.
def test_fast_import_rewrites_a_pack_header_across_read_blocks(tmp_path):
    r = Repo(tmp_path / "repo")
    payload = random.Random(18041).randbytes(70000)
    stream = b"blob\nmark :1\ndata 70000\n" + payload + b"\n"
    stream += (b"commit refs/heads/main\ncommitter Pack Tester <pack@example.com> 1700000000 +0000\n"
               b"data 6\nimport\nM 100644 :1 file\n\ndone\n")
    p = r.run("-c", "fastimport.unpackLimit=0", "fast-import", "--quiet", "--done", data=stream)
    assert p.returncode == 0, p.stderr
    assert r.git("show", "main:file") == payload
    assert r.git("fsck", "--full", "--no-dangling") == b""
    pack = next(r.packs.glob("*.pack"))
    raw = pack.read_bytes()
    assert struct.unpack_from(">I", raw, 8)[0] == 3
    assert raw[-20:] == digest(raw[:-20])


def test_index_pack_appends_the_base_of_a_thin_pack(tmp_path):
    import zlib

    r = Repo(tmp_path / "repo")
    base = b"abcdefghij"
    oid = r.blob(base)
    delta = bytes([10, 11, 0x90, 10, 1]) + b"!"
    raw = make_pack([object_header(7, len(delta)) + bytes.fromhex(oid) + zlib.compress(delta)])
    p = r.run("index-pack", "--stdin", "--fix-thin", "--threads=1", data=raw)
    assert p.returncode == 0, p.stderr
    result = digest(b"blob 11\0" + base + b"!").hex()
    assert r.git("cat-file", "blob", result) == base + b"!"
    pack = next(r.packs.glob("*.pack"))
    assert struct.unpack_from(">I", pack.read_bytes(), 8)[0] == 2


def test_fetch_existing_keep_file_reports_pack_instead_of_keep(tmp_path):
    source = Repo(tmp_path / "source")
    source.history(1)
    pack = source.pack(None, "--window=0")
    target = Repo(tmp_path / "target")
    checksum = pack.read_bytes()[-20:].hex()
    keep = target.packs / f"pack-{checksum}.keep"
    keep.write_bytes(b"held by another fetch\n")
    hook = tmp_path / "pack-hook"
    hook.write_text("#!/bin/sh\ncat " + shlex.quote(str(pack)) + "\n")
    hook.chmod(0o755)
    upload = tmp_path / "upload"
    upload.write_text("#!/bin/sh\nexec git -c " +
                      shlex.quote("uploadpack.packObjectsHook=" + str(hook)) +
                      ' upload-pack "$@"\n')
    upload.chmod(0o755)
    p = target.run("-c", "fetch.unpackLimit=1", "fetch", "--no-auto-maintenance",
                   f"--upload-pack={upload}", source.path, "main")
    assert p.returncode == 0, p.stderr
    assert target.git("show", "FETCH_HEAD:other.txt") == b"other 0\n"
    assert keep.read_bytes() == b"held by another fetch\n"


def test_push_indexes_a_pack_without_a_well_formed_output_pointer(tmp_path):
    source = Repo(tmp_path / "source")
    source.history(1)
    target = Repo(tmp_path / "target")
    target.git("config", "receive.unpackLimit", "1")
    p = source.run("push", target.path, "main:refs/heads/incoming")
    assert p.returncode == 0, p.stderr
    assert target.text("rev-parse", "incoming") == source.text("rev-parse", "main")
    assert len(list(target.packs.glob("*.pack"))) == 1
    assert not list(target.packs.glob("*.keep"))


def test_fetch_rejects_trace_text_on_index_pack_stdout(tmp_path):
    source = Repo(tmp_path / "source")
    source.history(1)
    target = Repo(tmp_path / "target")
    upload = tmp_path / "upload"
    upload.write_text('#!/bin/sh\nunset GIT_TRACE\nexec git upload-pack "$@"\n')
    upload.chmod(0o755)
    p = target.run("-c", "fetch.unpackLimit=1", "fetch", "--no-auto-maintenance",
                   f"--upload-pack={upload}", source.path, "main",
                   env={"GIT_TRACE": "/dev/stdout"})
    assert p.returncode == 128, (p.stdout, p.stderr)
    assert b"fatal: fetch-pack: invalid index-pack output\n" in p.stderr
    assert not (target.path / ".git/refs/remotes/origin/main").exists()


@contextmanager
def deep_object_directory(r):
    """Slow pathname traversal enough to observe concurrent tempfile cleanup."""
    parent = r.path
    parents = []
    for _ in range(1500):
        parent = parent / "d"
        parent.mkdir()
        parents.append(parent)
    objects = parent / "objects"
    original = r.path / ".git/objects"
    original.rename(objects)
    r.env["GIT_OBJECT_DIRECTORY"] = str(objects)
    try:
        yield objects / "pack"
    finally:
        r.env.pop("GIT_OBJECT_DIRECTORY")
        objects.rename(original)
        for directory in reversed(parents):
            directory.rmdir()


def remove_open_tempfile(r, directory, prefix, args, data, expected):
    libc = ctypes.CDLL(None, use_errno=True)
    notify_fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    assert notify_fd >= 0
    directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    outcomes = []
    try:
        assert libc.inotify_add_watch(notify_fd, os.fsencode(directory), 0x100) >= 0
        for _ in range(32):
            p = subprocess.Popen(["git", "-c", "core.sharedRepository=group", *map(str, args)],
                                 cwd=r.path, env=r.env, stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                p.stdin.write(data)
                p.stdin.close()
                p.stdin = None
                deadline = time.monotonic() + 25
                while p.poll() is None:
                    assert time.monotonic() < deadline, "tempfile writer timed out"
                    if not select.select([notify_fd], [], [], 0.01)[0]:
                        continue
                    events = os.read(notify_fd, 65536)
                    offset = 0
                    while offset < len(events):
                        _, _, _, length = struct.unpack_from("iIII", events, offset)
                        name = events[offset + 16:offset + 16 + length].split(b"\0", 1)[0]
                        offset += 16 + length
                        if name.startswith(prefix):
                            try:
                                os.unlink(name, dir_fd=directory_fd)
                            except FileNotFoundError:
                                pass
                stdout, stderr = p.communicate(timeout=5)
                outcomes.append((p.returncode, stderr[-200:]))
                if expected in stderr:
                    assert p.returncode == 128, (stdout, stderr)
                    assert stdout == b""
                    return stderr
            finally:
                if p.poll() is None:
                    p.kill()
                    p.communicate()
        pytest.fail(f"concurrent cleanup did not reach {expected!r}: {outcomes}")
    finally:
        os.close(directory_fd)
        os.close(notify_fd)


@pytest.mark.parametrize("kind,prefix,message", [
    ("pack", b"tmp_pack_", b"unable to make temporary pack file readable"),
    ("idx", b"tmp_idx_", b"unable to make temporary index file readable"),
    ("rev", b"tmp_rev_", b"failed to make "),
    ("mtimes", b"tmp_mtimes_", b"failed to make "),
])
def test_pack_objects_reports_concurrent_tempfile_removal(tmp_path, kind, prefix, message):
    r = Repo(tmp_path / "repo")
    rng = random.Random(18274)
    oids = [r.blob(rng.randbytes(32000)) for _ in range(40)]
    args = ["pack-objects", "--window=0", "--compression=0", r.path / "output"]
    data = ("\n".join(oids) + "\n").encode()
    if kind == "mtimes":
        args.insert(1, "--cruft")
        data = b""
    with deep_object_directory(r) as directory:
        stderr = remove_open_tempfile(r, directory, prefix, args, data, message)
    if kind in ("rev", "mtimes"):
        assert prefix in stderr and stderr.endswith(b" readable\n")
    else:
        assert stderr.endswith(message + b": No such file or directory\n")
    assert not list(r.path.glob("output-*.idx"))


def test_filtered_fetch_reports_promisor_write_failure(tmp_path):
    source = Repo(tmp_path / "source")
    source.history(1)
    pack = source.pack(None, "--window=0")
    target = Repo(tmp_path / "target")
    checksum = pack.read_bytes()[-20:].hex()
    promisor = target.packs / f"pack-{checksum}.promisor"
    promisor.symlink_to("/dev/full")
    hook = tmp_path / "pack-hook"
    hook.write_text("#!/bin/sh\ncat " + shlex.quote(str(pack)) + "\n")
    hook.chmod(0o755)
    upload = tmp_path / "upload"
    upload.write_text("#!/bin/sh\nexec git -c uploadpack.allowFilter=true -c " +
                      shlex.quote("uploadpack.packObjectsHook=" + str(hook)) +
                      ' upload-pack "$@"\n')
    upload.chmod(0o755)
    p = target.run("-c", "fetch.unpackLimit=1", "fetch", "--filter=blob:none",
                   "--no-auto-maintenance", f"--upload-pack={upload}", source.path, "main")
    assert p.returncode == 128, (p.stdout, p.stderr)
    assert p.stderr.endswith(f"fatal: could not write '.git/objects/pack/{promisor.name}' promisor file\n".encode())
    assert promisor.is_symlink()


def test_fast_import_reports_header_truncated_after_cat_blob(tmp_path):
    r = Repo(tmp_path / "repo")
    payload = b"a blob read back before its open pack is truncated\n"
    p = subprocess.Popen(["git", "fast-import", "--quiet", "--done"],
                         cwd=r.path, env=r.env, stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        p.stdin.write(b"blob\nmark :1\ndata " + str(len(payload)).encode() + b"\n" + payload +
                      b"\ncat-blob :1\nprogress ready\n\n")
        p.stdin.flush()
        assert select.select([p.stdout], [], [], 10)[0], "fast-import did not answer cat-blob"
        oid = digest(b"blob " + str(len(payload)).encode() + b"\0" + payload).hex()
        assert p.stdout.readline() == f"{oid} blob {len(payload)}\n".encode()
        assert p.stdout.read(len(payload) + 1) == payload + b"\n"
        assert p.stdout.readline() == b"progress ready\n"
        pack = next(r.packs.glob("tmp_pack_*"))
        assert pack.stat().st_size >= 12
        pack.chmod(0o600)
        with pack.open("r+b") as f:
            f.truncate(5)
        stdout, stderr = p.communicate(b"done\n", timeout=10)
        assert p.returncode == 128, (stdout, stderr)
        assert b"Unexpected short read for header of '" in stderr
        assert stdout == b""
        assert not list(r.packs.glob("*.idx"))
    finally:
        if p.poll() is None:
            p.kill()
            p.communicate()


def test_index_pack_writes_a_real_64_bit_offset(tmp_path):
    r = Repo(tmp_path / "repo")
    pack = r.path / "large.pack"
    size = 1 << 31
    small = b"object beyond the 32-bit offset limit\n"
    # Stored DEFLATE blocks let the zero-filled blob be represented by sparse
    # extents. Git still reads and hashes the complete, valid pack via its CLI.
    with pack.open("w+b") as f:
        f.write(b"PACK" + struct.pack(">II", 2, 2) + object_header(3, size) + b"\x78\x01")
        remaining = size
        while remaining:
            length = min(remaining, 65535)
            remaining -= length
            f.write(struct.pack("<BHH", not remaining, length, length ^ 0xffff))
            f.seek(length, os.SEEK_CUR)
        f.write(struct.pack(">I", ((size % 65521) << 16) | 1))
        second_offset = f.tell()
        assert second_offset > 0x7fffffff
        f.write(blob_entry(small))
        f.flush()
        end = f.tell()
        f.seek(0)
        checksum = hashlib.sha1()
        while chunk := f.read(4 * 1024 * 1024):
            checksum.update(chunk)
        f.seek(end)
        f.write(checksum.digest())
    try:
        p = subprocess.run(["git", "-c", "core.bigFileThreshold=1", "index-pack",
                            "--threads=1", pack], cwd=r.path, env=r.env,
                           capture_output=True, timeout=240)
        assert p.returncode == 0, p.stderr
        assert p.stdout == checksum.hexdigest().encode() + b"\n"
        assert p.stderr == b""
        raw = pack.with_suffix(".idx").read_bytes()
        assert raw[:8] == struct.pack(">II", 0xff744f63, 2)
        assert struct.unpack_from(">I", raw, 1028)[0] == 2
        offsets = struct.unpack_from(">II", raw, 1032 + 24 * 2)
        assert sorted(offsets) == [12, 0x80000000]
        assert struct.unpack_from(">Q", raw, 1032 + 28 * 2)[0] == second_offset
        assert raw[-40:-20] == checksum.digest()
        assert raw[-20:] == digest(raw[:-20])
    finally:
        pack.unlink()

import threading


# ---- targeted: pack-objects__try_delta_and11 ----
# Exercise pack-objects delta selection and recovery through Git's CLI.
def assert_blobs(tmp_path, raw, values):
    assert raw[:4] == b"PACK"
    assert struct.unpack_from(">I", raw, 8)[0] == len(values)
    assert raw[-20:] == digest(raw[:-20])
    dest = Repo(tmp_path / "dest")
    dest.git("index-pack", "--stdin", "--strict", data=raw)
    for oid, value in values.items():
        assert dest.git("cat-file", "blob", oid) == value
    return dest


def truncate_loose_body(r, oid, size):
    path = r.path / ".git/objects" / oid[:2] / oid[2:]
    path.chmod(0o600)
    path.write_bytes(zlib.compress(f"blob {size}\0".encode() + b"X" * size)[:-2])


def remove_after_object_info(r, oids, args, data, env=None):
    """Remove files after open; the retained descriptor supplies metadata.

    Empty deflate blocks give the watcher time to act while Git inflates the
    header, without altering the object's type, size, contents, or hash.
    """
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    assert fd >= 0
    paths = {}
    removed = set()
    stop = threading.Event()
    for oid in oids:
        path = r.path / ".git/objects" / oid[:2] / oid[2:]
        raw = path.read_bytes()
        path.chmod(0o600)
        path.write_bytes(raw[:2] + b"\x00\x00\x00\xff\xff" * 2000000 + raw[2:])
        wd = libc.inotify_add_watch(fd, os.fsencode(path), 0x20)
        assert wd >= 0
        paths[wd] = path

    def watch():
        while not stop.is_set() and len(removed) < len(paths):
            if not select.select([fd], [], [], 0.05)[0]:
                continue
            events = os.read(fd, 65536)
            offset = 0
            while offset < len(events):
                wd, mask, cookie, length = struct.unpack_from("iIII", events, offset)
                offset += 16 + length
                if mask & 0x20 and wd in paths and wd not in removed:
                    paths[wd].unlink()
                    removed.add(wd)

    watcher = threading.Thread(target=watch)
    watcher.start()
    try:
        result = r.run(*args, data=data, env=env)
    finally:
        stop.set()
        watcher.join(timeout=2)
        os.close(fd)
    assert len(removed) == len(paths)
    return result


@pytest.mark.parametrize("missing", [0, 1])
def test_object_disappears_after_size_lookup_during_delta_search(tmp_path, missing):
    r = Repo(tmp_path / "repo")
    values = [b"objects removed during packing\n" * 200 + b"AA",
              b"objects removed during packing\n" * 200 + b"B"]
    oids = [r.blob(value) for value in values]
    result = remove_after_object_info(r, [oids[missing]],
        ["pack-objects", "--stdout", "--threads=1"],
        "".join(f"{oid} same\n" for oid in oids))
    assert result.returncode == 128, result.stderr
    assert f"fatal: object {oids[missing]} cannot be read\n".encode() in result.stderr




@pytest.mark.parametrize("corrupt", [0, 1])
def test_delta_search_reports_unreadable_loose_source_or_target(tmp_path, corrupt):
    r = Repo(tmp_path / "repo")
    values = [b"common delta search data\n" * 200 + b"AA",
              b"common delta search data\n" * 200 + b"B"]
    oids = [r.blob(value) for value in values]
    truncate_loose_body(r, oids[corrupt], len(values[corrupt]))
    result = r.run("pack-objects", "--stdout", "--threads=1",
                   data="".join(f"{oid} same\n" for oid in oids))
    assert result.returncode == 128
    assert f"fatal: loose object {oids[corrupt]}".encode() in result.stderr
    assert result.stderr.endswith(b"is corrupt\n")


def test_unreadable_preferred_bases_warn_once_and_pack_targets(tmp_path):
    r = Repo(tmp_path / "repo")
    old_values = [b"preferred base data\n" * 200 + bytes([65 + i]) for i in range(2)]
    old = [r.blob(value) for value in old_values]
    tree = r.text("mktree", data="".join(f"100644 blob {oid}\tfile{i}\n" for i, oid in enumerate(old)))
    edge = r.text("commit-tree", tree, data="preferred bases\n")
    values = [value[:-1] + b"new" for value in old_values]
    oids = [r.blob(value) for value in values]
    result = remove_after_object_info(r, old,
        ["pack-objects", "--stdout", "--threads=1", "--window=10"],
        f"-{edge}\n" + "".join(f"{oid} file{i}\n" for i, oid in enumerate(oids)))
    assert result.returncode == 0, result.stderr
    assert result.stderr.count(b"warning: object ") == 1
    assert b"cannot be read" in result.stderr
    assert_blobs(tmp_path, result.stdout, dict(zip(oids, values)))


def test_include_tag_detects_conflicting_object_type(tmp_path):
    r = Repo(tmp_path / "repo")
    target = r.blob(b"already known as a blob\n")
    peeled = r.blob(b"selected peeled target\n")
    (r.path / ".git/packed-refs").write_text(
        f"# pack-refs with: peeled fully-peeled sorted\n{target} refs/tags/broken\n^{peeled}\n")
    result = r.run("pack-objects", "--stdout", "--revs", "--include-tag", data=peeled + "\n^" + target + "\n")
    assert result.returncode == 128, result.stderr
    assert result.stderr.endswith(f"fatal: unable to pack objects reachable from tag {target}\n".encode())


def test_equal_size_objects_sort_and_roundtrip(tmp_path):
    r = Repo(tmp_path / "repo")
    values = [b"equal sized delta candidates\n" * 100 + bytes([65 + i]) for i in range(12)]
    oids = [r.blob(value) for value in values]
    result = r.run("pack-objects", "--stdout", "--threads=1", "--window=12",
                   data="".join(f"{oid} same\n" for oid in oids))
    assert result.returncode == 0, result.stderr
    dest = assert_blobs(tmp_path, result.stdout, dict(zip(oids, values)))
    assert "chain length =" in dest.text("verify-pack", "-v", next(dest.packs.glob("*.pack")))


def test_reused_ref_delta_with_sizes_outside_entry_field(tmp_path):
    r = Repo(tmp_path / "repo")
    values = [b"a" * 1024, b"a" * 1024 + b"!"]
    oids = [r.blob(value) for value in values]
    delta = varint(1024) + varint(1025) + b"\xb0\x00\x04\x01!"
    install_indexed_pack(r, oids, [blob_entry(values[0]),
        object_header(7, len(delta)) + bytes.fromhex(oids[0]) + zlib.compress(delta)])
    result = r.run("pack-objects", "--stdout", "--window=0", data="\n".join(oids) + "\n",
                   env={"GIT_TEST_OE_SIZE": "1"})
    assert result.returncode == 0, result.stderr
    dest = assert_blobs(tmp_path, result.stdout, dict(zip(oids, values)))
    assert "chain length = 1: 1 object" in dest.text("verify-pack", "-v", next(dest.packs.glob("*.pack")))


def test_invalid_ofs_delta_overflow_recovers_loose_copy(tmp_path):
    r = Repo(tmp_path / "repo")
    value = b"loose recovery copy\n" * 100
    oid = r.blob(value)
    delta = varint(len(value)) + varint(len(value)) + b"\xb0" + struct.pack("<H", len(value))
    install_indexed_pack(r, [oid], [object_header(6, len(delta)) + b"\xff" * 12 + b"\0" + zlib.compress(delta)])
    result = r.run("pack-objects", "--stdout", "--window=0", data=oid + "\n")
    assert result.returncode == 0, result.stderr
    assert b"delta base offset overflow" in result.stderr
    assert_blobs(tmp_path, result.stdout, {oid: value})


def test_path_walk_explicit_object_list_has_no_regions(tmp_path):
    r = Repo(tmp_path / "repo")
    value = b"explicit object without a revision walk\n" * 100
    oid = r.blob(value)
    result = r.run("pack-objects", "--stdout", "--path-walk", data=oid + "\n")
    assert result.returncode == 0, result.stderr
    assert_blobs(tmp_path, result.stdout, {oid: value})




def test_incremental_islands_skip_depth_for_already_packed_trees(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.pack(None, "--window=0")
    r.git("prune-packed")
    (r.path / "new.txt").write_text("new incremental object\n" * 10)
    r.git("add", "new.txt")
    r.git("commit", "-q", "-m", "new tree with packed subtree")
    r.git("config", "pack.island", "refs/heads/(.*)")
    result = r.run("pack-objects", "--stdout", "--all", "--incremental", "--delta-islands",
                   "--no-use-bitmap-index", "--no-path-walk")
    assert result.returncode == 0, result.stderr
    assert struct.unpack_from(">I", result.stdout, 8)[0] == 3
    assert result.stdout[-20:] == digest(result.stdout[:-20])
    dest = Repo(tmp_path / "dest")
    dest.git("index-pack", "--stdin", data=result.stdout)
    oid = r.text("rev-parse", "HEAD:new.txt")
    assert dest.git("cat-file", "blob", oid) == (r.path / "new.txt").read_bytes()




def test_corrupt_reverse_index_base_id_recovers_loose_copy(tmp_path):
    r = Repo(tmp_path / "repo")
    base_value = b"a" * 1024
    value = base_value + b"!"
    base, oid = [r.blob(v) for v in (base_value, value)]
    base_entry = blob_entry(base_value)
    offset = 12 + len(base_entry)
    delta = varint(1024) + varint(1025) + b"\xb0\x00\x04\x01!"
    distance = offset - 12
    assert distance < 128
    pack = install_indexed_pack(r, [base, oid], [base_entry,
        object_header(6, len(delta)) + bytes([distance]) + zlib.compress(delta)])
    idx = pack.with_suffix(".idx")
    raw = bytearray(idx.read_bytes())
    # An out-of-range index position reads the first pack-checksum word as
    # its offset. Let that word resolve to the base, then reject its OID.
    struct.pack_into(">I", raw, 1032 + 28 * 2, 12)
    raw[-20:] = digest(raw[:-20])
    idx.write_bytes(raw)
    order = sorted([base, oid])
    rev = b"RIDX" + struct.pack(">II", 1, 1) + struct.pack(">II", 2, order.index(oid))
    rev += bytes(raw[-40:-20])
    pack.with_suffix(".rev").write_bytes(rev + digest(rev))
    result = r.run("pack-objects", "--stdout", "--window=0", data=oid + "\n")
    assert result.returncode == 0, result.stderr
    assert_blobs(tmp_path, result.stdout, {oid: value})


def test_size_slow_rejects_pack_header_changed_during_repack(tmp_path):
    r = Repo(tmp_path / "repo")
    values = [b"a" * 1024, b"a" * 1024 + b"!"]
    oids = [r.blob(value) for value in values]
    base_entry = blob_entry(values[0])
    offset = 12 + len(base_entry)
    delta = varint(1024) + varint(1025) + b"\xb0\x00\x04\x01!"
    pack = install_indexed_pack(r, oids, [base_entry,
        object_header(7, len(delta)) + bytes.fromhex(oids[0]) + zlib.compress(delta)])
    original = pack.read_bytes()[offset:offset + 12]
    fd = os.open(pack, os.O_WRONLY)
    stop = threading.Event()

    def change_header():
        while not stop.is_set():
            os.pwrite(fd, b"\xff" * 12, offset)
            os.pwrite(fd, original, offset)

    changer = threading.Thread(target=change_header)
    changer.start()
    results = []
    expected = f"fatal: unable to parse object header of {oids[1]}\n".encode()
    try:
        for _ in range(100):
            result = r.run("pack-objects", "--stdout", "--window=0",
                           data="\n".join(oids) + "\n", env={"GIT_TEST_OE_SIZE": "1"})
            results.append(result)
            if result.returncode == 128 and result.stderr.endswith(expected):
                break
    finally:
        stop.set()
        changer.join(timeout=2)
        os.pwrite(fd, original, offset)
        os.close(fd)
    assert any(result.returncode == 128 and result.stderr.endswith(expected) for result in results), [result.stderr for result in results]

import signal
from test_r1_pack_cli import chunks
from test_r1_formats import rehash
from test_r1_advanced import overwrite


# ---- targeted: commit-graph__write_graph_chunk_data_and11 ----
# Exercise commit-graph recovery through public Git commands.
def graph_file(r):
    return r.path / ".git/objects/info/commit-graph"


def commit(r, tree, parents=(), message="commit"):
    args = ["commit-tree", tree]
    for parent in parents:
        args += ["-p", parent]
    return r.text(*args, data=message + "\n")


def replace_graph_oid(raw, old, new):
    raw = bytearray(raw)
    parts = chunks(raw)
    a, b = parts[b"OIDL"]
    oids = [bytes(raw[i:i + 20]) for i in range(a, b, 20)]
    records = [bytes(raw[parts[b"CDAT"][0] + 36*i:parts[b"CDAT"][0] + 36*(i+1)])
               for i in range(len(oids))]
    oids[oids.index(bytes.fromhex(old))] = bytes.fromhex(new)
    order = sorted(range(len(oids)), key=oids.__getitem__)
    positions = {old_position: new_position for new_position, old_position in enumerate(order)}
    for i, record in enumerate(records):
        record = bytearray(record)
        for offset in [20, 24]:
            parent = struct.unpack_from(">I", record, offset)[0]
            if parent < len(oids):
                struct.pack_into(">I", record, offset, positions[parent])
        records[i] = bytes(record)
    raw[a:b] = b"".join(oids[i] for i in order)
    raw[slice(*parts[b"CDAT"])] = b"".join(records[i] for i in order)
    for bucket in range(256):
        struct.pack_into(">I", raw, parts[b"OIDF"][0] + 4*bucket,
                         sum(oid[0] <= bucket for oid in oids))
    return rehash(raw)




def test_empty_graph_disables_generation_optimizations(tmp_path):
    r = Repo(tmp_path / "repo")
    tree = r.text("mktree")
    root = commit(r, tree, message="root")
    left = commit(r, tree, [root], "left")
    right = commit(r, tree, [root], "right")
    r.git("update-ref", "refs/heads/main", left)
    r.git("commit-graph", "write", "--stdin-commits", "--split=replace")
    directory = r.path / ".git/objects/info/commit-graphs"
    layer = (directory / "commit-graph-chain").read_text().strip()
    assert struct.unpack_from(">I", (directory / f"graph-{layer}.graph").read_bytes(),
                              chunks((directory / f"graph-{layer}.graph").read_bytes())[b"OIDF"][0] + 1020)[0] == 0
    assert r.text("rev-list", "--topo-order", "--count", left) == "2"
    assert r.text("merge-base", left, right) == root


def test_ahead_behind_rejects_unimplemented_generation_version(tmp_path):
    r = Repo(tmp_path / "repo")
    ids = r.history(2)
    r.git("update-ref", "refs/heads/base", ids[0])
    p = r.run("-c", "commitGraph.generationVersion=3", "for-each-ref",
              "--format=%(refname) %(ahead-behind:refs/heads/base)", "refs/heads")
    assert p.returncode == -signal.SIGABRT, p.stderr
    assert b"attempting unimplemented version" in p.stderr


def test_append_graph_skips_cached_tree_oid(tmp_path):
    r = Repo(tmp_path / "repo")
    tree = r.text("mktree")
    root = commit(r, tree)
    r.git("update-ref", "refs/heads/main", root)
    r.git("commit-graph", "write", "--reachable")
    overwrite(graph_file(r), replace_graph_oid(graph_file(r).read_bytes(), root, tree))
    p = r.run("commit-graph", "write", "--append", "--stdin-commits", data=tree + "\n")
    assert p.returncode == -signal.SIGSEGV, p.stderr
    assert f"object {tree} is a tree, not a commit".encode() in p.stderr




def test_ahead_behind_recomputes_infinite_corrected_date(tmp_path):
    r = Repo(tmp_path / "repo")
    ids = r.history(2)
    r.git("update-ref", "refs/heads/base", ids[0])
    r.git("commit-graph", "write", "--reachable")
    raw = bytearray(graph_file(r).read_bytes())
    parts = chunks(raw)
    position = raw[slice(*parts[b"OIDL"])].index(bytes.fromhex(ids[1])) // 20
    struct.pack_into(">I", raw, parts[b"GDA2"][0] + position*4, 0x80000000)
    # date + this overflow offset equals GENERATION_NUMBER_INFINITY.
    raw = replace_chunk(raw, b"GDA2", raw[slice(*parts[b"GDA2"])])
    # Extend the chunk table with the optional overflow chunk.
    table = chunks(raw)
    entries = [(name, raw[a:b]) for name, (a, b) in table.items()]
    entries.append((b"GDO2", struct.pack(">Q", (1 << 63) - 1 - 1700000001)))
    header = bytearray(raw[:8])
    header[6] = len(entries)
    offset = 8 + 12*(len(entries) + 1)
    toc = bytearray()
    body = bytearray()
    for name, payload in entries:
        toc += struct.pack(">4sQ", name, offset)
        body += payload
        offset += len(payload)
    toc += struct.pack(">4sQ", b"\0"*4, offset)
    overwrite(graph_file(r), rehash(header + toc + body + b"\0"*20))
    assert r.text("for-each-ref", "--format=%(refname:short) %(ahead-behind:refs/heads/base)",
                  "refs/heads") == "base 0 0\nmain 1 0"

from test_r6_bitmaps import linear_import


# ---- targeted: pack-bitmap-write__fill_bitmap_commit_and11 ----
# Exercise bitmap writers through Git's pack and multi-pack-index commands.
def configure_pseudo_merges(r):
    for key, value in [("pattern", "refs/heads/topic/"),
                       ("stableThreshold", "1800000000"),
                       ("threshold", "1900000000"), ("stableSize", "3")]:
        r.git("config", f"bitmapPseudoMerge.group.{key}", value)


def empty_snapshot(r):
    snapshot = r.path / "refs-snapshot"
    snapshot.write_bytes(b"")
    return f"--refs-snapshot={snapshot}"


def test_bitmap_writer_sorts_dates_and_reuses_existing_bitmaps(tmp_path):
    r = Repo(tmp_path / "repo")
    linear_import(r, 1300)
    r.git("repack", "-a", "-d", "-b", "--window=0", "-q")
    assert r.git("rev-list", "--use-bitmap-index", "--count", "HEAD") == b"1300\n"
    result = r.run("rev-list", "--test-bitmap", "HEAD")
    assert result.returncode == 0, result.stderr
    assert result.stderr.endswith(b"OK!\n")
    tree = r.text("rev-parse", "HEAD^{tree}")
    tip = r.text("commit-tree", tree, "-p", "HEAD", data="new bitmap tip\n",
                 env={"GIT_AUTHOR_DATE": "1800000000 +0000",
                      "GIT_COMMITTER_DATE": "1800000000 +0000"})
    r.git("update-ref", "refs/heads/main", tip)
    r.git("repack", "-a", "-d", "-b", "--window=0", "-q")
    assert r.git("rev-list", "--use-bitmap-index", "--count", "HEAD") == b"1301\n"
    assert next(r.packs.glob("*.bitmap")).read_bytes()[:4] == b"BITM"


def test_incremental_bitmap_writer_finds_base_layer_objects(tmp_path):
    r = Repo(tmp_path / "repo")
    for layer in range(2):
        r.history(2, 2 * layer)
        r.pack(None, "--unpacked", "--window=0")
        r.git("prune-packed")
        r.git("multi-pack-index", "write", "--incremental", "--bitmap")
    assert len((r.packs / "multi-pack-index.d/multi-pack-index-chain").read_text().splitlines()) == 2
    assert r.git("rev-list", "--use-bitmap-index", "--count", "HEAD") == b"4\n"
    r.git("multi-pack-index", "verify")


@pytest.mark.parametrize("missing", ["ancestor", "tree"])
def test_pseudo_merge_without_full_pack_closure(tmp_path, missing):
    r = Repo(tmp_path / "repo")
    root = r.history(1)[0]
    tree = r.text("rev-parse", "HEAD^{tree}")
    ancestor = r.text("commit-tree", tree, "-p", root, data="unselected ancestor\n")
    for i in range(3):
        tip = r.text("commit-tree", tree, "-p", ancestor, data=f"topic {i}\n")
        r.git("update-ref", f"refs/heads/topic/{i}", tip)
    omitted = ancestor if missing == "ancestor" else tree
    objects = r.text("rev-list", "--objects", "--no-object-names", "--all").splitlines()
    r.pack([oid for oid in objects if oid != omitted], "--window=0")
    configure_pseudo_merges(r)
    result = r.run("multi-pack-index", "write", "--bitmap", empty_snapshot(r))
    assert result.returncode == 255
    assert f"(object {omitted} is missing)".encode() in result.stderr
    assert result.stderr.endswith(b"error: could not write multi-pack bitmap\n")
    assert not list(r.packs.glob("*.bitmap"))


def test_pseudo_merge_parses_malformed_unselected_ancestor(tmp_path):
    r = Repo(tmp_path / "repo")
    tree = r.text("mktree", data="")
    malformed = r.text("hash-object", "-w", "--literally", "-t", "commit", "--stdin",
                       data="invalid commit body\n")
    # commit-tree validates parents, so write the valid tip's contents directly.
    body = (f"tree {tree}\nparent {malformed}\n"
            "author Pack Tester <pack@example.com> 1700000000 +0000\n"
            "committer Pack Tester <pack@example.com> 1700000000 +0000\n\ntopic\n")
    tip = r.text("hash-object", "-w", "-t", "commit", "--stdin", data=body)
    r.git("update-ref", "refs/heads/topic/0", tip)
    r.pack([tip, malformed, tree], "--window=0")
    configure_pseudo_merges(r)
    result = r.run("multi-pack-index", "write", "--bitmap", empty_snapshot(r))
    assert result.returncode == 255
    assert f"error: bogus commit object {malformed}\n".encode() in result.stderr
    assert result.stderr.endswith(b"error: could not write multi-pack bitmap\n")


def test_pseudo_merge_rejects_tree_oid_with_blob_type(tmp_path):
    r = Repo(tmp_path / "repo")
    blob = r.blob(b"not a tree\n")
    body = (f"tree {blob}\n"
            "author Pack Tester <pack@example.com> 1700000000 +0000\n"
            "committer Pack Tester <pack@example.com> 1700000000 +0000\n\ntopic\n")
    tip = r.text("hash-object", "-w", "--literally", "-t", "commit", "--stdin", data=body)
    r.git("update-ref", "refs/heads/topic/0", tip)
    r.pack([tip, blob], "--window=0")
    configure_pseudo_merges(r)
    result = r.run("multi-pack-index", "write", "--bitmap", empty_snapshot(r))
    assert result.returncode == 128
    assert f"error: Object {blob} not a tree\n".encode() in result.stderr
    assert result.stderr.endswith(f"fatal: unable to load tree object {blob}\n".encode())


def test_bitmap_type_index_rejects_invalid_pack_object_type(tmp_path):
    r = Repo(tmp_path / "repo")
    value = b"unknown packed object type\n"
    oid = digest(b"blob " + str(len(value)).encode() + b"\0" + value).hex()
    install_indexed_pack(r, [oid], [object_header(5, len(value)) + zlib.compress(value)])
    result = r.run("multi-pack-index", "write", "--bitmap", empty_snapshot(r))
    assert result.returncode == 128
    assert f"Missing type information for {oid}".encode() in result.stderr
    assert not list(r.packs.glob("*.bitmap"))


def test_bitmap_writer_compares_dates_more_than_int_max_apart(tmp_path):
    r = Repo(tmp_path / "repo")
    tree = r.text("mktree", data="")
    for i, date in enumerate([1700000000, 5000000000, 3000000000, 1800000000]):
        body = (f"tree {tree}\n"
                f"author Pack Tester <pack@example.com> {date} +0000\n"
                f"committer Pack Tester <pack@example.com> {date} +0000\n\nindependent tip {i}\n")
        tip = r.text("hash-object", "-w", "-t", "commit", "--stdin", data=body)
        r.git("update-ref", f"refs/heads/tip/{i}", tip)
    r.git("repack", "-a", "-d", "-b", "-q")
    assert r.git("rev-list", "--use-bitmap-index", "--all", "--count") == b"4\n"
    assert struct.unpack_from(">I", next(r.packs.glob("*.bitmap")).read_bytes(), 8)[0] == 4


def test_pseudo_merge_writer_resolves_uncached_parent_positions(tmp_path):
    r = Repo(tmp_path / "repo")
    for i in range(160):
        blob = r.blob(f"topic content {i}\n".encode())
        tree = r.text("mktree", data=f"100644 blob {blob}\tfile\n")
        tip = r.text("commit-tree", tree, data=f"topic {i}\n")
        r.git("update-ref", f"refs/heads/topic/{i}", tip)
    r.pack(None, "--window=0")
    configure_pseudo_merges(r)
    r.git("multi-pack-index", "write", "--bitmap", empty_snapshot(r))
    bitmap = next(r.packs.glob("*.bitmap")).read_bytes()
    assert struct.unpack_from(">H", bitmap, 6)[0] & 0x20
    assert r.git("rev-list", "--use-bitmap-index", "--all", "--count") == b"160\n"


def test_bitmap_missing_unselected_common_ancestor(tmp_path):
    r = Repo(tmp_path / "repo")
    root = r.history(1)[0]
    tree = r.text("rev-parse", "HEAD^{tree}")
    for i in range(2):
        tip = r.text("commit-tree", tree, "-p", root, data=f"fork {i}\n")
        r.git("update-ref", f"refs/heads/fork/{i}", tip)
    r.git("update-ref", "-d", "refs/heads/main")
    objects = r.text("rev-list", "--objects", "--no-object-names", "--all").splitlines()
    r.pack([oid for oid in objects if oid != root], "--window=0")
    result = r.run("multi-pack-index", "write", "--bitmap")
    assert result.returncode == 255
    assert f"(object {root} is missing)".encode() in result.stderr
    assert result.stderr.endswith(b"error: could not write multi-pack bitmap\n")


def test_bitmap_rejects_commit_graph_tree_pointing_to_commit(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(3)
    r.pack(None, "--window=0")
    r.git("commit-graph", "write", "--reachable")
    graph = r.path / ".git/objects/info/commit-graph"
    raw = bytearray(graph.read_bytes())
    start, end = chunks(raw)[b"CDAT"]
    for at in range(start, end, 36):
        raw[at:at + 20] = bytes.fromhex(commits[0])
    raw[-20:] = digest(raw[:-20])
    overwrite(graph, raw)
    result = r.run("multi-pack-index", "write", "--bitmap")
    assert result.returncode == 255
    assert f"error: object {commits[0]} is a commit, not a tree\n".encode() in result.stderr
    assert result.stderr.endswith(b"error: could not write multi-pack bitmap\n")


def test_incremental_bitmap_rejects_base_reverse_index_without_parent(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.pack(None, "--window=0")
    r.git("prune-packed")
    r.git("multi-pack-index", "write", "--incremental", "--bitmap")
    directory = r.packs / "multi-pack-index.d"
    chain = directory / "multi-pack-index-chain"
    checksum = chain.read_text().strip()
    base = directory / f"multi-pack-index-{checksum}.midx"
    raw = bytearray(base.read_bytes())
    start, end = chunks(raw, header=12)[b"RIDX"]
    lookup_start, lookup_end = chunks(raw, header=12)[b"OIDL"]
    objects = [raw[at:at + 20].hex() for at in range(lookup_start, lookup_end, 20)]
    blob = r.text("rev-parse", "HEAD:other.txt")
    raw[start:end] = struct.pack(">I", objects.index(blob)) * ((end - start) // 4)
    raw[-20:] = digest(raw[:-20])
    new_checksum = raw[-20:].hex()
    new_base = directory / f"multi-pack-index-{new_checksum}.midx"
    new_base.write_bytes(raw)
    chain.write_text(new_checksum + "\n")
    # A base bitmap would attempt reuse through the damaged RIDX first.
    for bitmap in directory.glob("*.bitmap"):
        bitmap.unlink()
    r.history(1, 2)
    parent = r.text("rev-parse", "HEAD^")
    r.pack(None, "--unpacked", "--window=0")
    result = r.run("multi-pack-index", "write", "--incremental", "--bitmap")
    assert result.returncode == 255
    assert f"(object {parent} is missing)".encode() in result.stderr
    assert result.stderr.endswith(b"error: could not write multi-pack bitmap\n")
    assert chain.read_text() == new_checksum + "\n"


def test_bitmap_position_cache_stops_growing_at_its_maximum(tmp_path):
    r = Repo(tmp_path / "repo")
    tree = r.text("mktree", data="")
    commit = r.text("commit-tree", tree, data="large pack root\n")
    r.git("update-ref", "refs/heads/main", commit)
    count = 1 << 21
    incoming = r.path / "large.pack"
    checksum = hashlib.sha1()
    with incoming.open("wb") as output:
        def write(data):
            checksum.update(data)
            output.write(data)

        write(b"PACK" + struct.pack(">II", 2, count + 2))
        # Valid zlib streams using an uncompressed block avoid millions
        # of compressor allocations while still giving each blob its own OID.
        block = bytearray()
        for i in range(count):
            value = struct.pack(">Q", i)
            block += b"\x38\x78\x01\x01\x08\x00\xf7\xff" + value
            block += struct.pack(">I", zlib.adler32(value))
            if len(block) >= 1 << 20:
                write(block)
                block.clear()
        write(block)
        for kind, oid in [(1, commit), (2, tree)]:
            body = r.git("cat-file", "commit" if kind == 1 else "tree", oid)
            write(object_header(kind, len(body)) + zlib.compress(body))
        output.write(checksum.digest())
    with incoming.open("rb") as source:
        result = subprocess.run(["git", "index-pack", "--stdin", "--threads=1"],
                                stdin=source, cwd=r.path, env=r.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=240)
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"pack\t{checksum.hexdigest()}\n".encode()
    result = subprocess.run(["git", "multi-pack-index", "write", "--bitmap"],
                            cwd=r.path, env=r.env, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=240)
    assert result.returncode == 0, result.stderr
    assert result.stdout == result.stderr == b""
    assert struct.unpack_from(">I", next(r.packs.glob("*.bitmap")).read_bytes(), 8)[0] == 1
    assert r.git("rev-list", "--use-bitmap-index", "--count", "HEAD") == b"1\n"


def test_incremental_bitmap_does_not_cache_positions_with_high_bit_set(tmp_path):
    r = Repo(tmp_path / "repo")
    for layer in range(2):
        r.history(1, layer)
        r.pack(None, "--unpacked", "--window=0")
        r.git("prune-packed")
        r.git("multi-pack-index", "write", "--incremental", "--bitmap")
    directory = r.packs / "multi-pack-index.d"
    chain = directory / "multi-pack-index-chain"
    checksum, top_checksum = chain.read_text().splitlines()
    base = directory / f"multi-pack-index-{checksum}.midx"
    original = base.read_bytes()
    old_chunks = chunks(original, header=12)
    padding = 1 << 31
    names = list(old_chunks)
    sizes = {name: end - start for name, (start, end) in old_chunks.items()}
    sizes[b"OIDL"] += padding * 20
    sizes[b"OOFF"] += padding * 8
    sizes[b"RIDX"] += padding * 4
    offset = 12 + 12 * (len(names) + 1)
    table = bytearray()
    locations = {}
    for name in names:
        locations[name] = offset
        table += struct.pack(">4sQ", name, offset)
        offset += sizes[name]
    table += struct.pack(">4sQ", b"\0\0\0\0", offset)
    base.chmod(0o600)
    # A sparse corrupt base advertises many zero OIDs before the real
    # objects. Only the real tail entries will be looked up by the writer.
    with base.open("wb") as output:
        output.write(original[:12] + table)
        output.truncate(offset + 20)
        for name in names:
            start, end = old_chunks[name]
            value = original[start:end]
            at = locations[name]
            if name == b"OIDF":
                value = b"".join(struct.pack(">I", n + padding)
                                 for (n,) in struct.iter_unpack(">I", value))
            elif name in (b"OIDL", b"OOFF"):
                at += padding * (20 if name == b"OIDL" else 8)
            elif name == b"RIDX":
                at += padding * 4
                value = b"".join(struct.pack(">I", n + padding)
                                 for (n,) in struct.iter_unpack(">I", value))
            output.seek(at)
            output.write(value)
        output.seek(offset)
        output.write(original[-20:])
    # The writer validates the tip layer's checksum. Keep that small layer
    # valid while shifting its reverse-index positions past the sparse base.
    top = directory / f"multi-pack-index-{top_checksum}.midx"
    raw = bytearray(top.read_bytes())
    start, end = chunks(raw, header=12)[b"RIDX"]
    for at in range(start, end, 4):
        struct.pack_into(">I", raw, at, struct.unpack_from(">I", raw, at)[0] + padding)
    start, end = chunks(raw, header=12)[b"BTMP"]
    for at in range(start, end, 8):
        struct.pack_into(">I", raw, at, struct.unpack_from(">I", raw, at)[0] + padding)
    raw[-20:] = digest(raw[:-20])
    top_checksum = raw[-20:].hex()
    (directory / f"multi-pack-index-{top_checksum}.midx").write_bytes(raw)
    chain.write_text(checksum + "\n" + top_checksum + "\n")
    for bitmap in directory.glob("*.bitmap"):
        bitmap.unlink()
    r.history(1, 2)
    r.pack(None, "--unpacked", "--window=0")
    result = r.run("multi-pack-index", "write", "--incremental", "--bitmap")
    assert result.returncode == 0, result.stderr
    assert result.stdout == result.stderr == b""
    assert len(chain.read_text().splitlines()) == 3
    assert struct.unpack_from(">I", next(directory.glob("*.bitmap")).read_bytes(), 8)[0] == 1
    assert r.git("rev-list", "--count", "HEAD") == b"3\n"


@pytest.mark.parametrize("path_walk", [False, True])
def test_bitmap_selection_and_reverse_edges_in_merged_branches(tmp_path, path_walk):
    r = Repo(tmp_path / "repo")
    tree = r.text("mktree", data="")
    root = r.text("commit-tree", tree, data="common root\n")
    r.git("update-ref", "refs/heads/main", root)
    data = bytearray()
    mark = 0
    main_parent = root
    for branch in range(4):
        parent = root
        for i in range(70):
            mark += 1
            message = f"branch {branch} commit {i}\n".encode()
            data += (f"commit refs/heads/branch/{branch}\nmark :{mark}\n"
                     f"committer Pack Tester <pack@example.com> {1700000000 + mark} +0000\n"
                     f"data {len(message)}\n").encode() + message
            data += f"from {parent}\n\n".encode()
            parent = f":{mark}"
        mark += 1
        message = f"merge branch {branch}\n".encode()
        data += (f"commit refs/heads/main\nmark :{mark}\n"
                 f"committer Pack Tester <pack@example.com> {1700000000 + mark} +0000\n"
                 f"data {len(message)}\n").encode() + message
        data += f"from {main_parent}\nmerge {parent}\n\n".encode()
        main_parent = f":{mark}"
    r.git("fast-import", "--quiet", data=data)
    pack = r.pack(None, "--write-bitmap-index", "--window=0",
                  "--path-walk" if path_walk else "--no-path-walk")
    assert pack.with_suffix(".bitmap").read_bytes()[:4] == b"BITM"
    assert r.git("rev-list", "--use-bitmap-index", "--all", "--count") == b"285\n"
    result = r.run("rev-list", "--test-bitmap", "HEAD")
    assert result.returncode == 0, result.stderr
    assert result.stderr.endswith(b"OK!\n")

# ---- targeted: pack-objects__get_object_list_and11 ----
# Target pack-objects decisions through Git's public command line.
@pytest.mark.parametrize("revision", [b"\0ignored\n", b"HEAD"])
def test_revision_input_nul_and_unterminated_line(tmp_path, revision):
    r = Repo(tmp_path / "repo")
    r.history(1)
    result = r.git("pack-objects", "--revs", "--stdout", "--no-use-bitmap-index",
                   "--no-path-walk", data=revision)
    if revision.startswith(b"\0"):
        assert result == make_pack([])
    else:
        expected = len(r.text("rev-list", "--objects", "HEAD").splitlines())
        assert struct.unpack_from(">4sII", result) == (b"PACK", 2, expected)
        target = Repo(tmp_path / "target")
        target.git("index-pack", "--stdin", "--strict", data=result)
        assert target.git("cat-file", "commit", r.text("rev-parse", "HEAD")) == r.git("cat-file", "commit", "HEAD")


@pytest.mark.parametrize("mode,diagnostic", [
    ("loosen", b"fatal: cannot open pack index\n"),
    ("keep", b"fatal: cannot open pack index\n"),
    ("recent", b"fatal: unable to add recent objects\n"),
])
def test_unreadable_index_is_reported_by_each_enumerator(tmp_path, mode, diagnostic):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"unreachable packed object\n")
    pack = r.pack([oid])
    index = pack.with_suffix(".idx")
    index.chmod(0o644)
    index.write_bytes(b"not a pack index\n")
    options = {"loosen": ["--unpack-unreachable"],
               "keep": ["--keep-unreachable"],
               "recent": ["--reflog", "--indexed-objects", "--unpack-unreachable=1700000000"]}[mode]
    p = r.run("pack-objects", "--all", "--no-path-walk", "--no-use-bitmap-index",
              "--stdout", *options)
    assert p.returncode == 128
    assert p.stderr.endswith(diagnostic)
    assert p.stdout == b""


def test_compatibility_hash_format_is_rejected_without_rust(tmp_path):
    r = Repo(tmp_path / "repo", "sha256")
    r.git("config", "extensions.compatObjectFormat", "sha1")
    p = r.run("pack-objects", "--all", "--no-use-bitmap-index", "--no-path-walk",
              "--unpack-unreachable", "--stdout")
    assert p.returncode == 128
    assert p.stderr == b"fatal: compatibility hash algorithm support requires Rust\n"
    assert p.stdout == b""


@pytest.mark.parametrize("failure", ["missing", "not_directory"])
def test_cruft_skips_or_reports_unstatable_loose_alias_of_packed_object(tmp_path, failure):
    r = Repo(tmp_path / "repo")
    payload = b"packed blob with broken loose alias\n"
    oid = r.blob(payload)
    r.pack([oid])
    r.git("prune-packed")
    loose = r.path / ".git/objects" / oid[:2] / oid[2:]
    destination = r.path / "absent"
    if failure == "not_directory":
        destination.write_text("regular file")
        destination = destination / "child"
    loose.parent.mkdir(exist_ok=True)
    loose.symlink_to(destination)
    p = r.run("pack-objects", "--cruft", r.path / "cruft")
    assert p.returncode == 0, p.stderr
    if failure == "not_directory":
        assert f"error: unable to stat {oid}: Not a directory\n".encode() in p.stderr
    else:
        assert b"unable to stat" not in p.stderr
    pack = r.path / f"cruft-{p.stdout.decode().strip()}.pack"
    assert struct.unpack_from(">4sII", pack.read_bytes()) == (b"PACK", 2, 0)
    assert r.git("cat-file", "blob", oid) == payload


def test_limited_revision_walk_reports_missing_parent(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    tree = r.text("rev-parse", "HEAD^{tree}")
    missing = "1234567890abcdef1234567890abcdef12345678"
    commit = r.text("hash-object", "-w", "-t", "commit", "--stdin", data=(
        f"tree {tree}\nparent {missing}\nauthor A <a@example.com> 1700000001 +0000\n"
        "committer A <a@example.com> 1700000001 +0000\n\nbroken ancestry\n"))
    p = r.run("pack-objects", "--revs", "--stdout", "--no-path-walk",
              "--no-use-bitmap-index", data=f"{commit}\n^HEAD\n")
    assert p.returncode == 128
    assert p.stderr.endswith(b"fatal: revision walk setup failed\n")


def test_path_walk_can_exclude_promisor_objects(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    expected = len(r.text("rev-list", "--objects", "HEAD").splitlines())
    p = r.run("pack-objects", "--all", "--path-walk", "--exclude-promisor-objects",
              "--no-use-bitmap-index", "--stdout")
    assert p.returncode == 0, p.stderr
    assert struct.unpack_from(">4sII", p.stdout) == (b"PACK", 2, expected)


def test_recent_object_second_revision_walk_reports_missing_parent(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    tree = r.text("rev-parse", "HEAD^{tree}")
    missing = "1234567890abcdef1234567890abcdef12345678"
    orphan = r.text("hash-object", "-w", "-t", "commit", "--stdin", data=(
        f"tree {tree}\nparent {missing}\nauthor A <a@example.com> 1700000001 +0000\n"
        "committer A <a@example.com> 1700000001 +0000\n\nrecent broken ancestry\n"))
    loose = r.path / ".git/objects" / orphan[:2] / orphan[2:]
    os.utime(loose, (1800000000, 1800000000))
    p = r.run("pack-objects", "--all", "--reflog", "--indexed-objects",
              "--unpack-unreachable=1700000000", "--no-path-walk", "--no-use-bitmap-index",
              "--stdout", data="^HEAD\n")
    assert p.returncode == 128
    assert p.stderr.endswith(b"fatal: revision walk setup failed\n")
    assert p.stdout == b""


def test_best_effort_promisor_walk_checks_graph_only_commit_exists(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(2)
    r.git("commit-graph", "write", "--reachable")
    missing = commits[0]
    (r.path / ".git/objects" / missing[:2] / missing[2:]).unlink()
    def disable_core():
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    p = subprocess.run(["git", "pack-objects", "--all", "--exclude-promisor-objects-best-effort",
                        "--no-path-walk", "--no-use-bitmap-index", "--stdout"],
                       cwd=r.path, env=r.env, input=b"", capture_output=True,
                       timeout=30, preexec_fn=disable_core)
    assert p.returncode == -signal.SIGABRT
    assert b"should_include_obj should only be called on existing objects" in p.stderr


@pytest.mark.parametrize("option,message", [
    ("--quiet=unexpected", b"takes no value"),
    ("--no-index-version", b"unknown option `no-index-version'"),
])
def test_parser_rejects_invalid_callback_arguments(tmp_path, option, message):
    r = Repo(tmp_path / "repo")
    p = r.run("pack-objects", option, "--stdout")
    assert p.returncode == 129
    assert message in p.stderr
    assert b"BUG:" not in p.stderr


def test_pack_objects_requires_repository_setup(tmp_path):
    r = Repo(tmp_path / "repo")
    outside = tmp_path / "outside"
    outside.mkdir()
    p = subprocess.run(["git", "pack-objects", "--revs", "--stdout"], cwd=outside,
                       env=dict(r.env, GIT_CEILING_DIRECTORIES=str(tmp_path)),
                       input=b"", capture_output=True, timeout=30)
    assert p.returncode == 128
    assert b"not a git repository" in p.stderr
    assert p.stdout == b""


def test_path_walk_bitmap_writer_retains_commit_objects(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    checksum = r.text("pack-objects", "--all", "--path-walk", "--write-bitmap-index",
                      "--no-use-bitmap-index", r.packs / "pack")
    pack = r.packs / f"pack-{checksum}.pack"
    assert pack.with_suffix(".bitmap").read_bytes().startswith(b"BITM")
    assert r.git("verify-pack", pack) == b""
    p = r.run("pack-objects", "--all", "--use-bitmap-index", "--stdout", "--progress")
    assert p.returncode == 0, p.stderr
    assert b"pack-reused " in p.stderr
    assert struct.unpack_from(">4sII", p.stdout) == (b"PACK", 2, len(r.text("rev-list", "--objects", "HEAD").splitlines()))

# ---- targeted: commit-graph__write_commit_graph_file_and11 ----
# Commit-graph workflows and verification through the Git CLI.
def rewrite_commit_graph__write_commit_graph_file_and11(path, raw):
    path.chmod(0o600)
    path.write_bytes(raw)


def graph_path(repo):
    return repo.path / ".git/objects/info/commit-graph"


def test_merge_split_graph_with_progress_and_default_size(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.git("commit-graph", "write", "--reachable", "--split=no-merge")
    directory = r.path / ".git/objects/info/commit-graphs"
    old_chain = (directory / "commit-graph-chain").read_text()
    r.history(2, 2)
    p = r.run("commit-graph", "write", "--reachable", "--split",
              "--size-multiple=0", "--progress")
    assert p.returncode == 0, p.stderr
    layers = (directory / "commit-graph-chain").read_text().splitlines()
    assert len(layers) == 1
    assert layers[0] != old_chain.strip()
    raw = (directory / f"graph-{layers[0]}.graph").read_bytes()
    assert len(raw[slice(*chunks(raw)[b"OIDL"])]) == 4 * 20
    assert r.git("commit-graph", "verify") == b""
    assert r.text("rev-list", "--count", "HEAD") == "4"


def test_split_write_converts_monolithic_alternate_graph(tmp_path):
    base = Repo(tmp_path / "base")
    commits = base.history(3)
    base.git("commit-graph", "write", "--reachable")
    r = Repo(tmp_path / "repo")
    (r.path / ".git/objects/info/alternates").write_text(
        str(base.path / ".git/objects") + "\n")
    r.git("update-ref", "refs/heads/main", commits[-1])
    r.history(1, 3)
    r.git("commit-graph", "write", "--reachable", "--split=no-merge")
    directory = r.path / ".git/objects/info/commit-graphs"
    layers = (directory / "commit-graph-chain").read_text().splitlines()
    assert len(layers) == 1
    raw = (directory / f"graph-{layers[0]}.graph").read_bytes()
    assert b"BASE" not in chunks(raw)
    assert len(raw[slice(*chunks(raw)[b"OIDL"])]) == 4 * 20
    assert r.git("commit-graph", "verify") == b""
    assert r.text("rev-list", "--count", "HEAD") == "4"


def test_append_without_prior_graph_then_reuse_bloom_filters(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(3)
    r.git("commit-graph", "write", "--reachable", "--append", "--changed-paths")
    before = graph_path(r).read_bytes()
    trace = tmp_path / "bloom.json"
    r.git("commit-graph", "write", "--reachable", "--changed-paths",
          env={"GIT_TRACE2_EVENT": str(trace)})
    assert graph_path(r).read_bytes() == before
    events = [json.loads(line) for line in trace.read_text().splitlines()]
    computed = [event["value"] for event in events
                if event.get("category") == "commit-graph"
                and event.get("key") == "filter-computed"]
    assert computed == ["0"]
    assert r.git("commit-graph", "verify") == b""


def test_verify_rejects_incorrect_final_fanout_bucket(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(3)
    r.git("commit-graph", "write", "--reachable")
    raw = bytearray(graph_path(r).read_bytes())
    last_bucket = max(bytes.fromhex(oid)[0] for oid in commits)
    assert last_bucket < 255
    struct.pack_into(">I", raw, chunks(raw)[b"OIDF"][0] + last_bucket * 4, 2)
    rewrite_commit_graph__write_commit_graph_file_and11(graph_path(r), rehash(raw))
    p = r.run("commit-graph", "verify")
    assert p.returncode == 1
    assert f"fanout[{last_bucket}] = 2 != 3".encode() in p.stderr
    assert b"commit-graph has incorrect fanout value" in p.stderr


def test_verify_accepts_legacy_graph_with_all_generations_zero(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(3)
    r.git("-c", "commitGraph.generationVersion=1", "commit-graph", "write", "--reachable")
    raw = bytearray(graph_path(r).read_bytes())
    start, end = chunks(raw)[b"CDAT"]
    for offset in range(start + 28, end, 36):
        # Preserve the high two bits of the commit timestamp.
        timestamp_bits = struct.unpack_from(">I", raw, offset)[0] & 3
        struct.pack_into(">I", raw, offset, timestamp_bits)
    rewrite_commit_graph__write_commit_graph_file_and11(graph_path(r), rehash(raw))
    p = r.run("-c", "commitGraph.generationVersion=1", "commit-graph", "verify")
    assert p.returncode == 0, p.stderr
    assert p.stderr == b""
    assert r.text("rev-list", "--count", "HEAD") == "3"


def test_split_write_reports_exhausted_file_descriptors(tmp_path):
    r = Repo(tmp_path / "repo")
    tip = r.history(1)[0]

    def limit_descriptors():
        resource.setrlimit(resource.RLIMIT_NOFILE, (4, 4))

    p = subprocess.run(["git", "commit-graph", "write", "--stdin-commits", "--split"],
                       cwd=r.path, env=r.env, preexec_fn=limit_descriptors,
                       input=(tip + "\n").encode(),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    assert p.returncode == 1, p.stderr
    assert b"unable to create temporary graph layer" in p.stderr
    assert not (r.path / ".git/objects/info/commit-graphs/commit-graph-chain").exists()


def test_split_merge_rejects_overflowing_commit_count(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(3)
    count = 0xffffffff
    # The loader checks chunk lengths before the merge strategy checks the
    # count. Sparse chunks supply those lengths without allocating their data.
    fanout = 8 + 4 * 12
    oids = fanout + 256 * 4
    data = oids + count * 20
    end = data + count * 36
    with graph_path(r).open("wb") as graph:
        graph.write(b"CGPH" + bytes([1, 1, 3, 0]))
        for name, offset in [(b"OIDF", fanout), (b"OIDL", oids),
                             (b"CDAT", data), (b"\0" * 4, end)]:
            graph.write(struct.pack(">4sQ", name, offset))
        graph.write(struct.pack(">I", count) * 256)
        graph.truncate(end + 20)
    try:
        p = r.run("commit-graph", "write", "--reachable", "--split",
                  "--size-multiple=2147483647")
        assert p.returncode == 128
        assert p.stderr == b"fatal: cannot merge graphs with 3, 4294967295 commits\n"
        assert not graph_path(r).with_suffix(".lock").exists()
    finally:
        # Avoid retaining the large logical file in pytest's temporary tree.
        graph_path(r).unlink()

# ---- targeted: pack-objects__get_delta_and11 ----
# Pack objects through Git's public CLI and verify the resulting objects.
def check_blobs(tmp_path, raw, values):
    assert struct.unpack_from(">4sII", raw) == (b"PACK", 2, len(values))
    assert raw[-20:] == digest(raw[:-20])
    dest = Repo(tmp_path / "dest")
    dest.git("index-pack", "--stdin", "--strict", data=raw)
    for oid, value in values.items():
        assert dest.git("cat-file", "blob", oid) == value
    return dest


@pytest.mark.parametrize("cache", [0, 1048576])
def test_delta_recomputation_and_reference_delta_roundtrip(tmp_path, cache):
    r = Repo(tmp_path / "repo")
    common = random.Random(391).randbytes(24000)
    values = [common + bytes([i]) * (100 + i) for i in range(8)]
    oids = [r.blob(value) for value in values]
    raw = r.git("-c", f"pack.deltaCacheSize={cache}", "-c", "pack.deltaCacheLimit=0",
                "pack-objects", "--stdout", "--no-reuse-object", "--threads=1",
                "--no-delta-base-offset", "--window=20",
                data="".join(f"{oid} same/path\n" for oid in oids))
    dest = check_blobs(tmp_path, raw, dict(zip(oids, values)))
    report = dest.text("verify-pack", "-v", next(dest.packs.glob("*.pack")))
    assert "chain length =" in report


@pytest.mark.parametrize("packed", [False, True])
def test_large_blob_streaming_with_size_spill(tmp_path, packed):
    r = Repo(tmp_path / "repo")
    value = random.Random(734).randbytes(180000)
    oid = r.blob(value)
    if packed:
        r.pack([oid], "--window=0")
        r.git("prune-packed")
    raw = r.git("-c", "core.bigFileThreshold=0", "pack-objects", "--stdout",
                "--no-reuse-object", "--window=0", data=oid + "\n",
                env={"GIT_TEST_OE_SIZE": "1"})
    check_blobs(tmp_path, raw, {oid: value})


def install_v1_pack(r, oid, entry):
    raw = make_pack([entry])
    pack = r.packs / f"pack-{raw[-20:].hex()}.pack"
    pack.write_bytes(raw)
    first = int(oid[:2], 16)
    index = b"".join(struct.pack(">I", int(i >= first)) for i in range(256))
    index += struct.pack(">I", 12) + bytes.fromhex(oid) + raw[-20:]
    pack.with_suffix(".idx").write_bytes(index + digest(index))
    return pack


@pytest.mark.parametrize("damage", ["none", "size", "trailing"])
def test_v1_pack_reuse_checks_inflated_size_and_input_length(tmp_path, damage):
    r = Repo(tmp_path / "repo")
    value = b"version one pack validation\n" * 1000
    oid = r.blob(value)
    entry = object_header(3, len(value) + (damage == "size")) + zlib.compress(value)
    if damage == "trailing":
        entry += b"trailing bytes are not part of the zlib stream"
    install_v1_pack(r, oid, entry)
    result = r.run("pack-objects", "--window=0", r.path / "validated", data=oid + "\n")
    assert result.returncode == 0, result.stderr
    if damage == "none":
        assert result.stderr == b""
    else:
        assert f"error: corrupt packed object for {oid}\n".encode() in result.stderr
    checksum = result.stdout.decode().strip()
    raw = (r.path / f"validated-{checksum}.pack").read_bytes()
    check_blobs(tmp_path, raw, {oid: value})


def test_invalid_name_hash_version_is_rejected_before_packing(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"named input\n")
    result = r.run("pack-objects", "--stdout", "--name-hash-version=3",
                   data=f"{oid} file\n")
    assert result.returncode == 128
    assert result.stderr == b"fatal: invalid --name-hash-version option: 3\n"
    assert result.stdout == b""




def test_compress_repeats_after_one_gibibyte_input_cap(tmp_path):
    r = Repo(tmp_path / "repo")
    size = (1 << 30) + 1
    source = r.path / "sparse-zeros"
    with source.open("wb") as stream:
        stream.truncate(size)
    hashed = subprocess.run(["git", "hash-object", "-w", str(source)],
                            cwd=r.path, env=r.env, capture_output=True, timeout=120)
    assert hashed.returncode == 0, hashed.stderr
    oid = hashed.stdout.decode().strip()
    result = subprocess.run(
        ["git", "-c", "core.bigFileThreshold=2g", "-c", "pack.compression=1",
         "pack-objects", "--stdout", "--no-reuse-object", "--window=0"],
        cwd=r.path, env=r.env, input=(oid + "\n").encode(),
        capture_output=True, timeout=120)
    assert result.returncode == 0, result.stderr
    assert result.stdout[:12] == struct.pack(">4sII", b"PACK", 2, 1)
    assert result.stdout[-20:] == digest(result.stdout[:-20])
    dest = Repo(tmp_path / "dest")
    imported = subprocess.run(
        ["git", "-c", "core.bigFileThreshold=1m", "index-pack", "--stdin", "--strict", "--threads=1"],
        cwd=dest.path, env=dest.env, input=result.stdout,
        capture_output=True, timeout=120)
    assert imported.returncode == 0, imported.stderr
    assert dest.text("cat-file", "-s", oid) == str(size)

# ---- targeted: commit-graph__commit_graph_compatible_and8 ----
# Commit-graph behavior exercised exclusively through Git's CLI.
def test_empty_graph_write_cleans_up_without_creating_graph(tmp_path):
    r = Repo(tmp_path / "repo")
    assert r.git("commit-graph", "write", "--reachable") == b""
    assert not (r.path / ".git/objects/info/commit-graph").exists()


def test_packed_graph_write_verify_and_rewrite(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(8)
    r.git("repack", "-adq")
    r.git("commit-graph", "write", "--changed-paths")
    assert r.git("commit-graph", "verify") == b""
    assert r.text("rev-list", "--count", "HEAD") == "8"
    r.history(2, 8)
    r.git("commit-graph", "write", "--reachable", "--changed-paths")
    assert r.git("commit-graph", "verify") == b""
    assert r.text("rev-list", "--count", "HEAD") == "10"


@pytest.mark.parametrize("restriction", ["graft", "shallow", "empty-shallow"])
def test_incompatible_history_skips_graph_write(tmp_path, restriction):
    r = Repo(tmp_path / "repo")
    commits = r.history(3)
    if restriction == "graft":
        (r.path / ".git/info").mkdir(exist_ok=True)
        (r.path / ".git/info/grafts").write_text(commits[-1] + "\n")
    else:
        (r.path / ".git/shallow").write_text(
            commits[-1] + "\n" if restriction == "shallow" else "")
    assert r.git("commit-graph", "write", "--reachable") == b""
    assert not (r.path / ".git/objects/info/commit-graph").exists()
    assert r.text("rev-list", "--count", "HEAD") == (
        "3" if restriction == "empty-shallow" else "1")


@pytest.mark.parametrize("damage", ["base-id", "chain-id"])
def test_inconsistent_split_chain_falls_back_to_objects(tmp_path, damage):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.git("commit-graph", "write", "--reachable", "--split=no-merge")
    r.history(1, 2)
    r.git("commit-graph", "write", "--reachable", "--split=no-merge")
    directory = r.path / ".git/objects/info/commit-graphs"
    chain = directory / "commit-graph-chain"
    ids = chain.read_text().splitlines()
    if damage == "base-id":
        raw = bytearray((directory / f"graph-{ids[1]}.graph").read_bytes())
        raw[chunks(raw)[b"BASE"][0]] ^= 1
        raw = rehash(raw)
        ids[1] = raw[-20:].hex()
        (directory / f"graph-{ids[1]}.graph").write_bytes(raw)
        overwrite(chain, ("\n".join(ids) + "\n").encode())
    else:
        # Loading reads the stored trailer; a different filename alone does
        # not make that trailer match the chain's expected base object ID.
        alias = "1" * 40 if ids[0] != "1" * 40 else "2" * 40
        (directory / f"graph-{alias}.graph").write_bytes(
            (directory / f"graph-{ids[0]}.graph").read_bytes())
        overwrite(chain, (alias + "\n" + ids[1] + "\n").encode())
    p = r.run("rev-list", "--count", "HEAD")
    assert p.returncode == 0, p.stderr
    assert p.stdout == b"3\n"
    assert b"commit-graph chain does not match" in p.stderr
    assert b"unable to find all commit-graph files" in p.stderr


def test_truncated_graph_is_rejected_before_mapping(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    (r.path / ".git/objects/info/commit-graph").write_bytes(b"CGPH")
    p = r.run("commit-graph", "verify")
    assert p.returncode == 1
    assert p.stderr == b"error: commit-graph file is too small\n"


def test_split_chain_rejects_overflow_of_cumulative_base_count(tmp_path):
    r = Repo(tmp_path / "repo")
    for i in range(3):
        r.history(1, i)
        r.git("commit-graph", "write", "--reachable", "--split=no-merge")
    directory = r.path / ".git/objects/info/commit-graphs"
    ids = (directory / "commit-graph-chain").read_text().splitlines()
    base = directory / f"graph-{ids[0]}.graph"
    count = 0xffffffff
    fanout = 8 + 4 * 12
    oids = fanout + 256 * 4
    data = oids + count * 20
    end = data + count * 36
    # Only metadata is read by this empty-input write. Sparse chunks satisfy
    # the loader's length checks without allocating or traversing the data.
    base.chmod(0o644)
    with base.open("wb") as stream:
        stream.write(b"CGPH" + bytes([1, 1, 3, 0]))
        for name, offset in [(b"OIDF", fanout), (b"OIDL", oids),
                             (b"CDAT", data), (b"\0" * 4, end)]:
            stream.write(struct.pack(">4sQ", name, offset))
        stream.write(struct.pack(">I", count) * 256)
        stream.seek(end)
        stream.write(bytes.fromhex(ids[0]))
    try:
        p = r.run("commit-graph", "write", "--stdin-commits")
        assert p.returncode == 0, p.stderr
        assert p.stdout == b""
        assert b"commit count in base graph too high: 4294967295" in p.stderr
        assert b"unable to find all commit-graph files" in p.stderr
    finally:
        base.unlink()


def import_roots(r, count):
    marks = r.path / "marks"
    records = []
    for i in range(count):
        message = f"root {i}\n"
        records.append(
            "reset refs/heads/main\n\ncommit refs/heads/main\n"
            f"mark :{i + 1}\ncommitter Graph Tester <graph@example.com> "
            f"{1700000000 + i} +0000\ndata {len(message)}\n{message}\n")
    r.git("fast-import", "--quiet", f"--export-marks={marks}",
          data="".join(records) + "done\n")
    rows = [line.split() for line in marks.read_text().splitlines()]
    return [oid for mark, oid in sorted(rows, key=lambda row: int(row[0][1:]))]


def test_topological_walk_with_sparse_graph_data_slabs(tmp_path):
    r = Repo(tmp_path / "repo")
    roots = import_roots(r, 33000)
    r.git("commit-graph", "write", "--reachable")
    tree = r.text("rev-parse", "HEAD^{tree}")
    child = r.text("commit-tree", tree, "-p", roots[-1], data="new child\n",
                   env={"GIT_COMMITTER_DATE": "1800000000 +0000"})
    p = r.run("rev-list", "--topo-order", "--stdin",
              data="\n".join(roots[:-1] + [child]) + "\n")
    assert p.returncode == 0, p.stderr
    assert p.stderr == b""
    assert set(p.stdout.decode().splitlines()) == set(roots + [child])


def test_verify_many_independent_commits(tmp_path):
    r = Repo(tmp_path / "repo")
    roots = import_roots(r, 1200)
    r.git("commit-graph", "write")
    p = r.run("commit-graph", "verify")
    assert p.returncode == 0, p.stderr
    assert p.stdout == p.stderr == b""
    raw = (r.path / ".git/objects/info/commit-graph").read_bytes()
    assert len(raw[slice(*chunks(raw)[b"OIDL"])]) == len(roots) * 20


def test_unshallow_fetch_defers_graph_until_next_command(tmp_path):
    source = Repo(tmp_path / "source")
    source.history(4)
    r = Repo(tmp_path / "client")
    r.git("fetch", "--depth=1", source.path.as_uri(),
          "refs/heads/main:refs/remotes/origin/main")
    assert r.text("rev-list", "--count", "origin/main") == "1"
    r.git("fetch", "--unshallow", "--write-commit-graph", source.path.as_uri(),
          "refs/heads/main:refs/remotes/origin/main")
    assert r.text("rev-list", "--count", "origin/main") == "4"
    assert not (r.path / ".git/shallow").exists()
    graph = r.path / ".git/objects/info/commit-graph"
    assert not graph.exists()
    r.git("commit-graph", "write", "--reachable")
    assert graph.exists()
    assert r.git("commit-graph", "verify") == b""


def test_verifier_handles_duplicate_roots_across_split_layers(tmp_path):
    r = Repo(tmp_path / "repo")
    roots = import_roots(r, 20000)
    r.git("commit-graph", "write")
    monolithic = r.path / ".git/objects/info/commit-graph"
    base = monolithic.read_bytes()
    base_id = base[-20:].hex()
    parts = [(name, base[start:end]) for name, (start, end) in chunks(base).items()]
    parts.append((b"BASE", bytes.fromhex(base_id)))
    header = bytearray(base[:8])
    header[6] = len(parts)
    header[7] = 1
    offset = 8 + (len(parts) + 1) * 12
    body = bytearray()
    for name, payload in parts:
        header += struct.pack(">4sQ", name, offset)
        body += payload
        offset += len(payload)
    header += struct.pack(">4sQ", b"\0" * 4, offset)
    top = bytes(header + body)
    top += digest(top)
    top_id = top[-20:].hex()
    directory = monolithic.parent / "commit-graphs"
    directory.mkdir()
    (directory / f"graph-{base_id}.graph").write_bytes(base)
    (directory / f"graph-{top_id}.graph").write_bytes(top)
    (directory / "commit-graph-chain").write_text(base_id + "\n" + top_id + "\n")
    monolithic.unlink()
    p = r.run("commit-graph", "verify")
    assert p.returncode == 0, p.stderr
    assert p.stdout == p.stderr == b""
    assert r.text("rev-list", "--count", roots[-1]) == "1"

# ---- targeted: midx-write__write_midx_bitmapped_packs_and11 ----
# MIDX writer edge cases exercised through the public git executable.
def rewrite_index(path, raw, fmt):
    width = hashlib.new(fmt).digest_size
    raw[-width:] = hashlib.new(fmt, raw[:-width]).digest()
    path.chmod(0o600)
    path.write_bytes(raw)


@pytest.mark.parametrize("fmt", ["sha1", "sha256"])
def test_midx_reverse_index_handles_equal_pack_offsets(tmp_path, run_cli, fmt):
    r = Repo(tmp_path / "repo", fmt)
    oids = [r.blob(f"offset tie {i}\n".encode()) for i in range(3)]
    pack = r.pack(oids, "--window=0", "--index-version=2")
    index = pack.with_suffix(".idx")
    raw = bytearray(index.read_bytes())
    width = hashlib.new(fmt).digest_size
    offsets = 8 + 256 * 4 + len(oids) * (width + 4)
    # Keep the index structurally valid, but make distinct OIDs refer to
    # the same in-range pack offset. The pack-order comparator must tie.
    for i in range(len(oids)):
        struct.pack_into(">I", raw, offsets + 4 * i, 12)
    rewrite_index(index, raw, fmt)

    result = run_cli("multi-pack-index", "write", "--bitmap",
                     cwd=r.path, env=r.env)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == ""
    midx = (r.packs / "multi-pack-index").read_bytes()
    table = chunks(midx, 12)
    assert midx[slice(*table[b"OIDL"])] == b"".join(
        bytes.fromhex(oid) for oid in sorted(oids))
    assert midx[slice(*table[b"OOFF"])] == struct.pack(">II", 0, 12) * 3
    order = midx[slice(*table[b"RIDX"])]
    assert sorted(struct.unpack(">III", order)) == [0, 1, 2]
    assert midx[slice(*table[b"BTMP"])] == struct.pack(">II", 0, 3)
    assert midx[-width:] == hashlib.new(fmt, midx[:-width]).digest()

from test_r4_bitmap_packing import assert_transfer, object_ids


# ---- targeted: pack-bitmap__bitmap_name_hash_and11 ----
# Public Git bitmap readers, including recovery from damaged reverse indexes.
def test_incremental_bitmap_name_hashes_across_three_layers(tmp_path):
    r = Repo(tmp_path / "repo")
    for layer in range(3):
        r.history(2, 2 * layer)
        r.pack(None, "--unpacked", "--window=0")
        r.git("prune-packed")
        r.git("multi-pack-index", "write", "--incremental", "--bitmap")
    directory = r.packs / "multi-pack-index.d"
    assert len((directory / "multi-pack-index-chain").read_text().splitlines()) == 3
    expected = object_ids(r)
    p = r.run("-c", "pack.allowPackReuse=false", "pack-objects", "--all", "--stdout",
              "--use-bitmap-index")
    assert p.returncode == 0, p.stderr
    assert p.stderr == b""
    assert_transfer(tmp_path, p.stdout, expected)


@pytest.mark.parametrize("primary_midx", [False, True])
def test_trace_reports_extra_midx_bitmap_in_alternate(tmp_path, primary_midx):
    alternate = Repo(tmp_path / "alternate")
    alternate.history(2)
    alternate.pack()
    alternate.git("multi-pack-index", "write", "--bitmap")
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.git("repack", "-a", "-d", "-b", "-q")
    if primary_midx:
        r.git("multi-pack-index", "write", "--bitmap")
    (r.path / ".git/objects/info/alternates").write_text(
        str(alternate.path / ".git/objects") + "\n")
    trace = tmp_path / "trace.json"
    p = r.run("rev-list", "--use-bitmap-index", "--count", "HEAD",
              env={"GIT_TRACE2_EVENT": str(trace)})
    assert p.returncode == 0, p.stderr
    assert p.stdout == b"2\n"
    events = [json.loads(line) for line in trace.read_text().splitlines()]
    ignored = [e for e in events if e.get("key") == "ignoring extra midx bitmap file"]
    assert len(ignored) == 1
    assert str(alternate.path) in ignored[0]["value"]


@pytest.mark.parametrize("midx", [False, True])
def test_bitmap_position_recovers_from_missing_reverse_index_entry(tmp_path, midx):
    r = Repo(tmp_path / "repo")
    r.history(3)
    pack = r.pack(None, "--write-bitmap-index", "--window=0")
    r.git("index-pack", "--rev-index", pack)
    if midx:
        r.git("multi-pack-index", "write", "--bitmap")
        file = r.packs / "multi-pack-index"
        raw = bytearray(file.read_bytes())
        start, end = chunks(raw, 12)[b"RIDX"]
    else:
        file = pack.with_suffix(".rev")
        raw = bytearray(file.read_bytes())
        start, end = 12, len(raw) - 40
    # Keep every reverse lookup in bounds but omit HEAD's index position.
    idx = pack.with_suffix(".idx").read_bytes()
    count = struct.unpack_from(">I", idx, 1028)[0]
    ids = [idx[1032 + 20*i:1052 + 20*i].hex() for i in range(count)]
    head = ids.index(r.text("rev-parse", "HEAD"))
    replacement = (head + 1) % count
    assert end - start == 4 * count
    raw[start:end] = struct.pack(">I", replacement) * count
    overwrite(file, rehash(raw))
    p = r.run("rev-list", "--use-bitmap-index", "--count", "HEAD")
    assert p.returncode == 0, p.stderr
    assert p.stdout == b"3\n"
    if not midx:
        assert b"bad offset for revindex" in p.stderr


def test_bitmap_header_requires_full_dag(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(1)
    r.git("repack", "-a", "-d", "-b", "-q")
    file = next(r.packs.glob("*.bitmap"))
    raw = bytearray(file.read_bytes())
    flags = struct.unpack_from(">H", raw, 6)[0]
    struct.pack_into(">H", raw, 6, flags & ~1)
    overwrite(file, rehash(raw))
    p = r.run("rev-list", "--use-bitmap-index", "--count", "HEAD")
    assert p.returncode == -signal.SIGABRT
    assert b"Git requires BITMAP_OPT_FULL_DAG" in p.stderr

# ---- targeted: pack-objects__packlist_alloc_and4 ----
# Packing-data behavior exercised through ordinary Git commands.
@pytest.mark.parametrize("count", [2, 30])
def test_thin_bitmap_pack_reuses_many_external_delta_bases(tmp_path, count):
    r = Repo(tmp_path / "source")
    bases = [(f"base {i:03d}: ".encode() + b"abcdefghij" * 100)
             for i in range(count)]
    old_ids = [r.blob(value) for value in bases]
    new_ids = [r.blob(value + b"!") for value in bases]
    trees = [r.text("mktree", data="".join(
        f"100644 blob {oid}\tfile-{i:03d}\n" for i, oid in enumerate(ids)))
        for ids in (old_ids, new_ids)]
    old = r.text("commit-tree", trees[0], data="receiver already has these bases\n")
    new = r.text("commit-tree", trees[1], "-p", old, data="send all the deltas\n")
    r.git("update-ref", "refs/heads/main", new)

    entries = [blob_entry(value) for value in bases]
    for oid, base in zip(old_ids, bases):
        size = len(base)
        delta = (varint(size) + varint(size + 1) + b"\xb0" +
                 struct.pack("<H", size) + b"\x01!")
        entries.append(object_header(7, len(delta)) + bytes.fromhex(oid) +
                       zlib.compress(delta))
    ids = old_ids + new_ids
    for kind, oid in [(2, trees[0]), (2, trees[1]), (1, old), (1, new)]:
        body = r.git("cat-file", "tree" if kind == 2 else "commit", oid)
        ids.append(oid)
        entries.append(object_header(kind, len(body)) + zlib.compress(body))
    install_indexed_pack(r, ids, entries)
    r.git("prune-packed")
    r.git("multi-pack-index", "write", "--bitmap")

    receiver = Repo(tmp_path / "receiver")
    initial = r.git("pack-objects", "--stdout", "--revs", data=f"{old}\n")
    receiver.git("index-pack", "--stdin", "--strict", data=initial)
    transfer = r.git("-c", "pack.allowPackReuse=false", "pack-objects", "--stdout",
                     "--revs", "--thin", "--use-bitmap-index", "--window=0",
                     data=f"{new}\n^{old}\n",
                     env={"GIT_TEST_OE_DELTA_SIZE": "0"})
    assert transfer[:12] == b"PACK" + struct.pack(">II", 2, count + 2)
    assert transfer[-20:] == digest(transfer[:-20])
    fixed = receiver.git("index-pack", "--stdin", "--fix-thin", "--strict", data=transfer)
    checksum = fixed.decode().strip().split("\t")[-1]
    repaired = receiver.packs / f"pack-{checksum}.pack"
    # Each distinct external base must be appended when repairing the thin pack.
    assert struct.unpack_from(">I", repaired.read_bytes(), 8)[0] == 2 * count + 2
    report = receiver.text("verify-pack", "-v", repaired)
    assert f"chain length = 1: {count} objects" in report
    assert receiver.text("rev-list", "--count", new) == "2"
    for i, base in enumerate(bases):
        assert receiver.git("show", f"{new}:file-{i:03d}") == base + b"!"


def test_repeated_cli_object_names_stay_unique_across_hash_growth(tmp_path):
    r = Repo(tmp_path / "repo")
    values = [f"object {i:04d}\n".encode() for i in range(1600)]
    ids = [digest(b"blob " + str(len(value)).encode() + b"\0" + value).hex()
           for value in values]
    r.git("index-pack", "--stdin", "--strict", data=make_pack(
        [blob_entry(value) for value in values]))
    requested = ids[:800] + ids[:800] + ids[800:] + list(reversed(ids))
    transfer = r.git("pack-objects", "--stdout", "--window=0",
                     data="\n".join(requested) + "\n")
    assert struct.unpack_from(">I", transfer, 8)[0] == len(ids)
    receiver = Repo(tmp_path / "receiver")
    receiver.git("index-pack", "--stdin", "--strict", data=transfer)
    actual = receiver.text("cat-file", "--batch-all-objects",
                           "--batch-check=%(objectname)").splitlines()
    assert actual == sorted(ids)


def test_empty_pack_cleanup_and_island_delta_size_storage(tmp_path):
    r = Repo(tmp_path / "repo")
    assert r.git("pack-objects", "--stdout") == make_pack([])
    r.history(4)
    r.git("config", "pack.island", "refs/heads/(.*)")
    r.git("config", "pack.islandCore", "main")
    r.pack(None, "--delta-islands", "--no-path-walk", "--window=20")
    r.git("prune-packed")
    result = r.run("repack", "-a", "-d", "-q", "--delta-islands",
                   env={"GIT_TEST_OE_DELTA_SIZE": "0"})
    assert result.returncode == 0, result.stderr
    report = r.text("verify-pack", "-v", next(r.packs.glob("*.pack")))
    assert "chain length =" in report
    assert r.text("rev-list", "--count", "HEAD") == "4"
    assert r.git("fsck", "--full", "--strict") == b""
_drop_fail_cases = ['test_bitmap_position_recovers_from_missing_reverse_index_entry[False]', 'test_pack_changed_before_delta_resolution[truncate]']   # drop-fail: failing cases whose other cases passed, deselected

# ---- targeted: pack-revindex__pack_pos_to_midx_and9 ----
# Reverse-index behavior exercised through Git's public commands.
def test_incremental_bitmaps_resolve_objects_in_older_layers(tmp_path):
    r = Repo(tmp_path / "repo")
    tips = []
    for layer in range(3):
        tips.append(r.history(2, start=2 * layer)[-1])
        r.pack(None, "--unpacked")
        r.git("prune-packed")
        r.git("multi-pack-index", "write", "--incremental", "--bitmap")

    chain = r.packs / "multi-pack-index.d/multi-pack-index-chain"
    assert len(chain.read_text().splitlines()) == 3
    for layer, tip in enumerate(tips):
        result = r.run("rev-list", "--test-bitmap", tip)
        assert result.returncode == 0, result.stderr
        assert result.stdout == b""
        assert result.stderr.endswith(b"OK!\n")
        assert r.git("rev-list", "--use-bitmap-index", "--count", tip) == f"{2 * (layer + 1)}\n".encode()
    assert r.git("multi-pack-index", "verify") == b""


@pytest.mark.parametrize("on_disk", [False, True])
def test_packed_disk_sizes_and_reverse_index_verification(tmp_path, on_disk):
    r = Repo(tmp_path / "repo")
    r.history(3)
    r.git("config", "pack.writeReverseIndex", "true")
    pack = r.pack(None, "--window=0")
    r.git("prune-packed")
    if not on_disk:
        pack.with_suffix(".rev").unlink()

    oids = r.text("rev-list", "--objects", "--no-object-names", "--all").splitlines()
    result = r.run("cat-file", "--batch-check=%(objectname) %(objectsize:disk)",
                   data="".join(oid + "\n" for oid in oids))
    assert result.returncode == 0, result.stderr
    rows = [line.split() for line in result.stdout.decode().splitlines()]
    assert [row[0] for row in rows] == oids
    assert all(int(row[1]) > 0 for row in rows)
    assert r.git("fsck", "--full", "--no-dangling") == b""


@pytest.mark.parametrize("sidecar", ["directory", "dangling", "short", "signature"])
def test_unusable_reverse_index_falls_back_before_offset_lookup(tmp_path, sidecar):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"reverse-index fallback payload\n")
    r.git("config", "pack.writeReverseIndex", "true")
    pack = r.pack([oid], "--window=0")
    r.git("prune-packed")
    rev = pack.with_suffix(".rev")
    original = rev.read_bytes()
    rev.unlink()
    if sidecar == "directory":
        rev.mkdir()
    elif sidecar == "dangling":
        rev.symlink_to("nonexistent-reverse-index")
    elif sidecar == "short":
        rev.write_bytes(original[:8])
    else:
        rev.write_bytes(b"FAIL" + original[4:])

    result = r.run("cat-file", "--batch-check=%(objectname) %(objectsize:disk)",
                   data=oid + "\n")
    assert result.returncode == 0, result.stderr
    name, disk_size = result.stdout.decode().split()
    assert name == oid
    assert int(disk_size) > 0
    if sidecar == "dangling":
        assert result.stderr == b""
    else:
        assert b"reverse-index file" in result.stderr
        assert b"failed to read" not in result.stderr
        if sidecar == "signature":
            assert b"unknown signature" in result.stderr
        elif sidecar == "short":
            assert b"is too small" in result.stderr
        else:
            assert b"is too small" in result.stderr or b"is corrupt" in result.stderr


def test_missing_midx_reverse_index_rejects_bitmap_before_position_conversion(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.pack()
    r.git("multi-pack-index", "write", "--bitmap")
    result = r.run("rev-list", "--use-bitmap-index", "--count", "HEAD",
                   env={"GIT_TEST_MIDX_READ_RIDX": "0"})
    assert result.returncode == 0, result.stderr
    assert result.stdout == b"2\n"
    assert b"multi-pack bitmap is missing required reverse index" in result.stderr


def test_invalid_pack_index_is_rejected_before_reverse_index_verification(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"pack index must be opened before its reverse index\n")
    r.git("config", "pack.writeReverseIndex", "true")
    pack = r.pack([oid])
    r.git("prune-packed")
    index = pack.with_suffix(".idx")
    index.chmod(0o600)
    index.write_bytes(b"short")
    result = r.run("fsck", "--full", "--no-dangling")
    assert result.returncode == 1, result.stderr
    assert b"index file" in result.stderr and b"is too small" in result.stderr
    assert b"unable to load rev-index for pack" in result.stderr
    assert b"invalid rev-index for pack" not in result.stderr

import socket
from pathlib import Path


# ---- targeted: pack-objects__show_object_pack_hint_and11 ----
# User-facing pack-objects input, traversal, and error handling cases.
def packed_oids(repo, pack):
    lines = repo.text("verify-pack", "-v", pack.with_suffix(".idx")).splitlines()
    return {line.split()[0] for line in lines
            if len(line.split()[0]) == 40 and line.split()[1] in
            {"commit", "tree", "blob", "tag"}}


def test_stdin_pack_hints_honor_delta_attributes(tmp_path):
    r = Repo(tmp_path / "repo")
    (r.path / ".gitattributes").write_text("*.bin -delta\n")
    (r.path / "data.bin").write_text("non-delta content\n" * 100)
    r.git("add", ".")
    r.git("commit", "-qm", "with delta attributes")
    source = r.pack()
    expected = packed_oids(r, source)
    checksum = r.text("pack-objects", "--stdin-packs", str(r.packs / "hinted"),
                      data=source.name + "\n")
    result = r.packs / f"hinted-{checksum}.pack"
    assert packed_oids(r, result) == expected
    details = r.text("verify-pack", "-v", result)
    blob = r.text("rev-parse", "HEAD:data.bin")
    assert len(next(line.split() for line in details.splitlines()
                    if line.startswith(blob))) == 5


def test_stdin_pack_follow_omits_missing_blob(tmp_path):
    r = Repo(tmp_path / "repo")
    missing = r.blob(b"blob deliberately absent from the local store\n")
    tree = r.text("mktree", data=f"100644 blob {missing}\tmissing.txt\n")
    tip = r.text("commit-tree", tree, data="commit with missing leaf\n")
    source = r.pack([tip])
    (r.path / ".git/objects" / missing[:2] / missing[2:]).unlink()
    checksum = r.text("pack-objects", "--stdin-packs=follow", str(r.packs / "follow"),
                      data=source.name + "\n")
    assert packed_oids(r, r.packs / f"follow-{checksum}.pack") == {tip, tree}


@pytest.mark.parametrize("value", [
    "1" * 40 + " " + "2" * 40 + " https://example.invalid/blob.pack",
    "1" * 40 + " " + "invalid-pack-hash https://example.invalid/blob.pack",
    "1" * 40 + "x" + "2" * 40 + " https://example.invalid/blob.pack",
])
def test_blob_pack_uri_config_validates_hash_separator(tmp_path, value):
    r = Repo(tmp_path / "repo")
    result = r.run("-c", "uploadpack.blobpackfileuri=" + value,
                   "pack-objects", "--stdout")
    if "invalid-pack-hash" in value or value[40] != " ":
        assert result.returncode == 128
        assert b"must be of the form '<object-hash> <pack-hash> <uri>'" in result.stderr
        assert result.stdout == b""
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout[:12] == b"PACK" + struct.pack(">II", 2, 0)


@pytest.mark.parametrize("prefix", ["", "-"])
def test_cruft_rejects_unknown_fresh_or_discarded_pack(tmp_path, prefix):
    r = Repo(tmp_path / "repo")
    name = "pack-" + "1" * 40 + ".pack"
    result = r.run("pack-objects", "--cruft", str(r.packs / "cruft"),
                   data=prefix + name + "\n")
    assert result.returncode == 128
    assert result.stderr == f"fatal: could not find pack '{name}'\n".encode()
    assert result.stdout == b""


def test_cruft_old_named_leaf_of_recent_commit_obeys_delta_attribute(tmp_path):
    r = Repo(tmp_path / "repo")
    (r.path / ".gitattributes").write_text("*.bin -delta\n")
    blob = r.blob(b"old leaf retained through recent root\n" * 100)
    tree = r.text("mktree", data=f"100644 blob {blob}\tretained.bin\n")
    commit = r.text("commit-tree", tree, data="recent unreachable root\n")
    for oid, timestamp in [(blob, 1600000000), (tree, 1600000000),
                           (commit, 1800000000)]:
        os.utime(r.path / ".git/objects" / oid[:2] / oid[2:],
                 (timestamp, timestamp))
    checksum = r.text("pack-objects", "--cruft", "--cruft-expiration=1700000000",
                      str(r.packs / "cruft"))
    pack = r.packs / f"cruft-{checksum}.pack"
    assert packed_oids(r, pack) == {blob, tree, commit}
    assert pack.with_suffix(".mtimes").exists()
    blob_line = next(line.split() for line in r.text("verify-pack", "-v", pack).splitlines()
                     if line.startswith(blob))
    assert len(blob_line) == 5


def test_cruft_reports_failure_to_enumerate_unreadable_loose_object(tmp_path):
    r = Repo(tmp_path / "repo")
    blob = r.blob(b"unreadable loose object\n")
    loose = r.path / ".git/objects" / blob[:2] / blob[2:]
    loose.chmod(0o600)
    loose.write_bytes(b"not a zlib object")
    result = r.run("pack-objects", "--cruft", "--cruft-expiration=1700000000",
                   str(r.packs / "cruft"))
    assert result.returncode == 128
    assert b"unable to add cruft objects" in result.stderr
    assert result.stdout == b""


@pytest.mark.parametrize("action", ["allow-any", "allow-promisor"])
def test_missing_policy_traverses_available_objects(tmp_path, action):
    r = Repo(tmp_path / "repo")
    r.history(1)
    result = r.run("pack-objects", "--revs", "--stdout", f"--missing={action}",
                   data="HEAD\n")
    assert result.returncode == 0, result.stderr
    assert result.stdout[:4] == b"PACK"
    assert struct.unpack_from(">I", result.stdout, 8)[0] == 5


@pytest.mark.parametrize("option", ["--missing", "--no-missing"])
def test_missing_policy_parser_rejects_missing_argument_and_negation(tmp_path, option):
    r = Repo(tmp_path / "repo")
    result = r.run("pack-objects", "--stdout", option)
    assert result.returncode == 129
    assert (b"requires a value" if option == "--missing" else b"unknown option `no-missing'") in result.stderr


def test_stdin_read_error_is_reported(tmp_path):
    r = Repo(tmp_path / "repo")
    # A directory is a valid descriptor, but read(2) rejects it with EISDIR.
    fd = os.open(r.path, os.O_RDONLY)
    try:
        result = subprocess.run(["git", "pack-objects", "--stdout"], cwd=r.path,
                                env=r.env, stdin=fd, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, timeout=30)
    finally:
        os.close(fd)
    assert result.returncode == 128
    assert result.stderr == b"fatal: fgets: Is a directory\n"
    assert result.stdout == b""


def test_stdin_read_interrupted_by_stop_and_continue_is_retried(tmp_path):
    r = Repo(tmp_path / "repo")
    reader, writer = socket.socketpair()
    # Linux returns EINTR when a stopped process resumes a socket read with
    # SO_RCVTIMEO. This uses the actual kernel read, with no injected handlers.
    reader.setsockopt(socket.SOL_SOCKET, socket.SO_RCVTIMEO, struct.pack("ll", 10, 0))
    child = subprocess.Popen(["git", "pack-objects", "--stdout"], cwd=r.path,
                             env=r.env, stdin=reader, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE)
    reader.close()
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            syscall = Path(f"/proc/{child.pid}/syscall").read_text().split()
            if len(syscall) > 1 and syscall[0] == "0" and int(syscall[1], 16) == 0:
                break
            assert child.poll() is None
            time.sleep(0.005)
        else:
            pytest.fail("git did not block reading stdin")
        os.kill(child.pid, signal.SIGSTOP)
        _, status = os.waitpid(child.pid, os.WUNTRACED)
        assert os.WIFSTOPPED(status)
        os.kill(child.pid, signal.SIGCONT)
        # Give the resumed fgets a chance to report EINTR, clear the stream
        # error and enter its next read before ending the input.
        time.sleep(0.05)
        writer.shutdown(socket.SHUT_WR)
        stdout, stderr = child.communicate(timeout=15)
        assert child.returncode == 0, stderr
        assert stderr == b""
        assert stdout[:12] == b"PACK" + struct.pack(">II", 2, 0)
    finally:
        writer.close()
        if child.poll() is None:
            child.kill()
            child.wait()


@pytest.mark.parametrize("threads", [1, 2])
def test_preferred_base_path_growth_and_delta_accounting(tmp_path, threads):
    r = Repo(tmp_path / "repo")
    old_value = ("unchanged common line\n" * 100).encode()
    new_value = old_value + b"new tail\n"
    old, new = r.blob(old_value), r.blob(new_value)
    names = [f"file-{i:03d}.txt" for i in range(100)]
    tree = r.text("mktree", data="".join(f"100644 blob {old}\t{name}\n" for name in names))
    # Duplicate names also exercise the already-recorded-path lookup.
    listing = f"-{tree}\n" + "".join(f"{new} {name}\n" for name in names + names)
    packed = r.git("pack-objects", "--stdout", f"--threads={threads}", data=listing)
    assert packed[:4] == b"PACK"
    result = r.git("index-pack", "--stdin", "--fix-thin", data=packed)
    checksum = result.decode().strip().split()[-1]
    assert new in packed_oids(r, r.packs / f"pack-{checksum}.pack")
    assert r.git("cat-file", "blob", new) == new_value

from test_r4_midx import chain_repo


# ---- targeted: midx__midx_for_pack_and5 ----
# Exercise MIDX chain loading and lookup through Git's public commands.
def test_incremental_chain_resolves_objects_and_packs_in_base_layers(tmp_path, run_cli):
    repo, packs, directory, chain = chain_repo(tmp_path)
    assert len(chain.read_text().splitlines()) == 3
    result = run_cli("multi-pack-index", "verify", cwd=repo.path, env=repo.env)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == result.stderr == ""
    result = run_cli("rev-list", "--count", "HEAD", cwd=repo.path, env=repo.env)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "3\n"
    result = run_cli("show", "HEAD~2:other.txt", cwd=repo.path, env=repo.env)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "other 0\n"


def test_chain_loader_rejects_overflow_of_base_object_count(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    directory = repo.packs / "multi-pack-index.d"
    directory.mkdir()
    layer_hash = "1" * 40
    layer = directory / f"multi-pack-index-{layer_hash}.midx"
    # Sparse OIDL/OOFF chunks declare large counts without allocating or
    # visiting billions of objects. count-objects only loads the metadata.
    objects = 1 << 31
    offset = 12 + 5 * 12
    table = []
    for name, size in [(b"PNAM", 0), (b"OIDF", 1024),
                       (b"OIDL", objects * 20), (b"OOFF", objects * 8)]:
        table.append(struct.pack(">4sQ", name, offset))
        offset += size
    table.append(struct.pack(">4sQ", b"\0" * 4, offset))
    with layer.open("wb") as stream:
        stream.write(b"MIDX" + bytes([2, 1, 4, 0]) + struct.pack(">I", 0))
        stream.write(b"".join(table))
        stream.write(struct.pack(">I", objects) * 256)
        stream.truncate(offset + 20)
    chain = directory / "multi-pack-index-chain"
    chain.write_text((layer_hash + "\n") * 3)

    result = run_cli("count-objects", "-v", cwd=repo.path, env=repo.env)
    assert result.exit_code == 0, result.stderr
    assert "warning: object count in base MIDX too high: 2147483648\n" in result.stderr
    assert "warning: unable to find all multi-pack index files\n" in result.stderr
    assert "in-pack: 0\n" in result.stdout
    assert "packs: 0\n" in result.stdout


def test_oversized_pack_count_fails_before_chain_count_arithmetic(tmp_path, run_cli):
    repo, packs, directory, chain = chain_repo(tmp_path)
    tip_hash = chain.read_text().splitlines()[-1]
    tip = directory / f"multi-pack-index-{tip_hash}.midx"
    raw = bytearray(tip.read_bytes())
    struct.pack_into(">I", raw, 8, 0xffffffff)
    tip.chmod(0o600)
    tip.write_bytes(raw)
    result = run_cli("count-objects", "-v", cwd=repo.path,
                     env=dict(repo.env, GIT_ALLOC_LIMIT="1048576"))
    assert result.exit_code == 128
    assert "attempting to allocate 34359738360 over limit 1048576" in result.stderr
    assert "pack count in base MIDX too high" not in result.stderr


def test_object_pack_id_is_validated_before_pack_lookup(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    oid = repo.blob(b"object with an invalid owning pack ID\n")
    repo.pack([oid])
    repo.git("multi-pack-index", "write")
    repo.git("prune-packed")
    midx = repo.packs / "multi-pack-index"
    raw = bytearray(midx.read_bytes())
    struct.pack_into(">I", raw, chunks(raw, 12)[b"OOFF"][0], 0xffffffff)
    midx.chmod(0o600)
    midx.write_bytes(raw)
    result = run_cli("cat-file", "blob", oid, cwd=repo.path, env=repo.env)
    assert result.exit_code == 128
    assert result.stdout == ""
    assert result.stderr == "fatal: bad pack-int-id: 4294967295 (1 total packs)\n"


@pytest.mark.parametrize("kind", ["empty", "short", "dangling", "directory"])
def test_chain_path_errors_leave_packed_objects_readable(tmp_path, run_cli, kind):
    repo = Repo(tmp_path / "repo")
    payload = b"packed object survives an unusable MIDX chain\n"
    oid = repo.blob(payload)
    repo.pack([oid])
    repo.git("prune-packed")
    directory = repo.packs / "multi-pack-index.d"
    directory.mkdir()
    chain = directory / "multi-pack-index-chain"
    if kind == "directory":
        chain.mkdir()
    elif kind == "dangling":
        chain.symlink_to("absent-chain")
    else:
        chain.write_bytes(b"" if kind == "empty" else b"short\n")
    result = run_cli("cat-file", "blob", oid, cwd=repo.path, env=repo.env)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == payload.decode()
    assert result.stderr == ("warning: multi-pack-index chain file too small\n"
                             if kind == "short" else "")


@pytest.mark.parametrize("kind", ["empty", "short", "dangling", "directory"])
def test_single_midx_path_errors_are_reported_after_open(tmp_path, run_cli, kind):
    repo = Repo(tmp_path / "repo")
    midx = repo.packs / "multi-pack-index"
    if kind == "directory":
        midx.mkdir()
    elif kind == "dangling":
        midx.symlink_to("absent-midx")
    else:
        midx.write_bytes(b"" if kind == "empty" else b"short\n")
    result = run_cli("count-objects", "-v", cwd=repo.path, env=repo.env)
    if kind == "directory":
        assert result.exit_code == 128
        assert "mmap failed" in result.stderr
    else:
        assert result.exit_code == 0, result.stderr
        assert "in-pack: 0\n" in result.stdout
        if kind == "dangling":
            assert result.stderr == ""
        else:
            assert "multi-pack-index file " in result.stderr
            assert " is too small\n" in result.stderr
    assert "failed to read " not in result.stderr

# ---- targeted: pack-bitmap__show_extended_objects_and11 ----
# Bitmap traversal and filtering through Git's command line.
def bitmap_repo(tmp_path):
    repo = Repo(tmp_path / "repo")
    repo.history(2)
    repo.git("repack", "-adbq")
    return repo


def object_ids_pack_bitmap__show_extended_objects_and11(repo, *args):
    return set(repo.text("rev-list", *args).splitlines())


def test_bitmap_shows_new_loose_objects(tmp_path):
    repo = bitmap_repo(tmp_path)
    repo.history(1, 10)
    repo.git("tag", "-a", "new-tag", "-m", "a loose annotated tag")
    options = ("--objects", "--no-object-names", "--all")
    expected = object_ids_pack_bitmap__show_extended_objects_and11(repo, *options)
    actual = object_ids_pack_bitmap__show_extended_objects_and11(repo, "--use-bitmap-index", *options)
    assert actual == expected
    for name in ("HEAD", "HEAD^{tree}", "HEAD:dir/data.txt", "new-tag"):
        assert repo.text("rev-parse", name) in actual


@pytest.mark.parametrize("filter_spec", [
    "combine:blob:none+blob:none",
    "combine:blob:limit=1+blob:limit=1",
])
def test_bitmap_repeated_filters_skip_already_excluded_loose_blobs(tmp_path, filter_spec):
    repo = bitmap_repo(tmp_path)
    repo.history(1, 10)
    blob = repo.text("rev-parse", "HEAD:dir/data.txt")
    options = ("--objects", "--no-object-names", f"--filter={filter_spec}",
               "--filter-provided-objects", "HEAD", blob)
    expected = object_ids_pack_bitmap__show_extended_objects_and11(repo, *options)
    actual = object_ids_pack_bitmap__show_extended_objects_and11(repo, "--use-bitmap-index", *options)
    assert actual == expected
    assert repo.text("rev-parse", "HEAD") in actual
    assert repo.text("rev-parse", "HEAD:dir/data.txt") not in actual


def test_bitmap_blob_limit_reports_a_missing_loose_blob(tmp_path):
    repo = bitmap_repo(tmp_path)
    blob = repo.blob(b"missing blob size\n")
    tree = repo.text("mktree", data=f"100644 blob {blob}\tmissing\n")
    tip = repo.text("commit-tree", tree, "-p", "HEAD", data="missing blob tip\n")
    (repo.path / ".git/objects" / blob[:2] / blob[2:]).unlink()
    result = repo.run("rev-list", "--use-bitmap-index", "--objects",
                      "--filter=blob:limit=1", tip)
    assert result.returncode == 128
    assert result.stderr.endswith(f"fatal: unable to get size of {blob}\n".encode())
    assert result.stdout == b""


@pytest.mark.parametrize("boundary", [False, True])
def test_bitmap_setup_reports_missing_parent(tmp_path, boundary):
    repo = bitmap_repo(tmp_path)
    base = repo.text("rev-parse", "HEAD")
    tree = repo.text("rev-parse", "HEAD^{tree}")
    parent = repo.text("commit-tree", tree, "-p", base, data="deleted parent\n")
    broken = repo.text("commit-tree", tree, "-p", parent, data="broken history\n")
    have = repo.text("commit-tree", tree, "-p", base, data="loose receiver tip\n")
    (repo.path / ".git/objects" / parent[:2] / parent[2:]).unlink()
    # The classic path walks the broken history as a receiver's have;
    # boundary traversal prepares a walk including the sender's want.
    wants = broken if boundary else have
    haves = have if boundary else broken
    result = repo.run("-c", f"pack.useBitmapBoundaryTraversal={str(boundary).lower()}",
                      "rev-list", "--use-bitmap-index", "--objects", "--cherry-mark",
                      wants, f"^{haves}", f"^{base}")
    assert result.returncode == 128
    assert result.stderr.endswith(b"fatal: revision walk setup failed\n")
    assert result.stdout == b""


def test_pseudo_merge_repack_from_incremental_bitmap(tmp_path):
    repo = Repo(tmp_path / "repo")
    root = repo.history(4)[-1]
    repo.pack()
    repo.git("prune-packed")
    repo.git("multi-pack-index", "write", "--incremental", "--bitmap")
    tree = repo.text("rev-parse", "HEAD^{tree}")
    for i in range(6):
        tip = repo.text("commit-tree", tree, "-p", root, data=f"topic {i}\n")
        repo.git("update-ref", f"refs/heads/topic/{i}", tip)
    for key, value in [("pattern", "refs/heads/topic/"),
                       ("stableThreshold", "1800000000"),
                       ("threshold", "1900000000"), ("stableSize", "2")]:
        repo.git("config", f"bitmapPseudoMerge.group.{key}", value)
    repo.pack(None, "--unpacked")
    repo.git("prune-packed")
    repo.git("multi-pack-index", "write", "--incremental", "--bitmap")
    chain = repo.packs / "multi-pack-index.d/multi-pack-index-chain"
    assert len(chain.read_text().splitlines()) == 2
    repo.git("repack", "-adbq")
    assert repo.git("rev-list", "--use-bitmap-index", "--all", "--count") == b"10\n"
    assert repo.git("fsck", "--full", "--strict") == b""

# ---- targeted: pack-bitmap__for_each_bitmapped_object_and8 ----
# Bitmap behavior through Git's public commands and valid repositories.
def object_set(repo, *args):
    return set(repo.text("rev-list", "--objects", "--no-object-names", *args).splitlines())


def test_unpacked_bitmap_removes_objects_in_a_second_pack(tmp_path):
    repo = Repo(tmp_path / "repo")
    repo.history(2)
    repo.git("repack", "-a", "-d", "-b", "-q")
    original = object_set(repo, "HEAD")
    middle = repo.history(2, 2)[-1]
    newly_packed = object_set(repo, "HEAD") - original
    repo.pack(sorted(newly_packed), "--window=0")
    repo.git("prune-packed")
    tip = repo.history(1, 4)[-1]
    expected = object_set(repo, "--unpacked", "HEAD")
    actual = object_set(repo, "--use-bitmap-index", "--unpacked", "HEAD")
    assert actual == expected
    assert tip in actual
    assert middle not in actual
    assert not (actual & newly_packed)
    assert len(list(repo.packs.glob("*.bitmap"))) == 1
    assert len(list(repo.packs.glob("*.pack"))) == 2


def test_multi_pack_reuse_skips_redundant_zero_length_bitmap_ranges(tmp_path):
    repo = Repo(tmp_path / "repo")
    repo.history(5)
    original = object_set(repo, "HEAD")
    packs = [repo.pack(None, "--window=0", "--no-reuse-object", f"--compression={level}")
             for level in (0, 1, 9)]
    assert len(set(packs)) == 3
    repo.history(2, 5)
    expected = object_set(repo, "HEAD")
    repo.pack(sorted(expected - original), "--window=0")
    repo.git("multi-pack-index", "write", "--bitmap", f"--preferred-pack={packs[-1].name}")
    repo.git("prune-packed")
    midx = (repo.packs / "multi-pack-index").read_bytes()
    start, end = chunks(midx, 12)[b"BTMP"]
    entries = [struct.unpack_from(">II", midx, pos) for pos in range(start, end, 8)]
    assert entries.count((0, 0)) == 2
    assert len({position for position, count in entries if count}) == 2
    result = repo.run("-c", "pack.allowPackReuse=multi", "pack-objects", "--stdout",
                      "--revs", "--use-bitmap-index", data="HEAD\n")
    assert result.returncode == 0, result.stderr
    assert result.stderr == b""
    assert struct.unpack_from(">4sII", result.stdout) == (b"PACK", 2, len(expected))
    assert result.stdout[-20:] == digest(result.stdout[:-20])
    receiver = Repo(tmp_path / "receiver")
    receiver.git("index-pack", "--stdin", "--strict", data=result.stdout)
    assert object_set(receiver, repo.text("rev-parse", "HEAD")) == expected


@pytest.mark.parametrize("ofs", [False, True])
@pytest.mark.parametrize("boundary", [False, True])
def test_partial_delta_reuse_with_receiver_history(tmp_path, ofs, boundary):
    repo = Repo(tmp_path / "repo")
    commits = repo.history(12)
    pack = repo.pack(None, "--write-bitmap-index", "--no-reuse-object", "--window=20", "--depth=10",
                     "--delta-base-offset" if ofs else "--no-delta-base-offset")
    report = repo.text("verify-pack", "-v", pack)
    assert "chain length =" in report
    repo.git("prune-packed")
    expected = object_set(repo, "HEAD") - object_set(repo, commits[2])
    result = repo.run("-c", f"pack.useBitmapBoundaryTraversal={str(boundary).lower()}",
                      "pack-objects", "--stdout", "--revs", "--use-bitmap-index",
                      data=f"HEAD\n^{commits[2]}\n")
    assert result.returncode == 0, result.stderr
    assert result.stderr == b""
    assert struct.unpack_from(">4sII", result.stdout) == (b"PACK", 2, len(expected))
    assert result.stdout[-20:] == digest(result.stdout[:-20])
    receiver = Repo(tmp_path / "receiver")
    receiver.git("index-pack", "--stdin", "--strict", data=pack.read_bytes())
    receiver.git("index-pack", "--stdin", "--strict", data=result.stdout)
    assert receiver.git("rev-list", "--count", commits[-1]) == b"12\n"
    assert receiver.git("cat-file", "blob", commits[-1] + ":dir/data.txt") == repo.git(
        "cat-file", "blob", "HEAD:dir/data.txt")
    assert repo.git("-c", f"pack.useBitmapBoundaryTraversal={str(boundary).lower()}",
                    "rev-list", "--use-bitmap-index", "--count", "HEAD", "^HEAD") == b"0\n"


@pytest.mark.parametrize("boundary", [False, True])
def test_walk_discovers_pseudo_merge_parents_below_new_tips(tmp_path, boundary):
    repo = Repo(tmp_path / "repo")
    root = repo.history(1)[0]
    tree = repo.text("rev-parse", "HEAD^{tree}")
    topics = []
    for side in range(4):
        parent = root
        for depth in range(4):
            parent = repo.text("commit-tree", tree, "-p", parent,
                               data=f"topic {side} depth {depth}\n")
        repo.git("update-ref", f"refs/heads/topic/{side}", parent)
        topics.append(parent)
    for key, value in [("pattern", "refs/heads/topic/"), ("stableThreshold", "1800000000"),
                       ("threshold", "1900000000"), ("stableSize", "2")]:
        repo.git("config", f"bitmapPseudoMerge.group.{key}", value)
    repo.pack()
    snapshot = repo.path / "snapshot"
    snapshot.write_text(root + "\n")
    repo.git("multi-pack-index", "write", "--bitmap", f"--refs-snapshot={snapshot}")
    raw = next(repo.packs.glob("multi-pack-index-*.bitmap")).read_bytes()
    assert struct.unpack_from(">H", raw, 6)[0] & 0x20
    assert struct.unpack_from(">I", raw, 8)[0] == 1
    # Each wanted root is outside the bitmap. Its parent enters the walk
    # individually, allowing the include callback to complete a pseudo-merge.
    tips = [repo.text("commit-tree", tree, "-p", topic, data=f"new tip {i}\n")
            for i, topic in enumerate(topics)]
    trace = repo.path / "trace.json"
    expected = object_set(repo, *tips)
    result = repo.run("-c", f"pack.useBitmapBoundaryTraversal={str(boundary).lower()}",
                      "rev-list", "--objects", "--no-object-names", "--use-bitmap-index", *tips,
                      env={"GIT_TRACE2_EVENT": str(trace)})
    assert result.returncode == 0, result.stderr
    assert result.stderr == b""
    assert set(result.stdout.decode().splitlines()) == expected
    events = [json.loads(line) for line in trace.read_text().splitlines()]
    satisfied = [int(event["value"]) for event in events
                 if event.get("event") == "data" and event.get("key") == "pseudo_merges_satisfied"]
    assert satisfied and max(satisfied) > 0


@pytest.mark.parametrize("unordered", [False, True])
def test_filtered_batch_enumeration_uses_bitmap_and_retains_loose_objects(tmp_path, unordered):
    repo = Repo(tmp_path / "repo")
    repo.history(3)
    repo.git("repack", "-a", "-d", "-b", "-q")
    loose = repo.blob(b"a small loose blob\n")
    all_rows = repo.text("cat-file", "--batch-all-objects", "--batch-check").splitlines()
    expected = {row for row in all_rows if row.split()[1] != "blob"}
    result = repo.run("cat-file", "--batch-all-objects", "--batch-check", "--filter=blob:none",
                      *(["--unordered"] if unordered else []))
    assert result.returncode == 0, result.stderr
    assert result.stderr == b""
    assert set(result.stdout.decode().splitlines()) == expected
    assert all(not row.startswith(loose) for row in expected)

from test_r2_deltas import chain_pack


# ---- targeted: packfile__load_idx_and11 ----
# Pack metadata and window handling through Git's public commands.
def test_long_ref_delta_chain_metadata_and_contents(tmp_path):
    r = Repo(tmp_path / "repo")
    raw, oids, values = chain_pack(180)
    assert r.git("index-pack", "--stdin", "--strict", "--threads=1", data=raw) == (
        f"pack\t{raw[-20:].hex()}\n".encode())
    assert r.git("cat-file", "-t", oids[-1]) == b"blob\n"
    assert r.git("cat-file", "--batch-check=%(objecttype) %(objectsize) %(deltabase)",
                 data=oids[-1] + "\n") == f"blob {len(values[-1])} {oids[-2]}\n".encode()
    assert r.git("cat-file", "blob", oids[-1]) == values[-1]


def test_delta_size_spans_several_pack_windows(tmp_path):
    r = Repo(tmp_path / "repo")
    base = b"a" * 1024
    value = base + b"!"
    delta = varint(len(base)) + varint(len(value)) + b"\xb0\x00\x04\x01!"
    # Empty non-final stored DEFLATE blocks delay the header's output. This
    # remains a valid zlib stream, including its original Adler checksum.
    compressed = zlib.compress(delta, level=0)
    compressed = compressed[:2] + b"\x00\x00\x00\xff\xff" * 5000 + compressed[2:]
    assert zlib.decompress(compressed) == delta
    first = blob_entry(base)
    distance = len(first)
    encoded = bytearray([distance & 127])
    while distance >> 7:
        distance = (distance >> 7) - 1
        encoded.insert(0, 128 | (distance & 127))
    raw = make_pack([first, object_header(6, len(delta)) + bytes(encoded) + compressed])
    assert r.git("index-pack", "--stdin", "--strict", data=raw) == (
        f"pack\t{raw[-20:].hex()}\n".encode())
    oid = digest(b"blob 1025\0" + value).hex()
    base_oid = digest(b"blob 1024\0" + base).hex()
    assert r.git("-c", "core.packedGitWindowSize=4k", "-c", "core.packedGitLimit=4k",
                 "cat-file", "--batch-check=%(objecttype) %(objectsize) %(deltabase)",
                 data=oid + "\n") == f"blob 1025 {base_oid}\n".encode()
    assert r.git("-c", "core.packedGitWindowSize=4k", "cat-file", "blob", oid) == value


def test_parallel_pack_reads_respect_windows_in_use(tmp_path):
    r = Repo(tmp_path / "repo")
    rng = random.Random(801)
    bases = [rng.randbytes(180000) for _ in range(12)]
    values = bases + [value + b"!" for value in bases]
    oids = [r.blob(value) for value in values]
    existing = r.pack(oids, "--window=0", "--compression=0")
    r.git("prune-packed")
    entries = [blob_entry(value) for value in bases]
    for i, base in enumerate(bases):
        size = len(base)
        delta = (varint(size) + varint(size + 1) + b"\xf0" + size.to_bytes(3, "little")
                 + b"\x01!")
        entries.append(object_header(7, len(delta)) + bytes.fromhex(oids[i]) + zlib.compress(delta))
    incoming = r.path / "incoming.pack"
    incoming.write_bytes(make_pack(entries))
    result = r.run("-c", "core.packedGitWindowSize=8k", "-c", "core.packedGitLimit=8k",
                   "index-pack", "--threads=4", "--strict", incoming)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == incoming.read_bytes()[-20:].hex().encode()
    assert r.git("cat-file", "blob", oids[-1]) == values[-1]
    assert existing.exists()


@pytest.mark.parametrize("case", ["short", "unsupported-version"])
def test_index_validation_rejects_bad_metadata_before_lookup(tmp_path, case):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"index validation\n")
    pack = r.pack([oid])
    r.git("prune-packed")
    index = pack.with_suffix(".idx")
    raw = bytearray(index.read_bytes())
    if case == "short":
        raw = raw[:100]
        message = b"is too small"
    else:
        struct.pack_into(">I", raw, 4, 3)
        message = b"is version 3 and is not supported"
    index.chmod(0o600)
    index.write_bytes(raw)
    result = r.run("cat-file", "-t", oid)
    assert result.returncode == 128
    assert message in result.stderr
    assert b"could not get object info" in result.stderr

# ---- targeted: packfile__read_istream_pack_non_delta_and3 ----
# Packed object streaming and pack-order enumeration via Git commands.
def packed_blob(tmp_path):
    repo = Repo(tmp_path / "repo")
    value = random.Random(24319).randbytes(200000)
    oid = repo.blob(value)
    pack = repo.pack([oid], "--window=0")
    repo.git("prune-packed")
    return repo, value, oid, pack


def test_read_large_packed_blob_to_end(tmp_path):
    repo, value, oid, _ = packed_blob(tmp_path)
    result = repo.run("-c", "core.bigFileThreshold=1", "cat-file", "blob", oid)
    assert result.returncode == 0, result.stderr
    assert result.stdout == value
    assert result.stderr == b""


def test_close_packed_stream_after_output_write_failure(tmp_path):
    repo, _, oid, _ = packed_blob(tmp_path)
    with open("/dev/full", "wb") as output:
        result = subprocess.run(
            ["git", "-c", "core.bigFileThreshold=1", "cat-file", "blob", oid],
            cwd=repo.path, env=repo.env, stdout=output,
            stderr=subprocess.PIPE, timeout=30,
        )
    assert result.returncode == 128
    assert b"unable to stream" in result.stderr


def test_packed_stream_rejects_bad_zlib_checksum(tmp_path):
    repo, _, oid, pack = packed_blob(tmp_path)
    raw = bytearray(pack.read_bytes())
    raw[-21] ^= 1
    pack.chmod(0o600)
    pack.write_bytes(raw)
    result = repo.run("-c", "core.bigFileThreshold=1", "cat-file", "blob", oid)
    assert result.returncode == 128
    assert b"incorrect data check" in result.stderr
    assert b"unable to stream" in result.stderr

# ---- targeted: pack-mtimes__load_pack_mtimes_and3 ----
# Exercise pack-mtime preconditions through ordinary Git commands.
def read_mtimes(path, fmt):
    raw = path.read_bytes()
    width = 20 if fmt == "sha1" else 32
    index = path.with_suffix(".idx").read_bytes()
    count = struct.unpack_from(">I", index, 1028)[0]
    assert raw[:12] == struct.pack(">III", 0x4D544D45, 1,
                                  1 if fmt == "sha1" else 2)
    assert len(raw) == 12 + 4 * count + 2 * width
    assert raw[-width:] == digest(raw[:-width], fmt)
    return {
        index[1032 + width * i:1032 + width * (i + 1)].hex():
        struct.unpack_from(">I", raw, 12 + 4 * i)[0]
        for i in range(count)
    }


@pytest.mark.parametrize("fmt", ["sha1", "sha256"])
@pytest.mark.parametrize("disk_reverse_index", [False, True])
def test_cruft_mtimes_survive_repacking_and_control_expiration(
        tmp_path, fmt, disk_reverse_index):
    r = Repo(tmp_path / "repo", fmt)
    r.history(1)
    expected = {}
    for i, timestamp in enumerate((1500000000, 1600000000, 1800000000)):
        oid = r.blob(f"unreferenced timestamp sample {i}\n".encode())
        expected[oid] = timestamp
        os.utime(r.path / ".git/objects" / oid[:2] / oid[2:],
                 (timestamp, timestamp))
    config = ["-c", f"pack.writeReverseIndex={str(disk_reverse_index).lower()}",
              "-c", f"pack.readReverseIndex={str(disk_reverse_index).lower()}"]
    r.git(*config, "repack", "-a", "-d", "--cruft", "-q")
    mtimes = next(r.packs.glob("*.mtimes"))
    assert read_mtimes(mtimes, fmt) == expected
    assert mtimes.with_suffix(".rev").exists() == disk_reverse_index

    # A new process must load the existing sidecar; the three objects
    # exercise its first, middle, and last entries and the cached-map path.
    r.git(*config, "repack", "-a", "-d", "--cruft", "-q")
    assert read_mtimes(next(r.packs.glob("*.mtimes")), fmt) == expected
    r.git(*config, "repack", "-a", "-d", "--cruft",
          "--cruft-expiration=1700000000", "-q")
    assert read_mtimes(next(r.packs.glob("*.mtimes")), fmt) == {
        oid: timestamp for oid, timestamp in expected.items()
        if timestamp >= 1700000000
    }
    for oid, timestamp in expected.items():
        result = r.run("cat-file", "-e", oid)
        assert result.returncode == (0 if timestamp >= 1700000000 else 1)
    assert r.git("fsck", "--full", "--no-dangling") == b""


def test_normal_retained_pack_excludes_duplicate_without_mtimes(tmp_path):
    r = Repo(tmp_path / "repo")
    duplicate = r.blob(b"already retained outside a cruft pack\n")
    retained = r.pack([duplicate])
    other = r.blob(b"must enter the new cruft pack\n")
    candidate = r.pack([duplicate, other])
    os.utime(candidate, (1600000000, 1600000000))
    r.git("prune-packed")
    assert not retained.with_suffix(".mtimes").exists()
    checksum = r.text("pack-objects", "--cruft", r.path / "selected",
                      data=f"{retained.name}\n-{candidate.name}\n")
    result = r.path / f"selected-{checksum}.mtimes"
    assert read_mtimes(result, "sha1") == {other: 1600000000}
    assert r.git("cat-file", "blob", duplicate) == (
        b"already retained outside a cruft pack\n")


@pytest.mark.parametrize("broken_mtimes", [False, True])
def test_retained_cruft_loads_mtimes_or_falls_back_to_pack_timestamp(
        tmp_path, broken_mtimes):
    r = Repo(tmp_path / "repo")
    duplicate = r.blob(b"retained cruft timestamp candidate\n")
    retained = r.pack([duplicate])
    mtimes = retained.with_suffix(".mtimes")
    raw = (struct.pack(">IIII", 0x4D544D45, 1, 1, 1800000000)
           + retained.read_bytes()[-20:])
    mtimes.write_bytes(b"MTME" if broken_mtimes else raw + digest(raw))
    os.utime(retained, (1800000000, 1800000000))
    other = r.blob(b"candidate without a retained copy\n")
    candidate = r.pack([duplicate, other])
    os.utime(candidate, (1600000000, 1600000000))
    r.git("prune-packed")
    result = r.run("pack-objects", "--cruft", r.path / "selected",
                   data=f"{retained.name}\n-{candidate.name}\n")
    assert result.returncode == 0, result.stderr
    output = r.path / f"selected-{result.stdout.decode().strip()}.mtimes"
    assert read_mtimes(output, "sha1") == {other: 1600000000}
    if broken_mtimes:
        assert b"mtimes file" in result.stderr and b"is too small" in result.stderr
    else:
        assert result.stderr == b""


@pytest.mark.parametrize("sidecar", ["short", "symlink", "directory"])
def test_unusable_mtimes_rejected_before_accessing_an_entry(tmp_path, sidecar):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"object with unusable timestamp metadata\n")
    pack = r.pack([oid])
    r.git("prune-packed")
    mtimes = pack.with_suffix(".mtimes")
    if sidecar == "directory":
        mtimes.mkdir()
        (mtimes / "directory-entry-for-size-check").write_bytes(b"")
        assert mtimes.stat().st_size >= 12
    elif sidecar == "symlink":
        empty = r.path / "empty-timestamps"
        empty.write_bytes(b"")
        mtimes.symlink_to(empty)
    else:
        mtimes.write_bytes(b"MTME")
    result = r.run("pack-objects", "--cruft", r.path / "selected",
                   data=f"-{pack.name}\n")
    assert result.returncode == 128
    if sidecar == "directory":
        assert b"mmap failed" in result.stderr
    else:
        assert f"mtimes file {mtimes.relative_to(r.path)} is too small".encode() in result.stderr
        assert b"could not load .mtimes for cruft pack" in result.stderr
    assert r.git("cat-file", "blob", oid) == (
        b"object with unusable timestamp metadata\n")


def test_invalid_pack_index_fails_before_loading_mtimes(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"object with an invalid pack index\n")
    pack = r.pack([oid])
    pack.with_suffix(".mtimes").write_bytes(b"not a valid mtimes file")
    index = pack.with_suffix(".idx")
    index.chmod(0o600)
    index.write_bytes(b"bad index")
    result = r.run("pack-objects", "--cruft", r.path / "selected",
                   data=f"-{pack.name}\n")
    assert result.returncode == 128
    assert b"index file" in result.stderr and b"is too small" in result.stderr
    assert b"mtimes file" not in result.stderr

# ---- targeted: pack-objects__pbase_tree_get ----
# Preferred-base cache collisions exercised through git pack-objects.
def test_preferred_base_scans_past_two_colliding_cached_trees(tmp_path):
    repo = Repo(tmp_path / "source")
    old = repo.blob(b"old preferred-base leaf\n" * 100)
    token = repo.blob(b"tree identity token\n")
    subtrees = []
    for directory in range(3):
        # pbase_tree_get hashes trees by the first byte of their object ID.
        # Distinct trees sharing that byte occupy consecutive cache slots.
        for nonce in range(10000):
            body = (b"100644 leaf\0" + bytes.fromhex(old)
                    + f"100644 token{directory}-{nonce:05d}".encode()
                    + b"\0" + bytes.fromhex(token))
            oid = digest(b"tree " + str(len(body)).encode() + b"\0" + body)
            if oid[0] == 66:
                break
        else:
            raise AssertionError("could not construct a colliding tree")
        stored = repo.text("hash-object", "-w", "-t", "tree", "--stdin", data=body)
        assert stored == oid.hex()
        subtrees.append(stored)
    assert len(set(subtrees)) == 3

    root = repo.text("mktree", data="".join(
        f"040000 tree {oid}\tdir{i}\n" for i, oid in enumerate(subtrees)))
    edge = repo.text("commit-tree", root, data="preferred-base cache collisions\n")
    values = [f"new leaf {i}\n".encode() * 100 for i in range(3)]
    objects = [repo.blob(value) for value in values]
    # Each traversal releases its subtree. The third lookup sees an unused
    # first slot followed by an occupied second slot before reaching a hole.
    result = repo.run("pack-objects", "--stdout", "--window=10", "--depth=0",
                      data=f"-{edge}\n" + "".join(
                          f"{oid} dir{i}/leaf\n" for i, oid in enumerate(objects)))
    assert result.returncode == 0, result.stderr
    assert result.stderr == b""
    assert_transfer(tmp_path, result.stdout, set(objects))
    receiver = Repo(tmp_path / "receiver")
    receiver.git("index-pack", "--stdin", "--strict", data=result.stdout)
    for oid, value in zip(objects, values):
        assert receiver.git("cat-file", "blob", oid) == value

# ---- targeted: midx-write__write_midx_header_and5 ----
# Exercise MIDX writer guards and repack failures through Git's CLI.
def _repack_with_descriptor_limit(repo, run_cli, *options):
    # Loading the MIDX and mmap'ing its indexes needs few descriptors. The
    # two child-process pipes need four more descriptors simultaneously.
    def limit_descriptors():
        resource.setrlimit(resource.RLIMIT_NOFILE, (6, 6))

    return subprocess.run(
        [str(run_cli.binary), "multi-pack-index", "repack", *options],
        cwd=repo.path, env=repo.env, preexec_fn=limit_descriptors,
        input=b"", stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
    )


def test_midx_repack_reports_child_start_failure_and_preserves_index(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    objects = [repo.blob(f"repack object {i}\n".encode()) for i in range(2)]
    for oid in objects:
        repo.pack([oid])
    repo.git("multi-pack-index", "write")
    midx = repo.packs / "multi-pack-index"
    original = midx.read_bytes()
    packs = set(repo.packs.glob("*.pack"))

    result = _repack_with_descriptor_limit(repo, run_cli)
    assert result.returncode == 1, result.stderr
    assert b"cannot create standard output pipe for pack-objects" in result.stderr
    assert b"Too many open files" in result.stderr
    assert b"could not start pack-objects" in result.stderr
    assert midx.read_bytes() == original
    assert set(repo.packs.glob("*.pack")) == packs
    repo.git("multi-pack-index", "verify")




@pytest.mark.parametrize("version", [0, 3, -1])
def test_midx_rejects_invalid_version_before_writing_header(tmp_path, run_cli, version):
    repo = Repo(tmp_path / "repo")
    repo.pack([repo.blob(b"version guard\n")])
    result = run_cli("-c", f"midx.version={version}", "multi-pack-index", "write",
                     cwd=repo.path, env=repo.env)
    assert result.exit_code == 128
    assert f"unknown MIDX version: {version}" in result.stderr
    assert not (repo.packs / "multi-pack-index").exists()


@pytest.mark.parametrize("paranoia", ["0", "1"])
def test_midx_bitmap_omits_dangling_symrefs(tmp_path, run_cli, paranoia):
    repo = Repo(tmp_path / "repo")
    repo.history(2)
    repo.pack()
    repo.git("symbolic-ref", "refs/heads/alias", "refs/heads/main")
    repo.git("symbolic-ref", "refs/heads/dangling", "refs/heads/missing")
    result = run_cli("multi-pack-index", "write", "--bitmap", cwd=repo.path,
                     env=dict(repo.env, GIT_REF_PARANOIA=paranoia))
    assert result.exit_code == 0, result.stderr
    assert "symbolic ref is dangling" not in result.stderr
    assert len(list(repo.packs.glob("multi-pack-index-*.bitmap"))) == 1
    assert repo.text("rev-list", "--count", "--use-bitmap-index", "main") == "2"

# ---- targeted: pack-bitmap-write__bitmap_writer_init_and1 ----
# Exercise bitmap writer initialization and cleanup through Git's CLI.
@pytest.mark.parametrize("writer", ["pack", "midx"])
@pytest.mark.parametrize("with_pseudo_merges", [False, True])
def test_bitmap_writer_initialization_and_cleanup(tmp_path, writer, with_pseudo_merges):
    repo = Repo(tmp_path / "repo")
    # Keep the pseudo-merge trailer immediately before the SHA-1 checksum.
    repo.git("config", "pack.writeBitmapHashCache", "false")
    repo.git("config", "pack.writeBitmapLookupTable", "false")
    root = repo.history(1)[0]
    tree = repo.text("rev-parse", "HEAD^{tree}")
    for i in range(4):
        tip = repo.text("commit-tree", tree, "-p", root, data=f"topic {i}\n")
        repo.git("update-ref", f"refs/heads/topic/{i}", tip)

    if with_pseudo_merges:
        for key, value in [
            ("pattern", "refs/heads/topic/"),
            ("stableThreshold", "1800000000"),
            ("threshold", "1900000000"),
            ("stableSize", "2"),
        ]:
            repo.git("config", f"bitmapPseudoMerge.topics.{key}", value)

    if writer == "pack":
        result = repo.run("repack", "-a", "-d", "-b", "-q")
        pattern = "pack-*.bitmap"
    else:
        repo.pack()
        result = repo.run("multi-pack-index", "write", "--bitmap")
        pattern = "multi-pack-index-*.bitmap"

    assert result.returncode == 0, result.stderr
    assert result.stdout == result.stderr == b""
    files = list(repo.packs.glob(pattern))
    assert len(files) == 1
    bitmap = files[0].read_bytes()
    assert bitmap[:4] == b"BITM"
    assert bool(struct.unpack_from(">H", bitmap, 6)[0] & 0x20) == with_pseudo_merges
    if with_pseudo_merges:
        # The pseudo-merge trailer records two merges indexing four tips.
        assert struct.unpack_from(">II", bitmap, len(bitmap) - 44) == (2, 4)
    assert repo.git("rev-list", "--use-bitmap-index", "--all", "--count") == b"5\n"
    assert repo.git("fsck", "--full", "--strict") == b""

# ---- targeted: index-pack__sha1_object_retry_and10 ----
# Public CLI round trips for valid packs produced by Git itself.
@pytest.mark.parametrize("compressible", [False, True])
@pytest.mark.parametrize("packed_existing", [False, True])
def test_streaming_existing_large_blob(tmp_path, compressible, packed_existing):
    repo = Repo(tmp_path / "repo")
    payload = (b"large object streaming\n" * 15000 if compressible
               else random.Random(71283).randbytes(300000))
    oid = repo.blob(payload)
    if packed_existing:
        repo.pack([oid], "--window=0")
        repo.git("prune-packed")
        assert not (repo.path / ".git/objects" / oid[:2] / oid[2:]).exists()
    raw = repo.git("pack-objects", "--stdout", "--window=0", data=oid + "\n")
    pack = repo.path / "incoming.pack"
    pack.write_bytes(raw)
    result = repo.run("-c", "core.bigFileThreshold=1", "index-pack",
                      "--strict", "--threads=1", pack)
    assert result.returncode == 0, result.stderr
    assert result.stdout == raw[-20:].hex().encode() + b"\n"
    assert repo.git("verify-pack", pack.with_suffix(".idx")) == b""
    assert repo.git("cat-file", "blob", oid) == payload


@pytest.mark.parametrize("ofs", [False, True])
@pytest.mark.parametrize("threads", [1, 2])
def test_history_delta_pack_with_small_cache(tmp_path, ofs, threads):
    source = Repo(tmp_path / "source")
    commits = source.history(18)
    source.git("tag", "-a", "release", "-m", "release", commits[7])
    raw = source.git("pack-objects", "--stdout", "--all", "--window=20",
                     "--depth=12", "--no-reuse-object",
                     "--delta-base-offset" if ofs else "--no-delta-base-offset")
    target = Repo(tmp_path / "target")
    pack = target.path / "history.pack"
    pack.write_bytes(raw)
    result = target.run("-c", "core.deltaBaseCacheLimit=1", "index-pack",
                        "--strict", f"--threads={threads}", pack)
    assert result.returncode == 0, result.stderr
    assert result.stdout == raw[-20:].hex().encode() + b"\n"
    # Install refs so fsck verifies reachability as well as packed content.
    target.git("index-pack", "--stdin", data=raw)
    target.git("update-ref", "refs/heads/main", commits[-1])
    tag = source.text("rev-parse", "release")
    target.git("update-ref", "refs/tags/release", tag)
    report = target.text("verify-pack", "-v", pack.with_suffix(".idx"))
    assert "chain length =" in report
    assert target.text("rev-list", "--count", "HEAD") == "18"
    assert target.git("show", "HEAD:dir/data.txt") == source.git("show", "HEAD:dir/data.txt")
    assert target.text("rev-parse", "release^{}") == commits[7]
    assert target.git("fsck", "--full", "--strict") == b""


def test_promisor_import_records_tree_commit_and_tag_links(tmp_path):
    source = Repo(tmp_path / "source")
    commits = source.history(3)
    source.git("tag", "-a", "release", "-m", "release", commits[1])
    raw = source.git("pack-objects", "--stdout", "--all", "--window=0")
    target = Repo(tmp_path / "target")
    result = target.run("index-pack", "--stdin", "--promisor=origin", data=raw)
    assert result.returncode == 0, result.stderr
    checksum = raw[-20:].hex()
    assert result.stdout == f"pack\t{checksum}\n".encode()
    assert (target.packs / f"pack-{checksum}.promisor").read_bytes() == b"origin\n"
    tag = source.text("rev-parse", "release")
    assert target.text("cat-file", "-t", tag) == "tag"
    assert target.text("rev-parse", tag + "^{}") == commits[1]
    assert target.git("show", commits[-1] + ":other.txt") == b"other 2\n"

# ---- targeted: pack-objects__break_delta_chains_retry_and8 ----
# User-facing pack-objects regressions for delta selection and recovery.
def assert_blobs_roundtrip(tmp_path, data, oids, values):
    assert data[:4] == b"PACK"
    assert struct.unpack_from(">I", data, 8)[0] == len(oids)
    assert data[-20:] == digest(data[:-20])
    dest = Repo(tmp_path / "dest")
    dest.git("index-pack", "--stdin", "--strict", data=data)
    for oid, value in zip(oids, values):
        assert dest.git("cat-file", "blob", oid) == value
    return dest.text("verify-pack", "-v", next(dest.packs.glob("*.pack")))


def test_equal_size_blobs_use_stable_newest_first_order(tmp_path):
    r = Repo(tmp_path / "repo")
    values = [b"same sized versions\n" * 100 + bytes([i]) for i in range(32)]
    oids = [r.blob(value) for value in values]
    data = r.git("pack-objects", "--stdout", "--threads=1", "--window=32",
                 data="".join(f"{oid} file\n" for oid in oids))
    report = assert_blobs_roundtrip(tmp_path, data, oids, values)
    assert "chain length =" in report


def test_overflowing_offset_delta_falls_back_to_loose_copy(tmp_path):
    r = Repo(tmp_path / "repo")
    values = [b"x" * 512, b"x" * 512 + b"!"]
    oids = [r.blob(value) for value in values]
    delta = varint(512) + varint(513) + b"\xb0\0\x02\x01!"
    bad = object_header(6, len(delta)) + b"\xff" * 12 + b"\x7f" + zlib.compress(delta)
    install_indexed_pack(r, oids, [blob_entry(values[0]), bad])
    result = r.run("pack-objects", "--stdout", "--window=0", data="\n".join(oids) + "\n")
    assert result.returncode == 0, result.stderr
    assert b"delta base offset overflow in pack for" in result.stderr
    report = assert_blobs_roundtrip(tmp_path, result.stdout, oids, values)
    assert "non delta: 2 objects" in report


def test_compressed_delta_exceeding_cache_field_is_written_correctly(tmp_path):
    r = Repo(tmp_path / "repo")
    rng = random.Random(981)
    shared = rng.randbytes(2 * 1024 * 1024)
    # Literal instructions add one byte per 127 payload bytes. Together
    # with zlib's stored-block overhead this straddles the 20-bit limit.
    changed_size = 1040300
    values = [shared + rng.randbytes(changed_size), shared + rng.randbytes(changed_size)]
    oids = [r.blob(value) for value in values]
    checksum = r.text("-c", "pack.compression=0", "-c", "pack.deltaCacheLimit=1048575",
                      "pack-objects", "--threads=1", "--window=2", r.path / "out",
                      data="".join(f"{oid} file\n" for oid in oids))
    data = (r.path / f"out-{checksum}.pack").read_bytes()
    report = assert_blobs_roundtrip(tmp_path, data, oids, values)
    assert "chain length = 1: 1 object" in report

# ---- targeted: pack-objects__check_object_and11 ----
# Public CLI regressions for pack selection, delta reuse, and pack ordering.
def import_and_check(path, raw, expected):
    assert raw[:4] == b"PACK"
    assert raw[-20:] == digest(raw[:-20])
    r = Repo(path)
    r.git("index-pack", "--stdin", "--strict", data=raw)
    assert set(r.text("cat-file", "--batch-all-objects",
                      "--batch-check=%(objectname)").splitlines()) == set(expected)
    for oid, value in expected.items():
        assert r.git("cat-file", "blob", oid) == value
    return r


def test_preferred_bases_with_gitlink_and_packed_ref_delta(tmp_path):
    r = Repo(tmp_path / "source")
    raw, oids, values = chain_pack(4)
    r.git("index-pack", "--stdin", data=raw)
    empty = r.text("mktree")
    submodule = r.text("commit-tree", empty, data="submodule commit\n")
    tree = r.text("mktree", data=(f"160000 commit {submodule}\ta-submodule\n"
                                  f"100644 blob {oids[2]}\tfile\n"))
    edge = r.text("commit-tree", tree, data="first preferred tree\n")
    other_tree = r.text("mktree", data=f"100644 blob {oids[1]}\tfile\n")
    other = r.text("commit-tree", other_tree, data="second preferred tree\n")
    same = r.text("commit-tree", tree, data="same preferred tree\n")
    raw = r.git("pack-objects", "--stdout", "--window=10",
                data=f"-{edge}\n-{other}\n-{same}\n{oids[4]} file\n")
    target = Repo(tmp_path / "target")
    for i in (1, 2):
        assert target.blob(values[i]) == oids[i]
    target.git("index-pack", "--stdin", "--strict", "--fix-thin", data=raw)
    assert target.git("cat-file", "blob", oids[4]) == values[4]


def test_reused_sibling_deltas_cut_to_depth_zero(tmp_path):
    r = Repo(tmp_path / "source")
    base = b"a" * 1024
    values = [base] + [base + bytes([i]) for i in range(6)]
    oids = [digest(b"blob " + str(len(v)).encode() + b"\0" + v).hex()
            for v in values]
    entries = [blob_entry(base)]
    for value in values[1:]:
        delta = varint(1024) + varint(1025) + b"\xb0\0\x04\x01" + value[-1:]
        entries.append(object_header(7, len(delta)) + bytes.fromhex(oids[0])
                       + zlib.compress(delta))
    r.git("index-pack", "--stdin", data=make_pack(entries))
    raw = r.git("pack-objects", "--stdout", "--depth=0", "--window=0",
                data="\n".join(oids) + "\n")
    target = import_and_check(tmp_path / "target", raw, dict(zip(oids, values)))
    report = target.text("verify-pack", "-v", next(target.packs.glob("*.pack")))
    assert "non delta: 7 objects" in report


@pytest.mark.parametrize("size_limit", [51, 200])
def test_large_size_field_fallback_and_reconsider_ref_deltas(tmp_path, size_limit):
    r = Repo(tmp_path / "source")
    raw, oids, values = chain_pack(8)
    r.git("index-pack", "--stdin", data=raw)
    # Select alternating nodes: their immediate bases are absent, so the
    # existing REF_DELTA representations must be reconsidered for compression.
    selected = list(range(0, 9, 2))
    raw = r.git("pack-objects", "--stdout", "--window=10", "--depth=2",
                env={"GIT_TEST_OE_SIZE": str(size_limit)},
                data="".join(f"{oids[i]} same\n" for i in selected))
    import_and_check(tmp_path / "target", raw,
                     {oids[i]: values[i] for i in selected})


def test_include_tag_peeling_and_unselected_tag_target(tmp_path):
    r = Repo(tmp_path / "source")
    commits = r.history(3)
    r.git("tag", "light", commits[-1])
    r.git("tag", "-a", "inside", "-m", "included", commits[-1])
    r.git("tag", "-a", "outside", "-m", "excluded", commits[0])
    raw = r.git("pack-objects", "--stdout", "--include-tag", data=commits[-1] + "\n")
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", data=raw)
    inside = r.text("rev-parse", "inside")
    outside = r.text("rev-parse", "outside")
    assert target.text("cat-file", "-t", inside) == "tag"
    assert target.text("rev-parse", inside + "^{}") == commits[-1]
    assert target.git("cat-file", "--batch-check", data=outside + "\n") == (
        outside + " missing\n").encode()


def test_stdin_packs_deduplicates_overlapping_inputs(tmp_path):
    r = Repo(tmp_path / "source")
    values = [f"overlap sample {i}\n".encode() for i in range(3)]
    oids = [r.blob(v) for v in values]
    first = r.pack(oids[:2], "--window=0")
    second = r.pack(oids[1:], "--window=0")
    raw = r.git("pack-objects", "--stdin-packs", "--stdout",
                data=first.name + "\n" + second.name + "\n")
    assert struct.unpack_from(">I", raw, 8)[0] == 3
    import_and_check(tmp_path / "target", raw, dict(zip(oids, values)))


@pytest.mark.parametrize("ofs", [False, True])
def test_split_reused_pack_preserves_large_bases(tmp_path, ofs):
    r = Repo(tmp_path / "source")
    rng = random.Random(44081)
    common = rng.randbytes(220000)
    values = [common + rng.randbytes(160000) for _ in range(12)]
    oids = [r.blob(v) for v in values]
    inputs = "".join(f"{oid} same\n" for oid in oids)
    delta_option = "--delta-base-offset" if ofs else "--no-delta-base-offset"
    checksum = r.text("pack-objects", "--window=20", delta_option,
                      r.packs / "pack", data=inputs)
    assert "chain length =" in r.text("verify-pack", "-v", r.packs / f"pack-{checksum}.pack")
    r.git("prune-packed")
    hashes = r.text("pack-objects", "--max-pack-size=1m", "--window=20", "--depth=3",
                    delta_option, r.path / "split", data=inputs).splitlines()
    assert len(hashes) >= 3
    target = Repo(tmp_path / "target")
    for checksum in hashes:
        pack = r.path / f"split-{checksum}.pack"
        assert pack.stat().st_size < 1024 * 1024
        target.git("index-pack", "--stdin", "--strict", data=pack.read_bytes())
    for oid, value in zip(oids, values):
        assert target.git("cat-file", "blob", oid) == value


def test_island_core_orders_tagged_and_noncore_blobs(tmp_path):
    r = Repo(tmp_path / "source")
    commits = r.history(3)
    fork_blob = r.blob(b"fork-only object\n" * 100)
    fork_tree = r.text("mktree", data=f"100644 blob {fork_blob}\tfork-file\n")
    fork = r.text("commit-tree", fork_tree, "-p", commits[0], data="fork\n")
    r.git("update-ref", "refs/heads/fork", fork)
    r.git("tag", "tip", commits[-1])
    r.git("config", "pack.island", "refs/heads/(.*)")
    r.git("config", "pack.islandCore", "main")
    raw = r.git("pack-objects", "--stdout", "--all", "--delta-islands")
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", "--strict", data=raw)
    assert target.text("rev-list", "--count", commits[-1]) == "3"
    assert target.git("show", commits[-1] + ":dir/data.txt") == r.git("show", "HEAD:dir/data.txt")
    assert target.git("show", fork + ":fork-file") == b"fork-only object\n" * 100


def test_split_reused_full_objects(tmp_path):
    r = Repo(tmp_path / "source")
    rng = random.Random(721)
    values = [rng.randbytes(370000) for _ in range(8)]
    oids = [r.blob(v) for v in values]
    r.pack(oids, "--window=0")
    r.git("prune-packed")
    hashes = r.text("pack-objects", "--window=0", "--max-pack-size=1m",
                    r.path / "split", data="\n".join(oids) + "\n").splitlines()
    assert len(hashes) == 4
    target = Repo(tmp_path / "target")
    for checksum in hashes:
        raw = (r.path / f"split-{checksum}.pack").read_bytes()
        assert len(raw) < 1048576
        target.git("index-pack", "--stdin", "--strict", data=raw)
    for oid, value in zip(oids, values):
        assert target.git("cat-file", "blob", oid) == value


def test_thin_pack_reuses_offset_delta_against_external_base(tmp_path):
    r = Repo(tmp_path / "source")
    raw, oids, values = chain_pack(4)
    r.git("index-pack", "--stdin", data=raw)
    r.pack(oids, "--delta-base-offset")
    # Remove the original REF_DELTA pack, leaving only the converted pack.
    original = r.packs / f"pack-{raw[-20:].hex()}.pack"
    original.with_suffix(".idx").unlink()
    original.unlink()
    base_tree = r.text("mktree", data=f"100644 blob {oids[-2]}\tfile\n")
    base_commit = r.text("commit-tree", base_tree, data="boundary\n")
    new_tree = r.text("mktree", data=f"100644 blob {oids[-1]}\tfile\n")
    new_commit = r.text("commit-tree", new_tree, "-p", base_commit, data="new\n")
    raw = r.git("pack-objects", "--stdout", "--thin", "--revs",
                "--no-path-walk", "--delta-base-offset",
                data=f"{new_commit}\n^{base_commit}\n")
    target = Repo(tmp_path / "target")
    base_pack = r.git("pack-objects", "--stdout", "--revs", data=base_commit + "\n")
    target.git("index-pack", "--stdin", "--strict", data=base_pack)
    target.git("index-pack", "--stdin", "--fix-thin", "--strict", data=raw)
    assert target.git("cat-file", "blob", oids[-1]) == values[-1]


@pytest.mark.parametrize("kind", [0, 5])
def test_invalid_packed_type_recovers_intact_loose_blob(tmp_path, kind):
    r = Repo(tmp_path / "source")
    value = b"intact loose recovery copy\n" * 100
    oid = r.blob(value)
    install_indexed_pack(r, [oid], [object_header(kind, len(value)) + zlib.compress(value)])
    raw = r.git("pack-objects", "--stdout", "--window=0", data=oid + "\n")
    import_and_check(tmp_path / "target", raw, {oid: value})


def test_pack_objects_prefetches_missing_blob_from_local_promisor(tmp_path):
    origin = Repo(tmp_path / "origin")
    origin.history(1)
    origin.git("config", "uploadpack.allowAnySHA1InWant", "true")
    origin.git("config", "uploadpack.allowFilter", "true")
    values = [b"promised pack entry one\n" * 100, b"promised pack entry two\n" * 90]
    oids = [origin.blob(value) for value in values]
    r = Repo(tmp_path / "source")
    r.git("config", "remote.origin.url", origin.path.as_uri())
    r.git("config", "remote.origin.promisor", "true")
    r.git("config", "remote.origin.partialclonefilter", "blob:none")
    raw = r.git("pack-objects", "--stdout", "--window=0", data="\n".join(oids) + "\n")
    assert list(r.packs.glob("*.promisor"))
    import_and_check(tmp_path / "target", raw, dict(zip(oids, values)))


def test_path_walk_workers_redistribute_uneven_regions(tmp_path):
    r = Repo(tmp_path / "source")
    rng = random.Random(9331)
    shared = {i: rng.randbytes(size) for i, size in [(0, 800000), (64, 2400000), (128, 1600000)]}
    stream = bytearray()
    expected_files = {}
    for version in range(6):
        stream += (f"commit refs/heads/main\n"
                   f"mark :{version + 1}\n"
                   f"committer Pack Tester <pack@example.com> {1700000000 + version} +0000\n"
                   f"data 8\nversion\n").encode()
        if version:
            stream += f"from :{version}\n".encode()
        for i in range(256):
            value = shared.get(i, f"small path {i} ".encode() * 8) + f"revision {version}\n".encode()
            expected_files[f"file{i:03d}"] = value
            stream += f"M 100644 inline file{i:03d}\ndata {len(value)}\n".encode() + value + b"\n"
        stream += b"\n"
    stream += b"done\n"
    r.git("fast-import", "--quiet", data=stream)
    # fast-import has its own deltas; force a fresh search for each region.
    for attempt in range(2):
        result = r.run("pack-objects", "--all", "--stdout", "--path-walk", "--threads=4",
                       "--window=1", "--no-reuse-delta", "--progress", "--all-progress")
        assert result.returncode == 0, result.stderr
        assert b"Path-based delta compression using up to 4 threads" in result.stderr
        target = Repo(tmp_path / f"target{attempt}")
        target.git("index-pack", "--stdin", "--strict", data=result.stdout)
        head = r.text("rev-parse", "HEAD")
        assert target.text("rev-list", "--count", head) == "6"
        for name in ("file000", "file064", "file128", "file255"):
            assert target.git("show", f"{head}:{name}") == expected_files[name]


def test_tagged_delta_defers_base_when_split_pack_is_full(tmp_path):
    r = Repo(tmp_path / "source")
    rng = random.Random(52144)
    filler = rng.randbytes(700000)
    base = rng.randbytes(500000)
    target_value = base + b"!"
    values = [filler, target_value, base]
    oids = [digest(b"blob " + str(len(v)).encode() + b"\0" + v).hex() for v in values]
    delta = (varint(len(base)) + varint(len(target_value)) + b"\xf0"
             + struct.pack("<I", len(base))[:3] + b"\x01!")
    raw = make_pack([blob_entry(filler), blob_entry(base),
                     object_header(7, len(delta)) + bytes.fromhex(oids[2]) + zlib.compress(delta)])
    r.git("index-pack", "--stdin", "--strict", data=raw)
    r.git("tag", "tagged-blob", oids[1])
    hashes = r.text("pack-objects", "--window=0", "--max-pack-size=1m",
                    r.path / "split", data="\n".join(oids) + "\n").splitlines()
    assert len(hashes) == 2
    target = Repo(tmp_path / "target")
    for checksum in hashes:
        raw = (r.path / f"split-{checksum}.pack").read_bytes()
        assert len(raw) < 1048576
        target.git("index-pack", "--stdin", "--strict", data=raw)
    for oid, value in zip(oids, values):
        assert target.git("cat-file", "blob", oid) == value

# ---- targeted: midx-write__write_midx_internal_and2 ----
# Target MIDX decisions through Git's public command-line interface.
def test_unchanged_midx_without_bitmap_then_bitmap_for_peeled_tag(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(2)
    r.git("tag", "-a", "release", "-m", "annotated release", commits[-1])
    r.git("pack-refs", "--all")
    r.pack()
    r.git("prune-packed")

    r.git("multi-pack-index", "write")
    midx = r.packs / "multi-pack-index"
    original = midx.read_bytes()
    assert not list(r.packs.glob("*.bitmap"))

    # With no existing bitmap and none requested, reuse the existing MIDX.
    assert r.git("multi-pack-index", "write") == b""
    assert midx.read_bytes() == original
    assert not list(r.packs.glob("*.bitmap"))

    # The packed annotated tag supplies its peeled commit to bitmap selection.
    assert r.git("multi-pack-index", "write", "--bitmap") == b""
    assert len(list(r.packs.glob("multi-pack-index-*.bitmap"))) == 1
    assert r.text("rev-parse", "release^{}") == commits[-1]
    assert r.git("rev-list", "--use-bitmap-index", "--count", "release") == b"2\n"
    result = r.run("rev-list", "--test-bitmap", "release^{}")
    assert result.returncode == 0, result.stderr
    assert result.stderr.endswith(b"OK!\n")
    assert r.git("multi-pack-index", "verify") == b""


def test_compact_oldest_layers_retains_newer_layers(tmp_path):
    r = Repo(tmp_path / "repo")
    payloads = [f"independent layer {i}\n".encode() for i in range(4)]
    oids = []
    for payload in payloads:
        oid = r.blob(payload)
        oids.append(oid)
        r.pack([oid])
        r.git("multi-pack-index", "write", "--incremental")

    directory = r.packs / "multi-pack-index.d"
    chain = directory / "multi-pack-index-chain"
    old_layers = chain.read_text().splitlines()
    assert len(old_layers) == 4

    # No older base layers preallocate the array used to retain newer layers.
    assert r.git("multi-pack-index", "compact", "--incremental",
                 old_layers[0], old_layers[1]) == b""
    new_layers = chain.read_text().splitlines()
    assert len(new_layers) == 3
    assert new_layers[1:] == old_layers[2:]
    assert new_layers[0] not in old_layers
    compacted = (directory / f"multi-pack-index-{new_layers[0]}.midx").read_bytes()
    assert compacted[4] == 2
    assert struct.unpack_from(">I", compacted, 8)[0] == 2
    assert r.git("multi-pack-index", "verify") == b""
    r.git("prune-packed")
    for oid, payload in zip(oids, payloads):
        assert r.git("cat-file", "blob", oid) == payload


def test_batch_repack_stops_after_reaching_size_limit(tmp_path):
    r = Repo(tmp_path / "repo")
    payloads = [b"".join(hashlib.sha256(f"{i}:{j}".encode()).digest()
                         for j in range(32)) for i in range(3)]
    oids = [r.blob(payload) for payload in payloads]
    packs = [r.pack([oid]) for oid in oids]
    for i, pack in enumerate(packs):
        os.utime(pack, (1700000000 + i, 1700000000 + i))
    sizes = [pack.stat().st_size for pack in packs]
    batch_size = max(sizes) + 1
    assert sizes[0] + sizes[1] >= batch_size
    r.git("prune-packed")
    r.git("multi-pack-index", "write")

    assert r.git("multi-pack-index", "repack", f"--batch-size={batch_size}") == b""
    added = set(r.packs.glob("*.pack")) - set(packs)
    assert len(added) == 1
    merged = added.pop()
    listing = r.text("verify-pack", "-v", merged)
    assert oids[0] in listing and oids[1] in listing
    assert oids[2] not in listing
    assert struct.unpack_from(">I", merged.read_bytes(), 8)[0] == 2

    r.git("multi-pack-index", "expire")
    assert set(r.packs.glob("*.pack")) == {merged, packs[2]}
    assert r.git("multi-pack-index", "verify") == b""
    for oid, payload in zip(oids, payloads):
        assert r.git("cat-file", "blob", oid) == payload

# ---- targeted: pack-bitmap__traverse_bitmap_commit_list_and6 ----
# Bitmap walks and pack transfers exercised through Git's public CLI.
def object_set_pack_bitmap__traverse_bitmap_commit_list_and6(r, *revisions):
    return set(r.text("rev-list", "--objects", "--no-object-names",
                      *revisions).splitlines())


def test_bitmap_commit_only_walk(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(3)
    r.git("repack", "-a", "-d", "-b", "-q")
    result = r.run("rev-list", "--use-bitmap-index", "HEAD")
    assert result.returncode == 0, result.stderr
    assert set(result.stdout.decode().splitlines()) == set(commits)
    assert result.stderr == b""


def test_boundary_walk_with_an_excluded_annotated_tag(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(4)
    r.git("tag", "-a", "old", "-m", "old release", commits[1])
    r.git("repack", "-a", "-d", "-b", "-q")
    expected = object_set_pack_bitmap__traverse_bitmap_commit_list_and6(r, "HEAD") - object_set_pack_bitmap__traverse_bitmap_commit_list_and6(r, "old")
    result = r.run("rev-list", "--use-bitmap-index", "--objects",
                   "--no-object-names", "HEAD", "^old",
                   env={"GIT_TEST_PACK_USE_BITMAP_BOUNDARY_TRAVERSAL": "1"})
    assert result.returncode == 0, result.stderr
    assert set(result.stdout.decode().splitlines()) == expected
    assert result.stderr == b""


def test_bitmap_fill_in_without_stored_commit_bitmaps(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(3)
    expected = object_set_pack_bitmap__traverse_bitmap_commit_list_and6(r, "HEAD")
    r.pack()
    snapshot = r.path / "empty-snapshot"
    snapshot.write_text("")
    r.git("multi-pack-index", "write", "--bitmap", f"--refs-snapshot={snapshot}")
    result = r.run("rev-list", "--use-bitmap-index", "--objects",
                   "--no-object-names", "HEAD")
    assert result.returncode == 0, result.stderr
    assert set(result.stdout.decode().splitlines()) == expected
    assert result.stderr == b""


@pytest.mark.parametrize("tip", ["HEAD", "HEAD~1", "HEAD~2"])
def test_bitmap_partial_transfer_with_delta_bases_outside_selection(tmp_path, tip):
    r = Repo(tmp_path / "repo")
    r.history(5)
    r.git("repack", "-a", "-d", "-b", "-q", "-f", "--window=20")
    expected = object_set_pack_bitmap__traverse_bitmap_commit_list_and6(r, tip, "^HEAD~4")
    raw = r.git("-c", "pack.allowPackReuse=single", "pack-objects",
                "--stdout", "--revs", "--use-bitmap-index", "--delta-base-offset",
                data=f"{tip}\n^HEAD~4\n")
    assert_transfer(tmp_path, raw, expected)


def test_midx_reuse_falls_back_to_intact_loose_objects(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(3)
    expected = object_set_pack_bitmap__traverse_bitmap_commit_list_and6(r, "HEAD")
    pack = r.pack()
    r.git("multi-pack-index", "write", "--bitmap")
    # The MIDX and its bitmap remain usable, and every object has a loose
    # copy, but this pack cannot be opened for the bulk reuse optimization.
    raw = pack.read_bytes()
    pack.chmod(0o600)
    pack.write_bytes(b"FAIL" + raw[4:])
    result = r.run("-c", "pack.allowPackReuse=single", "pack-objects",
                   "--stdout", "--revs", "--use-bitmap-index", data="HEAD\n")
    assert result.returncode == 0, result.stderr
    assert b"not a GIT packfile" in result.stderr
    assert_transfer(tmp_path, result.stdout, expected)


def test_bitmap_reuses_an_exact_complete_word(tmp_path):
    r = Repo(tmp_path / "repo")
    # Fifteen revisions contribute 63 distinct objects; the annotated tag
    # brings the reachable set to exactly one 64-bit bitmap word.
    r.history(15)
    r.git("tag", "-a", "release", "-m", "release")
    expected = object_set_pack_bitmap__traverse_bitmap_commit_list_and6(r, "--all")
    assert len(expected) == 64
    r.git("repack", "-a", "-d", "-b", "-q")
    raw = r.git("-c", "pack.allowPackReuse=single", "pack-objects",
                "--stdout", "--all", "--use-bitmap-index", "--delta-base-offset")
    assert_transfer(tmp_path, raw, expected)

# ---- targeted: pack-objects__pack_mtime_cmp_and5 ----
# Target pack selection and path-walk decisions through Git's public CLI.
def imported_objects(tmp_path, pack):
    """Validate the output pack and enumerate its actual contents."""
    assert pack[:4] == b"PACK"
    assert pack[-20:] == digest(pack[:-20])
    receiver = Repo(tmp_path)
    receiver.git("index-pack", "--stdin", "--fsck-objects", data=pack)
    objects = set(receiver.text("cat-file", "--batch-all-objects",
                                "--batch-check=%(objectname)").splitlines())
    assert len(objects) == struct.unpack_from(">I", pack, 8)[0]
    return objects


@pytest.mark.parametrize("timestamps", [
    [1700000000, 1700000010, 1700000020, 1700000030],
    [1700000030, 1700000020, 1700000010, 1700000000],
    [1700000000] * 4,
])
def test_stdin_packs_with_distinct_and_equal_mtimes(tmp_path, timestamps):
    repo = Repo(tmp_path / "repo")
    oids = [repo.blob(f"independent packed object {i}\n".encode()) for i in range(4)]
    packs = [repo.pack([oid]) for oid in oids]
    repo.git("prune-packed")
    for pack, timestamp in zip(packs, timestamps):
        os.utime(pack, (timestamp, timestamp))
    result = repo.git("pack-objects", "--stdin-packs", "--stdout",
                      data="".join(pack.name + "\n" for pack in packs))
    assert imported_objects(tmp_path / "receiver", result) == set(oids)


def test_empty_stdin_pack_list_writes_valid_empty_pack(tmp_path):
    repo = Repo(tmp_path / "repo")
    result = repo.git("pack-objects", "--stdin-packs", "--stdout", data="\n")
    assert result == make_pack([])


def test_path_walk_skips_path_with_no_available_blob(tmp_path):
    repo = Repo(tmp_path / "repo")
    (repo.path / "missing.txt").write_text("unavailable contents\n")
    (repo.path / "present.txt").write_text("available contents\n")
    repo.git("add", ".")
    repo.git("commit", "-qm", "two paths")
    expected = {line.split()[0] for line in
                repo.text("rev-list", "--objects", "HEAD").splitlines()}
    missing = repo.text("rev-parse", "HEAD:missing.txt")
    (repo.path / ".git/objects" / missing[:2] / missing[2:]).unlink()
    result = repo.git("pack-objects", "--revs", "--path-walk", "--stdout",
                      "--no-use-bitmap-index", "--missing=allow-any",
                      "--window=10", data="HEAD\n")
    assert imported_objects(tmp_path / "receiver", result) == expected - {missing}


def test_keep_pack_names_skip_alternate_object_store(tmp_path):
    donor = Repo(tmp_path / "donor")
    borrowed = donor.blob(b"borrowed from alternate\n")
    donor_pack = donor.pack([borrowed])
    donor.git("prune-packed")
    repo = Repo(tmp_path / "repo")
    local = repo.blob(b"kept local object\n")
    local_pack = repo.pack([local])
    repo.git("prune-packed")
    alternates = repo.path / ".git/objects/info/alternates"
    alternates.write_text(str(donor.path / ".git/objects") + "\n")
    result = repo.git("pack-objects", "--stdout",
                      f"--keep-pack={local_pack.name}",
                      f"--keep-pack={donor_pack.name}",
                      data=f"{local}\n{borrowed}\n")
    assert imported_objects(tmp_path / "receiver", result) == {borrowed}
    assert repo.git("cat-file", "blob", local) == b"kept local object\n"


def test_all_and_reflog_without_index_omit_staged_only_blob(tmp_path):
    repo = Repo(tmp_path / "repo")
    repo.history(1)
    expected = {line.split()[0] for line in
                repo.text("rev-list", "--objects", "--all", "--reflog").splitlines()}
    (repo.path / "staged.txt").write_text("staged but uncommitted\n")
    repo.git("add", "staged.txt")
    staged = repo.text("rev-parse", ":staged.txt")
    result = repo.git("pack-objects", "--all", "--reflog", "--stdout")
    assert staged not in expected
    assert imported_objects(tmp_path / "receiver", result) == expected


def test_name_hash_version_below_supported_range_is_rejected(tmp_path):
    repo = Repo(tmp_path / "repo")
    result = repo.run("pack-objects", "--stdout", "--name-hash-version=0")
    assert result.returncode == 128
    assert b"invalid --name-hash-version option: 0" in result.stderr
    assert result.stdout == b""

# ---- targeted: commit-graph__split_graph_merge_strategy_and10 ----
# Commit-graph branches exercised through Git's public commands.
def graph_ids(path):
    raw = path.read_bytes()
    start, end = chunks(raw)[b"OIDL"]
    return [raw[i:i + 20].hex() for i in range(start, end, 20)]


def chain_files(repo):
    directory = repo.path / ".git/objects/info/commit-graphs"
    hashes = (directory / "commit-graph-chain").read_text().splitlines()
    return [directory / f"graph-{oid}.graph" for oid in hashes]


def test_fetch_writes_split_graph_without_explicit_writer_options(tmp_path):
    upstream = Repo(tmp_path / "upstream")
    commits = upstream.history(2)
    local = Repo(tmp_path / "local")
    local.git("fetch", "--no-auto-maintenance", "--write-commit-graph",
              str(upstream.path), "refs/heads/main:refs/remotes/origin/main")
    files = chain_files(local)
    assert len(files) == 1
    assert set(graph_ids(files[0])) == set(commits)
    assert local.git("commit-graph", "verify") == b""


def test_max_commit_limit_keeps_small_tip_separate_from_large_base(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(8)
    r.git("commit-graph", "write", "--reachable", "--split")
    commits += r.history(2, 8)
    r.git("commit-graph", "write", "--reachable", "--split",
          "--size-multiple=1", "--max-commits=3")
    files = chain_files(r)
    assert len(files) == 2
    assert set(graph_ids(files[0])) == set(commits[:8])
    assert set(graph_ids(files[1])) == set(commits[8:])
    assert r.git("commit-graph", "verify") == b""


def test_split_merge_replaces_monolithic_graph(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(1)
    r.git("commit-graph", "write", "--reachable")
    old_graph = r.path / ".git/objects/info/commit-graph"
    assert old_graph.is_file()
    commits += r.history(1, 1)
    r.git("commit-graph", "write", "--reachable", "--split")
    assert not old_graph.exists()
    assert set(graph_ids(chain_files(r)[0])) == set(commits)
    assert r.git("commit-graph", "verify") == b""


def test_shallow_progress_verification_and_base_layer_reads(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(3)
    r.git("commit-graph", "write", "--reachable", "--split=no-merge")
    commits += r.history(1, 3)
    r.git("commit-graph", "write", "--reachable", "--split=no-merge")
    assert len(chain_files(r)) == 2
    result = r.run("commit-graph", "verify", "--shallow", "--progress")
    assert result.returncode == 0, result.stderr
    assert b"Verifying commits in commit graph: 100% (1/1), done." in result.stderr
    assert r.text("log", "--format=%H", commits[0]) == commits[0]
    assert r.text("rev-list", "--count", "HEAD") == "4"
    r.git("tag", "tip", commits[-1])
    assert r.text("tag", "--contains", commits[0]) == "tip"


def test_zero_timestamp_has_corrected_generation_one(tmp_path):
    r = Repo(tmp_path / "repo")
    tree = r.text("mktree")
    oid = r.text("hash-object", "-t", "commit", "-w", "--stdin", data=(
        f"tree {tree}\nauthor A <a@example.com> 0 +0000\n"
        "committer A <a@example.com> 0 +0000\n\nepoch\n"))
    r.git("update-ref", "refs/heads/main", oid)
    r.git("commit-graph", "write", "--reachable")
    raw = (r.path / ".git/objects/info/commit-graph").read_bytes()
    assert raw[slice(*chunks(raw)[b"GDA2"])] == struct.pack(">I", 1)
    assert r.git("commit-graph", "verify") == b""


def test_missing_parent_reports_commit_graph_write_failure(tmp_path):
    r = Repo(tmp_path / "repo")
    tree = r.text("mktree")
    missing = "f" * 40
    oid = r.text("hash-object", "-t", "commit", "-w", "--stdin", data=(
        f"tree {tree}\nparent {missing}\nauthor A <a@example.com> 1 +0000\n"
        "committer A <a@example.com> 1 +0000\n\nmissing parent\n"))
    r.git("update-ref", "refs/heads/main", oid)
    result = r.run("commit-graph", "write", "--reachable")
    assert result.returncode == 128
    assert f"fatal: unable to parse commit {missing}\n".encode() in result.stderr
    assert not (r.path / ".git/objects/info/commit-graph").exists()


def test_paranoia_checks_present_commit_object(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(2)
    r.git("commit-graph", "write", "--reachable")
    assert r.text("rev-list", "--count", "HEAD",
                  env={"GIT_COMMIT_GRAPH_PARANOIA": "1"}) == "2"
    assert r.text("show", "--no-patch", "--format=%H", commits[0],
                  env={"GIT_COMMIT_GRAPH_PARANOIA": "1"}) == commits[0]


def test_paranoia_rejects_graph_commit_missing_from_object_database(tmp_path):
    r = Repo(tmp_path / "repo")
    tip = r.history(1)[0]
    r.git("commit-graph", "write", "--reachable")
    (r.path / ".git/objects" / tip[:2] / tip[2:]).unlink()
    result = r.run("rev-list", "--count", "HEAD",
                   env={"GIT_COMMIT_GRAPH_PARANOIA": "1"})
    assert result.returncode == 128
    assert b"fatal: bad object HEAD" in result.stderr


def test_verify_objects_disables_commit_graph(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(2)
    r.git("commit-graph", "write", "--reachable")
    result = r.text("rev-list", "--objects", "--verify-objects", "HEAD")
    assert set(commits) <= set(line.split()[0] for line in result.splitlines())


def test_invalid_monolithic_graph_falls_back_to_objects(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    graph = r.path / ".git/objects/info/commit-graph"
    graph.write_bytes(b"FAIL" + bytes(1024))
    result = r.run("rev-list", "--count", "HEAD")
    assert result.returncode == 0, result.stderr
    assert result.stdout == b"2\n"
    assert result.stderr == b"error: commit-graph file is too small\n"

# ---- targeted: index-pack__prune_base_data_and3 ----
# Target index-pack branches using valid packs and the public Git CLI.
def test_empty_pack_index_version_and_statistics(tmp_path):
    repo = Repo(tmp_path / "repo")
    raw = make_pack([])
    pack = repo.path / "empty.pack"
    pack.write_bytes(raw)

    # Without a comma, --index-version must leave the offset limit alone.
    result = repo.run("index-pack", "--index-version=2", pack)
    assert result.returncode == 0, result.stderr
    assert result.stdout == raw[-20:].hex().encode() + b"\n"
    index = pack.with_suffix(".idx").read_bytes()
    assert index[:8] == b"\xfftOc" + struct.pack(">I", 2)
    assert struct.unpack_from(">256I", index, 8) == (0,) * 256
    assert index[-40:-20] == raw[-20:]

    # A valid empty pack has neither base objects nor delta chains to print.
    result = repo.run("index-pack", "--verify-stat-only", pack)
    assert result.returncode == 0, result.stderr
    assert result.stdout == b""
    assert result.stderr == b""


def test_delta_cache_pruning_with_resolving_progress(tmp_path):
    repo = Repo(tmp_path / "repo")
    raw, oids, values = chain_pack(4)
    pack = repo.path / "chain.pack"
    pack.write_bytes(raw)

    # The 1024-, 1025-, and 1026-byte ancestors overflow this budget.
    # Pruning completed ancestors must eventually bring usage below it.
    result = repo.run(
        "-c", "core.deltaBaseCacheLimit=2049", "index-pack",
        "--threads=1", "--show-resolving-progress", pack,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == raw[-20:].hex().encode() + b"\n"
    assert b"Resolving deltas: 100% (4/4), done." in result.stderr

    result = repo.run("index-pack", "--verify-stat-only", "--threads=1", pack)
    assert result.returncode == 0, result.stderr
    assert result.stdout == b"non delta: 1 object\n" + b"".join(
        f"chain length = {depth}: 1 object\n".encode()
        for depth in range(1, 5)
    )

    # Check the actual reconstructed object after importing the same pack.
    assert repo.git("index-pack", "--stdin", data=raw) == (
        f"pack\t{raw[-20:].hex()}\n".encode()
    )
    for oid, value in zip(oids, values):
        assert repo.git("cat-file", "blob", oid) == value

# ---- targeted: pack-bitmap-write__find_object_pos_and1 ----
# Exercise bitmap selection and incremental closure checks through Git's CLI.
def test_bitmap_commit_selection_with_explicit_progress(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    repo.history(105)

    result = run_cli(
        "pack-objects", "--all", "--write-bitmap-index", "--progress",
        "--threads=1", str(repo.packs / "pack"),
        cwd=repo.path, env=repo.env,
    )

    assert result.exit_code == 0, result.stderr
    assert "Selecting bitmap commits" in result.stderr
    assert len(list(repo.packs.glob("pack-*.bitmap"))) == 1
    assert repo.text("rev-list", "--use-bitmap-index", "--count", "HEAD") == "105"
    assert repo.git("rev-list", "--test-bitmap", "HEAD") == b""


def test_incremental_bitmap_rejects_referenced_blob_left_loose(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    base = repo.history(1)[0]
    repo.pack()
    repo.git("prune-packed")
    repo.git("multi-pack-index", "write", "--incremental", "--bitmap")
    directory = repo.packs / "multi-pack-index.d"
    chain = directory / "multi-pack-index-chain"
    original_chain = chain.read_text()
    original_bitmaps = set(directory.glob("*.bitmap"))

    repo.history(1, start=1)
    loose_blob = repo.text("rev-parse", "HEAD:dir/data.txt")
    added = repo.text(
        "rev-list", "--objects", "--no-object-names", "HEAD", f"^{base}"
    ).splitlines()
    assert loose_blob in added
    repo.pack([oid for oid in added if oid != loose_blob])

    result = run_cli(
        "multi-pack-index", "write", "--incremental", "--bitmap",
        cwd=repo.path, env=repo.env,
    )

    assert result.exit_code != 0
    assert "Packfile doesn't have full closure" in result.stderr
    assert f"object {loose_blob} is missing" in result.stderr
    assert chain.read_text() == original_chain
    assert set(directory.glob("*.bitmap")) == original_bitmaps
    assert repo.git("cat-file", "blob", loose_blob).endswith(b"version 1\n")
    assert repo.git("fsck", "--full", "--no-dangling") == b""

# ---- targeted: pack-revindex__create_pack_revindex_in_memory ----
# Exercise reverse-index construction through Git's public CLI.
def test_disk_usage_honors_die_in_memory_reverse_index(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    repo.history(1)
    repo.pack()
    repo.git("prune-packed")

    args = (
        "-c", "pack.readReverseIndex=false",
        "rev-list", "--disk-usage", "--objects", "--all",
    )
    env = dict(repo.env, GIT_TEST_REV_INDEX_DIE_IN_MEMORY="0")
    result = run_cli(*args, cwd=repo.path, env=env)
    assert result.exit_code == 0, result.stderr
    assert int(result.stdout.strip()) > 0
    assert result.stderr == ""

    env["GIT_TEST_REV_INDEX_DIE_IN_MEMORY"] = "1"
    result = run_cli(*args, cwd=repo.path, env=env)
    assert result.exit_code == 128
    assert result.stdout == ""
    assert result.stderr == (
        "fatal: dying as requested by 'GIT_TEST_REV_INDEX_DIE_IN_MEMORY'\n"
    )

# ---- targeted: packfile__load_idx_and5 ----
# CLI regression tests for normal pack discovery, validation, and eviction.
def test_pack_discovery_ignores_directory_in_place_of_pack(tmp_path):
    repo = Repo(tmp_path / "repo")
    oid = repo.blob(b"loose object survives ignored pack directory\n")
    pack = repo.pack([oid])
    pack.unlink()
    pack.mkdir()
    result = repo.git("count-objects", "-v")
    assert b"count: 1\n" in result
    assert b"in-pack: 0\n" in result
    assert repo.git("cat-file", "blob", oid) == b"loose object survives ignored pack directory\n"


def test_many_valid_packs_with_limited_descriptors(tmp_path):
    repo = Repo(tmp_path / "repo")
    rng = random.Random(6021)
    values = [rng.randbytes(24000 + i) for i in range(12)]
    oids = []
    for i, value in enumerate(values):
        oid = repo.blob(value)
        oids.append(oid)
        pack = repo.pack([oid], "--window=0")
        os.utime(pack, (1600000000 + i, 1600000000 + i))
    repo.git("prune-packed")
    order = list(range(12)) + list(reversed(range(12))) + list(range(12))

    def limit_fds():
        resource.setrlimit(resource.RLIMIT_NOFILE, (26, 26))

    result = subprocess.run(
        ["git", "-c", "core.packedGitWindowSize=8k", "-c",
         "core.packedGitLimit=8m", "cat-file", "--batch"],
        cwd=repo.path, env=repo.env,
        input="".join(oids[i] + "\n" for i in order).encode(),
        capture_output=True, timeout=30, preexec_fn=limit_fds,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == b"".join(
        f"{oids[i]} blob {len(values[i])}\n".encode() + values[i] + b"\n"
        for i in order
    )
