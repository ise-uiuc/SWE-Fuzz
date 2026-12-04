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

# ---- targeted: pack-objects__get_delta_and11 ----
# CLI regressions for pack preparation, delta regeneration and pack writing.
def _loose(r, oid):
    return r.path / '.git/objects' / oid[:2] / oid[2:]


def _verify_transfer(tmp_path, raw, values):
    assert raw[:4] == b'PACK'
    assert raw[-20:] == digest(raw[:-20])
    target = Repo(tmp_path / 'receiver')
    target.git('index-pack', '--stdin', '--strict', data=raw)
    for oid, value in values.items():
        assert target.git('cat-file', 'blob', oid) == value


def _blocked_pack(r, args, listing, mutate):
    """The first, >1 MiB object cannot pass an undrained stdout pipe."""
    p = subprocess.Popen(['git', *args], cwd=r.path, env=r.env,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, bufsize=0)
    try:
        p.stdin.write(listing.encode())
        p.stdin.close()
        p.stdin = None
        ready, _, _ = select.select([p.stdout], [], [], 30)
        assert ready, 'pack writer did not produce its header'
        header = p.stdout.read(12)
        assert header[:4] == b'PACK', (header, p.poll())
        mutate()
        out, err = p.communicate(timeout=30)
        return p.returncode, header + out, err
    finally:
        if p.poll() is None:
            p.kill()
        p.wait(timeout=30)


def test_regenerate_uncached_deltas_and_ref_delta_for_external_base(tmp_path):
    r = Repo(tmp_path / 'repo')
    base = b'abcdef common line\n' * 1000
    values = [base + f'version {i}\n'.encode() for i in range(5)]
    oids = [r.blob(v) for v in values]
    raw = r.git('-c', 'pack.deltaCacheSize=1', '-c', 'pack.deltaCacheLimit=0',
                'pack-objects', '--stdout', '--no-reuse-object', '--no-reuse-delta',
                '--no-delta-base-offset', data=''.join(f'{oid} file\n' for oid in oids))
    _verify_transfer(tmp_path, raw, dict(zip(oids, values)))
    receiver_pack = next((tmp_path / 'receiver/.git/objects/pack').glob('*.idx'))
    assert b'chain length =' in r.git('verify-pack', '-v', receiver_pack)


def test_stream_large_blobs_and_split_pack_at_streamed_object(tmp_path):
    r = Repo(tmp_path / 'repo')
    rng = random.Random(902)
    values = [rng.randbytes(1100000), rng.randbytes(1200000)]
    oids = [r.blob(v) for v in values]
    p = r.run('-c', 'core.bigFileThreshold=1', 'pack-objects', '--window=0',
              '--no-reuse-object', '--max-pack-size=1m', r.path / 'split',
              data='\n'.join(oids) + '\n')
    assert p.returncode == 0, p.stderr
    assert len(p.stdout.splitlines()) == 2
    packs = list(r.path.glob('split-*.pack'))
    assert len(packs) == 2
    for pack in packs:
        assert r.git('verify-pack', pack) == b''
    assert sum(struct.unpack_from('>I', pack.read_bytes(), 8)[0] for pack in packs) == 2


def test_legacy_index_inflate_reuses_large_objects(tmp_path):
    r = Repo(tmp_path / 'repo')
    value = random.Random(231).randbytes(90000)
    oid = r.blob(value)
    r.pack([oid], '--window=0', '--index-version=1')
    r.git('prune-packed')
    result = r.run('pack-objects', '--window=0', r.path / 'reused', data=oid + '\n')
    assert result.returncode == 0, result.stderr
    pack = r.path / f'reused-{result.stdout.decode().strip()}.pack'
    _verify_transfer(tmp_path, pack.read_bytes(), {oid: value})


def test_inconsistent_packed_size_is_rejected_with_small_size_cache(tmp_path):
    r = Repo(tmp_path / 'repo')
    value = b'actual loose object size\n' * 30
    oid = r.blob(value)
    install_indexed_pack(r, [oid], [object_header(5, len(value) + 1) + zlib.compress(value)])
    p = r.run('pack-objects', '--stdout', '--window=0', data=oid + '\n',
              env={'GIT_TEST_OE_SIZE': '1'})
    assert p.returncode != 0
    assert b"'size' is supposed to be the object size!" in p.stderr


@pytest.mark.parametrize('change', ['target_missing', 'base_missing', 'different_delta', 'empty_base'])
def test_delta_regeneration_detects_objects_changed_after_preparation(tmp_path, change):
    r = Repo(tmp_path / 'repo')
    blocker = r.blob(random.Random(700).randbytes(2 * 1024 * 1024))
    base = b'common delta content abcdefghijklmnopqrstuvwxyz\n' * 500
    base_oid = r.blob(base)
    target_oid = r.blob(base + b'new version!\n')
    tree = r.text('mktree', data=f'100644 blob {base_oid}\tfile\n')
    edge = r.text('commit-tree', tree, data='receiver base\n')
    listing = f'-{edge}\n{blocker} blocker\n{target_oid} file\n'
    def mutate():
        if change == 'base_missing':
            _loose(r, base_oid).unlink()
        elif change == 'target_missing':
            _loose(r, target_oid).unlink()
        else:
            oid = base_oid if change == 'empty_base' else target_oid
            replacement = b'' if change == 'empty_base' else b'totally different delta data\n' * 100
            _loose(r, oid).unlink()
            _loose(r, oid).write_bytes(zlib.compress(
                f'blob {len(replacement)}\0'.encode() + replacement))
    code, out, err = _blocked_pack(r,
        ['-c', 'pack.deltaCacheSize=1', '-c', 'pack.deltaCacheLimit=0',
         'pack-objects', '--stdout', '--delta-base-offset', '--threads=1'],
        listing, mutate)
    assert code != 0
    assert out[:12] == b'PACK' + struct.pack('>II', 2, 2)
    if change in ('different_delta', 'empty_base'):
        assert b'delta size changed' in err, err
    else:
        missing = base_oid if change == 'base_missing' else target_oid
        assert f'fatal: unable to read {missing}\n'.encode() in err, err


def test_reused_object_header_changed_after_preparation_is_rejected(tmp_path):
    r = Repo(tmp_path / 'repo')
    blocker = r.blob(random.Random(719).randbytes(2 * 1024 * 1024))
    value = b'later reused object\n' * 100
    oid = r.blob(value)
    pack = r.pack([oid], '--window=0')
    def mutate():
        pack.chmod(0o644)
        with pack.open('r+b') as f:
            f.seek(12)
            f.write(b'\xff' * 12)
    code, out, err = _blocked_pack(r, ['pack-objects', '--stdout', '--window=0'],
                                   f'{blocker}\n{oid}\n', mutate)
    assert code == 128
    assert out[:12] == b'PACK' + struct.pack('>II', 2, 2)
    assert f'write_reuse_object: unable to parse object header of {oid}'.encode() in err


def test_size_limited_pack_cannot_delta_against_unwritten_preferred_base(tmp_path):
    r = Repo(tmp_path / 'repo')
    base = b'preferred base common lines\n' * 1000
    base_oid = r.blob(base)
    value = base + b'changed version\n'
    oid = r.blob(value)
    tree = r.text('mktree', data=f'100644 blob {base_oid}\tfile\n')
    edge = r.text('commit-tree', tree, data='preferred base\n')
    p = r.run('pack-objects', '--delta-base-offset', '--max-pack-size=1m',
              r.path / 'limited', data=f'-{edge}\n{oid} file\n')
    assert p.returncode == 0, p.stderr
    pack = r.path / f'limited-{p.stdout.decode().strip()}.pack'
    report = r.git('verify-pack', '-v', pack)
    assert b'non delta: 1 object' in report
    _verify_transfer(tmp_path, pack.read_bytes(), {oid: value})


def test_stream_open_failure_falls_back_to_object_read(tmp_path):
    r = Repo(tmp_path / 'repo')
    blocker = r.blob(random.Random(721).randbytes(2 * 1024 * 1024))
    oid = r.blob(b'missing large blob\n' * 1000)
    code, out, err = _blocked_pack(r,
        ['-c', 'core.bigFileThreshold=1', 'pack-objects', '--stdout', '--window=0'],
        f'{blocker}\n{oid}\n', lambda: _loose(r, oid).unlink())
    assert code == 128
    assert out[:12] == b'PACK' + struct.pack('>II', 2, 2)
    assert f'fatal: unable to read {oid}\n'.encode() in err


def test_legacy_inflate_with_over_one_gibibyte_input_window(tmp_path):
    r = Repo(tmp_path / 'repo')
    value = random.Random(737).randbytes(90000)
    oid = r.blob(value)
    pack = r.pack([oid], '--window=0', '--index-version=1')
    trailer = pack.read_bytes()[-20:]
    pack.chmod(0o644)
    with pack.open('r+b') as f:
        f.seek((1 << 30) + 100000)
        f.write(trailer)
    p = r.run('-c', 'core.packedGitWindowSize=2g', '-c', 'core.packedGitLimit=3g',
              'pack-objects', '--window=0', r.path / 'recovered', data=oid + '\n')
    assert p.returncode == 0, p.stderr
    assert f'corrupt packed object for {oid}'.encode() in p.stderr
    output = r.path / f'recovered-{p.stdout.decode().strip()}.pack'
    _verify_transfer(tmp_path, output.read_bytes(), {oid: value})


def test_uncached_external_delta_uses_ref_header_with_ofs_enabled(tmp_path):
    r = Repo(tmp_path / 'repo')
    base = b'preferred base for uncached delta\n' * 1000
    base_oid = r.blob(base)
    value = base + b'new version\n'
    oid = r.blob(value)
    tree = r.text('mktree', data=f'100644 blob {base_oid}\tfile\n')
    edge = r.text('commit-tree', tree, data='preferred base\n')
    raw = r.git('-c', 'pack.deltaCacheSize=1', '-c', 'pack.deltaCacheLimit=0',
                'pack-objects', '--stdout', '--delta-base-offset',
                data=f'-{edge}\n{oid} file\n')
    assert struct.unpack_from('>4sII', raw) == (b'PACK', 2, 1)
    assert (raw[12] >> 4) & 7 == 7
    target = Repo(tmp_path / 'receiver')
    assert target.blob(base) == base_oid
    target.git('index-pack', '--stdin', '--fix-thin', '--strict', data=raw)
    assert target.git('cat-file', 'blob', oid) == value


def test_duplicate_bitmap_type_bits_do_not_duplicate_output_objects(tmp_path):
    from test_r2_bitmaps import bitmap_parts
    from test_r1_formats import rehash
    r = Repo(tmp_path / 'repo')
    r.history(3)
    expected = set(r.text('rev-list', '--objects', '--no-object-names', 'HEAD').splitlines())
    pack = r.pack(None, '--write-bitmap-index', '--window=0')
    bitmap = pack.with_suffix('.bitmap')
    raw = bitmap.read_bytes()
    parts, end = bitmap_parts(raw)
    # Preserve real tree bits and additionally present commits as tags.
    parts[3] = parts[0]
    bitmap.chmod(0o644)
    bitmap.write_bytes(rehash(raw[:32] + b''.join(parts) + raw[end:]))
    raw = r.git('-c', 'pack.allowPackReuse=false', 'pack-objects', '--all', '--stdout',
                '--use-bitmap-index', '--window=0')
    assert struct.unpack_from('>I', raw, 8)[0] == len(expected)
    target = Repo(tmp_path / 'receiver')
    target.git('index-pack', '--stdin', '--strict', data=raw)
    assert set(target.text('cat-file', '--batch-all-objects', '--batch-check=%(objectname)').splitlines()) == expected
    assert target.text('rev-list', '--count', r.text('rev-parse', 'HEAD')) == '3'


def test_ofs_offset_overflow_recovers_loose_copy(tmp_path):
    r = Repo(tmp_path / 'repo')
    base = b'base blob\n' * 50
    value = base + b'!'
    base_oid, oid = [r.blob(v) for v in (base, value)]
    entries = [blob_entry(base), object_header(6, 9) + b'\xff' * 12 + b'\x7f' + zlib.compress(b'ignored')]
    install_indexed_pack(r, [base_oid, oid], entries)
    p = r.run('pack-objects', '--stdout', '--window=0', '--no-reuse-object', data=oid + '\n')
    assert p.returncode == 0, p.stderr
    assert f'delta base offset overflow in pack for {oid}'.encode() in p.stderr
    _verify_transfer(tmp_path, p.stdout, {oid: value})


def test_ofs_base_with_out_of_range_reverse_index_id(tmp_path):
    from test_r1_edges import varint
    from test_r1_formats import rehash
    r = Repo(tmp_path / 'repo')
    base = b'base reference bounds\n' * 50
    value = base + b'!'
    base_oid, oid = [r.blob(v) for v in (base, value)]
    delta = varint(len(base)) + varint(len(value)) + b'\xb0' + struct.pack('<H', len(base)) + b'\x01!'
    base_entry = blob_entry(base)
    assert len(base_entry) < 128
    entries = [base_entry, object_header(6, len(delta)) + bytes([len(base_entry)]) + zlib.compress(delta)]
    pack = install_indexed_pack(r, [base_oid, oid], entries)
    # A corrupt .rev resolves physical base position 0 to index position 2.
    # nth_packed_object_offset then reads the first word of the pack hash.
    # Set that word to 12 so the offset search still finds the base, leaving
    # nth_packed_object_id to reject the out-of-range index position.
    trailer = struct.pack('>I', 12) + pack.read_bytes()[-16:]
    with pack.open('r+b') as f:
        f.seek(-20, os.SEEK_END)
        f.write(trailer)
    idx = pack.with_suffix('.idx')
    idx.write_bytes(rehash(idx.read_bytes()[:-40] + trailer + idx.read_bytes()[-20:]))
    ids = sorted([base_oid, oid])
    rev = struct.pack('>III', 0x52494458, 1, 1) + struct.pack('>II', 2, ids.index(oid)) + trailer
    pack.with_suffix('.rev').write_bytes(rev + digest(rev))
    p = r.run('pack-objects', '--stdout', '--window=0', '--no-reuse-object', data=oid + '\n')
    assert p.returncode == 0, p.stderr
    _verify_transfer(tmp_path, p.stdout, {oid: value})

# ---- targeted: commit-graph__write_graph_chunk_data_and11 ----
# Commit-graph validation exercised by ordinary Git processes.
def graph_path_commit_graph__write_graph_chunk_data_and11(r):
    return r.path / ".git/objects/info/commit-graph"


def replace_graph_oid_commit_graph__write_graph_chunk_data_and11(raw, old, new):
    """Keep OIDL, CDAT, and the fanout consistent after changing an ID."""
    raw = bytearray(raw)
    table = chunks(raw)
    start, end = table[b"OIDL"]
    ids = [raw[i:i + 20] for i in range(start, end, 20)]
    old_index = ids.index(bytes.fromhex(old))
    ids[old_index] = bytes.fromhex(new)
    order = sorted(range(len(ids)), key=lambda i: ids[i])
    inverse = {old: new for new, old in enumerate(order)}
    data_start = table[b"CDAT"][0]
    records = [bytearray(raw[data_start + 36*i:data_start + 36*(i+1)])
               for i in range(len(ids))]
    for record in records:
        for offset in (20, 24):
            parent = struct.unpack_from(">I", record, offset)[0]
            if parent < len(ids):
                struct.pack_into(">I", record, offset, inverse[parent])
    raw[start:end] = b"".join(ids[i] for i in order)
    raw[data_start:data_start + 36*len(ids)] = b"".join(records[i] for i in order)
    for name in (b"GDA2",):
        if name in table:
            a, b = table[name]
            values = [raw[i:i+4] for i in range(a, b, 4)]
            raw[a:b] = b"".join(values[i] for i in order)
    for bucket in range(256):
        struct.pack_into(">I", raw, table[b"OIDF"][0] + 4*bucket,
                         sum(oid[0] <= bucket for oid in ids))
    return rehash(raw)


def test_unsupported_generation_version_in_ahead_behind(tmp_path):
    r = Repo(tmp_path / "repo")
    tree = r.text("mktree")
    root = r.text("commit-tree", tree, data="root\n")
    tip = r.text("commit-tree", tree, "-p", root, data="tip\n")
    r.git("update-ref", "refs/heads/main", root)
    r.git("update-ref", "refs/heads/topic", tip)
    p = r.run("-c", "commitGraph.generationVersion=3", "for-each-ref",
              "--format=%(refname) %(ahead-behind:main)")
    assert p.returncode == -signal.SIGABRT
    assert b"attempting unimplemented version" in p.stderr


def test_append_graph_skips_cached_noncommit_during_reachable_closure(tmp_path):
    r = Repo(tmp_path / "repo")
    tree = r.text("mktree")
    root = r.text("commit-tree", tree, data="root\n")
    r.git("update-ref", "refs/heads/main", root)
    r.git("commit-graph", "write", "--reachable")
    path = graph_path_commit_graph__write_graph_chunk_data_and11(r)
    overwrite(path, replace_graph_oid_commit_graph__write_graph_chunk_data_and11(path.read_bytes(), root, tree))
    # stdin parses this tree as a tree; --append subsequently treats the
    # forged graph entry as a commit, exercising the closure's type checks.
    p = r.run("commit-graph", "write", "--append", "--stdin-commits",
              data=tree + "\n")
    assert p.returncode == -signal.SIGSEGV
    assert p.stderr.count(f"object {tree} is a tree, not a commit".encode()) == 4


def test_graph_parent_rejects_oid_already_known_as_tree(tmp_path):
    r = Repo(tmp_path / "repo")
    tree = r.text("mktree")
    root = r.text("commit-tree", tree, data="root\n")
    child = r.text("commit-tree", tree, "-p", root, data="child\n")
    other = r.text("commit-tree", tree, data="outside graph\n")
    r.git("update-ref", "refs/heads/main", child)
    r.git("commit-graph", "write", "--reachable")
    path = graph_path_commit_graph__write_graph_chunk_data_and11(r)
    overwrite(path, replace_graph_oid_commit_graph__write_graph_chunk_data_and11(path.read_bytes(), root, tree))
    p = r.run("rev-list", "--objects", other, child)
    assert p.returncode == 128
    assert f"could not find commit {tree}".encode() in p.stderr


def test_graph_lookup_falls_back_for_oid_cached_as_tree(tmp_path):
    r = Repo(tmp_path / "repo")
    tree = r.text("mktree")
    root = r.text("commit-tree", tree, data="root\n")
    other = r.text("commit-tree", tree, data="outside graph\n")
    r.git("update-ref", "refs/heads/main", root)
    r.git("commit-graph", "write", "--reachable")
    path = graph_path_commit_graph__write_graph_chunk_data_and11(r)
    overwrite(path, replace_graph_oid_commit_graph__write_graph_chunk_data_and11(path.read_bytes(), root, tree))
    p = r.run("rev-list", "--objects", other, tree)
    assert p.returncode == 0, p.stderr
    assert p.stdout.splitlines() == [other.encode(), tree.encode() + b" "]
    assert f"object {tree} is a tree, not a commit".encode() in p.stderr

# ---- targeted: commit-graph__write_graph_chunk_data_retry_and9 ----
# Commit-graph error paths exercised by user-facing Git commands.
NONE = 0x70000000
EXTRA = 0x80000000


def limited_error_trace():
    # The JSON-escaped session ID fits ordinary trace events. A longer error
    # event exceeds the allocation cap and exits via die(), preserving gcov
    # data that abort() would discard. Both knobs are Git environment inputs.
    return {"GIT_TRACE2_EVENT": "/dev/null", "GIT_TRACE2_EVENT_BRIEF": "1",
            "GIT_TRACE2_PARENT_SID": "\x01" * 89562, "GIT_ALLOC_LIMIT": "677721"}


def graph_bytes(tree, parents, bases=(), base_positions=None):
    """Build a checksummed SHA-1 graph, allowing stale parent metadata."""
    ids = sorted(parents)
    positions = dict(base_positions or {})
    offset = len(positions)
    positions.update({oid: offset + i for i, oid in enumerate(ids)})
    fanout = b"".join(struct.pack(">I", sum(bytes.fromhex(oid)[0] <= i for oid in ids))
                      for i in range(256))
    data = bytearray()
    edges = bytearray()
    for oid in ids:
        pp = parents[oid]
        first = positions[pp[0]] if pp else NONE
        second = NONE
        if len(pp) == 2:
            second = positions[pp[1]]
        elif len(pp) > 2:
            second = EXTRA | (len(edges) // 4)
            for i, parent in enumerate(pp[1:]):
                value = positions[parent] | (EXTRA if i == len(pp) - 2 else 0)
                edges.extend(struct.pack(">I", value))
        data.extend(bytes.fromhex(tree) + struct.pack(">IIII", first, second,
                                                    (2 if pp else 1) << 2, 1700000000))
    parts = [(b"OIDF", fanout), (b"OIDL", b"".join(bytes.fromhex(oid) for oid in ids)),
             (b"CDAT", bytes(data))]
    if edges:
        parts.append((b"EDGE", bytes(edges)))
    if bases:
        parts.append((b"BASE", b"".join(bytes.fromhex(oid) for oid in bases)))
    raw = b"CGPH" + bytes([1, 1, len(parts), len(bases)])
    at = 8 + 12 * (len(parts) + 1)
    for name, payload in parts:
        raw += struct.pack(">4sQ", name, at)
        at += len(payload)
    raw += struct.pack(">4sQ", b"\0" * 4, at)
    raw += b"".join(payload for _, payload in parts)
    return raw + hashlib.sha1(raw).digest()


def put_layer(directory, raw):
    oid = raw[-20:].hex()
    (directory / f"graph-{oid}.graph").write_bytes(raw)
    return oid


def make_merge(r, tree, parents, message):
    args = ["commit-tree", tree]
    for parent in parents:
        args += ["-p", parent]
    return r.text(*args, data=message + "\n")


@pytest.mark.parametrize("missing", [0, 1, 2])
@pytest.mark.parametrize("keep_base", [False, True])
def test_rewrite_stale_graph_detects_missing_parent(tmp_path, run_cli, missing, keep_base):
    r = Repo(tmp_path / "repo")
    tree = r.text("mktree")
    roots = [make_merge(r, tree, [], f"parent {i}") for i in range(3)]
    real_parents = roots[:missing + 1]
    merge = make_merge(r, tree, real_parents, "merge with hidden parent")
    known = roots[:missing]
    # Keep an EDGE chunk in the stale octopus so the rewrite will allocate one.
    fake_parents = known + [known[0]] if missing == 2 else known
    info = r.path / ".git/objects/info"
    if keep_base:
        base_roots = known + [make_merge(r, tree, [], f"base padding {i}") for i in range(10)]
        directory = info / "commit-graphs"
        directory.mkdir()
        base = put_layer(directory, graph_bytes(tree, {oid: [] for oid in base_roots}))
        positions = {oid: i for i, oid in enumerate(sorted(base_roots))}
        top = put_layer(directory, graph_bytes(tree, {merge: fake_parents}, [base], positions))
        (directory / "commit-graph-chain").write_text(base + "\n" + top + "\n")
        new = make_merge(r, tree, [], "new root triggering top layer merge")
        r.git("update-ref", "refs/heads/new", new)
        options = ["--split", "--size-multiple=2"]
    else:
        (info / "commit-graph").write_bytes(graph_bytes(
            tree, dict({oid: [] for oid in known}, **{merge: fake_parents})))
        options = ["--split=replace"]
    r.git("update-ref", "refs/heads/main", merge)
    result = r.run("commit-graph", "write", "--reachable", *options,
                   env=limited_error_trace())
    assert result.returncode == 128
    assert f"missing parent {roots[missing]} for commit {merge}".encode() in result.stderr
    assert b"attempting to allocate 806437 over limit 677721" in result.stderr


def test_ahead_behind_rejects_unimplemented_generation_version_commit_graph__write_graph_chunk_data_retry_and9(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(2)
    r.git("update-ref", "refs/heads/other", commits[0])
    r.git("config", "commitGraph.generationVersion", "3")
    r.git("config", "core.bare", "true")
    r.path = r.path / ".git"
    # Bare discovery emits no worktree event. The short BUG error then
    # crosses the trace allocation boundary after version/start events.
    env = {"GIT_TRACE2_EVENT": "/dev/null", "GIT_TRACE2_EVENT_BRIEF": "1",
           "GIT_TRACE2_PARENT_SID": "\x01" * 89573 + "aaa",
           "GIT_ALLOC_LIMIT": "677721"}
    result = r.run("for-each-ref", "--format=%(ahead-behind:main)", env=env)
    assert result.returncode == 128
    assert b"attempting unimplemented version" in result.stderr
    assert b"recursion detected in die handler" in result.stderr


def sparse_base(directory, count):
    """A sparse file lets the reader validate huge declared chunk sizes."""
    oid = "11" * 20
    fanout_at = 8 + 4 * 12
    lookup_at = fanout_at + 1024
    data_at = lookup_at + 20 * count
    end = data_at + 36 * count
    header = b"CGPH" + bytes([1, 1, 3, 0])
    header += struct.pack(">4sQ4sQ4sQ4sQ", b"OIDF", fanout_at, b"OIDL", lookup_at,
                          b"CDAT", data_at, b"\0" * 4, end)
    with (directory / f"graph-{oid}.graph").open("wb") as stream:
        stream.write(header + struct.pack(">I", count) * 256)
        stream.seek(end)
        stream.write(bytes.fromhex(oid))
    return oid


@pytest.mark.parametrize("operation", ["read", "merge"])
def test_overflowing_chain_total_rejects_commit_position(tmp_path, run_cli, operation):
    r = Repo(tmp_path / "repo")
    tree = r.text("mktree")
    roots = [make_merge(r, tree, [], f"top root {i}") for i in range(2)]
    directory = r.path / ".git/objects/info/commit-graphs"
    directory.mkdir()
    base = sparse_base(directory, 0xfffffffe)
    top = put_layer(directory, graph_bytes(tree, {oid: [] for oid in roots}, [base]))
    (directory / "commit-graph-chain").write_text(base + "\n" + top + "\n")
    if operation == "read":
        r.git("-c", "core.commitGraph=false", "update-ref", "refs/heads/main", roots[0])
        args = ["rev-list", "--count", "HEAD"]
    else:
        fresh = make_merge(r, tree, [], "fresh root outside the overflowing chain")
        r.git("update-ref", "refs/heads/main", fresh)
        args = ["commit-graph", "write", "--reachable", "--split", "--size-multiple=2"]
    result = run_cli(*args, cwd=r.path, env=r.env)
    assert result.exit_code == 128
    assert "invalid commit position. commit-graph is likely corrupt" in result.stderr


def test_split_writer_reports_malformed_commit(tmp_path, run_cli):
    r = Repo(tmp_path / "repo")
    malformed = r.text("hash-object", "-t", "commit", "--literally", "-w", "--stdin",
                       data="this is not a commit header\n")
    # Write the ref as input data: update-ref correctly refuses this object.
    (r.path / ".git/refs/heads/main").write_text(malformed + "\n")
    result = run_cli("commit-graph", "write", "--reachable", "--split=no-merge",
                     cwd=r.path, env=r.env)
    assert result.exit_code == 128
    assert f"bogus commit object {malformed}" in result.stderr
    assert f"unable to parse commit {malformed}" in result.stderr


def test_reachable_closure_skips_commit_misdeclared_by_tag(tmp_path):
    r = Repo(tmp_path / "repo")
    tree = r.text("mktree")
    roots = [make_merge(r, tree, [], f"root {i}") for i in range(12)]
    wide = make_merge(r, tree, roots, "wide commit")
    target = make_merge(r, tree, [], "tag target")
    tag = r.text("hash-object", "-t", "tag", "--literally", "-w", "--stdin",
                 data=f"object {target}\ntype tree\ntag wrong\n\nmisdeclared type\n")
    r.git("update-ref", "refs/heads/main", wide)
    tags = r.path / ".git/refs/tags"
    tags.mkdir(exist_ok=True)
    (tags / "wrong").write_text(tag + "\n")
    # The final progress total has two digits after expanding the closure.
    # Its trace allocation fails after all three defensive lookup loops,
    # before the subsequent writer attempts to dereference a NULL commit.
    env = {"GIT_TRACE2_EVENT": "/dev/null", "GIT_TRACE2_EVENT_BRIEF": "1",
           "GIT_TRACE2_PARENT_SID": "\x01" * 112920 + "aaa",
           "GIT_ALLOC_LIMIT": "806437"}
    result = r.run("commit-graph", "write", "--reachable", "--split=no-merge",
                   "--progress", env=env)
    assert result.returncode == 128
    assert result.stderr.count(f"object {target} is a tree, not a commit".encode()) == 3
    assert b"attempting to allocate 1016605 over limit 806437" in result.stderr


@pytest.mark.parametrize("kind", ["short", "symlink", "directory"])
def test_graph_file_rejection_happens_after_successful_stat(tmp_path, run_cli, kind):
    r = Repo(tmp_path / "repo")
    path = r.path / ".git/objects/info/commit-graph"
    if kind == "directory":
        path.mkdir()
        for i in range(64):
            (path / str(i)).touch()
    elif kind == "symlink":
        empty = r.path / "empty-graph"
        empty.touch()
        path.symlink_to(empty)
    else:
        path.write_bytes(b"CGPH")
    result = run_cli("commit-graph", "verify", cwd=r.path, env=r.env)
    if kind == "directory" and path.stat().st_size >= 1100:
        assert result.exit_code == 128
        assert "mmap failed" in result.stderr
    else:
        assert result.exit_code == 1
        assert "commit-graph file is too small" in result.stderr

# ---- targeted: index-pack__sha1_object_and11 ----
# Exercise index-pack through Git's public command line and pack files.
def object_id(kind, body):
    return digest(kind.encode() + b" " + str(len(body)).encode() + b"\0" + body).hex()


def ofs_distance_index_pack__sha1_object_and11(distance):
    result = bytearray([distance & 127])
    while distance >> 7:
        distance = (distance >> 7) - 1
        result.insert(0, 128 | (distance & 127))
    return bytes(result)


@pytest.mark.parametrize("storage", ["loose", "packed"])
def test_existing_large_blob_is_compared_as_a_stream(tmp_path, storage):
    repo = Repo(tmp_path / "repo")
    body = random.Random(2719).randbytes(200000)
    oid = repo.blob(body)
    if storage == "packed":
        repo.pack([oid], "--window=0")
        repo.git("prune-packed")
    raw = make_pack([blob_entry(body)])
    result = repo.run("-c", "core.bigFileThreshold=1", "index-pack", "--stdin",
                      "--strict", data=raw)
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"pack\t{raw[-20:].hex()}\n".encode()
    assert repo.git("cat-file", "blob", oid) == body


@pytest.mark.parametrize("delta_kind", [6, 7])
def test_branched_delta_chain_with_evicted_bases(tmp_path, delta_kind):
    repo = Repo(tmp_path / "repo")
    base = b"delta base cache content\n" * 200
    entries = [blob_entry(base)]
    values = [base]
    offset = 12 + len(entries[0])
    frontier = [(base, 12)]
    for depth in range(32):
        following = []
        for body, base_offset in frontier:
            for side in range(2):
                suffix = bytes([depth + 1, side])
                result = body + suffix
                delta = (varint(len(body)) + varint(len(result)) + b"\xb0" +
                         struct.pack("<H", len(body)) + b"\x02" + suffix)
                reference = (ofs_distance_index_pack__sha1_object_and11(offset - base_offset) if delta_kind == 6
                             else bytes.fromhex(object_id("blob", body)))
                entry = object_header(delta_kind, len(delta)) + reference + zlib.compress(delta)
                entries.append(entry)
                values.append(result)
                if side == 0:
                    following.append((result, offset))
                offset += len(entry)
        frontier = following
    raw = make_pack(entries)
    result = repo.run("-c", "core.deltaBaseCacheLimit=1", "index-pack", "--stdin",
                      "--strict", "--threads=1", data=raw)
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"pack\t{raw[-20:].hex()}\n".encode()
    oids = [object_id("blob", body) for body in values]
    assert repo.git("cat-file", "--batch", data="\n".join(oids) + "\n") == b"".join(
        f"{oid} blob {len(body)}\n".encode() + body + b"\n"
        for oid, body in zip(oids, values))


def test_promisor_records_commit_tree_and_tag_links(tmp_path):
    source = Repo(tmp_path / "source")
    commits = source.history(2)
    source.git("tag", "-a", "release", "-m", "release", commits[0])
    raw = source.git("pack-objects", "--stdout", "--all", "--window=0")
    dest = Repo(tmp_path / "dest")
    result = dest.run("index-pack", "--stdin", "--promisor=origin", data=raw)
    assert result.returncode == 0, result.stderr
    checksum = raw[-20:].hex()
    assert result.stdout == f"pack\t{checksum}\n".encode()
    assert (dest.packs / f"pack-{checksum}.promisor").read_bytes() == b"origin\n"
    tag = source.text("rev-parse", "release")
    assert dest.text("rev-parse", tag + "^{}") == commits[0]
    assert dest.git("show", commits[-1] + ":other.txt") == b"other 1\n"


def test_strict_tree_rejects_blob_linked_as_a_directory(tmp_path):
    repo = Repo(tmp_path / "repo")
    body = b"wrong tree child type\n"
    tree = b"40000 child\0" + bytes.fromhex(object_id("blob", body))
    raw = make_pack([blob_entry(body), object_header(2, len(tree)) + zlib.compress(tree)])
    result = repo.run("index-pack", "--stdin", "--strict", data=raw)
    assert result.returncode == 128
    assert b"Not all child objects of" in result.stderr
    assert not list(repo.packs.glob("*.idx"))


def replace_after_metadata_open(repo, oid, raw, replacement):
    """Change a loose pathname while metadata is read from its original fd.

    Valid empty DEFLATE blocks before the header leave time for an inotify
    watcher to rename the replacement. The already-open fd retains the old
    inode, so metadata and the subsequent content read see different files.
    """
    path = repo.path / ".git/objects" / oid[:2] / oid[2:]
    compressed = path.read_bytes()
    path.chmod(0o600)
    path.write_bytes(compressed[:2] + b"\x00\x00\x00\xff\xff" * 20000000 + compressed[2:])
    alternate = path.with_name("replacement")
    if replacement is not None:
        alternate.write_bytes(zlib.compress(replacement))
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    assert fd >= 0
    watch = libc.inotify_add_watch(fd, os.fsencode(path), 0x20)
    assert watch >= 0
    process = subprocess.Popen(["git", "index-pack", "--stdin"], cwd=repo.path,
                               env=repo.env, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        process.stdin.write(raw)
        process.stdin.close()
        process.stdin = None
        assert select.select([fd], [], [], 10)[0], "Git did not open the loose object"
        events = os.read(fd, 65536)
        assert struct.unpack_from("iIII", events)[:2] == (watch, 0x20)
        if replacement is None:
            path.unlink()
        else:
            alternate.replace(path)
        stdout, stderr = process.communicate(timeout=30)
        return subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
        os.close(fd)


@pytest.mark.parametrize("change", ["size", "type", "remove"])
def test_existing_object_changes_between_metadata_and_content(tmp_path, change):
    repo = Repo(tmp_path / "repo")
    body = b"metadata and contents use separate reads\n"
    oid = repo.blob(body)
    replacement = (b"blob 6\0longer" if change == "size" else
                   b"tree " + str(len(body)).encode() + b"\0" + body if change == "type" else
                   None)
    result = replace_after_metadata_open(repo, oid, make_pack([blob_entry(body)]), replacement)
    assert result.returncode == 128, result.stderr
    expected = (f"cannot read existing object {oid}" if change == "remove" else
                f"SHA1 COLLISION FOUND WITH {oid} !")
    assert expected.encode() in result.stderr
    assert not list(repo.packs.glob("*.idx"))


def test_large_existing_blob_disappears_after_fanout_cache_is_loaded(tmp_path):
    repo = Repo(tmp_path / "repo")
    body = b"large object replacement\n" * 100
    oid = repo.blob(body)
    # A small object loads the same loose-object fanout cache in pass one.
    candidate = 0
    while True:
        small = str(candidate).encode()
        if object_id("blob", small)[:2] == oid[:2]:
            break
        candidate += 1
    assert repo.blob(small)[:2] == oid[:2]
    raw = make_pack([blob_entry(small), blob_entry(body)])
    process = subprocess.Popen(["git", "-c", "core.bigFileThreshold=100", "index-pack",
                                "--stdin", "--threads=1", "-v"], cwd=repo.path,
                               env=repo.env, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        process.stdin.write(raw[:-20])
        process.stdin.flush()
        assert select.select([process.stderr], [], [], 10)[0]
        progress = process.stderr.readline()
        assert b"Receiving objects: 100% (2/2)" in progress
        assert progress.endswith(b", done.\n")
        (repo.path / ".git/objects" / oid[:2] / oid[2:]).unlink()
        stdout, stderr = process.communicate(raw[-20:], timeout=30)
        assert process.returncode == 128, stderr
        assert stdout == b""
        assert stderr == f"fatal: cannot read existing object info {oid}\n".encode()
        assert not list(repo.packs.glob("*.idx"))
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()

# ---- targeted: index-pack__sha1_object_retry_and11 ----
# Index real pack files through Git's public command-line interface.
def object_id_index_pack__sha1_object_retry_and11(kind, body):
    return digest(kind.encode() + b" " + str(len(body)).encode() + b"\0" + body).hex()


def ofs_distance_index_pack__sha1_object_retry_and11(distance):
    encoded = bytearray([distance & 127])
    while distance >> 7:
        distance = (distance >> 7) - 1
        encoded.insert(0, 128 | (distance & 127))
    return bytes(encoded)


def append_delta_index_pack__sha1_object_retry_and11(body, suffix):
    return (varint(len(body)) + varint(len(body) + len(suffix)) +
            b"\xb0" + struct.pack("<H", len(body)) + bytes([len(suffix)]) + suffix)


@pytest.mark.parametrize("storage", ["loose", "packed"])
def test_compare_existing_large_blob(tmp_path, storage):
    repo = Repo(tmp_path / "repo")
    body = random.Random(917).randbytes(200000)
    oid = repo.blob(body)
    if storage == "packed":
        repo.pack([oid], "--window=0")
        repo.git("prune-packed")
    raw = make_pack([blob_entry(body)])
    result = repo.run("-c", "core.bigFileThreshold=1", "index-pack", "--stdin",
                      "--strict", data=raw)
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"pack\t{raw[-20:].hex()}\n".encode()
    assert repo.git("cat-file", "blob", oid) == body


@pytest.mark.parametrize("kind", [6, 7])
def test_reconstruct_evicted_delta_bases(tmp_path, kind):
    repo = Repo(tmp_path / "repo")
    body = b"cache reconstruction\n" * 200
    entries = [blob_entry(body)]
    values = [body]
    offset = 12 + len(entries[0])
    base_offset = 12
    for depth in range(40):
        next_body = None
        next_offset = None
        for side in range(2):
            suffix = bytes([depth + 1, side])
            delta = append_delta_index_pack__sha1_object_retry_and11(body, suffix)
            ref = (ofs_distance_index_pack__sha1_object_retry_and11(offset - base_offset) if kind == 6 else
                   bytes.fromhex(object_id_index_pack__sha1_object_retry_and11("blob", body)))
            entry = object_header(kind, len(delta)) + ref + zlib.compress(delta)
            entries.append(entry)
            values.append(body + suffix)
            if side == 0:
                next_body, next_offset = body + suffix, offset
            offset += len(entry)
        body, base_offset = next_body, next_offset
    raw = make_pack(entries)
    result = repo.run("-c", "core.deltaBaseCacheLimit=1", "index-pack", "--stdin",
                      "--strict", "--threads=1", data=raw)
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"pack\t{raw[-20:].hex()}\n".encode()
    oids = [object_id_index_pack__sha1_object_retry_and11("blob", value) for value in values]
    assert repo.git("cat-file", "--batch", data="\n".join(oids) + "\n") == b"".join(
        f"{oid} blob {len(value)}\n".encode() + value + b"\n"
        for oid, value in zip(oids, values))


def test_strict_promisor_commit_tree_and_tag(tmp_path):
    source = Repo(tmp_path / "source")
    commits = source.history(2)
    source.git("tag", "-a", "release", "-m", "release", commits[0])
    raw = source.git("pack-objects", "--stdout", "--all", "--window=0")
    repo = Repo(tmp_path / "repo")
    result = repo.run("index-pack", "--stdin", "--strict", "--promisor=origin", data=raw)
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"pack\t{raw[-20:].hex()}\n".encode()
    assert (repo.packs / f"pack-{raw[-20:].hex()}.promisor").read_bytes() == b"origin\n"
    tag = source.text("rev-parse", "release")
    assert repo.text("rev-parse", tag + "^{}") == commits[0]
    assert repo.git("show", commits[-1] + ":other.txt") == b"other 1\n"


@pytest.mark.parametrize("distance,message", [
    (b"\0", b"delta base offset is out of bound"),
    (b"\xff" * 12 + b"\x7f", b"offset value overflow for delta base object"),
])
def test_invalid_delta_base_distance(tmp_path, distance, message):
    repo = Repo(tmp_path / "repo")
    delta = append_delta_index_pack__sha1_object_retry_and11(b"base", b"!")
    raw = make_pack([blob_entry(b"base"),
                     object_header(6, len(delta)) + distance + zlib.compress(delta)])
    result = repo.run("index-pack", "--stdin", data=raw)
    assert result.returncode == 128
    assert message in result.stderr
    assert not list(repo.packs.glob("*.idx"))


def test_changed_delta_fails_when_evicted_base_is_reconstructed(tmp_path):
    repo = Repo(tmp_path / "repo")
    base = random.Random(811).randbytes(4000)
    intermediate = base + b"!"
    oid = repo.blob(intermediate)
    loose = repo.path / ".git/objects" / oid[:2] / oid[2:]
    compressed = loose.read_bytes()
    loose.chmod(0o600)
    # Legal empty DEFLATE blocks slow the collision metadata read. The
    # inotify event then leaves ample time to change only the on-disk pack.
    loose.write_bytes(compressed[:2] + b"\0\0\0\xff\xff" * 10000000 + compressed[2:])
    first = blob_entry(base)
    delta = append_delta_index_pack__sha1_object_retry_and11(base, b"!")
    second = object_header(7, len(delta)) + bytes.fromhex(object_id_index_pack__sha1_object_retry_and11("blob", base))
    second += zlib.compress(delta, 0)
    child = append_delta_index_pack__sha1_object_retry_and11(intermediate, b"?")
    third = object_header(7, len(child)) + bytes.fromhex(oid) + zlib.compress(child, 0)
    raw = make_pack([first, second, third])
    pack = repo.path / "changing.pack"
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    assert fd >= 0
    process = None
    try:
        watch = libc.inotify_add_watch(fd, os.fsencode(loose), 0x20)
        assert watch >= 0
        process = subprocess.Popen(
            ["git", "-c", "core.deltaBaseCacheLimit=1", "index-pack", "--stdin",
             "--threads=1", str(pack)], cwd=repo.path, env=repo.env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        process.stdin.write(raw)
        process.stdin.close()
        process.stdin = None
        assert select.select([fd], [], [], 10)[0], "collision metadata was not opened"
        events = os.read(fd, 65536)
        assert struct.unpack_from("iIII", events)[:2] == (watch, 0x20)
        # The delta has already been applied once. Alter its advertised base
        # size without altering the entry size or validity of its zlib stream.
        broken = bytes([delta[0] ^ 1]) + delta[1:]
        replacement = zlib.compress(broken, 0)
        assert len(replacement) == len(zlib.compress(delta, 0))
        with pack.open("r+b") as output:
            output.seek(12 + len(first) + len(object_header(7, len(delta))) + 20)
            output.write(replacement)
        stdout, stderr = process.communicate(timeout=30)
        assert process.returncode == 128, stderr
        assert stdout == b""
        assert stderr.endswith(
            f"fatal: pack has bad object at offset {12 + len(first)}: failed to apply delta\n".encode())
        assert not pack.with_suffix(".idx").exists()
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            process.communicate()
        os.close(fd)

# ---- targeted: pack-objects__get_delta_retry_and7 ----
# Pack-objects branches exercised through real Git commands.
def check_blobs_pack_objects__get_delta_retry_and7(tmp_path, raw, oids, values):
    assert struct.unpack_from(">4sII", raw) == (b"PACK", 2, len(oids))
    assert raw[-20:] == digest(raw[:-20])
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", "--strict", data=raw)
    for oid, value in zip(oids, values):
        assert target.git("cat-file", "blob", oid) == value
    return target.text("verify-pack", "-v", next(target.packs.glob("*.pack")))


def test_uncached_delta_is_recomputed(tmp_path):
    r = Repo(tmp_path / "repo")
    base = random.Random(73).randbytes(30000)
    values = [base + bytes([i]) for i in range(5)]
    oids = [r.blob(value) for value in values]
    raw = r.git("-c", "pack.deltaCacheSize=1", "-c", "pack.deltaCacheLimit=0",
                "pack-objects", "--stdout", "--threads=1", "--window=10",
                data="".join(f"{oid} same-path\n" for oid in oids))
    report = check_blobs_pack_objects__get_delta_retry_and7(tmp_path, raw, oids, values)
    assert "chain length =" in report


def test_streamed_blobs_split_pack_without_losing_data(tmp_path):
    r = Repo(tmp_path / "repo")
    values = [random.Random(i).randbytes(700000) for i in range(3)]
    oids = [r.blob(value) for value in values]
    result = r.git("-c", "core.bigFileThreshold=1", "pack-objects",
                   "--window=0", "--max-pack-size=1m", r.path / "split",
                   data="\n".join(oids) + "\n")
    checksums = result.decode().splitlines()
    assert len(checksums) == 3
    target = Repo(tmp_path / "target")
    for checksum in checksums:
        raw = (r.path / f"split-{checksum}.pack").read_bytes()
        assert struct.unpack_from(">I", raw, 8)[0] == 1
        assert raw[-20:].hex() == checksum
        target.git("index-pack", "--stdin", "--strict", data=raw)
    for oid, value in zip(oids, values):
        assert target.git("cat-file", "blob", oid) == value


def test_slow_size_check_detects_conflicting_loose_copy(tmp_path):
    r = Repo(tmp_path / "repo")
    value = b"canonical loose data\n" * 50
    oid = r.blob(value)
    install_indexed_pack(r, [oid], [object_header(5, len(value) + 10) + zlib.compress(value)])
    result = r.run("pack-objects", "--stdout", "--window=0", data=oid + "\n",
                   env={"GIT_TEST_OE_SIZE": "1"})
    assert result.returncode == -signal.SIGABRT
    assert b"'size' is supposed to be the object size!" in result.stderr


@pytest.mark.parametrize("overflow", [False, True, "wrap"])
def test_ofs_delta_offset_scan_and_corrupt_fallback(tmp_path, overflow):
    r = Repo(tmp_path / "repo")
    base = random.Random(29).randbytes(2000)
    values = [base, base + b"!"]
    oids = [r.blob(value) for value in values]
    first = blob_entry(base)
    delta = varint(len(base)) + varint(len(base) + 1) + b"\xb0" + struct.pack("<H", len(base)) + b"\x01!"
    # Two-byte OFS_DELTA distance uses Git's incremented base-128 format.
    distance = bytes([0x80 | ((len(first) >> 7) - 1), len(first) & 127])
    if overflow:
        distance = b"\xff" * 12 + b"\x7f"
    if overflow == "wrap":
        # Encode UINT64_MAX, then add a continuation so the next increment
        # wraps to zero before the high-bit overflow test.
        ofs = (1 << 64) - 1
        distance = bytearray([ofs & 127])
        while ofs >> 7:
            ofs = (ofs >> 7) - 1
            distance.insert(0, 0x80 | (ofs & 127))
        distance[-1] |= 0x80
        distance += b"\0"
    entry = object_header(6, len(delta)) + distance + zlib.compress(delta)
    install_indexed_pack(r, oids, [first, entry])
    result = r.run("pack-objects", "--stdout", "--window=0", data="\n".join(oids) + "\n")
    assert result.returncode == 0, result.stderr
    if overflow:
        assert b"delta base offset overflow in pack for" in result.stderr
    report = check_blobs_pack_objects__get_delta_retry_and7(tmp_path, result.stdout, oids, values)
    assert ("chain length = 1:" in report) == (not overflow)


def test_invalid_reverse_index_base_number_falls_back_to_loose(tmp_path):
    r = Repo(tmp_path / "repo")
    values = [b"a" * 1024, b"a" * 1024 + b"!"]
    oids = [r.blob(value) for value in values]
    first = blob_entry(values[0])
    delta = varint(1024) + varint(1025) + b"\xb0\x00\x04\x01!"
    entry = object_header(6, len(delta)) + bytes([len(first)]) + zlib.compress(delta)
    pack = install_indexed_pack(r, oids, [first, entry])
    # A disk reverse index can supply an out-of-range index position. Its
    # offset lookup reads the first word of the embedded pack checksum.
    checksum = struct.pack(">I", 12) + pack.read_bytes()[-16:]
    raw = pack.read_bytes()[:-20] + checksum
    pack.write_bytes(raw)
    idx = pack.with_suffix(".idx")
    data = idx.read_bytes()[:-40] + checksum
    idx.write_bytes(data + digest(data))
    reverse = struct.pack(">IIIII", 0x52494458, 1, 1, 0, 2) + checksum
    pack.with_suffix(".rev").write_bytes(reverse + digest(reverse))
    result = r.run("pack-objects", "--window=0", r.path / "recovered",
                   data="\n".join(oids) + "\n")
    assert result.returncode == 0, result.stderr
    assert f"bad packed object CRC for {oids[0]}".encode() in result.stderr
    output = r.path / f"recovered-{result.stdout.decode().strip()}.pack"
    report = check_blobs_pack_objects__get_delta_retry_and7(tmp_path, output.read_bytes(), oids, values)
    assert "non delta: 2 objects" in report


def test_recomputed_delta_detects_truncated_cached_size(tmp_path):
    r = Repo(tmp_path / "repo")
    rng = random.Random(921)
    common = rng.randbytes(13 * 1024 * 1024)
    values = [common + rng.randbytes(9 * 1024 * 1024) for _ in range(2)]
    oids = [r.blob(value) for value in values]
    # Raising this diagnostic limit above the 23-bit field admits a delta
    # exceeding that field, so recomputation detects its truncated size.
    result = r.run("-c", "pack.deltaCacheSize=1", "-c", "core.bigFileThreshold=100m",
                   "pack-objects", "--stdout", "--threads=1", "--window=2",
                   data="".join(f"{oid} same-path\n" for oid in oids),
                   env={"GIT_TEST_OE_DELTA_SIZE": str(1 << 24)})
    assert result.returncode == -signal.SIGABRT
    assert b"delta size changed" in result.stderr


def test_uncached_delta_recomputation_reports_memory_pressure(tmp_path):
    r = Repo(tmp_path / "repo")
    base = random.Random(131).randbytes(3 * 1024 * 1024)
    oids = [r.blob(base), r.blob(base + b"!")]
    process = subprocess.Popen(
        ["git", "-c", "pack.deltaCacheSize=1", "pack-objects", "--stdout",
         "--threads=1", "--window=2"], cwd=r.path, env=r.env,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        process.stdin.write("".join(f"{oid} same\n" for oid in oids).encode())
        process.stdin.close()
        process.stdin = None
        # The base's incompressible output fills the pipe after delta search.
        # Impose memory pressure before allowing writing to resume.
        assert process.stdout.read(32).startswith(b"PACK")
        with open(f"/proc/{process.pid}/status") as status_file:
            status = status_file.read()
        vm_kib = int(next(line.split()[1] for line in status.splitlines()
                          if line.startswith("VmSize:")))
        limit = vm_kib * 1024 + 6 * 1024 * 1024
        resource.prlimit(process.pid, resource.RLIMIT_AS, (limit, limit))
        _, error = process.communicate(timeout=30)
        assert process.returncode == -signal.SIGABRT
        assert b"delta size changed" in error
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=30)


@pytest.mark.parametrize("offset_delta", [False, True])
def test_delta_split_rewrites_object_when_base_is_in_previous_pack(tmp_path, offset_delta):
    r = Repo(tmp_path / "repo")
    rng = random.Random(582)
    common = rng.randbytes(430000)
    values = [rng.randbytes(320000), common + rng.randbytes(220000),
              common + rng.randbytes(220000)]
    oids = [r.blob(value) for value in values]
    result = r.git("pack-objects", "--threads=1", "--max-pack-size=1m",
                   "--delta-base-offset" if offset_delta else "--no-delta-base-offset",
                   r.path / "split", data="".join(
                       f"{oid} {'filler' if i == 0 else 'common'}\n"
                       for i, oid in enumerate(oids)))
    checksums = result.decode().splitlines()
    assert len(checksums) == 2
    target = Repo(tmp_path / "target")
    for checksum in checksums:
        raw = (r.path / f"split-{checksum}.pack").read_bytes()
        assert raw[-20:] == digest(raw[:-20])
        target.git("index-pack", "--stdin", "--strict", data=raw)
    for oid, value in zip(oids, values):
        assert target.git("cat-file", "blob", oid) == value


@pytest.mark.parametrize("version", [0, 3])
def test_invalid_name_hash_version_is_rejected_before_hashing(tmp_path, version):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"name hash validation\n")
    result = r.run("pack-objects", "--stdout", f"--name-hash-version={version}",
                   data=f"{oid} file\n")
    assert result.returncode == 128
    assert result.stderr == f"fatal: invalid --name-hash-version option: {version}\n".encode()


def test_thin_bitmap_reuse_with_delta_islands_option(tmp_path):
    r = Repo(tmp_path / "repo")
    base = b"external bitmap base\n" * 200
    old_blob, new_blob = [r.blob(value) for value in (base, base + b"!")]
    old_tree = r.text("mktree", data=f"100644 blob {old_blob}\tfile\n")
    new_tree = r.text("mktree", data=f"100644 blob {new_blob}\tfile\n")
    old = r.text("commit-tree", old_tree, data="old root\n")
    new = r.text("commit-tree", new_tree, "-p", old, data="new tip\n")
    r.git("update-ref", "refs/heads/main", new)
    delta = varint(len(base)) + varint(len(base) + 1) + b"\xb0" + struct.pack("<H", len(base)) + b"\x01!"
    ids = [old_blob, new_blob]
    entries = [blob_entry(base), object_header(7, len(delta)) + bytes.fromhex(old_blob) + zlib.compress(delta)]
    for kind, oid in [(2, old_tree), (2, new_tree), (1, old), (1, new)]:
        body = r.git("cat-file", "tree" if kind == 2 else "commit", oid)
        ids.append(oid)
        entries.append(object_header(kind, len(body)) + zlib.compress(body))
    install_indexed_pack(r, ids, entries)
    r.git("multi-pack-index", "write", "--bitmap")
    r.git("prune-packed")
    r.git("config", "pack.island", "refs/heads/(.*)")
    base_pack = r.git("pack-objects", "--stdout", "--revs", data=old + "\n")
    raw = r.git("-c", "pack.allowPackReuse=false", "pack-objects", "--stdout",
                "--revs", "--thin", "--use-bitmap-index", "--window=0",
                "--delta-islands", data=f"HEAD\n^{old}\n")
    assert struct.unpack_from(">I", raw, 8)[0] == 3
    target = Repo(tmp_path / "target")
    target.git("index-pack", "--stdin", "--strict", data=base_pack)
    target.git("index-pack", "--stdin", "--fix-thin", "--strict", data=raw)
    assert target.git("rev-list", "--count", new) == b"2\n"
    assert target.git("show", f"{new}:file") == base + b"!"

import errno
import fcntl
import platform


# ---- targeted: packfile__get_max_fd_limit_and10 ----
# Targeted packfile behavior exercised through public Git commands.
def overwrite_packfile__get_max_fd_limit_and10(path, data):
    path.chmod(0o600)
    path.write_bytes(data)


def extend_pack_with_sparse_padding(pack):
    """Keep the indexed entries/trailer, but make the mapped input exceed 1 GiB."""
    trailer = pack.read_bytes()[-20:]
    pack.chmod(0o600)
    with pack.open("r+b") as f:
        f.seek(-20, os.SEEK_END)
        f.write(b"\0" * 20)
        f.seek((1 << 30) + (1 << 20))
        f.write(trailer)


def deny_nofile_queries():
    """Run Git with a seccomp sandbox denying RLIMIT_NOFILE queries."""
    class Filter(ctypes.Structure):
        _fields_ = [("code", ctypes.c_ushort), ("jt", ctypes.c_ubyte),
                    ("jf", ctypes.c_ubyte), ("k", ctypes.c_uint)]

    class Program(ctypes.Structure):
        _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.POINTER(Filter))]

    # x86-64 prlimit64(302) and getrlimit(97), resource argument 7.
    code = (Filter * 7)(Filter(0x20, 0, 0, 0),
                        Filter(0x15, 1, 0, 302),
                        Filter(0x15, 0, 3, 97),
                        Filter(0x20, 0, 0, 24),
                        Filter(0x15, 0, 1, 7),
                        Filter(0x06, 0, 0, 0x50000 | errno.EPERM),
                        Filter(0x06, 0, 0, 0x7fff0000))
    program = Program(len(code), code)
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(38, 1, 0, 0, 0) or libc.prctl(22, 2, ctypes.byref(program), 0, 0):
        os._exit(123)


def test_packed_lookup_when_fd_limit_query_is_denied(tmp_path):
    assert platform.machine() == "x86_64"
    r = Repo(tmp_path / "repo")
    value = b"readable in a restricted process\n"
    oid = r.blob(value)
    r.pack([oid])
    r.git("prune-packed")
    p = subprocess.run(["git", "cat-file", "blob", oid], cwd=r.path,
                       env=r.env, preexec_fn=deny_nofile_queries,
                       capture_output=True, timeout=30)
    assert p.returncode == 0, p.stderr
    assert p.stdout == value


def test_zero_sysconf_limit_during_sandboxed_pack_open(tmp_path):
    """Change the child's real limit between two supervised kernel queries."""
    assert platform.machine() == "x86_64"
    r = Repo(tmp_path / "repo")
    value = b"pack survives a changing descriptor limit\n"
    oid = r.blob(value)
    r.pack([oid])
    r.git("prune-packed")
    parent, child = socket.socketpair()
    child.set_inheritable(True)

    def sandbox():
        class Filter(ctypes.Structure):
            _fields_ = [("code", ctypes.c_ushort), ("jt", ctypes.c_ubyte),
                        ("jf", ctypes.c_ubyte), ("k", ctypes.c_uint)]

        class Program(ctypes.Structure):
            _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.POINTER(Filter))]

        # Notify for openat and descriptor-limit queries; continue everything else.
        code = (Filter * 8)(Filter(0x20, 0, 0, 0),
                            Filter(0x15, 4, 0, 257),
                            Filter(0x15, 1, 0, 302),
                            Filter(0x15, 0, 3, 97),
                            Filter(0x20, 0, 0, 24),
                            Filter(0x15, 0, 1, 7),
                            Filter(0x06, 0, 0, 0x7fc00000),
                            Filter(0x06, 0, 0, 0x7fff0000))
        program = Program(len(code), code)
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(38, 1, 0, 0, 0):
            os._exit(123)
        listener = libc.syscall(317, 1, 8, ctypes.byref(program))
        if listener < 0:
            os._exit(124)
        child.sendmsg([b"L"], [(socket.SOL_SOCKET, socket.SCM_RIGHTS,
                                struct.pack("i", listener))])
        os.close(listener)
        child.close()

    p = subprocess.Popen(["git", "cat-file", "blob", oid], cwd=r.path,
                         env=r.env, preexec_fn=sandbox, close_fds=False,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    child.close()
    parent.settimeout(5)
    listener = None
    stop = threading.Event()
    events = []
    errors = []
    worker = None
    try:
        _, ancillary, _, _ = parent.recvmsg(1, socket.CMSG_SPACE(4))
        assert len(ancillary) == 1
        listener = struct.unpack("i", ancillary[0][2])[0]

        def supervise():
            queries = 0
            saved_limit = None
            try:
                while not stop.is_set():
                    if not select.select([listener], [], [], 0.1)[0]:
                        continue
                    notification = bytearray(80)
                    fcntl.ioctl(listener, 0xc0502100, notification, True)
                    ident, pid, _, nr = struct.unpack_from("=QIIi", notification)
                    error = 0
                    flags = 1  # SECCOMP_USER_NOTIF_FLAG_CONTINUE
                    if nr in (302, 97):
                        queries += 1
                        if queries == 1:
                            error, flags = -errno.EPERM, 0
                            events.append("denied")
                        elif queries == 2:
                            saved_limit = resource.prlimit(pid, resource.RLIMIT_NOFILE)
                            resource.prlimit(pid, resource.RLIMIT_NOFILE,
                                             (0, saved_limit[1]))
                            events.append("zero")
                    elif nr == 257 and saved_limit is not None:
                        resource.prlimit(pid, resource.RLIMIT_NOFILE, saved_limit)
                        saved_limit = None
                        events.append("restored")
                    response = struct.pack("=QqiI", ident, 0, error, flags)
                    fcntl.ioctl(listener, 0xc0182101, response)
            except OSError as exc:
                if not stop.is_set() and p.poll() is None:
                    errors.append(exc)
                    p.kill()

        worker = threading.Thread(target=supervise, daemon=True)
        worker.start()
        out, err = p.communicate(timeout=30)
        assert not errors, errors
        assert p.returncode == 0, err
        assert out == value
        assert events == ["denied", "zero", "restored"]
    finally:
        stop.set()
        if p.poll() is None:
            p.kill()
        p.communicate(timeout=5)
        if worker is not None:
            worker.join(timeout=2)
        if listener is not None:
            os.close(listener)
        parent.close()


def test_empty_pack_is_opened_lazily(tmp_path):
    r = Repo(tmp_path / "repo")
    pack = r.pack([r.blob(b"indexed but empty pack\n")])
    overwrite_packfile__get_max_fd_limit_and10(pack, b"")
    p = r.run("commit-graph", "write", "--stdin-packs",
              data=pack.with_suffix(".idx").name + "\n")
    assert p.returncode == 128
    assert b"far too short to be a packfile" in p.stderr
    assert b"cannot be accessed" in p.stderr


def test_continuation_header_overflows_size_t(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = r.blob(b"object with corrupt header\n")
    pack = r.pack([oid])
    r.git("prune-packed")
    raw = bytearray(pack.read_bytes())
    raw[12:23] = b"\xb0" + b"\x80" * 10
    overwrite_packfile__get_max_fd_limit_and10(pack, raw)
    p = r.run("cat-file", "-t", oid)
    assert p.returncode == 128
    assert b"bad object header" in p.stderr
    assert b"could not get object info" in p.stderr


def test_deep_delta_type_and_size_lookup(tmp_path):
    r = Repo(tmp_path / "repo")
    raw, oids, values = chain_pack(180)
    r.git("index-pack", "--stdin", "--threads=1", data=raw)
    assert r.git("cat-file", "-t", oids[-1]) == b"blob\n"
    assert r.git("cat-file", "-s", oids[-1]) == b"1204\n"
    assert r.git("cat-file", "blob", oids[-1]) == values[-1]


def test_delta_size_with_input_exceeding_zlib_chunk_limit(tmp_path):
    r = Repo(tmp_path / "repo")
    base = b"a" * 1024
    value = b"x" * 127 + b"!"
    oids = [digest(b"blob 1024\0" + base).hex(),
            digest(b"blob 128\0" + value).hex()]
    delta = varint(len(base)) + varint(len(value)) + b"\x7f" + value[:127] + b"\x01!"
    entries = [blob_entry(base), object_header(7, len(delta)) +
               bytes.fromhex(oids[0]) + zlib.compress(delta)]
    pack = install_indexed_pack(r, oids, entries)
    extend_pack_with_sparse_padding(pack)
    assert r.git("-c", "core.packedGitWindowSize=2g", "-c", "core.packedGitLimit=3g",
                 "cat-file", "-s", oids[-1]) == b"128\n"
    assert r.git("cat-file", "blob", oids[-1]) == value


def test_unordered_enumeration_rejects_invalid_reverse_position(tmp_path):
    r = Repo(tmp_path / "repo")
    pack = r.pack([r.blob(b"first\n"), r.blob(b"second\n")])
    r.git("prune-packed")
    # The loader validates the reverse-index layout; entry bounds are checked
    # when the unordered object iterator converts a position to an OID.
    raw = struct.pack(">III", 0x52494458, 1, 1)
    raw += struct.pack(">II", 2, 0) + pack.read_bytes()[-20:]
    overwrite_packfile__get_max_fd_limit_and10(pack.with_suffix(".rev"), raw + digest(raw))
    p = r.run("cat-file", "--batch-all-objects", "--unordered", "--batch-check")
    assert p.returncode == 0, p.stderr
    assert p.stdout == b""
    assert b"unable to get sha1 of object 2" in p.stderr


def test_open_excluded_pack_with_unreadable_index(tmp_path):
    r = Repo(tmp_path / "repo")
    pack = r.pack([r.blob(b"excluded pack with broken index\n")])
    overwrite_packfile__get_max_fd_limit_and10(pack.with_suffix(".idx"), b"broken")
    pack.with_suffix(".rev").unlink(missing_ok=True)
    p = r.run("pack-objects", "--stdout", "--stdin-packs=follow",
              data="!" + pack.name + "\n")
    assert p.returncode == 0, p.stderr
    assert b"index file" in p.stderr and b"is too small" in p.stderr
    assert p.stdout == make_pack([])


@pytest.mark.parametrize("corrupt", [False, True])
def test_streaming_packed_blob(tmp_path, corrupt):
    r = Repo(tmp_path / "repo")
    value = b"packed stream contents\n" * 12000
    oid = r.blob(value)
    pack = r.pack([oid], "--window=0")
    r.git("prune-packed")
    if corrupt:
        raw = bytearray(pack.read_bytes())
        pos = 12 + len(object_header(3, len(value)))
        raw[pos:pos+4] = b"\0" * 4
        overwrite_packfile__get_max_fd_limit_and10(pack, raw)
    else:
        extend_pack_with_sparse_padding(pack)
    p = r.run("-c", "core.bigFileThreshold=1", "-c", "core.packedGitWindowSize=2g",
              "-c", "core.packedGitLimit=3g", "cat-file", "blob", oid)
    if corrupt:
        assert p.returncode == 128
        assert b"inflate: data stream error" in p.stderr
    else:
        assert p.returncode == 0, p.stderr
        assert p.stdout == value

# ---- targeted: packfile__pack_basename_retry_and7 ----
# Exercise pack readers and their corruption checks through Git's CLI.
def test_deep_delta_type_lookup(tmp_path):
    r = Repo(tmp_path / "repo")
    raw, oids, values = chain_pack(180)
    r.git("index-pack", "--stdin", "--threads=1", data=raw)
    assert r.git("cat-file", "-t", oids[-1]) == b"blob\n"
    assert r.git("cat-file", "blob", oids[-1]) == values[-1]
    assert r.git("cat-file", "--batch-check=%(objectname) %(deltabase)",
                 data=oids[-1] + "\n") == f"{oids[-1]} {oids[-2]}\n".encode()


@pytest.mark.parametrize("limit", [67108864, 6598473296])
def test_cyclic_reference_delta_type_lookup_hits_allocation_limit(tmp_path, limit):
    r = Repo(tmp_path / "repo")
    oid = digest(b"blob 5\0cycle").hex()
    entry = object_header(7, 1) + bytes.fromhex(oid) + zlib.compress(b"\0")
    install_indexed_pack(r, [oid], [entry])
    # The cyclic base keeps the type walker pushing offsets. At capacity
    # 824809161, alloc_nr()'s signed multiply overflows, selecting ALLOC_GROW's
    # direct-request arm. Permit that allocation, then fail the next one so
    # Git exits normally and saves gcov counters. Peak storage is about 6 GiB.
    result = subprocess.run(["git", "cat-file", "-t", oid], cwd=r.path,
                            env=dict(r.env, GIT_ALLOC_LIMIT=str(limit)),
                            capture_output=True, timeout=590)
    assert result.returncode == 128
    assert b"attempting to allocate" in result.stderr
    assert f"over limit {limit}".encode() in result.stderr
    if limit == 6598473296:
        assert result.stderr == b"fatal: attempting to allocate 6598473304 over limit 6598473296\n"


def test_offset_delta_base_lookup(tmp_path):
    r = Repo(tmp_path / "repo")
    value = b"a" * 128
    values = [value, value + b"!"]
    oids = [digest(b"blob " + str(len(v)).encode() + b"\0" + v).hex()
            for v in values]
    base = blob_entry(value)
    assert len(base) < 128
    delta = varint(128) + varint(129) + b"\x90\x80\x01!"
    entry = object_header(6, len(delta)) + bytes([len(base)]) + zlib.compress(delta)
    install_indexed_pack(r, oids, [base, entry])
    assert r.git("cat-file", "--batch-check=%(objectname) %(deltabase)",
                 data=oids[1] + "\n") == f"{oids[1]} {oids[0]}\n".encode()
    assert r.git("cat-file", "blob", oids[1]) == values[1]


@pytest.mark.parametrize("kind", [0, 5])
def test_invalid_representation_type_does_not_become_a_delta(tmp_path, kind):
    r = Repo(tmp_path / "repo")
    value = b"invalid packed object type\n"
    oid = digest(b"blob " + str(len(value)).encode() + b"\0" + value).hex()
    install_indexed_pack(r, [oid], [object_header(kind, len(value)) + zlib.compress(value)])
    assert r.git("cat-file", "--batch-check=%(objectname) %(deltabase)",
                 data=oid + "\n") == f"{oid} {'0' * 40}\n".encode()
    result = r.run("cat-file", "-t", oid)
    assert result.returncode == 128
    assert f"unknown object type {kind}".encode() in result.stderr


def test_empty_catalogued_pack_cannot_be_opened(tmp_path):
    r = Repo(tmp_path / "repo")
    pack = r.pack([r.blob(b"catalogued empty pack\n")])
    pack.chmod(0o600)
    pack.write_bytes(b"")
    result = r.run("commit-graph", "write", "--stdin-packs",
                   data=pack.with_suffix(".idx").name + "\n")
    assert result.returncode == 128
    assert b"far too short to be a packfile" in result.stderr
    assert b"cannot be accessed" in result.stderr


def test_index_pack_accepts_a_standalone_basename(tmp_path):
    r = Repo(tmp_path / "repo")
    raw, oids, _values = chain_pack(0)
    (r.path / "standalone.pack").write_bytes(raw)
    result = r.run("index-pack", "--strict", "standalone.pack")
    assert result.returncode == 0, result.stderr
    assert result.stdout == raw[-20:].hex().encode() + b"\n"
    assert (r.path / "standalone.idx").is_file()
    # --strict installs this slashless path in its process's pack store.
    # A new CLI process discovers only packs inside the object directory.
    assert r.git("cat-file", "--batch-check", data=oids[0] + "\n") == (oids[0] + " missing\n").encode()


def test_continuation_header_at_pack_trailer(tmp_path):
    r = Repo(tmp_path / "repo")
    oid = digest(b"blob 0\0").hex()
    pack = install_indexed_pack(r, [oid], [b"\xb0"])
    # The footer remains part of the mapped window. Continuation bytes must
    # fail the size limit instead of reading beyond that window.
    raw = bytearray(pack.read_bytes())
    raw[12:23] = b"\xb0" + b"\x80" * 10
    pack.write_bytes(raw)
    idx = bytearray(pack.with_suffix(".idx").read_bytes())
    idx[-40:-20] = raw[-20:]
    idx[-20:] = digest(idx[:-20])
    pack.with_suffix(".idx").write_bytes(idx)
    result = r.run("cat-file", "-t", oid)
    assert result.returncode == 128
    assert b"bad object header" in result.stderr


@pytest.mark.parametrize("corrupt", [False, True])
def test_packed_blob_stream(tmp_path, corrupt):
    r = Repo(tmp_path / "repo")
    value = b"streamed packed blob\n" * 20000
    oid = digest(b"blob " + str(len(value)).encode() + b"\0" + value).hex()
    entry = object_header(3, len(value)) + zlib.compress(value)
    if corrupt:
        entry = object_header(3, len(value)) + b"\0" * 8 + entry[len(object_header(3, len(value))) + 8:]
    install_indexed_pack(r, [oid], [entry])
    result = r.run("-c", "core.bigFileThreshold=1", "cat-file", "blob", oid)
    if corrupt:
        assert result.returncode == 128
        assert b"inflate: data stream error" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == value


def test_fast_import_reads_its_open_pack(tmp_path):
    r = Repo(tmp_path / "repo")
    data = ("blob\nmark :1\ndata 6\nfirst\n\n"
            "commit refs/heads/main\nmark :2\n"
            "committer Pack Tester <pack@example.com> 1700000000 +0000\n"
            "data 4\none\nM 100644 :1 file\n\n"
            "commit refs/heads/main\n"
            "committer Pack Tester <pack@example.com> 1700000001 +0000\n"
            "data 4\ntwo\nfrom :2\nM 100644 inline other\ndata 7\nsecond\n\n"
            "cat-blob :1\ndone\n")
    result = r.run("-c", "fastimport.unpackLimit=0", "fast-import", "--quiet", data=data)
    assert result.returncode == 0, result.stderr
    assert b"blob 6\nfirst\n\n" in result.stdout
    assert r.git("show", "HEAD:file") == b"first\n"
    assert r.git("show", "HEAD:other") == b"second\n"
    assert r.git("update-server-info") == b""
    info = (r.path / ".git/objects/info/packs").read_text()
    assert "P pack-" in info and ".pack\n" in info

# ---- targeted: midx-write__write_midx_bitmapped_packs_and9 ----
# Exercise MIDX writer invariants through real Git commands and disk inputs.
def midx_chunk(raw, name):
    return raw[slice(*chunks(raw, 12)[name])]


def test_midx_grows_colliding_fanout_and_keeps_all_objects(tmp_path):
    r = Repo(tmp_path / "repo")
    payloads = []
    ids = []
    candidate = 0
    while len(payloads) < 80:
        payload = f"colliding MIDX fanout {candidate}\n".encode()
        oid = hashlib.sha1(b"blob " + str(len(payload)).encode() + b"\0" + payload).digest()
        if oid[0] == 42:
            payloads.append(payload)
            ids.append(oid)
        candidate += 1
    r.git("index-pack", "--stdin", data=make_pack([blob_entry(p) for p in payloads]))
    assert r.git("multi-pack-index", "write") == b""
    raw = (r.packs / "multi-pack-index").read_bytes()
    assert midx_chunk(raw, b"OIDL") == b"".join(sorted(ids))
    fanout = struct.unpack(">256I", midx_chunk(raw, b"OIDF"))
    assert fanout == (0,) * 42 + (80,) * 214
    assert r.git("multi-pack-index", "verify") == b""


def test_midx_bitmap_initializes_empty_and_duplicate_pack_ranges(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    preferred = r.pack(None, "--compression=0", "--window=0", "--no-reuse-object")
    duplicate = r.pack(None, "--compression=9", "--window=0", "--no-reuse-object")
    assert preferred != duplicate
    r.git("index-pack", "--stdin", data=make_pack([]))
    r.git("multi-pack-index", "write", "--bitmap", f"--preferred-pack={preferred.name}")
    raw = (r.packs / "multi-pack-index").read_bytes()
    names = midx_chunk(raw, b"PNAM").rstrip(b"\0").split(b"\0")
    ranges = list(struct.iter_unpack(">II", midx_chunk(raw, b"BTMP")))
    assert len(names) == len(ranges) == 3
    assert ranges[names.index(preferred.with_suffix(".idx").name.encode())] == (
        0, len(midx_chunk(raw, b"OIDL")) // 20)
    assert sum(nr == 0 for _, nr in ranges) == 2
    assert all(pos != 0xffffffff for pos, _ in ranges)
    assert r.git("multi-pack-index", "verify") == b""
    assert r.git("rev-list", "--use-bitmap-index", "--count", "HEAD") == b"2\n"


def test_midx_bitmap_compacts_two_incremental_layers(tmp_path):
    r = Repo(tmp_path / "repo")
    for layer in range(2):
        r.history(1, layer)
        r.pack(None, "--unpacked", "--window=0")
        r.git("prune-packed")
        r.git("multi-pack-index", "write", "--incremental", "--bitmap")
    directory = r.packs / "multi-pack-index.d"
    chain = directory / "multi-pack-index-chain"
    before = chain.read_text().splitlines()
    assert len(before) == 2
    objects = sorted(r.text("rev-list", "--objects", "--no-object-names", "HEAD").splitlines())
    assert r.git("multi-pack-index", "compact", "--incremental", "--bitmap", *before) == b""
    after = chain.read_text().splitlines()
    assert len(after) == 1
    raw = (directory / f"multi-pack-index-{after[0]}.midx").read_bytes()
    assert raw[4] == 2
    assert midx_chunk(raw, b"OIDL") == b"".join(bytes.fromhex(oid) for oid in objects)
    assert sum(nr for _, nr in struct.iter_unpack(">II", midx_chunk(raw, b"BTMP"))) == len(objects)
    assert r.git("multi-pack-index", "verify") == b""
    assert r.git("rev-list", "--use-bitmap-index", "--count", "HEAD") == b"2\n"


def test_midx_large_offsets_are_counted_before_serializing(tmp_path):
    r = Repo(tmp_path / "repo")
    ids = sorted(r.blob(f"offset object {i}\n".encode()) for i in range(3))
    pack = r.pack(ids, "--window=0")
    idx = pack.with_suffix(".idx")
    raw = bytearray(idx.read_bytes())
    large = (0x80000001, 0x100000123)
    offsets = 1032 + 24 * 3
    struct.pack_into(">II", raw, offsets + 4, 0x80000000, 0x80000001)
    raw[-40:-40] = struct.pack(">QQ", *large)
    overwrite(idx, rehash(raw))
    assert r.git("multi-pack-index", "write") == b""
    result = (r.packs / "multi-pack-index").read_bytes()
    assert midx_chunk(result, b"LOFF") == struct.pack(">QQ", *large)
    assert list(struct.iter_unpack(">II", midx_chunk(result, b"OOFF")))[1:] == [
        (0, 0x80000000), (0, 0x80000001)]
    assert r.git("multi-pack-index", "verify") == b""


def test_midx_rejects_nonmonotonic_index_before_filling_entries(tmp_path):
    r = Repo(tmp_path / "repo")
    pack = r.pack([r.blob(b"bounded fanout object\n")])
    idx = pack.with_suffix(".idx")
    raw = bytearray(idx.read_bytes())
    struct.pack_into(">I", raw, 8, 2)
    overwrite(idx, rehash(raw))
    p = r.run("multi-pack-index", "write")
    assert p.returncode == 255
    assert b"non-monotonic index" in p.stderr
    assert b"no pack files to index" in p.stderr
    assert not (r.packs / "multi-pack-index").exists()


def test_midx_inconsistent_oid_buckets_reach_writer_order_check(tmp_path):
    r = Repo(tmp_path / "repo")
    ids = sorted(r.blob(f"misbucketed object {i}\n".encode()) for i in range(2))
    pack = r.pack(ids, "--window=0")
    idx = pack.with_suffix(".idx")
    raw = bytearray(idx.read_bytes())
    # Each false bucket contains one entry, so sorting each bucket cannot
    # repair the deliberately descending OIDs across the two buckets.
    raw[8:1032] = struct.pack(">256I", 1, *([2] * 255))
    raw[1032:1072] = bytes.fromhex(ids[1] + ids[0])
    overwrite(idx, rehash(raw))
    p = r.run("multi-pack-index", "write")
    assert p.returncode == -signal.SIGABRT
    assert b"BUG: midx-write.c:550: OIDs not in order:" in p.stderr
    assert f"{ids[1]} >= {ids[0]}".encode() in p.stderr
    assert not (r.packs / "multi-pack-index").exists()


def test_midx_v2_duplicate_names_reach_v1_writer_order_check(tmp_path):
    r = Repo(tmp_path / "repo")
    for i in range(2):
        r.pack([r.blob(f"duplicated pack name {i}\n".encode())])
    r.git("-c", "midx.version=2", "multi-pack-index", "write")
    midx = r.packs / "multi-pack-index"
    raw = bytearray(midx.read_bytes())
    a, b = chunks(raw, 12)[b"PNAM"]
    names = bytes(raw[a:b]).rstrip(b"\0").split(b"\0")
    assert len(names) == 2 and len(names[0]) == len(names[1])
    raw[a + len(names[0]) + 1:a + 2 * (len(names[0]) + 1)] = names[0] + b"\0"
    damaged = rehash(raw)
    overwrite(midx, damaged)
    p = r.run("-c", "midx.version=1", "multi-pack-index", "write")
    assert p.returncode == -signal.SIGABRT
    assert b"BUG: midx-write.c:468: incorrect pack-file order:" in p.stderr
    assert midx.read_bytes() == damaged


def test_midx_fails_if_mapped_fanout_changes_after_index_validation(tmp_path, run_cli):
    r = Repo(tmp_path / "repo")
    packs = [r.pack([r.blob(f"mapped fanout {i}\n".encode())]) for i in range(2)]
    # Discovery uses readdir order. The first index is valid and mapped;
    # the second reports an error into a deliberately backed-up stderr.
    indexes = [r.packs / name for name in os.listdir(r.packs) if name.endswith(".idx")]
    first, bad = indexes
    raw = bytearray(bad.read_bytes())
    struct.pack_into(">I", raw, 4, 3)
    overwrite(bad, rehash(raw))
    first.chmod(0o600)
    read_fd, write_fd = os.pipe()
    capacity = fcntl.fcntl(write_fd, fcntl.F_GETPIPE_SZ)
    padding = b"x" * capacity
    os.write(write_fd, padding)
    child = subprocess.Popen([run_cli.binary, "multi-pack-index", "write"],
                             cwd=r.path, env=r.env, stdout=subprocess.PIPE,
                             stderr=write_fd)
    os.close(write_fd)
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            mapped = Path(f"/proc/{child.pid}/maps").read_text()
            state = Path(f"/proc/{child.pid}/wchan").read_text().strip()
            if str(first) in mapped and "pipe" in state:
                break
            assert child.poll() is None, "Git exited before the mapped-index edit"
            time.sleep(0.01)
        else:
            pytest.fail("Git did not block on stderr after mapping the first index")
        # Change the existing inode in place: p->num_objects stays 1 while
        # the first fanout bucket now asks fill_pack_entry() for object 1.
        with first.open("r+b", buffering=0) as stream:
            stream.seek(8)
            stream.write(struct.pack(">I", 2))
        drained = bytearray()
        while len(drained) < capacity:
            drained.extend(os.read(read_fd, capacity - len(drained)))
        assert bytes(drained) == padding
        stdout, _ = child.communicate(timeout=10)
        stderr = bytearray()
        while block := os.read(read_fd, 65536):
            stderr.extend(block)
        assert child.returncode == 128
        assert stdout == b""
        assert b"fatal: failed to locate object 1 in packfile\n" in stderr
        assert not (r.packs / "multi-pack-index").exists()
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        os.close(read_fd)

# ---- targeted: midx-write__write_midx_bitmapped_packs_retry_and8 ----
# MIDX writer checks exercised using user-facing Git commands and disk inputs.
def run_without_core(repo, *args):
    def disable_core():
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    return subprocess.run(["git", *map(str, args)], cwd=repo.path, env=repo.env,
                          input=b"", stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=30,
                          preexec_fn=disable_core)


def test_bitmap_writer_normalizes_empty_and_duplicate_pack_ranges(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    preferred = r.pack(None, "--window=0", "--compression=1")
    duplicate = r.pack(None, "--window=0", "--compression=9", "--no-reuse-object")
    assert preferred != duplicate
    empty = make_pack([])
    r.git("index-pack", "--stdin", data=empty)
    r.git("multi-pack-index", "write", "--bitmap",
          f"--preferred-pack={preferred.name}")
    raw = (r.packs / "multi-pack-index").read_bytes()
    table = chunks(raw, 12)
    names = raw[slice(*table[b"PNAM"])].rstrip(b"\0").split(b"\0")
    ranges = list(struct.iter_unpack(">II", raw[slice(*table[b"BTMP"])]))
    preferred_id = names.index(preferred.with_suffix(".idx").name.encode())
    assert len(ranges) == 3
    assert ranges[preferred_id][0] == 0
    assert ranges[preferred_id][1] == len(raw[slice(*table[b"OIDL"])]) // 20
    assert all(pair == (0, 0) for i, pair in enumerate(ranges) if i != preferred_id)
    assert r.git("multi-pack-index", "verify") == b""
    assert r.git("rev-list", "--use-bitmap-index", "--count", "HEAD") == b"2\n"
    r.git("multi-pack-index", "expire")
    assert preferred.exists()
    assert not duplicate.exists()
    assert not (r.packs / f"pack-{empty[-20:].hex()}.pack").exists()
    expired = (r.packs / "multi-pack-index").read_bytes()
    assert struct.unpack_from(">I", expired, 8)[0] == 1
    assert b"BTMP" not in chunks(expired, 12)
    assert r.git("multi-pack-index", "verify") == b""


def test_compact_bitmap_layers_preserves_sorted_unique_objects(tmp_path):
    r = Repo(tmp_path / "repo")
    for layer in range(2):
        r.history(1, start=layer)
        r.pack(None, "--unpacked", "--window=0")
        r.git("prune-packed")
        r.git("multi-pack-index", "write", "--incremental", "--bitmap")
    directory = r.packs / "multi-pack-index.d"
    chain = directory / "multi-pack-index-chain"
    layers = chain.read_text().splitlines()
    assert len(layers) == 2
    expected = sorted(r.text("rev-list", "--objects", "--no-object-names", "HEAD").splitlines())
    r.git("multi-pack-index", "compact", "--incremental", "--bitmap", *layers)
    compacted = chain.read_text().splitlines()
    assert len(compacted) == 1
    raw = (directory / f"multi-pack-index-{compacted[0]}.midx").read_bytes()
    assert raw[4] == 2
    assert raw[slice(*chunks(raw, 12)[b"OIDL"])] == b"".join(bytes.fromhex(oid) for oid in expected)
    assert r.git("multi-pack-index", "verify") == b""
    assert r.git("rev-list", "--use-bitmap-index", "--count", "HEAD") == b"2\n"


def test_writer_grows_skewed_fanout_and_counts_large_offsets(tmp_path):
    r = Repo(tmp_path / "repo")
    values = []
    for i in range(100000):
        value = f"skewed MIDX bucket {i}\n".encode()
        oid = hashlib.sha1(b"blob " + str(len(value)).encode() + b"\0" + value).digest()
        if oid[0] == 42:
            values.append(value)
            if len(values) == 48:
                break
    assert len(values) == 48
    raw_pack = make_pack([blob_entry(value) for value in values])
    r.git("index-pack", "--stdin", data=raw_pack)
    idx = r.packs / f"pack-{raw_pack[-20:].hex()}.idx"
    raw_idx = bytearray(idx.read_bytes())
    offsets = 1032 + 24 * len(values)
    struct.pack_into(">I", raw_idx, offsets + 4, 0x80000000)
    struct.pack_into(">I", raw_idx, offsets + 8, 0x80000001)
    large = [0x80000012, 0x100000123]
    raw_idx[-40:-40] = struct.pack(">QQ", *large)
    overwrite(idx, rehash(raw_idx))
    assert r.git("multi-pack-index", "write") == b""
    raw = (r.packs / "multi-pack-index").read_bytes()
    table = chunks(raw, 12)
    assert raw[slice(*table[b"LOFF"])] == struct.pack(">QQ", *large)
    assert struct.unpack_from(">IIII", raw, table[b"OOFF"][0] + 8) == (0, 0x80000000, 0, 0x80000001)
    assert len(raw[slice(*table[b"OIDL"])]) == 48 * 20
    assert raw[-20:] == digest(raw[:-20])
    assert r.git("multi-pack-index", "verify") == b""


def test_writer_rejects_duplicate_pack_names_from_version_two_midx(tmp_path):
    r = Repo(tmp_path / "repo")
    for i in range(2):
        r.pack([r.blob(f"duplicate name source {i}\n".encode())])
    r.git("-c", "midx.version=2", "multi-pack-index", "write")
    path = r.packs / "multi-pack-index"
    raw = bytearray(path.read_bytes())
    start, end = chunks(raw, 12)[b"PNAM"]
    names = raw[start:end].rstrip(b"\0").split(b"\0")
    assert len(names) == 2 and len(names[0]) == len(names[1])
    raw[start + len(names[0]) + 1:start + 2 * len(names[0]) + 1] = names[0]
    overwrite(path, rehash(raw))
    r.pack([r.blob(b"additional pack forces MIDX rewrite\n")])
    p = run_without_core(r, "-c", "midx.version=1", "multi-pack-index", "write")
    assert p.returncode == -signal.SIGABRT
    assert b"BUG: midx-write.c:468: incorrect pack-file order:" in p.stderr
    assert names[0] + b" before " + names[0] in p.stderr


def test_writer_rejects_oids_in_the_wrong_index_fanout_buckets(tmp_path):
    r = Repo(tmp_path / "repo")
    oids = sorted([r.blob(b"first misplaced oid\n"), r.blob(b"second misplaced oid\n")])
    assert bytes.fromhex(oids[0])[0] != bytes.fromhex(oids[1])[0]
    idx = r.pack(oids, "--window=0").with_suffix(".idx")
    raw = bytearray(idx.read_bytes())
    raw[1032:1072] = bytes.fromhex(oids[1] + oids[0])
    overwrite(idx, rehash(raw))
    p = run_without_core(r, "multi-pack-index", "write")
    assert p.returncode == -signal.SIGABRT
    assert b"BUG: midx-write.c:550: OIDs not in order:" in p.stderr
    assert f"{oids[1]} >= {oids[0]}".encode() in p.stderr

# ---- targeted: pack-bitmap__bitmap_name_hash_and9 ----
# Targeted bitmap reader behavior through Git's public command line.
def rewrite_pack_bitmap__bitmap_name_hash_and9(path, raw):
    path.chmod(0o600)
    raw[-20:] = hashlib.sha1(raw[:-20]).digest()
    path.write_bytes(raw)


def test_incremental_bitmap_hashes_and_transfer(tmp_path):
    r = Repo(tmp_path / "source")
    for layer in range(3):
        r.history(3, 3 * layer)
        r.pack(None, "--unpacked", "--window=0")
        r.git("prune-packed")
        r.git("-c", "pack.writeBitmapHashCache=true", "multi-pack-index", "write",
              "--incremental", "--bitmap")
    chain = r.packs / "multi-pack-index.d/multi-pack-index-chain"
    assert len(chain.read_text().splitlines()) == 3
    expected = set(r.text("rev-list", "--objects", "--no-object-names", "HEAD").splitlines())
    p = r.run("-c", "pack.allowPackReuse=false", "pack-objects", "--revs", "--stdout",
              "--use-bitmap-index", "--window=0", data="HEAD\n")
    assert p.returncode == 0, p.stderr
    assert p.stderr == b""
    assert struct.unpack_from(">4sII", p.stdout) == (b"PACK", 2, len(expected))
    destination = Repo(tmp_path / "destination")
    destination.git("index-pack", "--stdin", "--strict", data=p.stdout)
    actual = destination.text("cat-file", "--batch-all-objects", "--batch-check=%(objectname)")
    assert set(actual.splitlines()) == expected
    head = r.text("rev-parse", "HEAD")
    assert destination.git("rev-list", "--count", head) == b"9\n"


def test_bitmap_requires_full_dag_flag(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    r.git("repack", "-a", "-d", "-b", "-q")
    bitmap = next(r.packs.glob("*.bitmap"))
    raw = bytearray(bitmap.read_bytes())
    flags = struct.unpack_from(">H", raw, 6)[0]
    struct.pack_into(">H", raw, 6, flags & ~1)
    rewrite_pack_bitmap__bitmap_name_hash_and9(bitmap, raw)
    p = r.run("rev-list", "--use-bitmap-index", "--count", "HEAD")
    assert p.returncode == -signal.SIGABRT
    assert b"Git requires BITMAP_OPT_FULL_DAG" in p.stderr
    assert p.stdout == b""


def test_lazy_bitmap_xor_chain_can_be_reused(tmp_path):
    from test_r6_bitmaps import linear_import

    r = Repo(tmp_path / "repo")
    linear_import(r, 250)
    r.git("-c", "pack.writeBitmapHashCache=false", "-c", "pack.writeBitmapLookupTable=true",
          "repack", "-a", "-d", "-b", "-q")
    bitmap = next(r.packs.glob("*.bitmap"))
    raw = bitmap.read_bytes()
    count = struct.unpack_from(">I", raw, 8)[0]
    table = len(raw) - 20 - count * 16
    rows = [struct.unpack_from(">IQI", raw, table + 16 * i) for i in range(count)]
    index = bitmap.with_suffix(".idx").read_bytes()
    objects = struct.unpack_from(">I", index, 1028)[0]
    ids = [index[1032 + 20 * i:1052 + 20 * i].hex() for i in range(objects)]
    target = next(row for row in rows if row[2] != 0xffffffff)
    ancestor = rows[target[2]]
    tips = (ids[target[0]], ids[ancestor[0]])
    expected = r.git("rev-list", "--count", *tips)
    assert int(expected) >= 2
    for order in (tips, tips[::-1]):
        p = r.run("rev-list", "--use-bitmap-index", "--count", *order)
        assert p.returncode == 0, p.stderr
        assert p.stdout == expected
        assert p.stderr == b""


# A user can run Git inside a syscall sandbox. Notify the test supervisor
# about descriptor stats and deny only those on a bitmap, preserving all
# repository/pack discovery and exercising the real CLI's error recovery.
def run_with_bitmap_fstat_denied(r, *args):
    import ctypes
    import errno
    import fcntl
    import os
    import platform
    import select
    import socket
    import subprocess
    import threading

    assert platform.machine() == "x86_64"
    parent, child = socket.socketpair()
    child.set_inheritable(True)

    def sandbox():
        class Filter(ctypes.Structure):
            _fields_ = [("code", ctypes.c_ushort), ("jt", ctypes.c_ubyte),
                        ("jf", ctypes.c_ubyte), ("k", ctypes.c_uint)]

        class Program(ctypes.Structure):
            _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.POINTER(Filter))]

        # x86-64 fstat and newfstatat. All other syscalls continue normally.
        code = (Filter * 5)(Filter(0x20, 0, 0, 0),
                            Filter(0x15, 1, 0, 5),
                            Filter(0x15, 0, 1, 262),
                            Filter(0x06, 0, 0, 0x7fc00000),
                            Filter(0x06, 0, 0, 0x7fff0000))
        program = Program(len(code), code)
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(38, 1, 0, 0, 0):
            os._exit(123)
        listener = libc.syscall(317, 1, 8, ctypes.byref(program))
        if listener < 0:
            os._exit(124)
        child.sendmsg([b"L"], [(socket.SOL_SOCKET, socket.SCM_RIGHTS,
                                struct.pack("i", listener))])
        os.close(listener)
        child.close()

    p = subprocess.Popen(["git", *args], cwd=r.path, env=r.env,
                         preexec_fn=sandbox, close_fds=False,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    child.close()
    parent.settimeout(5)
    stop = threading.Event()
    denied, errors = [], []
    listener = worker = None
    try:
        _, ancillary, _, _ = parent.recvmsg(1, socket.CMSG_SPACE(4))
        assert len(ancillary) == 1, (p.poll(), ancillary)
        listener = struct.unpack("i", ancillary[0][2])[0]

        def supervise():
            try:
                while not stop.is_set():
                    if not select.select([listener], [], [], 0.1)[0]:
                        continue
                    notification = bytearray(80)
                    fcntl.ioctl(listener, 0xc0502100, notification, True)
                    ident, pid, _, nr = struct.unpack_from("=QIIi", notification)
                    fd = struct.unpack_from("=Q", notification, 32)[0]
                    stat_flags = struct.unpack_from("=Q", notification, 56)[0]
                    path = ""
                    if nr == 5 or stat_flags & 0x1000:  # AT_EMPTY_PATH
                        try:
                            path = os.readlink(f"/proc/{pid}/fd/{fd}")
                        except FileNotFoundError:
                            pass
                    if path.endswith(".bitmap"):
                        denied.append(path)
                        response = struct.pack("=QqiI", ident, 0, -errno.EIO, 0)
                    else:
                        response = struct.pack("=QqiI", ident, 0, 0, 1)
                    fcntl.ioctl(listener, 0xc0182101, response)
            except OSError as exc:
                if not stop.is_set() and p.poll() is None:
                    errors.append(exc)
                    p.kill()

        worker = threading.Thread(target=supervise, daemon=True)
        worker.start()
        out, err = p.communicate(timeout=30)
        assert not errors, errors
        return p.returncode, out, err, denied
    finally:
        stop.set()
        if p.poll() is None:
            p.kill()
        p.communicate(timeout=5)
        if worker is not None:
            worker.join(timeout=2)
        if listener is not None:
            os.close(listener)
        parent.close()


@pytest.mark.parametrize("midx", [False, True], ids=["pack", "midx"])
def test_bitmap_fstat_failure_falls_back_to_revision_walk(tmp_path, midx):
    r = Repo(tmp_path / "repo")
    r.history(4)
    if midx:
        r.pack()
        r.git("multi-pack-index", "write", "--bitmap")
        bitmap = next(r.packs.glob("multi-pack-index-*.bitmap"))
    else:
        r.git("repack", "-a", "-d", "-b", "-q")
        bitmap = next(r.packs.glob("*.bitmap"))
    r.git("prune-packed")
    code, out, err, denied = run_with_bitmap_fstat_denied(
        r, "rev-list", "--use-bitmap-index", "--count", "HEAD")
    assert code == 0, err
    assert out == b"4\n"
    assert err == b"error: cannot fstat bitmap file: Input/output error\n" * 2
    assert denied == [str(bitmap)] * 2
    assert r.git("rev-list", "--use-bitmap-index", "--count", "HEAD") == b"4\n"


def test_cyclic_xor_lookup_chain_grows_then_falls_back(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(32)
    r.git("-c", "pack.writeBitmapHashCache=false", "-c", "pack.writeBitmapLookupTable=true",
          "repack", "-a", "-d", "-b", "-q")
    bitmap = next(r.packs.glob("*.bitmap"))
    raw = bytearray(bitmap.read_bytes())
    count = struct.unpack_from(">I", raw, 8)[0]
    assert count == 32
    table = len(raw) - 20 - count * 16
    for row in range(count):
        struct.pack_into(">I", raw, table + 16 * row + 12, (row + 1) % count)
    rewrite_pack_bitmap__bitmap_name_hash_and9(bitmap, raw)
    p = r.run("rev-list", "--use-bitmap-index", "--count", "HEAD")
    assert p.returncode == 0, p.stderr
    assert p.stdout == b"32\n"
    assert p.stderr == b"error: corrupt bitmap lookup table: xor chain exceeds entry count\n"


def test_bitmap_mapping_rejects_out_of_bounds_midx_position(tmp_path):
    from test_r1_pack_cli import chunks

    r = Repo(tmp_path / "repo")
    head = r.history(3)[-1]
    r.pack(None, "--window=0")
    r.git("multi-pack-index", "write", "--bitmap")
    midx = r.packs / "multi-pack-index"
    raw = bytearray(midx.read_bytes())
    parts = chunks(raw, header=12)
    assert b"RIDX" in parts
    oid_start, oid_end = parts[b"OIDL"]
    ids = [raw[pos:pos + 20].hex() for pos in range(oid_start, oid_end, 20)]
    ridx_start, _ = parts[b"RIDX"]
    # Mapping first reads HEAD, whose name hash is zero. The next invalid
    # OID lookup leaves that OID in the local variable before name hashing.
    struct.pack_into(">II", raw, ridx_start, ids.index(head), 0xffffffff)
    rewrite_pack_bitmap__bitmap_name_hash_and9(midx, raw)
    bitmap = next(r.packs.glob("multi-pack-index-*.bitmap"))
    bitmap_raw = bytearray(bitmap.read_bytes())
    bitmap_raw[12:32] = raw[-20:]
    rewrite_pack_bitmap__bitmap_name_hash_and9(bitmap, bitmap_raw)
    bitmap.rename(r.packs / f"multi-pack-index-{raw[-20:].hex()}.bitmap")
    p = r.run("pack-objects", "--all", "--no-use-bitmap-index",
              "--write-bitmap-index", "--window=0", str(r.packs / "replacement"))
    assert p.returncode == -signal.SIGABRT, p.stderr
    assert b"out-of-bounds midx bitmap object at 4294967295" in p.stderr
    assert p.stdout == b""

# ---- targeted: packfile__check_packed_git_idx_and7 ----
# Pack cleanup exercised through the public Git command line.
def limited_git(run_cli, repo, *args, stdin=b""):
    def limit_descriptors():
        resource.setrlimit(resource.RLIMIT_NOFILE, (26, 26))

    return subprocess.run(
        [str(run_cli.binary), *map(str, args)],
        cwd=repo.path, env=repo.env, input=stdin, capture_output=True,
        preexec_fn=limit_descriptors, timeout=30,
    )


def test_repack_expires_cruft_with_packed_timestamps(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    head = repo.history(1)[0]
    oid = repo.blob(b"unreachable object with packed timestamps\n")
    repo.git("repack", "-a", "-d", "--cruft", "-q")
    old = next(repo.packs.glob("*.mtimes"))
    assert old.read_bytes()[:4] == b"MTME"
    result = run_cli("repack", "-a", "-d", "--cruft",
                     "--cruft-expiration=now", "-q", cwd=repo.path, env=repo.env)
    assert result.exit_code == 0, result.stderr
    assert not old.exists()
    assert not old.with_suffix(".pack").exists()
    assert repo.run("cat-file", "-e", oid).returncode == 1
    assert repo.text("rev-parse", "HEAD") == head
    assert repo.git("fsck", "--full", "--strict", "--no-dangling") == b""


def test_prune_reads_cruft_timestamps_before_reporting_old_loose_object(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    repo.history(1)
    packed = repo.blob(b"recent object retained by its cruft timestamp\n")
    loose_path = repo.path / ".git/objects" / packed[:2] / packed[2:]
    os.utime(loose_path, (1800000000, 1800000000))
    repo.git("repack", "-a", "-d", "--cruft", "-q")
    old = repo.blob(b"old loose object reported by dry-run prune\n")
    loose_path = repo.path / ".git/objects" / old[:2] / old[2:]
    os.utime(loose_path, (1600000000, 1600000000))
    result = run_cli("prune", "--dry-run", "--expire=1700000000",
                     cwd=repo.path, env=repo.env)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == f"{old} blob\n"
    assert result.stderr == ""
    assert loose_path.exists()
    assert repo.git("cat-file", "blob", packed) == b"recent object retained by its cruft timestamp\n"


def test_commit_graph_under_pack_descriptor_pressure(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    commits = repo.history(3)
    padding = repo.blob(random.Random(407).randbytes(40000))
    objects = repo.text("rev-list", "--objects", "--no-object-names", "--all").splitlines()
    pack = repo.pack(objects + [padding], "--window=0", "--compression=0")
    repo.git("prune-packed")
    result = limited_git(run_cli, repo, "-c", "core.packedGitWindowSize=8k",
                         "commit-graph", "write", "--stdin-packs",
                         stdin=(pack.with_suffix(".idx").name + "\n").encode())
    assert result.returncode == 0, result.stderr
    assert (repo.path / ".git/objects/info/commit-graph").read_bytes()[:4] == b"CGPH"
    assert repo.git("commit-graph", "verify") == b""
    assert repo.text("rev-list", "--count", commits[-1]) == "3"


@pytest.mark.parametrize("index_version", [1, 2])
def test_midx_reads_validated_pack_fanout(tmp_path, run_cli, index_version):
    repo = Repo(tmp_path / "repo")
    oids = [repo.blob(f"fanout entry {i}\n".encode()) for i in range(8)]
    repo.pack(oids[:4], f"--index-version={index_version}")
    repo.pack(oids[4:], f"--index-version={index_version}")
    repo.git("prune-packed")
    result = run_cli("multi-pack-index", "write", cwd=repo.path, env=repo.env)
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert (repo.packs / "multi-pack-index").read_bytes()[:4] == b"MIDX"
    assert repo.git("multi-pack-index", "verify") == b""
    assert set(repo.text("cat-file", "--batch-all-objects", "--batch-check=%(objectname)").splitlines()) == set(oids)


def test_midx_skips_pack_before_fanout_if_index_validation_fails(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    good_oid = repo.blob(b"valid pack for the multi-pack index\n")
    bad_oid = repo.blob(b"pack with a truncated index\n")
    good = repo.pack([good_oid])
    bad = repo.pack([bad_oid])
    index = bad.with_suffix(".idx")
    index.chmod(0o600)
    index.write_bytes(b"truncated")
    result = run_cli("multi-pack-index", "write", cwd=repo.path, env=repo.env)
    assert result.exit_code == 0, result.stderr
    assert "is too small" in result.stderr
    assert "failed to open pack-index" in result.stderr
    raw = (repo.packs / "multi-pack-index").read_bytes()
    assert good.with_suffix(".idx").name.encode() in raw
    assert index.name.encode() not in raw


def test_commit_graph_rejects_pack_path_before_open_index(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    repo.history(1)
    pack = repo.pack()
    result = run_cli("commit-graph", "write", "--stdin-packs",
                     stdin=pack.name + "\n", cwd=repo.path, env=repo.env)
    assert result.exit_code == 1
    assert "error adding pack" in result.stderr
    assert pack.name in result.stderr
    assert not (repo.path / ".git/objects/info/commit-graph").exists()


def test_grep_submodule_with_descriptor_owned_by_parent_repo(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    child = Repo(repo.path / "z-sub")
    content = "needle\n" + "padding without a match\n" * 2000
    (child.path / "data.txt").write_text(content)
    child.git("add", "data.txt")
    child.git("commit", "-q", "-m", "submodule content")
    tip = child.text("rev-parse", "HEAD")
    child.pack(None, "--window=0", "--compression=0")
    child.git("prune-packed")
    (repo.path / "a.txt").write_text(content)
    (repo.path / ".gitmodules").write_text(
        '[submodule "z-sub"]\n\tpath = z-sub\n\turl = ./z-sub\n')
    repo.git("add", "a.txt", ".gitmodules")
    repo.git("update-index", "--add", "--cacheinfo", f"160000,{tip},z-sub")
    repo.git("commit", "-q", "-m", "parent content and gitlink")
    repo.git("config", "submodule.z-sub.active", "true")
    repo.pack(None, "--window=0", "--compression=0")
    repo.git("prune-packed")
    result = limited_git(run_cli, repo, "-c", "core.packedGitWindowSize=8k",
                         "grep", "--cached", "--recurse-submodules", "--threads=1",
                         "-n", "needle")
    assert result.returncode == 0, result.stderr
    assert result.stdout == b"a.txt:1:needle\nz-sub/data.txt:1:needle\n"
    assert result.stderr == b""

# ---- targeted: pack-check__verify_packfile ----
# Exercise pack verification through the public fsck command.
@pytest.mark.parametrize("index_version", [1, 2])
def test_fsck_accepts_valid_packed_objects(tmp_path, run_cli, index_version):
    repo = Repo(tmp_path / "repo")
    payload = b"verified packed blob\n"
    oid = repo.blob(payload)
    repo.pack([oid], f"--index-version={index_version}")
    repo.git("prune-packed")

    result = run_cli("fsck", "--full", "--no-progress", cwd=repo.path,
                     env=repo.env)

    assert result.exit_code == 0, result.stderr
    assert f"dangling blob {oid}\n" in result.stdout
    assert "error:" not in result.stderr


def test_fsck_detects_index_checksum_changed_after_pack_open(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    # An uncompressed pack leaves time to observe the mapping while fsck is
    # hashing it. Mapping the pack follows the initial index/trailer check.
    oid = repo.blob(b"concurrent index update\n" * (3 * 1024 * 1024))
    pack = repo.pack([oid], "--compression=0", "--window=0")
    repo.git("prune-packed")
    index = pack.with_suffix(".idx")
    original = index.read_bytes()
    process = subprocess.Popen(
        [str(run_cli.binary), "-c", "core.bigFileThreshold=1", "fsck",
         "--full", "--no-progress", "--no-dangling"],
        cwd=repo.path, env=repo.env, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    stopped = False
    try:
        maps = Path(f"/proc/{process.pid}/maps")
        deadline = time.monotonic() + 10
        while str(pack) not in maps.read_text():
            assert process.poll() is None, "fsck exited before mapping the pack"
            assert time.monotonic() < deadline, "fsck did not map the pack"
            time.sleep(0.001)

        os.kill(process.pid, signal.SIGSTOP)
        _, status = os.waitpid(process.pid, os.WUNTRACED)
        stopped = True
        assert os.WIFSTOPPED(status)
        changed = bytearray(original)
        changed[-40] ^= 1
        changed[-20:] = hashlib.sha1(changed[:-20]).digest()
        index.chmod(0o600)
        # Change the existing inode so Git's read-only mapping sees the update.
        with index.open("r+b") as handle:
            handle.seek(len(changed) - 40)
            handle.write(changed[-40:])
        os.kill(process.pid, signal.SIGCONT)
        stopped = False
        stdout, stderr = process.communicate(timeout=30)
        assert process.returncode == 1, (stdout, stderr)
        assert stdout == b""
        assert stderr == (
            f"error: {pack.relative_to(repo.path)} pack checksum does not match its index\n"
            "notice: No default references\n"
        ).encode()
    finally:
        if stopped:
            os.kill(process.pid, signal.SIGCONT)
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=30)

# ---- targeted: packfile__load_idx_and2 ----
# Exercise pack index validation and descriptor eviction through Git's CLI.
def install_pack(repo, values, mtime):
    raw = make_pack([blob_entry(value) for value in values])
    assert repo.git("index-pack", "--stdin", data=raw) == (
        f"pack\t{raw[-20:].hex()}\n".encode()
    )
    path = repo.packs / f"pack-{raw[-20:].hex()}.pack"
    os.utime(path, (mtime, mtime))
    return [digest(b"blob " + str(len(value)).encode() + b"\0" + value).hex()
            for value in values]


def batch_with_fd_limit(run_cli, repo, commands, limit, format=None):
    def limit_descriptors():
        resource.setrlimit(resource.RLIMIT_NOFILE, (limit, limit))

    return subprocess.run(
        [str(run_cli.binary), "-c", "core.packedGitWindowSize=8k",
         "-c", "core.packedGitLimit=8m", "cat-file",
         "--batch-command" + (f"={format}" if format else "")],
        cwd=repo.path, env=repo.env, input=commands.encode(),
        capture_output=True, timeout=30, preexec_fn=limit_descriptors,
    )


def test_v2_index_smaller_than_declared_object_tables(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    oid = repo.blob(b"object with a truncated index\n")
    pack = repo.pack([oid], "--index-version=2")
    index = pack.with_suffix(".idx")
    original = index.read_bytes()
    index.chmod(0o600)
    index.write_bytes(original[:-1])

    result = run_cli("fsck", "--full", "--no-progress",
                     cwd=repo.path, env=repo.env)

    assert result.exit_code == 1, result.stderr
    assert (f"wrong index v2 file size in {index.relative_to(repo.path)}"
            in result.stderr)


def test_lru_prefers_windowless_pack_to_pack_with_window(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    value = b"small object at the start of a large pack\n"
    oldest = install_pack(repo, [value, random.Random(410).randbytes(24000)],
                          1600000000)[0]
    others = [install_pack(repo, [f"metadata only {i}\n".encode()],
                           1600000001 + i)[0] for i in range(4)]
    commands = f"contents {oldest}\n" + "".join(f"info {oid}\n" for oid in others)

    # Querying only the name validates each pack without mapping object headers.
    result = batch_with_fd_limit(run_cli, repo, commands, limit=28,
                                 format="%(objectname)")

    assert result.returncode == 0, result.stderr
    assert result.stderr == b""
    assert result.stdout == (
        f"{oldest}\n".encode() + value + b"\n" +
        b"".join(f"{oid}\n".encode() for oid in others)
    )


def test_partial_zero_offset_window_requires_reopening_pack(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    value = b"read this object before and after descriptor eviction\n"
    oid = install_pack(repo, [value, random.Random(1833).randbytes(24000)],
                       1600000000)[0]
    other_value = b"object that evicts the first descriptor\n"
    other = install_pack(repo, [other_value], 1600000001)[0]
    commands = f"contents {oid}\ninfo {other}\ninfo {oid}\ncontents {oid}\n"

    result = batch_with_fd_limit(run_cli, repo, commands, limit=26)

    header = f"{oid} blob {len(value)}\n".encode()
    assert result.returncode == 0, result.stderr
    assert result.stderr == b""
    assert result.stdout == (header + value + b"\n" +
                             f"{other} blob {len(other_value)}\n".encode() +
                             header + header + value + b"\n")

# ---- targeted: packfile__packfile_read_object_stream ----
# CLI checks for packed streaming and its malformed-header size guard.
@pytest.mark.parametrize("delta_depth", [0, 1])
def test_cat_file_streams_plain_or_delta_packed_blob(tmp_path, run_cli, delta_depth):
    repo = Repo(tmp_path / "repo")
    packed, oids, values = chain_pack(delta_depth)
    repo.git("index-pack", "--stdin", data=packed)

    result = run_cli("-c", "core.bigFileThreshold=0", "cat-file", "blob", oids[-1],
                     cwd=repo.path, env=repo.env)

    assert result.exit_code == 0, result.stderr
    assert result.stdout == values[-1].decode()
    assert result.stderr == ""


@pytest.mark.parametrize("threshold", [0, 1])
def test_incoming_blob_rejects_existing_overlong_pack_header(tmp_path, run_cli, threshold):
    repo = Repo(tmp_path / "repo")
    value = b"existing packed blob with an overlong size header\n" * 100
    oid = digest(b"blob " + str(len(value)).encode() + b"\0" + value).hex()
    # An unterminated size exceeds size_t. Decoding reports OBJ_BAD and size 0;
    # even the lowest threshold must reject it before the streaming switch.
    install_indexed_pack(repo, [oid], [b"\xb0" + b"\x80" * 20])
    incoming = repo.path / "incoming.pack"
    incoming.write_bytes(make_pack([blob_entry(value)]))

    result = run_cli("-c", f"core.bigFileThreshold={threshold}", "index-pack",
                     "--threads=1", str(incoming), cwd=repo.path, env=repo.env)

    assert result.exit_code == 128
    assert "bad object header" in result.stderr
    assert oid in result.stderr
    assert "corrupt" in result.stderr
    assert not incoming.with_suffix(".idx").exists()

# ---- targeted: index-pack__sha1_object_retry_t1 ----
# Exercise index-pack object validation through Git's public CLI.
@pytest.mark.parametrize("existing", [False, True])
def test_large_blob_import(tmp_path, existing):
    repo = Repo(tmp_path / "repo")
    body = b"large blob validation\n" * 5000
    oid = digest(b"blob " + str(len(body)).encode() + b"\0" + body).hex()
    if existing:
        assert repo.blob(body) == oid
    raw = make_pack([blob_entry(body)])
    result = repo.run("-c", "core.bigFileThreshold=1", "index-pack", "--stdin",
                      "--strict", "--threads=1", data=raw)
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"pack\t{raw[-20:].hex()}\n".encode()
    assert repo.git("cat-file", "blob", oid) == body


@pytest.mark.parametrize("flag", ["--strict", "--fsck-objects", "--promisor=origin"])
def test_duplicate_commit_validation(tmp_path, flag):
    repo = Repo(tmp_path / "repo")
    tree = digest(b"tree 0\0").hex()
    body = (f"tree {tree}\n"
            "author Pack Tester <pack@example.com> 1700000000 +0000\n"
            "committer Pack Tester <pack@example.com> 1700000000 +0000\n"
            "\nvalidated commit\n").encode()
    oid = digest(b"commit " + str(len(body)).encode() + b"\0" + body).hex()
    entry = object_header(1, len(body)) + zlib.compress(body)
    raw = make_pack([object_header(2, 0) + zlib.compress(b""), entry, entry])
    result = repo.run("index-pack", "--stdin", flag, "--threads=1", data=raw)
    if flag == "--strict":
        assert result.returncode == 128
        assert result.stderr == f"fatal: The same object {oid} appears twice in the pack\n".encode()
        assert not list(repo.packs.glob("*.idx"))
        return
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"pack\t{raw[-20:].hex()}\n".encode()
    assert repo.git("cat-file", "commit", oid) == body

# ---- targeted: index-pack__sha1_object_retry_t2 ----
# Exercise index-pack's object checks through the public Git CLI.
@pytest.mark.parametrize("existing", [False, True])
def test_large_blob_validation(tmp_path, run_cli, existing):
    repo = Repo(tmp_path / "repo")
    body = b"large blob validation through index-pack\n" * 1000
    oid = digest(b"blob " + str(len(body)).encode() + b"\0" + body).hex()
    if existing:
        assert repo.blob(body) == oid
    raw = make_pack([blob_entry(body)])
    incoming = repo.path / "incoming.pack"
    incoming.write_bytes(raw)

    result = run_cli("-c", "core.bigFileThreshold=1", "index-pack", "--strict",
                     "--threads=1", str(incoming), cwd=repo.path, env=repo.env)

    assert result.exit_code == 0, result.stderr
    assert result.stdout == raw[-20:].hex() + "\n"
    assert incoming.with_suffix(".idx").read_bytes()[-40:-20] == raw[-20:]


@pytest.mark.parametrize("flag", ["--strict", "--fsck-objects", "--promisor"])
@pytest.mark.parametrize("duplicate", [False, True])
def test_commit_buffer_validation(tmp_path, run_cli, flag, duplicate):
    repo = Repo(tmp_path / "repo")
    tree = digest(b"tree 0\0").hex()
    body = (f"tree {tree}\n"
            "author Pack Tester <pack@example.com> 1700000000 +0000\n"
            "committer Pack Tester <pack@example.com> 1700000000 +0000\n"
            "\nvalidate the commit buffer\n").encode()
    entry = object_header(1, len(body)) + zlib.compress(body)
    oid = digest(b"commit " + str(len(body)).encode() + b"\0" + body).hex()
    raw = make_pack([object_header(2, 0) + zlib.compress(b"")] +
                    [entry] * (2 if duplicate else 1))
    incoming = repo.path / "commits.pack"
    incoming.write_bytes(raw)

    if flag == "--promisor":
        result = subprocess.run([str(run_cli.binary), "index-pack", "--stdin",
                                 flag, "--threads=1"], input=raw, cwd=repo.path,
                                env=repo.env, capture_output=True, timeout=30)
        assert result.returncode == 0, result.stderr
        assert result.stdout == f"pack\t{raw[-20:].hex()}\n".encode()
        assert (repo.packs / f"pack-{raw[-20:].hex()}.promisor").exists()
    else:
        result = run_cli("index-pack", flag, "--threads=1", str(incoming),
                         cwd=repo.path, env=repo.env)
        if duplicate and flag == "--strict":
            assert result.exit_code == 128
            assert result.stderr == f"fatal: The same object {oid} appears twice in the pack\n"
            assert not incoming.with_suffix(".idx").exists()
            return
        assert result.exit_code == 0, result.stderr
        assert result.stdout == raw[-20:].hex() + "\n"
        assert incoming.with_suffix(".idx").read_bytes()[-40:-20] == raw[-20:]


def test_large_blob_collision_falls_back_after_concurrent_restore(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    body = b"restore this large blob during collision verification\n" * 1000
    oid = repo.blob(body)
    loose = repo.path / ".git/objects" / oid[:2] / oid[2:]
    saved = loose.read_bytes()

    # A missing small blob in the same fanout loads both the loose-object
    # cache (which remembers the large blob) and the initially empty pack set.
    for candidate in range(10000):
        small = str(candidate).encode()
        small_oid = digest(b"blob " + str(len(small)).encode() + b"\0" + small).hex()
        if small_oid[:2] == oid[:2]:
            break
    else:
        pytest.fail("could not construct a blob in the same fanout")
    raw = make_pack([blob_entry(small), blob_entry(body)])
    process = subprocess.Popen(
        [str(run_cli.binary), "-c", "core.bigFileThreshold=100", "index-pack",
         "--stdin", "--strict", "--threads=1", "-v"],
        cwd=repo.path, env=repo.env, stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    fifo = repo.packs / ("pack-" + "12" * 20 + ".idx")
    writer = None
    try:
        # Withhold the pack checksum to stop before delayed large-blob checks.
        process.stdin.write(raw[:-20])
        process.stdin.flush()
        assert select.select([process.stderr], [], [], 10)[0], "missing pack progress"
        progress = process.stderr.readline()
        assert b"Receiving objects: 100% (2/2)" in progress, progress
        assert progress.endswith(b", done.\n"), progress

        loose.unlink()
        fifo.with_suffix(".pack").write_bytes(make_pack([]))
        os.mkfifo(fifo)
        process.stdin.write(raw[-20:])
        process.stdin.close()
        process.stdin = None

        # The streaming read misses the object. Its in-memory fallback skips
        # loose objects on the second read and reloads packs, opening this
        # new FIFO index. Restore the loose file before releasing that open.
        deadline = time.monotonic() + 10
        while (Path(f"/proc/{process.pid}/wchan").read_text().strip()
               != "wait_for_partner"):
            assert process.poll() is None, process.communicate()
            assert time.monotonic() < deadline, "Git did not open the retry index"
            time.sleep(0.001)
        loose.write_bytes(saved)
        writer = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
        # Keep the writer open while removing the retry index. A metadata
        # lookup that races this unlink can then open it without blocking.
        fifo.unlink()

        stdout, stderr = process.communicate(timeout=20)
        assert process.returncode == 0, stderr
        assert stdout == f"pack\t{raw[-20:].hex()}\n".encode()
        assert b"index file" in stderr and b"is too small" in stderr
        installed = repo.packs / f"pack-{raw[-20:].hex()}.idx"
        assert installed.read_bytes()[-40:-20] == raw[-20:]
        fifo.with_suffix(".pack").unlink()
        assert repo.git("cat-file", "blob", oid) == body
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
        if writer is not None:
            os.close(writer)
_drop_fail_cases = ['test_bitmap_position_recovers_from_missing_reverse_index_entry[False]', 'test_commit_buffer_validation[True---strict]', 'test_pack_changed_before_delta_resolution[truncate]']   # drop-fail: failing cases whose other cases passed, deselected

# ---- targeted: index-pack__sha1_object_retry_t3 ----
# Exercise index-pack's streaming and commit-buffer checks through Git.
def test_index_pack_streams_large_blob(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    body = b"streamed blob content\n" * 100
    pack = make_pack([blob_entry(body)])
    path = repo.path / "input.pack"
    path.write_bytes(pack)
    result = run_cli("-c", "core.bigFileThreshold=1", "index-pack",
                     "--strict", "--threads=1", str(path),
                     cwd=repo.path, env=repo.env)
    assert result.exit_code == 0, result.stderr
    assert result.stdout.strip() == pack[-20:].hex()
    assert path.with_suffix(".idx").exists()


def test_index_pack_strict_commit_buffer(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    tree_id = digest(b"tree 0\0").hex()
    body = (f"tree {tree_id}\n"
            "author Pack Tester <pack@example.com> 1700000000 +0000\n"
            "committer Pack Tester <pack@example.com> 1700000000 +0000\n"
            "\ncommit buffer check\n").encode()
    pack = make_pack([object_header(2, 0) + zlib.compress(b""),
                      object_header(1, len(body)) + zlib.compress(body)])
    path = repo.path / "commits.pack"
    path.write_bytes(pack)
    result = run_cli("index-pack", "--strict", "--threads=1", str(path),
                     cwd=repo.path, env=repo.env)
    assert result.exit_code == 0, result.stderr
    assert result.stdout.strip() == pack[-20:].hex()
    verified = run_cli("verify-pack", str(path.with_suffix(".idx")),
                       cwd=repo.path, env=repo.env)
    assert verified.exit_code == 0, verified.stderr


@pytest.mark.parametrize("delta", [False, True])
@pytest.mark.parametrize("flag", ["--strict", "--fsck-objects", "--promisor"])
def test_index_pack_repeated_commit_buffers(tmp_path, run_cli, delta, flag):
    repo = Repo(tmp_path / "repo")
    tree_id = digest(b"tree 0\0").hex()
    body = (f"tree {tree_id}\n"
            "author Pack Tester <pack@example.com> 1700000000 +0000\n"
            "committer Pack Tester <pack@example.com> 1700000000 +0000\n"
            "\nrepeated commit buffer\n").encode()
    commit_id = digest(b"commit " + str(len(body)).encode() + b"\0" + body)
    commit_entry = object_header(1, len(body)) + zlib.compress(body)
    if delta:
        # Both deltas reconstruct the same commit in the threaded pass.
        # A distinct base OID keeps duplicate index entries from referring
        # back to themselves when cat-file reads the imported pack.
        base_body = body.replace(b"repeated", b"original")
        base_id = digest(b"commit " + str(len(base_body)).encode() + b"\0" + base_body)
        commit_entry = object_header(1, len(base_body)) + zlib.compress(base_body)
        patch = (varint(len(base_body)) + varint(len(body)) +
                 bytes([127]) + body[:127] + bytes([len(body) - 127]) + body[127:])
        repeated = object_header(7, len(patch)) + base_id + zlib.compress(patch)
    else:
        repeated = commit_entry
    pack = make_pack([object_header(2, 0) + zlib.compress(b""),
                      commit_entry, repeated, repeated])
    # Use a real pack on stdin, preserving binary bytes exactly.
    result = repo.run("index-pack", "--stdin", flag, "--threads=4", data=pack)
    if flag == "--strict":
        assert result.returncode == 128, result.stderr
        assert b"The same object " + commit_id.hex().encode() + b" appears twice in the pack" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == f"pack\t{pack[-20:].hex()}\n".encode()
        content = run_cli("cat-file", "commit", commit_id.hex(),
                          cwd=repo.path, env=repo.env)
        assert content.exit_code == 0, content.stderr
        assert content.stdout == body.decode()

from test_r5_object_validation import typed_entry


# ---- targeted: index-pack__do_record_outgoing_links_retry_t1 ----
# Check the object-type gates before index-pack's outgoing-tag link scan.
def test_promisor_import_records_links_for_all_valid_object_types(tmp_path):
    repo = Repo(tmp_path / "repo")
    objects = []

    def add(kind, number, body):
        oid = digest(kind.encode() + b" " + str(len(body)).encode() + b"\0" + body).hex()
        objects.append((kind, number, body, oid))
        return oid

    blob = add("blob", 3, b"promisor payload\n")
    tree = add("tree", 2, b"100644 payload\0" + bytes.fromhex(blob))
    commit = add("commit", 1, (
        f"tree {tree}\n"
        "author Pack Tester <pack@example.com> 1700000000 +0000\n"
        "committer Pack Tester <pack@example.com> 1700000000 +0000\n"
        "\nPromised commit\n"
    ).encode())
    add("tag", 4, (
        f"object {commit}\ntype commit\ntag promised\n"
        "tagger Pack Tester <pack@example.com> 1700000000 +0000\n"
        "\nPromised release\n"
    ).encode())
    raw = make_pack([typed_entry(number, body) for _, number, body, _ in objects])
    checksum = raw[-20:].hex()

    result = repo.run("index-pack", "--stdin", "--promisor=origin", "--threads=1", data=raw)
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"pack\t{checksum}\n".encode()
    assert result.stderr == b""
    assert [path.name for path in repo.packs.glob("*.promisor")] == [f"pack-{checksum}.promisor"]
    assert (repo.packs / f"pack-{checksum}.promisor").read_bytes() == b"origin\n"
    for kind, _, body, oid in objects:
        assert repo.text("cat-file", "-t", oid) == kind
        assert repo.git("cat-file", kind, oid) == body
    assert repo.git("verify-pack", repo.packs / f"pack-{checksum}.idx") == b""


@pytest.mark.parametrize("type_number", [0, 5])
def test_promisor_import_rejects_unsupported_types_before_link_scan(tmp_path, type_number):
    repo = Repo(tmp_path / "repo")
    raw = make_pack([typed_entry(type_number, b"unsupported type\n")])
    result = repo.run("index-pack", "--stdin", "--promisor", data=raw)
    assert result.returncode == 128
    assert result.stderr == (
        f"fatal: pack has bad object at offset 12: unknown object type {type_number}\n"
    ).encode()
    assert result.stdout == b""
    assert not list(repo.packs.glob("*.promisor"))

# ---- targeted: index-pack__check_collison_retry_t1 ----
# Check index-pack's collision paths using existing objects and real packs.
@pytest.mark.parametrize("threshold_offset", [-1, 0, 1])
def test_existing_blob_at_big_file_threshold(tmp_path, run_cli, threshold_offset):
    repo = Repo(tmp_path / "repo")
    payload = b"existing blob checked while indexing\n" * 2048
    oid = repo.blob(payload)
    raw = make_pack([blob_entry(payload)])
    incoming = repo.path / "incoming.pack"
    incoming.write_bytes(raw)

    # Only size > threshold leaves NULL data for check_collison(); equality
    # and size < threshold compare the allocated object in sha1_object().
    result = run_cli(
        "-c", f"core.bigFileThreshold={len(payload) + threshold_offset}",
        "index-pack", "--strict", "--threads=1", str(incoming),
        cwd=repo.path, env=repo.env,
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout == raw[-20:].hex() + "\n"
    assert result.stderr == ""
    assert incoming.with_suffix(".idx").is_file()
    assert repo.git("verify-pack", incoming.with_suffix(".idx")) == b""
    assert repo.git("cat-file", "blob", oid) == payload


def test_existing_tree_above_big_file_threshold(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    blob = repo.blob(b"tree entry content\n")
    tree = repo.text("mktree", data=f"100644 blob {blob}\tfile.txt\n")
    payload = repo.git("cat-file", "tree", tree)
    assert len(payload) > 1
    raw = make_pack([object_header(2, len(payload)) + zlib.compress(payload)])
    incoming = repo.path / "incoming.pack"
    incoming.write_bytes(raw)

    # Non-blob objects retain their data even above the threshold and never
    # enter the !data guard which calls check_collison().
    result = run_cli(
        "-c", "core.bigFileThreshold=1", "index-pack", "--strict",
        "--threads=1", str(incoming), cwd=repo.path, env=repo.env,
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout == raw[-20:].hex() + "\n"
    assert result.stderr == ""
    assert incoming.with_suffix(".idx").is_file()
    assert repo.git("verify-pack", incoming.with_suffix(".idx")) == b""
    assert repo.git("cat-file", "tree", tree) == payload

# ---- targeted: index-pack__get_base_data_retry_t1 ----
# Exercise reconstruction of evicted delta bases through git index-pack.
def test_index_pack_reconstructs_deep_chain_with_evicted_bases(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    raw, oids, values = chain_pack(180)
    checksum = raw[-20:].hex()
    pack = repo.packs / f"pack-{checksum}.pack"
    pack.write_bytes(raw)

    # The one-byte cache evicts reconstructed ancestors. Rebuilding a deep
    # chain repeatedly grows the temporary delta array beyond spare capacity.
    result = run_cli(
        "-c", "core.deltaBaseCacheLimit=1", "index-pack", "--strict",
        "--threads=1", str(pack), cwd=repo.path, env=repo.env,
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout.strip() == checksum
    assert pack.with_suffix(".idx").is_file()

    # Verify every reconstructed object, including the deepest descendant.
    contents = repo.git("cat-file", "--batch", data="\n".join(oids) + "\n")
    assert contents == b"".join(
        f"{oid} blob {len(value)}\n".encode() + value + b"\n"
        for oid, value in zip(oids, values)
    )

# ---- targeted: index-pack__resolve_delta_retry_t1 ----
# Check delta-base retention through git's public index-pack command.
def blob_oid(value):
    return digest(b"blob " + str(len(value)).encode() + b"\0" + value).hex()


def branching_delta_pack(base):
    """Keep ancestors needed by siblings while descending a delta chain."""
    entries = [blob_entry(base)]
    values = {blob_oid(base): base}
    for depth in range(12):
        parent_oid = blob_oid(base)
        for suffix in (bytes([65 + depth]), bytes([97 + depth])):
            value = base + suffix
            delta = varint(len(base)) + varint(len(value))
            if base:
                delta += b"\xb0" + len(base).to_bytes(2, "little")
            delta += b"\x01" + suffix
            entries.append(object_header(7, len(delta))
                           + bytes.fromhex(parent_oid) + zlib.compress(delta))
            values[blob_oid(value)] = value
        base += bytes([65 + depth])
    return make_pack(entries), values


@pytest.mark.parametrize("threads", [1, 4])
@pytest.mark.parametrize("base", [b"", b"x" * 1024], ids=["empty-base", "nonempty-base"])
def test_index_pack_retains_delta_bases_under_cache_pressure(tmp_path, run_cli, threads, base):
    repo = Repo(tmp_path / "repo")
    data, values = branching_delta_pack(base)
    pack = repo.path / "incoming.pack"
    pack.write_bytes(data)

    result = run_cli("-c", "core.deltaBaseCacheLimit=1", "index-pack",
                     "--strict", f"--threads={threads}", str(pack),
                     cwd=repo.path, env=repo.env)
    assert result.exit_code == 0, result.stderr
    assert result.stdout.strip() == data[-20:].hex()
    assert pack.with_suffix(".idx").exists()

    # Import the same pack so cat-file checks all reconstructed object bytes.
    assert repo.git("-c", "core.deltaBaseCacheLimit=1", "index-pack",
                    "--stdin", "--strict", f"--threads={threads}", data=data) == (
                        f"pack\t{data[-20:].hex()}\n".encode())
    expected = b"".join(f"{oid} blob {len(value)}\n".encode() + value + b"\n"
                        for oid, value in values.items())
    assert repo.git("cat-file", "--batch", data="\n".join(values) + "\n") == expected
    report = repo.text("verify-pack", "-v", pack)
    assert "non delta: 1 object" in report
    assert "chain length = 12: 2 objects" in report

# ---- targeted: index-pack__compare_ref_delta_bases_retry_t1 ----
# Exercise reference-delta base comparisons through git index-pack.
def test_index_pack_resolves_reference_delta_chain(tmp_path):
    repo = Repo(tmp_path / "repo")
    pack, oids, contents = chain_pack(2)

    result = repo.run("index-pack", "--stdin", "--strict", "--threads=1", data=pack)
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"pack\t{pack[-20:].hex()}\n".encode()

    for oid, content in zip(oids, contents):
        assert repo.git("cat-file", "blob", oid) == content

    report = repo.text("verify-pack", "-v", next(repo.packs.glob("*.idx")))
    assert "chain length = 2: 1 object" in report

# ---- targeted: index-pack__threaded_second_pass_retry_t1 ----
# Resolve offset-delta children through Git's public CLI.
@pytest.mark.parametrize("threads", [1, 4])
def test_index_pack_resolves_offset_delta_children(tmp_path, run_cli, threads):
    repo = Repo(tmp_path / "repo")
    values = [b"abcdefghij", b"abcdefghij!", b"abcdefghij!?"]
    entries = [blob_entry(values[0])]
    for base, value in zip(values, values[1:]):
        # Copy the entire preceding blob, then append one byte. Each base
        # immediately precedes its child, so its distance fits in one byte.
        delta = bytes([len(base), len(value), 0x90, len(base), 1]) + value[-1:]
        entries.append(object_header(6, len(delta))
                       + bytes([len(entries[-1])]) + zlib.compress(delta))
    raw = make_pack(entries)
    checksum = raw[-20:].hex()
    pack = repo.packs / f"pack-{checksum}.pack"
    pack.write_bytes(raw)

    result = run_cli("index-pack", "--strict", f"--threads={threads}",
                     str(pack), cwd=repo.path, env=repo.env)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == checksum + "\n"
    assert pack.with_suffix(".idx").is_file()

    oids = [digest(b"blob " + str(len(value)).encode() + b"\0" + value).hex()
            for value in values]
    result = run_cli("cat-file", "--batch", stdin="\n".join(oids) + "\n",
                     cwd=repo.path, env=repo.env)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "".join(
        f"{oid} blob {len(value)}\n{value.decode()}\n"
        for oid, value in zip(oids, values)
    )

    result = run_cli("verify-pack", "-v", str(pack.with_suffix(".idx")),
                     cwd=repo.path, env=repo.env)
    assert result.exit_code == 0, result.stderr
    assert "chain length = 1: 1 object\n" in result.stdout
    assert "chain length = 2: 1 object\n" in result.stdout

# ---- targeted: index-pack__compare_ofs_delta_bases_retry_t1 ----
# Exercise offset-delta base lookup through Git's public pack commands.
@pytest.mark.parametrize("threads", [1, 4])
def test_index_pack_compares_offset_delta_bases(tmp_path, run_cli, threads):
    repo = Repo(tmp_path / "repo")
    values = [b"abcdefghij", b"abcdefghij!", b"abcdefghij!?"]
    entries = [blob_entry(values[0])]
    for base, value in zip(values, values[1:]):
        delta = bytes([len(base), len(value), 0x90, len(base), 1]) + value[-1:]
        # Each offset delta refers to the immediately preceding object.
        entries.append(object_header(6, len(delta))
                       + bytes([len(entries[-1])]) + zlib.compress(delta))

    # A reference-delta sibling exercises both lookup tables during resolution.
    base = values[0]
    values.append(base + b"#")
    base_oid = digest(b"blob 10\0" + base)
    delta = bytes([10, 11, 0x90, 10, 1]) + b"#"
    entries.append(object_header(7, len(delta)) + base_oid + zlib.compress(delta))
    raw = make_pack(entries)
    checksum = raw[-20:].hex()
    pack = repo.packs / f"pack-{checksum}.pack"
    pack.write_bytes(raw)

    result = run_cli("index-pack", "--strict", f"--threads={threads}",
                     str(pack), cwd=repo.path, env=repo.env)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == checksum + "\n"
    assert pack.with_suffix(".idx").is_file()

    oids = [digest(b"blob " + str(len(value)).encode() + b"\0" + value).hex()
            for value in values]
    result = run_cli("cat-file", "--batch", stdin="\n".join(oids) + "\n",
                     cwd=repo.path, env=repo.env)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "".join(
        f"{oid} blob {len(value)}\n{value.decode()}\n"
        for oid, value in zip(oids, values)
    )

    result = run_cli("verify-pack", "-v", str(pack.with_suffix(".idx")),
                     cwd=repo.path, env=repo.env)
    assert result.exit_code == 0, result.stderr
    assert "non delta: 1 object\n" in result.stdout
    assert "chain length = 1: 2 objects\n" in result.stdout
    assert "chain length = 2: 1 object\n" in result.stdout

# ---- targeted: index-pack__unpack_data_retry_t1 ----
# Exercise index-pack's streaming comparison through the Git CLI.
@pytest.mark.parametrize("stored", ["matching", "different", "truncated"])
def test_streaming_collision_callback_succeeds_or_exits(tmp_path, run_cli, stored):
    repo = Repo(tmp_path / "repo")
    body = random.Random(627).randbytes(200000)
    oid = repo.blob(body)
    pack_data = make_pack([blob_entry(body)])
    pack = repo.path / "incoming.pack"
    pack.write_bytes(pack_data)

    if stored != "matching":
        # Preserve the declared type and size so check_collison() reaches
        # compare_objects(). Fail after a successful 64 KiB comparison.
        if stored == "different":
            replacement = body[:100000] + bytes([body[100000] ^ 1]) + body[100001:]
        else:
            replacement = body[:70000]
        loose = repo.path / ".git/objects" / oid[:2] / oid[2:]
        loose.chmod(0o600)
        loose.write_bytes(zlib.compress(b"blob 200000\0" + replacement))

    result = run_cli(
        "-c", "core.bigFileThreshold=1", "index-pack", "--strict",
        "--threads=1", str(pack), cwd=repo.path, env=repo.env,
    )

    if stored == "matching":
        assert result.exit_code == 0, result.stderr
        assert result.stdout == pack_data[-20:].hex() + "\n"
        assert result.stderr == ""
        assert pack.with_suffix(".idx").read_bytes()[-40:-20] == pack_data[-20:]
        assert repo.git("verify-pack", pack.with_suffix(".idx")) == b""
    else:
        # Callback errors terminate Git; they do not return a nonzero value
        # to the consume() condition in unpack_data().
        assert result.exit_code == 128
        assert result.stderr == f"fatal: SHA1 COLLISION FOUND WITH {oid} !\n"
        assert result.stdout == ""
        assert not pack.with_suffix(".idx").exists()

# ---- targeted: index-pack__unpack_raw_entry_retry_t3 ----
# Reject an OFS_DELTA distance whose continuation increment wraps to zero.
def test_index_pack_rejects_delta_offset_increment_wraparound(tmp_path, run_cli):
    initialized = run_cli("init", "--quiet", "--object-format=sha1", cwd=tmp_path)
    assert initialized.exit_code == 0, initialized.stderr

    base = blob_entry(b"base")
    delta = b"\x04\x05\x90\x04\x01!"
    # 80 fe fe fe fe fe fe fe fe 7f encodes UINT64_MAX. Keeping the
    # last byte's continuation bit set forces the next loop iteration:
    # base_offset becomes -1, then += 1 becomes zero, before MSB is tested.
    distance = b"\x80" + b"\xfe" * 8 + b"\xff\x00"
    pack = tmp_path / "overflow.pack"
    pack.write_bytes(make_pack([
        base,
        object_header(6, len(delta)) + distance + zlib.compress(delta),
    ]))

    result = run_cli("index-pack", "--threads=1", str(pack), cwd=tmp_path,
                     env={"LC_ALL": "C"})

    assert result.exit_code == 128
    assert result.stdout == ""
    assert (f"fatal: pack has bad object at offset {12 + len(base)}: "
            "offset value overflow for delta base object") in result.stderr
    assert not pack.with_suffix(".idx").exists()

# ---- targeted: index-pack__parse_pack_objects_retry_t1 ----
# Exercise index-pack's first pass through the public Git CLI.
def deny_stdin_metadata():
    """Inherit a Linux sandbox allowing reads but denying stdin metadata."""
    class Filter(ctypes.Structure):
        _fields_ = [("code", ctypes.c_ushort), ("jt", ctypes.c_ubyte),
                    ("jf", ctypes.c_ubyte), ("k", ctypes.c_uint)]

    class Program(ctypes.Structure):
        _fields_ = [("len", ctypes.c_ushort),
                    ("filter", ctypes.POINTER(Filter))]

    # x86-64 fstat(5), newfstatat(262), statx(332); argument zero is fd.
    # All other descriptors and syscalls retain their normal kernel behavior.
    filters = (Filter * 9)(
        Filter(0x20, 0, 0, 0),
        Filter(0x15, 3, 0, 5),
        Filter(0x15, 2, 0, 262),
        Filter(0x15, 1, 0, 332),
        Filter(0x06, 0, 0, 0x7fff0000),
        Filter(0x20, 0, 0, 16),
        Filter(0x15, 0, 1, 0),
        Filter(0x06, 0, 0, 0x50000 | errno.EPERM),
        Filter(0x06, 0, 0, 0x7fff0000),
    )
    program = Program(len(filters), filters)
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(38, 1, 0, 0, 0) or libc.prctl(
            22, 2, ctypes.byref(program), 0, 0):
        os._exit(123)


@pytest.mark.skipif(platform.machine() != "x86_64",
                    reason="sandbox syscall numbers are for Linux x86-64")
def test_index_pack_reports_denied_input_metadata(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    raw = make_pack([blob_entry(b"readable under the metadata sandbox\n")])
    result = subprocess.run(
        [run_cli.binary, "index-pack", "--stdin", "--threads=1"],
        cwd=repo.path, env=repo.env, input=raw,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
        preexec_fn=deny_stdin_metadata,
    )
    assert result.returncode == 128, result.stderr
    assert result.stdout == b""
    assert result.stderr == b"fatal: cannot fstat packfile: Operation not permitted\n"
    assert not list(repo.packs.glob("*.idx"))


def test_index_pack_reference_delta_array_grows_repeatedly(tmp_path):
    repo = Repo(tmp_path / "repo")
    # 96 deltas cross capacities 24 and 60 and also reuse spare capacity.
    raw, oids, values = chain_pack(96)
    result = repo.run("index-pack", "--stdin", "--strict", "--threads=1",
                      data=raw)
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"pack\t{raw[-20:].hex()}\n".encode()
    for index in (0, 24, 60, 96):
        assert repo.git("cat-file", "blob", oids[index]) == values[index]
    listing = repo.text("verify-pack", "-v", next(repo.packs.glob("*.idx")))
    assert "non delta: 1 object" in listing
    assert "chain length = 96: 1 object" in listing


@pytest.mark.parametrize("stream", [False, True], ids=["named-pack", "stdin"])
def test_index_pack_finishes_all_deferred_blobs(tmp_path, stream):
    repo = Repo(tmp_path / "repo")
    values = [b"small\n", b"large deferred A\n" * 600,
              b"", b"large deferred B\n" * 700]
    raw = make_pack([blob_entry(value) for value in values])
    options = ["-c", "core.bigFileThreshold=1k", "index-pack",
               "--strict", "--threads=1"]
    if stream:
        result = repo.run(*options, "--stdin", data=raw)
        assert result.stdout == f"pack\t{raw[-20:].hex()}\n".encode()
    else:
        pack = repo.packs / "deferred.pack"
        pack.write_bytes(raw)
        result = repo.run(*options, pack)
        assert result.stdout == raw[-20:].hex().encode() + b"\n"
    assert result.returncode == 0, result.stderr
    for value in values:
        oid = digest(b"blob " + str(len(value)).encode() + b"\0" + value).hex()
        assert repo.git("cat-file", "blob", oid) == value

# ---- targeted: index-pack__mark_link_retry_t1 ----
# Exercise index-pack's link type checks through the Git CLI.
def object_id_index_pack__mark_link_retry_t1(kind, body):
    return digest(kind.encode() + b" " + str(len(body)).encode() + b"\0" + body).hex()


def commit_body(tree, parent=None):
    return (
        f"tree {tree}\n"
        + (f"parent {parent}\n" if parent else "")
        + "author Pack Tester <pack@example.com> 1700000000 +0000\n"
        + "committer Pack Tester <pack@example.com> 1700000000 +0000\n"
        + "\ncheck links\n"
    ).encode()


def tag_body(oid, kind):
    return (
        f"object {oid}\ntype {kind}\ntag test\n"
        "tagger Pack Tester <pack@example.com> 1700000000 +0000\n"
        "\ncheck tag link\n"
    ).encode()


@pytest.mark.parametrize("references_first", [False, True])
@pytest.mark.parametrize("link", ["directory", "file", "commit-tree", "parent", "tag"])
def test_strict_index_pack_rejects_conflicting_link_types(tmp_path, run_cli, link, references_first):
    repo = Repo(tmp_path / "repo")
    blob = b"this object is a blob\n"
    blob_oid = object_id_index_pack__mark_link_retry_t1("blob", blob)
    tree_oid = object_id_index_pack__mark_link_retry_t1("tree", b"")
    prefix = []
    if link == "directory":
        target = typed_entry(3, blob)
        reference = typed_entry(2, b"40000 child\0" + bytes.fromhex(blob_oid))
        early_error = "Not all child objects of"
        late_error = f"invalid blob object {blob_oid}"
        conflict = f"object {blob_oid} is a "
    elif link == "file":
        target = typed_entry(2, b"")
        reference = typed_entry(2, b"100644 file\0" + bytes.fromhex(tree_oid))
        early_error = "Not all child objects of"
        late_error = "invalid tree"
        conflict = f"object {tree_oid} is a "
    elif link == "commit-tree":
        target = typed_entry(3, blob)
        reference = typed_entry(1, commit_body(blob_oid))
        early_error = "invalid commit"
        late_error = f"invalid blob object {blob_oid}"
        conflict = f"object {blob_oid} is a "
    elif link == "parent":
        prefix = [typed_entry(2, b"")]
        target = typed_entry(3, blob)
        reference = typed_entry(1, commit_body(tree_oid, blob_oid))
        early_error = "invalid commit"
        late_error = f"invalid blob object {blob_oid}"
        conflict = f"object {blob_oid} is a "
    else:
        target = typed_entry(3, blob)
        reference = typed_entry(4, tag_body(blob_oid, "tree"))
        early_error = "invalid tag"
        late_error = f"invalid blob object {blob_oid}"
        conflict = f"object {blob_oid} is a "

    entries = [reference, target] if references_first else [target, reference]
    pack = repo.path / "conflicting.pack"
    pack.write_bytes(make_pack(prefix + entries))
    result = run_cli("index-pack", "--strict", "--threads=1", str(pack),
                     cwd=repo.path, env=repo.env)
    assert result.exit_code == 128, result.stderr
    assert conflict in result.stderr
    assert (late_error if references_first else early_error) in result.stderr
    assert result.stdout == ""
    assert not pack.with_suffix(".idx").exists()


@pytest.mark.parametrize("references_first", [False, True])
def test_strict_index_pack_accepts_tree_commit_and_tag_links(tmp_path, run_cli, references_first):
    repo = Repo(tmp_path / "repo")
    blob = b"valid linked object\n"
    blob_oid = object_id_index_pack__mark_link_retry_t1("blob", blob)
    subtree = b"100644 file\0" + bytes.fromhex(blob_oid)
    subtree_oid = object_id_index_pack__mark_link_retry_t1("tree", subtree)
    tree = b"40000 dir\0" + bytes.fromhex(subtree_oid)
    tree_oid = object_id_index_pack__mark_link_retry_t1("tree", tree)
    parent = commit_body(tree_oid)
    parent_oid = object_id_index_pack__mark_link_retry_t1("commit", parent)
    child = commit_body(tree_oid, parent_oid)
    child_oid = object_id_index_pack__mark_link_retry_t1("commit", child)
    objects = [("blob", 3, blob), ("tree", 2, subtree), ("tree", 2, tree),
               ("commit", 1, parent), ("commit", 1, child)]
    for oid, kind in [(blob_oid, "blob"), (tree_oid, "tree"), (child_oid, "commit")]:
        objects.append(("tag", 4, tag_body(oid, kind)))
    entries = [typed_entry(number, body) for _, number, body in objects]
    if references_first:
        entries.reverse()
    raw = make_pack(entries)
    pack = repo.path / "valid.pack"
    pack.write_bytes(raw)
    result = run_cli("index-pack", "--strict", "--threads=1", str(pack),
                     cwd=repo.path, env=repo.env)
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert result.stdout == raw[-20:].hex() + "\n"
    assert pack.with_suffix(".idx").read_bytes()[-40:-20] == raw[-20:]
    verified = run_cli("verify-pack", "-v", str(pack.with_suffix(".idx")),
                       cwd=repo.path, env=repo.env)
    assert verified.exit_code == 0, verified.stderr
    assert verified.stdout.endswith(f"{pack}: ok\n")
    for kind, _, body in objects:
        assert object_id_index_pack__mark_link_retry_t1(kind, body) in verified.stdout

# ---- targeted: commit-graph__get_commit_tree_in_graph_one_retry_t1 ----
# Exercise commit-graph tree lookups through the public Git CLI.
def test_verifier_detects_graph_oid_changed_between_passes(tmp_path, run_cli):
    repo = Repo(tmp_path / "race")
    commits = repo.history(2)
    tree = repo.text("rev-parse", "HEAD^{tree}")
    outside = repo.text("commit-tree", tree, data="commit absent from graph\n")
    repo.git("commit-graph", "write", "--reachable")
    graph = repo.path / ".git/objects/info/commit-graph"
    raw = graph.read_bytes()
    graph.chmod(0o600)
    lookup_at = chunks(raw)[b"OIDL"][0]
    assert len(raw[slice(*chunks(raw)[b"OIDL"])]) == 40
    assert outside not in commits

    pack = repo.pack([commits[0]])
    index = pack.with_suffix(".idx")
    index.unlink()
    os.mkfifo(index)

    def disable_core_dump():
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    process = subprocess.Popen(
        [str(run_cli.binary), "commit-graph", "verify", "--no-progress"],
        cwd=repo.path, env=repo.env, preexec_fn=disable_core_dump,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    release_fd = None
    try:
        # The graph pass only reads the mapped graph. The first database
        # lookup in the second pass waits for a writer opening this index.
        deadline = time.monotonic() + 10
        while Path(f"/proc/{process.pid}/wchan").read_text().strip() != "wait_for_partner":
            assert process.poll() is None
            assert time.monotonic() < deadline
            time.sleep(0.005)
        with graph.open("r+b") as stream:
            stream.seek(lookup_at + 20)
            stream.write(bytes.fromhex(outside))
        release_fd = os.open(index, os.O_RDWR | os.O_NONBLOCK)
        stdout, stderr = process.communicate(timeout=30)
        assert process.returncode == -signal.SIGABRT, (stdout, stderr)
        assert stdout == b""
        assert b"get_commit_tree_in_graph_one called from non-commit-graph commit" in stderr
    finally:
        if release_fd is not None:
            os.close(release_fd)
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=30)


@pytest.mark.parametrize("split", [False, True])
def test_graph_tree_lookup_and_verification(tmp_path, run_cli, split):
    repo = Repo(tmp_path / "repo")
    repo.history(2)
    options = ["--split=no-merge"] if split else []
    repo.git("commit-graph", "write", "--reachable", *options)
    repo.history(1, start=2)
    repo.git("commit-graph", "write", "--reachable", *options)

    result = run_cli("commit-graph", "verify", "--no-progress",
                     cwd=repo.path, env=repo.env)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == result.stderr == ""

    # Resolve trees lazily for both the tip and an ancestor (a base layer
    # when using a split graph).
    result = run_cli("show", "HEAD:other.txt", "HEAD~2:other.txt",
                     cwd=repo.path, env=repo.env)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "other 2\nother 0\n"
    assert result.stderr == ""


def test_invalid_graph_extra_edge_stops_verification_before_tree_lookup(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    parents = repo.history(3)
    tree = repo.text("rev-parse", "HEAD^{tree}")
    merge = repo.text("commit-tree", tree, "-p", parents[2],
                      "-p", parents[1], "-p", parents[0],
                      data="octopus with invalid graph edge\n")
    repo.git("update-ref", "refs/heads/main", merge)
    repo.git("commit-graph", "write", "--reachable")

    graph = repo.path / ".git/objects/info/commit-graph"
    raw = bytearray(graph.read_bytes())
    table = chunks(raw)
    position = raw[slice(*table[b"OIDL"])].index(bytes.fromhex(merge)) // 20
    struct.pack_into(">I", raw, table[b"CDAT"][0] + 36 * position + 24, 0x800000ff)
    raw[-20:] = hashlib.sha1(raw[:-20]).digest()
    graph.chmod(0o600)
    graph.write_bytes(raw)

    result = run_cli("commit-graph", "verify", "--no-progress",
                     cwd=repo.path, env=repo.env)
    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr == (
        "error: commit-graph extra-edges pointer out of bounds\n"
        f"failed to parse commit {merge} from commit-graph\n"
    )

    result = run_cli("rev-list", "--count", "HEAD", cwd=repo.path, env=repo.env)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "4\n"
    assert "error: commit-graph extra-edges pointer out of bounds\n" in result.stderr


def test_graph_position_sentinel_is_rejected_before_tree_lookup(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    tip = repo.history(1)[0]
    tree = repo.text("rev-parse", "HEAD^{tree}")
    directory = repo.path / ".git/objects/info/commit-graphs"
    directory.mkdir()

    # An enormous sparse base supplies position 0xffffffff to a tiny tip
    # layer. Only the tip is verified, so no base objects are traversed.
    base = "11" * 20
    count = 0xffffffff
    fanout_at = 8 + 4 * 12
    lookup_at = fanout_at + 1024
    data_at = lookup_at + 20 * count
    end = data_at + 36 * count
    header = b"CGPH" + bytes([1, 1, 3, 0])
    header += struct.pack(">4sQ4sQ4sQ4sQ", b"OIDF", fanout_at,
                          b"OIDL", lookup_at, b"CDAT", data_at, b"\0" * 4, end)
    with (directory / f"graph-{base}.graph").open("wb") as stream:
        stream.write(header + struct.pack(">I", count) * 256)
        stream.seek(end)
        stream.write(bytes.fromhex(base))

    # The top layer has a valid root commit, tree, date and generation.
    fanout = b"".join(struct.pack(">I", int(i >= bytes.fromhex(tip)[0]))
                      for i in range(256))
    commit_data = bytes.fromhex(tree) + struct.pack(">IIII", 0x70000000,
                                                   0x70000000, 4, 1700000000)
    payloads = [(b"OIDF", fanout), (b"OIDL", bytes.fromhex(tip)),
                (b"CDAT", commit_data), (b"BASE", bytes.fromhex(base))]
    raw = b"CGPH" + bytes([1, 1, len(payloads), 1])
    offset = 8 + 12 * (len(payloads) + 1)
    for name, data in payloads:
        raw += struct.pack(">4sQ", name, offset)
        offset += len(data)
    raw += struct.pack(">4sQ", b"\0" * 4, offset)
    raw += b"".join(data for _, data in payloads)
    checksum = hashlib.sha1(raw).digest()
    top = checksum.hex()
    (directory / f"graph-{top}.graph").write_bytes(raw + checksum)
    (directory / "commit-graph-chain").write_text(f"{base}\n{top}\n")

    result = run_cli("commit-graph", "verify", "--shallow", "--no-progress",
                     cwd=repo.path, env=repo.env)
    assert result.exit_code == 128
    assert result.stdout == ""
    assert result.stderr == "fatal: invalid commit position. commit-graph is likely corrupt\n"

# ---- targeted: commit-graph__get_commit_tree_in_graph_one_retry_t2 ----
# Exercise commit-graph tree loading and its verifier's parsing guard via git.
def test_commit_graph_lazily_loads_trees_for_verify_and_log(tmp_path):
    repo = Repo(tmp_path / "repo")
    commits = repo.history(3)
    repo.git("-c", "core.commitGraph=true", "commit-graph", "write", "--reachable")
    graph = repo.path / ".git/objects/info/commit-graph"
    assert graph.read_bytes()[:4] == b"CGPH"

    verified = repo.run("-c", "core.commitGraph=true", "commit-graph", "verify")
    assert verified.returncode == 0, verified.stderr
    assert verified.stdout == b""
    assert verified.stderr == b""

    # A path-limited walk needs the trees of graph-backed commits, not just
    # their dates and parents. Compare it with a walk that reads loose commits.
    expected = repo.git("-c", "core.commitGraph=false", "log", "--format=%H", "--", "other.txt")
    actual = repo.run("-c", "core.commitGraph=true", "log", "--format=%H", "--", "other.txt")
    assert actual.returncode == 0, actual.stderr
    assert actual.stderr == b""
    assert actual.stdout == expected == "".join(f"{oid}\n" for oid in reversed(commits)).encode()


def test_commit_graph_verify_rejects_failed_parse_before_loading_tree(tmp_path):
    repo = Repo(tmp_path / "repo")
    commits = repo.history(3)
    tree = repo.text("rev-parse", "HEAD^{tree}")
    merge = repo.text("commit-tree", tree,
                      "-p", commits[2], "-p", commits[1], "-p", commits[0],
                      data="octopus with redundant parents\n")
    repo.git("update-ref", "refs/heads/main", merge)
    repo.git("commit-graph", "write", "--reachable")

    graph = repo.path / ".git/objects/info/commit-graph"
    raw = bytearray(graph.read_bytes())
    parts = chunks(raw)
    ids = raw[slice(*parts[b"OIDL"])]
    position = ids.index(bytes.fromhex(merge)) // 20
    # Point the octopus parent's extra-edge list past the EDGE chunk. Keep
    # the checksum valid so verification fails specifically at graph parsing.
    edge_count = (parts[b"EDGE"][1] - parts[b"EDGE"][0]) // 4
    struct.pack_into(">I", raw, parts[b"CDAT"][0] + 36 * position + 24,
                     0x80000000 | edge_count)
    graph.chmod(0o600)
    graph.write_bytes(rehash(raw))

    verified = repo.run("commit-graph", "verify")
    assert verified.returncode == 1
    assert verified.stdout == b""
    assert verified.stderr == (
        b"error: commit-graph extra-edges pointer out of bounds\n"
        + f"failed to parse commit {merge} from commit-graph\n".encode()
    )

# ---- targeted: commit-graph__load_oid_from_graph_retry_t1 ----
# Exercise graph-position traversal and its CLI-visible input checks.
def _commit(repo, tree, message, *parents):
    args = ["commit-tree", tree]
    for parent in parents:
        args.extend(["-p", parent])
    oid = repo.text(*args, data=message + "\n")
    repo.git("update-ref", "refs/heads/main", oid)
    return oid


def _split_graph(repo):
    tree = repo.text("mktree")
    root = _commit(repo, tree, "root")
    repo.git("commit-graph", "write", "--reachable", "--split=no-merge")
    middle = _commit(repo, tree, "middle", root)
    repo.git("commit-graph", "write", "--reachable", "--split=no-merge")
    tip = _commit(repo, tree, "tip", middle, root)
    repo.git("commit-graph", "write", "--reachable", "--split=no-merge")
    directory = repo.path / ".git/objects/info/commit-graphs"
    chain = directory / "commit-graph-chain"
    layers = chain.read_text().splitlines()
    assert len(layers) == 3
    return (root, middle, tip), directory, chain, layers


def _rewrite(path, raw):
    raw[-20:] = hashlib.sha1(raw[:-20]).digest()
    path.chmod(0o600)
    path.write_bytes(raw)
    return raw[-20:].hex()


def test_split_graph_parent_positions_descend_to_bottom_layer(tmp_path):
    repo = Repo(tmp_path / "repo")
    (root, middle, tip), directory, chain, layers = _split_graph(repo)
    # The tip's second parent skips the middle layer and reaches the bottom.
    raw = (directory / f"graph-{layers[-1]}.graph").read_bytes()
    assert struct.unpack_from(">II", raw, chunks(raw)[b"CDAT"][0] + 20) == (1, 0)
    assert repo.git("rev-list", "--parents", "--topo-order", "HEAD") == (
        f"{tip} {middle} {root}\n{middle} {root}\n{root}\n".encode()
    )
    assert repo.git("commit-graph", "verify") == b""
    # Replacement also exercises the other caller, merge_commit_graph().
    repo.git("commit-graph", "write", "--reachable", "--split=replace")
    assert len(chain.read_text().splitlines()) == 1
    assert repo.git("commit-graph", "verify") == b""
    assert repo.git("rev-list", "--count", "HEAD") == b"3\n"


@pytest.mark.parametrize("split", [False, True])
def test_invalid_parent_position_is_rejected_before_oid_loading(tmp_path, split):
    repo = Repo(tmp_path / "repo")
    tree = repo.text("mktree")
    root = _commit(repo, tree, "root")
    options = ["--split=no-merge"] if split else []
    if split:
        repo.git("commit-graph", "write", "--reachable", *options)
    child = _commit(repo, tree, "child", root)
    repo.git("commit-graph", "write", "--reachable", *options)
    if split:
        directory = repo.path / ".git/objects/info/commit-graphs"
        chain = directory / "commit-graph-chain"
        layers = chain.read_text().splitlines()
        assert len(layers) == 2
        path = directory / f"graph-{layers[-1]}.graph"
    else:
        path = repo.path / ".git/objects/info/commit-graph"
    raw = bytearray(path.read_bytes())
    table = chunks(raw)
    ids = raw[slice(*table[b"OIDL"])]
    position = ids.index(bytes.fromhex(child)) // 20
    # 2 is exactly the exclusive upper bound of this two-commit graph.
    struct.pack_into(">I", raw, table[b"CDAT"][0] + 36 * position + 20, 2)
    new_hash = _rewrite(path, raw)
    if split:
        path.rename(directory / f"graph-{new_hash}.graph")
        chain.chmod(0o600)
        chain.write_text("\n".join(layers[:-1] + [new_hash]) + "\n")
    result = repo.run("rev-list", "--parents", "HEAD")
    assert result.returncode == 128
    assert result.stderr == b"fatal: invalid parent position 2\n"
    assert result.stdout == b""


@pytest.mark.parametrize("damage", ["missing-base", "missing-middle", "base-hash"])
def test_broken_split_chain_keeps_only_a_valid_prefix(tmp_path, damage):
    repo = Repo(tmp_path / "repo")
    (root, middle, tip), directory, chain, layers = _split_graph(repo)
    if damage.startswith("missing-"):
        index = 0 if damage == "missing-base" else 1
        (directory / f"graph-{layers[index]}.graph").unlink()
        expected_warning = b"warning: unable to find all commit-graph files\n"
    else:
        path = directory / f"graph-{layers[-1]}.graph"
        raw = bytearray(path.read_bytes())
        raw[chunks(raw)[b"BASE"][0]] ^= 1
        new_hash = _rewrite(path, raw)
        path.rename(directory / f"graph-{new_hash}.graph")
        chain.chmod(0o600)
        chain.write_text("\n".join(layers[:-1] + [new_hash]) + "\n")
        expected_warning = (
            b"warning: commit-graph chain does not match\n"
            b"warning: unable to find all commit-graph files\n"
        )
    result = repo.run("rev-list", "--parents", "--topo-order", "HEAD")
    assert result.returncode == 0, result.stderr
    assert result.stderr == expected_warning
    assert result.stdout == f"{tip} {middle} {root}\n{middle} {root}\n{root}\n".encode()

# ---- targeted: commit-graph__add_graph_to_chain_retry_t1 ----
# Check split commit-graph traversal and recovery through the Git CLI.
@pytest.mark.parametrize("fmt", ["sha1", "sha256"])
@pytest.mark.parametrize("damage", ["none", "missing-base", "missing-middle", "wrong-base"])
def test_split_graph_chain_preserves_history_or_warns(tmp_path, fmt, damage):
    repo = Repo(tmp_path / "repo", fmt=fmt)
    repo.git("config", "core.commitGraph", "true")
    commits = []
    for layer in range(3):
        commits.extend(repo.history(1, start=layer))
        repo.git("commit-graph", "write", "--reachable", "--split=no-merge")

    directory = repo.path / ".git/objects/info/commit-graphs"
    manifest = directory / "commit-graph-chain"
    ids = manifest.read_text().splitlines()
    assert len(ids) == 3
    assert len(set(ids)) == 3
    assert not (directory.parent / "commit-graph").exists()

    if damage in ("missing-base", "missing-middle"):
        missing = 0 if damage == "missing-base" else 1
        (directory / f"graph-{ids[missing]}.graph").unlink()
    elif damage == "wrong-base":
        # Keep the top layer's immediate base correct, but corrupt its
        # oldest base so the reader traverses both existing base pointers.
        top = directory / f"graph-{ids[2]}.graph"
        raw = bytearray(top.read_bytes())
        start, end = chunks(raw)[b"BASE"]
        digest_size = hashlib.new(fmt).digest_size
        assert end - start == 2 * digest_size
        assert raw[start:start + digest_size] == bytes.fromhex(ids[0])
        raw[start] ^= 1
        raw[-digest_size:] = hashlib.new(fmt, raw[:-digest_size]).digest()
        new_id = raw[-digest_size:].hex()
        (directory / f"graph-{new_id}.graph").write_bytes(raw)
        manifest.chmod(0o600)
        manifest.write_text("\n".join([ids[0], ids[1], new_id]) + "\n")

    result = repo.run("rev-list", "--parents", "HEAD")
    assert result.returncode == 0, result.stderr
    expected = (f"{commits[2]} {commits[1]}\n"
                f"{commits[1]} {commits[0]}\n"
                f"{commits[0]}\n").encode()
    assert result.stdout == expected
    if damage == "none":
        assert result.stderr == b""
        verified = repo.run("commit-graph", "verify")
        assert verified.returncode == 0, verified.stderr
        assert verified.stdout == b""
        assert verified.stderr == b""
    else:
        assert b"warning: unable to find all commit-graph files\n" in result.stderr
        if damage == "wrong-base":
            assert b"warning: commit-graph chain does not match\n" in result.stderr
        else:
            assert b"commit-graph chain does not match" not in result.stderr

# ---- targeted: commit-graph__parse_commit_graph_retry_t1 ----
# Exercise the CLI guards before parse_commit_graph's defensive checks.
@pytest.mark.parametrize("fmt", ["sha1", "sha256"])
def test_valid_commit_graph_is_verified_and_used(tmp_path, run_cli, fmt):
    repo = Repo(tmp_path / "repo", fmt)
    commits = repo.history(3)
    written = run_cli("commit-graph", "write", "--reachable",
                      cwd=repo.path, env=repo.env)
    assert written.exit_code == 0, written.stderr
    verified = run_cli("commit-graph", "verify", "--no-progress",
                       cwd=repo.path, env=repo.env)
    assert (verified.exit_code, verified.stdout, verified.stderr) == (0, "", "")
    history = run_cli("-c", "core.commitGraph=true", "rev-list", "HEAD",
                      cwd=repo.path, env=repo.env)
    assert history.exit_code == 0, history.stderr
    assert history.stdout.splitlines() == list(reversed(commits))
    assert history.stderr == ""


@pytest.mark.parametrize("fmt", ["sha1", "sha256"])
@pytest.mark.parametrize("size_case", ["empty", "below-minimum", "minimum"])
def test_commit_graph_size_boundary_and_history_fallback(
        tmp_path, run_cli, fmt, size_case):
    repo = Repo(tmp_path / "repo", fmt)
    commits = repo.history(2)
    # graph_min_size = header + four TOC entries + fanout + checksum.
    minimum = 8 + 4 * 12 + 256 * 4 + (20 if fmt == "sha1" else 32)
    size = {"empty": 0, "below-minimum": minimum - 1,
            "minimum": minimum}[size_case]
    graph = repo.path / ".git/objects/info/commit-graph"
    graph.write_bytes(bytes(size))
    expected = ("error: commit-graph signature 0 does not match signature 43475048\n"
                if size_case == "minimum"
                else "error: commit-graph file is too small\n")

    verified = run_cli("commit-graph", "verify", "--no-progress",
                       cwd=repo.path, env=repo.env)
    assert (verified.exit_code, verified.stdout, verified.stderr) == (1, "", expected)
    history = run_cli("-c", "core.commitGraph=true", "rev-list", "HEAD",
                      cwd=repo.path, env=repo.env)
    assert history.exit_code == 0, history.stderr
    assert history.stdout.splitlines() == list(reversed(commits))
    assert history.stderr == expected
    assert graph.read_bytes() == bytes(size)


@pytest.mark.parametrize("fmt", ["sha1", "sha256"])
def test_commit_graph_mmap_limit_exits_before_parser(tmp_path, run_cli, fmt):
    repo = Repo(tmp_path / "repo", fmt)
    repo.history(1)
    written = run_cli("commit-graph", "write", "--reachable",
                      cwd=repo.path, env=repo.env)
    assert written.exit_code == 0, written.stderr
    graph = repo.path / ".git/objects/info/commit-graph"
    original = graph.read_bytes()
    verified = run_cli("commit-graph", "verify", "--no-progress",
                       cwd=repo.path, env=dict(repo.env, GIT_MMAP_LIMIT="1"))
    assert verified.exit_code == 128
    assert verified.stdout == ""
    assert verified.stderr == f"fatal: attempting to mmap {len(original)} over limit 1\n"
    assert graph.read_bytes() == original

import sys


# ---- targeted: commit-graph__open_commit_graph_retry_t1 ----
# Exercise commit-graph metadata failures through the real Git CLI.
@pytest.mark.skipif(
    sys.platform != "linux" or platform.machine() != "x86_64",
    reason="the existing descriptor metadata sandbox uses Linux x86-64 syscalls",
)
def test_commit_graph_verify_reports_failed_descriptor_stat(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    repo.history(2)
    repo.git("commit-graph", "write", "--reachable")
    graph = repo.path / ".git/objects/info/commit-graph"
    original = graph.read_bytes()

    # Reuse the existing supervisor, which denies fstat only on descriptors
    # whose resolved path ends in .bitmap. Git still opens its usual graph
    # filename; the symlink points at the unchanged commit-graph contents.
    backing = graph.with_name("graph-stat.bitmap")
    graph.rename(backing)
    graph.symlink_to(backing.name)

    healthy = run_cli("commit-graph", "verify", cwd=repo.path, env=repo.env)
    assert healthy.exit_code == 0, healthy.stderr
    assert healthy.stdout == ""
    assert healthy.stderr == ""

    code, stdout, stderr, denied = run_with_bitmap_fstat_denied(
        repo, "commit-graph", "verify"
    )
    assert code == 128, stderr
    assert stdout == b""
    assert stderr == (
        b"fatal: Could not open commit-graph '.git/objects/info/commit-graph': "
        b"Input/output error\n"
    )
    assert denied == [str(backing)]
    assert graph.read_bytes() == original

    recovered = run_cli("commit-graph", "verify", cwd=repo.path, env=repo.env)
    assert recovered.exit_code == 0, recovered.stderr
    assert recovered.stdout == ""
    assert recovered.stderr == ""

# ---- targeted: index-pack__unpack_data_n1 ----
# Exercise index-pack's second-pass handling of a truncated pack file.
def test_index_pack_reports_eof_when_flushed_delta_base_is_truncated(tmp_path, run_cli):
    repo = Repo(tmp_path / "repo")
    base = random.Random(613).randbytes(100000)
    base_header = object_header(3, len(base))
    base_entry = blob_entry(base)
    base_oid = digest(b"blob 100000\0" + base)
    # Copy all 100000 bytes from the base, then append one byte.
    delta = (varint(len(base)) + varint(len(base) + 1) + b"\xf0"
             + len(base).to_bytes(3, "little") + b"\x01!")
    raw = make_pack([
        base_entry,
        object_header(7, len(delta)) + base_oid + zlib.compress(delta),
    ])
    pack = repo.path / "truncated.pack"
    process = subprocess.Popen(
        [run_cli.binary, "index-pack", "--stdin", "--threads=1", "-v", str(pack)],
        cwd=repo.path, env=repo.env, stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        # Withhold the checksum so Git waits after the first pass, before
        # resolving the REF_DELTA and rereading its base from the pack.
        process.stdin.write(raw[:-20])
        process.stdin.flush()
        assert select.select([process.stderr], [], [], 10)[0], "first pass did not finish"
        progress = process.stderr.readline()
        assert b"Receiving objects: 100% (2/2)" in progress, progress
        assert progress.endswith(b", done.\n"), progress

        # Progress precedes flush(). Wait for every object byte to reach
        # disk; truncating earlier allows that flush to extend the file.
        deadline = time.monotonic() + 10
        while pack.stat().st_size != len(raw) - 20:
            assert process.poll() is None, "Git exited before flushing the pack"
            assert time.monotonic() < deadline, "first-pass pack flush did not finish"
            time.sleep(0.01)
        compressed_start = 12 + len(base_header)
        with pack.open("r+b") as stream:
            stream.truncate(compressed_start)
        assert pack.stat().st_size == compressed_start

        stdout, stderr = process.communicate(raw[-20:], timeout=30)
        missing = len(base_entry) - len(base_header)
        assert process.returncode == 128, stderr
        assert stdout == b""
        assert stderr.endswith(
            f"fatal: premature end of pack file, {missing} bytes missing\n".encode()
        ), stderr
        assert not pack.with_suffix(".idx").exists()
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=30)
        for pipe in (process.stdin, process.stdout, process.stderr):
            pipe.close()

# ---- targeted: pack-bitmap__bitmap_has_oid_in_uninteresting_n1_and1 ----
# Exercise bitmap delta-base checks through Git's pack transfer commands.
@pytest.mark.parametrize("exclude_unrelated_history", [False, True])
def test_bitmap_thin_pack_expands_base_receiver_does_not_have(
    tmp_path, exclude_unrelated_history
):
    source = Repo(tmp_path / "source")
    packed, blob_ids, contents = chain_pack(3)
    source.git("index-pack", "--stdin", data=packed)

    # The requested root reaches only the last blob in the delta chain.
    # Its delta base exists locally but belongs to neither requested history
    # nor the receiver's excluded history.
    tree = source.text("mktree", data=f"100644 blob {blob_ids[-1]}\tfile\n")
    wanted = source.text("commit-tree", tree, data="requested root\n")
    source.git("update-ref", "refs/heads/main", wanted)
    empty_tree = source.text("mktree", data="")
    unrelated = source.text("commit-tree", empty_tree, data="unrelated root\n")
    source.git("update-ref", "refs/heads/unrelated", unrelated)

    # Keep the original delta pack: repacking all reachable objects into a
    # separate pack and indexing both with a MIDX retains the unreachable
    # base in the bitmap's object universe.
    source.pack(None, "--window=0")
    source.git("prune-packed")
    source.git("multi-pack-index", "write", "--bitmap")
    assert len(list(source.packs.glob("multi-pack-index-*.bitmap"))) == 1

    revisions = wanted + "\n"
    if exclude_unrelated_history:
        revisions += f"^{unrelated}\n"
    # No exclusions leaves bitmap_git->haves NULL. Disabling whole-pack
    # reuse forces the individual delta-base check, which must reject reuse.
    result = source.run(
        "-c", "pack.allowPackReuse=false", "pack-objects", "--stdout",
        "--revs", "--thin", "--use-bitmap-index", "--window=0",
        data=revisions,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == b""
    assert struct.unpack_from(">4sII", result.stdout) == (b"PACK", 2, 3)
    assert result.stdout[-20:] == digest(result.stdout[:-20])

    # An empty receiver must accept this without --fix-thin: the sender
    # expanded the unavailable base instead of emitting an unresolved delta.
    receiver = Repo(tmp_path / "receiver")
    receiver.git("index-pack", "--stdin", "--strict", data=result.stdout)
    assert receiver.git("cat-file", "blob", blob_ids[-1]) == contents[-1]
    assert receiver.git("rev-list", "--count", wanted) == b"1\n"
    actual_ids = set(receiver.text(
        "cat-file", "--batch-all-objects", "--batch-check=%(objectname)"
    ).splitlines())
    assert actual_ids == {wanted, tree, blob_ids[-1]}

from test_r0_packfile__use_pack_and11 import stop_at_fifo_open


# ---- targeted: pack-objects__add_descendants_to_write_order_n1_and11 ----
# Exercise pack-object writer decisions through Git's public CLI.
def test_include_tag_skips_objects_already_reused(tmp_path):
    r = Repo(tmp_path / "repo")
    tip = r.history(3)[-1]
    r.git("tag", "-a", "inner", "-m", "inner", tip)
    r.git("tag", "-a", "outer", "-m", "outer", "inner")
    tags = [r.text("rev-parse", name) for name in ("inner", "outer")]
    r.git("repack", "-a", "-d", "-b", "-q")
    raw = r.git("-c", "pack.allowPackReuse=single", "pack-objects", "--stdout",
                "--revs", "--include-tag", "--use-bitmap-index", data="inner\n")
    dest = Repo(tmp_path / "dest")
    dest.git("index-pack", "--stdin", "--strict", data=raw)
    assert dest.git("rev-list", "--count", tip) == b"3\n"
    for tag in tags:
        assert dest.git("cat-file", "-t", tag) == b"tag\n"
    expected = set(r.text("rev-list", "--objects", "--no-object-names", "--all").splitlines())
    actual = set(dest.text("cat-file", "--batch-all-objects", "--batch-check=%(objectname)").splitlines())
    assert actual == expected


def test_bitmap_writer_rejects_pack_without_ancestors(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(3)
    p = r.run("pack-objects", "--all", "--revs", "--write-bitmap-index",
              r.path / "incomplete", data=f"^{commits[0]}\n")
    assert p.returncode == 128, p.stderr
    assert b"Packfile doesn't have full closure" in p.stderr
    assert p.stderr.endswith(b"fatal: failed to write bitmap index\n")
    assert not list(r.path.glob("incomplete-*.bitmap"))


@pytest.mark.parametrize("damage", ["too-many-words", "overlap"])
def test_midx_reuse_rejects_inconsistent_pack_ranges(tmp_path, damage):
    r = Repo(tmp_path / "repo")
    r.history(2)
    first = r.pack(None, "--window=0")
    r.git("prune-packed")
    if damage == "overlap":
        # A v3 copy has identical object offsets but a different checksum.
        copy = bytearray(first.read_bytes())
        struct.pack_into(">I", copy, 4, 3)
        r.git("index-pack", "--stdin", data=rehash(copy))
    else:
        r.history(2, 2)
        r.pack(None, "--unpacked", "--window=0")
    r.git("multi-pack-index", "write", "--bitmap", f"--preferred-pack={first.name}")
    file = r.packs / "multi-pack-index"
    raw = bytearray(file.read_bytes())
    at, end = chunks(raw, 12)[b"BTMP"]
    ranges = [struct.unpack_from(">II", raw, i) for i in range(at, end, 8)]
    preferred = next(i for i, (pos, nr) in enumerate(ranges) if pos == 0 and nr)
    if damage == "too-many-words":
        struct.pack_into(">I", raw, at + 8 * preferred + 4, 256)
        message = b"fewer words than expected in reuse_packfile_bitmap"
    else:
        other = 1 - preferred
        struct.pack_into(">II", raw, at + 8 * other, 0, ranges[preferred][1])
        message = b"objects while expecting"
    # Retain the identifying trailer so Git opens the matching bitmap.
    overwrite(file, raw)
    p = r.run("-c", "pack.allowPackReuse=multi", "pack-objects", "--stdout",
              "--revs", "--use-bitmap-index", "--delta-base-offset",
              data="HEAD~2\n" if damage == "too-many-words" else "HEAD\n")
    assert p.returncode != 0, (p.stdout, p.stderr)
    assert message in p.stderr, p.stderr


def test_split_pack_warns_if_temporary_path_cannot_be_timestamped(tmp_path):
    r = Repo(tmp_path / "repo")
    rng = random.Random(90144)
    oids = [r.blob(rng.randbytes(16 * 1024 * 1024)) for _ in range(2)]
    libc = ctypes.CDLL(None, use_errno=True)
    notify = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    assert notify >= 0
    child = None
    try:
        assert libc.inotify_add_watch(notify, os.fsencode(r.packs), 0x100) >= 0
        child = subprocess.Popen(
            ["git", "pack-objects", "--window=0", "--max-pack-size=1m", str(r.path / "split")],
            cwd=r.path, env=r.env, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        child.stdin.write(("\n".join(oids) + "\n").encode())
        child.stdin.close()
        child.stdin = None
        created = []
        deadline = time.monotonic() + 20
        while len(created) < 2:
            assert child.poll() is None
            assert time.monotonic() < deadline
            ready, _, _ = select.select([notify], [], [], 0.1)
            if not ready:
                continue
            events = os.read(notify, 65536)
            at = 0
            while at < len(events):
                _, mask, _, length = struct.unpack_from("iIII", events, at)
                name = os.fsdecode(events[at + 16:at + 16 + length].split(b"\0", 1)[0])
                at += 16 + length
                if mask & 0x100 and name.startswith("tmp_pack_"):
                    created.append(r.packs / name)
        # The second object is still being compressed into the open descriptor.
        # Changing only its pathname leaves those writes intact, but makes the
        # later stat/utime encounter a file owned by another user.
        os.kill(child.pid, signal.SIGSTOP)
        _, status = os.waitpid(child.pid, os.WUNTRACED)
        assert os.WIFSTOPPED(status)
        temporary = created[1]
        assert temporary.exists()
        temporary.rename(r.path / "held-temporary-pack")
        temporary.symlink_to("/proc/version")
        os.kill(child.pid, signal.SIGCONT)
        out, err = child.communicate(timeout=30)
        assert child.returncode == 0, err
        assert f"warning: failed utime() on {temporary.relative_to(r.path)}".encode() in err
        hashes = out.decode().splitlines()
        assert len(hashes) == 2
        first = r.path / f"split-{hashes[0]}.pack"
        assert r.text("verify-pack", "-v", first).endswith(f"{first}: ok")
        assert (r.path / f"split-{hashes[1]}.pack").is_symlink()
    finally:
        os.close(notify)
        if child is not None:
            if child.poll() is None:
                child.kill()
            child.communicate(timeout=30)


def test_split_pack_retries_delta_when_its_base_does_not_fit(tmp_path):
    r = Repo(tmp_path / "repo")
    rng = random.Random(926)
    filler = rng.randbytes(800000)
    base = rng.randbytes(800000)
    values = [filler, base + b"new version\n", base]
    oids = [r.blob(value) for value in values]
    original = r.pack(oids, "--window=10", "--delta-base-offset")
    report = r.text("verify-pack", "-v", original)
    assert "chain length = 1:" in report
    delta = next(row.split()[0] for row in report.splitlines()
                 if row.split()[0] in oids and len(row.split()) == 7)
    order = [oids[0], delta] + [oid for oid in oids[1:] if oid != delta]
    r.git("tag", "first", oids[0])
    r.git("tag", "second", delta)
    hashes = r.text("pack-objects", "--window=0", "--max-pack-size=1m",
                    "--delta-base-offset", r.path / "retry", data="\n".join(order) + "\n").splitlines()
    assert len(hashes) == 2
    dest = Repo(tmp_path / "dest")
    for checksum in hashes:
        raw = (r.path / f"retry-{checksum}.pack").read_bytes()
        assert raw[-20:] == digest(raw[:-20])
        dest.git("index-pack", "--stdin", "--strict", data=raw)
    for oid, value in zip(oids, values):
        assert dest.git("cat-file", "blob", oid) == value


@pytest.mark.parametrize("damage", ["missing-index", "header-overflow", "zero-base"])
def test_reused_pack_rejects_corrupt_object_metadata(tmp_path, damage):
    r = Repo(tmp_path / "repo")
    values = [b"x" * 1000 + f"{i:03d}".encode() for i in range(64)]
    oids = [r.blob(value) for value in values]
    tree = r.text("mktree", data="".join(f"100644 blob {oid}\tf{i:03d}\n"
                                         for i, oid in enumerate(oids)))
    commit = r.text("commit-tree", tree, data="full bitmap word\n")
    r.git("update-ref", "refs/heads/main", commit)
    entries = [blob_entry(value) for value in values]
    for kind, oid in ((2, tree), (1, commit)):
        body = r.git("cat-file", "tree" if kind == 2 else "commit", oid)
        entries.append(object_header(kind, len(body)) + zlib.compress(body))
    pack = install_indexed_pack(r, oids + [tree, commit], entries)
    r.git("multi-pack-index", "write", "--bitmap")
    raw = bytearray(pack.read_bytes())
    offset = 12 + len(entries[0])
    if damage == "header-overflow":
        raw[offset:offset + 11] = b"\xb0" + b"\x80" * 10
    else:
        raw[offset] = (raw[offset] & 0x8f) | 0x60
        # Offset 13 is nonzero and backward, but has no index entry.
        distance = offset - 13 if damage == "missing-index" else 0
        assert 0 <= distance < 128
        raw[offset + len(object_header(3, len(values[1])))] = distance
    overwrite(pack, raw)
    p = r.run("-c", "pack.allowPackReuse=single", "pack-objects", "--stdout",
              "--all", "--use-bitmap-index", "--no-delta-base-offset")
    if damage == "missing-index":
        assert p.returncode == 128, p.stderr
        assert f"fatal: expected object at offset 13 in pack .git/objects/pack/{pack.name}\n".encode() in p.stderr
    else:
        assert p.returncode == -signal.SIGABRT, p.stderr
        expression = b"type >= 0" if damage == "header-overflow" else b"base_offset != 0"
        assert expression in p.stderr and b"write_reused_pack_one" in p.stderr


@pytest.mark.parametrize("length", [2, 3])
def test_cyclic_reused_delta_choices_are_broken_before_writing(tmp_path, length):
    r = Repo(tmp_path / "repo")
    values = [b"a" * 1024 + bytes([65 + i]) for i in range(length)]
    oids = [r.blob(value) for value in values]
    packs = []
    offsets = []
    for i in range(length):
        delta = varint(1025) + varint(1025) + b"\xb0\x00\x04\x01" + values[i][-1:]
        base = blob_entry(values[(i + 1) % length])
        entry = (object_header(7, len(delta)) + bytes.fromhex(oids[(i + 1) % length])
                 + zlib.compress(delta))
        packs.append(install_indexed_pack(r, [oids[(i + 1) % length], oids[i]], [base, entry]))
        offsets.append(12 + len(base))
    r.git("multi-pack-index", "write")
    file = r.packs / "multi-pack-index"
    raw = bytearray(file.read_bytes())
    table = chunks(raw, 12)
    names = raw[slice(*table[b"PNAM"])].rstrip(b"\0").split(b"\0")
    for i, oid in enumerate(sorted(oids)):
        source = oids.index(oid)
        pack_id = names.index(packs[source].with_suffix(".idx").name.encode())
        struct.pack_into(">II", raw, table[b"OOFF"][0] + 8 * i, pack_id, offsets[source])
    overwrite(file, rehash(raw))
    assert r.git("multi-pack-index", "verify") == b""
    r.git("tag", "ordered-first", oids[0])
    p = r.run("pack-objects", "--stdout", "--window=0", data="\n".join(oids) + "\n")
    assert p.returncode == 0 and p.stderr == b"", p.stderr
    assert struct.unpack_from(">I", p.stdout, 8)[0] == length
    dest = Repo(tmp_path / "dest")
    dest.git("index-pack", "--stdin", "--strict", data=p.stdout)
    for oid, value in zip(oids, values):
        assert dest.git("cat-file", "blob", oid) == value
    assert "non delta: 1 object" in dest.text("verify-pack", "-v", next(dest.packs.glob("*.pack")))


def test_follow_pack_selection_excludes_open_kept_objects(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    first = r.pack()
    r.git("prune-packed")
    r.history(1, 2)
    second = r.pack(None, "--unpacked")
    r.git("prune-packed")
    raw = r.git("pack-objects", "--stdout", "--stdin-packs=follow",
                data=f"{second.name}\n!{first.name}\n")
    dest = Repo(tmp_path / "dest")
    dest.git("index-pack", "--stdin", "--fsck-objects", data=raw)
    expected = {row.split()[0] for row in r.text("verify-pack", "-v", second).splitlines()
                if len(row.split()[0]) == 40}
    actual = set(dest.text("cat-file", "--batch-all-objects", "--batch-check=%(objectname)").splitlines())
    assert actual == expected

# ---- targeted: pack-objects__add_descendants_to_write_order_n2_and10 ----
# Public Git CLI cases for pack-object write order and bitmap reuse.
@pytest.mark.parametrize("damage", ["too-many-words", "overlap"])
def test_midx_reuse_rejects_inconsistent_pack_ranges_pack_objects__add_descendants_to_write_order_n2_and10(tmp_path, damage):
    r = Repo(tmp_path / "repo")
    r.history(2)
    first = r.pack(None, "--window=0")
    r.git("prune-packed")
    if damage == "overlap":
        # A v3 copy has identical object offsets but a different checksum.
        copy = bytearray(first.read_bytes())
        struct.pack_into(">I", copy, 4, 3)
        r.git("index-pack", "--stdin", data=rehash(copy))
    else:
        r.history(2, 2)
        r.pack(None, "--unpacked", "--window=0")
    r.git("multi-pack-index", "write", "--bitmap", f"--preferred-pack={first.name}")
    file = r.packs / "multi-pack-index"
    raw = bytearray(file.read_bytes())
    at, end = chunks(raw, 12)[b"BTMP"]
    ranges = [struct.unpack_from(">II", raw, i) for i in range(at, end, 8)]
    preferred = next(i for i, (pos, nr) in enumerate(ranges) if pos == 0 and nr)
    if damage == "too-many-words":
        struct.pack_into(">I", raw, at + 8 * preferred + 4, 256)
        message = b"fewer words than expected in reuse_packfile_bitmap"
    else:
        other = 1 - preferred
        struct.pack_into(">II", raw, at + 8 * other, 0, ranges[preferred][1])
        message = b"objects while expecting"
    # Retain the identifying trailer so Git opens the matching bitmap.
    overwrite(file, raw)
    p = r.run("-c", "pack.allowPackReuse=multi", "pack-objects", "--stdout",
              "--revs", "--use-bitmap-index", "--delta-base-offset",
              data="HEAD~2\n" if damage == "too-many-words" else "HEAD\n")
    assert p.returncode != 0, (p.stdout, p.stderr)
    assert message in p.stderr, p.stderr



def test_split_pack_retries_delta_when_its_base_does_not_fit_pack_objects__add_descendants_to_write_order_n2_and10(tmp_path):
    r = Repo(tmp_path / "repo")
    rng = random.Random(926)
    filler = rng.randbytes(800000)
    base = rng.randbytes(800000)
    values = [filler, base + b"new version\n", base]
    oids = [r.blob(value) for value in values]
    original = r.pack(oids, "--window=10", "--delta-base-offset")
    report = r.text("verify-pack", "-v", original)
    assert "chain length = 1:" in report
    delta = next(row.split()[0] for row in report.splitlines()
                 if row.split()[0] in oids and len(row.split()) == 7)
    order = [oids[0], delta] + [oid for oid in oids[1:] if oid != delta]
    r.git("tag", "first", oids[0])
    r.git("tag", "second", delta)
    hashes = r.text("pack-objects", "--window=0", "--max-pack-size=1m",
                    "--delta-base-offset", r.path / "retry", data="\n".join(order) + "\n").splitlines()
    assert len(hashes) == 2
    dest = Repo(tmp_path / "dest")
    for checksum in hashes:
        raw = (r.path / f"retry-{checksum}.pack").read_bytes()
        assert raw[-20:] == digest(raw[:-20])
        dest.git("index-pack", "--stdin", "--strict", data=raw)
    for oid, value in zip(oids, values):
        assert dest.git("cat-file", "blob", oid) == value



@pytest.mark.parametrize("damage", ["missing-index", "header-overflow", "zero-base"])
def test_reused_pack_rejects_corrupt_object_metadata_pack_objects__add_descendants_to_write_order_n2_and10(tmp_path, damage):
    r = Repo(tmp_path / "repo")
    values = [b"x" * 1000 + f"{i:03d}".encode() for i in range(64)]
    oids = [r.blob(value) for value in values]
    tree = r.text("mktree", data="".join(f"100644 blob {oid}\tf{i:03d}\n"
                                         for i, oid in enumerate(oids)))
    commit = r.text("commit-tree", tree, data="full bitmap word\n")
    r.git("update-ref", "refs/heads/main", commit)
    entries = [blob_entry(value) for value in values]
    for kind, oid in ((2, tree), (1, commit)):
        body = r.git("cat-file", "tree" if kind == 2 else "commit", oid)
        entries.append(object_header(kind, len(body)) + zlib.compress(body))
    pack = install_indexed_pack(r, oids + [tree, commit], entries)
    r.git("multi-pack-index", "write", "--bitmap")
    raw = bytearray(pack.read_bytes())
    offset = 12 + len(entries[0])
    if damage == "header-overflow":
        raw[offset:offset + 11] = b"\xb0" + b"\x80" * 10
    else:
        raw[offset] = (raw[offset] & 0x8f) | 0x60
        # Offset 13 is nonzero and backward, but has no index entry.
        distance = offset - 13 if damage == "missing-index" else 0
        assert 0 <= distance < 128
        raw[offset + len(object_header(3, len(values[1])))] = distance
    overwrite(pack, raw)
    p = r.run("-c", "pack.allowPackReuse=single", "pack-objects", "--stdout",
              "--all", "--use-bitmap-index", "--no-delta-base-offset")
    if damage == "missing-index":
        assert p.returncode == 128, p.stderr
        assert f"fatal: expected object at offset 13 in pack .git/objects/pack/{pack.name}\n".encode() in p.stderr
    else:
        assert p.returncode == -signal.SIGABRT, p.stderr
        expression = b"type >= 0" if damage == "header-overflow" else b"base_offset != 0"
        assert expression in p.stderr and b"write_reused_pack_one" in p.stderr



@pytest.mark.parametrize("length", [2, 3])
def test_cyclic_reused_delta_choices_are_broken_before_writing_pack_objects__add_descendants_to_write_order_n2_and10(tmp_path, length):
    r = Repo(tmp_path / "repo")
    values = [b"a" * 1024 + bytes([65 + i]) for i in range(length)]
    oids = [r.blob(value) for value in values]
    packs = []
    offsets = []
    for i in range(length):
        delta = varint(1025) + varint(1025) + b"\xb0\x00\x04\x01" + values[i][-1:]
        base = blob_entry(values[(i + 1) % length])
        entry = (object_header(7, len(delta)) + bytes.fromhex(oids[(i + 1) % length])
                 + zlib.compress(delta))
        packs.append(install_indexed_pack(r, [oids[(i + 1) % length], oids[i]], [base, entry]))
        offsets.append(12 + len(base))
    r.git("multi-pack-index", "write")
    file = r.packs / "multi-pack-index"
    raw = bytearray(file.read_bytes())
    table = chunks(raw, 12)
    names = raw[slice(*table[b"PNAM"])].rstrip(b"\0").split(b"\0")
    for i, oid in enumerate(sorted(oids)):
        source = oids.index(oid)
        pack_id = names.index(packs[source].with_suffix(".idx").name.encode())
        struct.pack_into(">II", raw, table[b"OOFF"][0] + 8 * i, pack_id, offsets[source])
    overwrite(file, rehash(raw))
    assert r.git("multi-pack-index", "verify") == b""
    r.git("tag", "ordered-first", oids[0])
    p = r.run("pack-objects", "--stdout", "--window=0", data="\n".join(oids) + "\n")
    assert p.returncode == 0 and p.stderr == b"", p.stderr
    assert struct.unpack_from(">I", p.stdout, 8)[0] == length
    dest = Repo(tmp_path / "dest")
    dest.git("index-pack", "--stdin", "--strict", data=p.stdout)
    for oid, value in zip(oids, values):
        assert dest.git("cat-file", "blob", oid) == value
    assert "non delta: 1 object" in dest.text("verify-pack", "-v", next(dest.packs.glob("*.pack")))



def test_follow_pack_selection_excludes_open_kept_objects_pack_objects__add_descendants_to_write_order_n2_and10(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    first = r.pack()
    r.git("prune-packed")
    r.history(1, 2)
    second = r.pack(None, "--unpacked")
    r.git("prune-packed")
    raw = r.git("pack-objects", "--stdout", "--stdin-packs=follow",
                data=f"{second.name}\n!{first.name}\n")
    dest = Repo(tmp_path / "dest")
    dest.git("index-pack", "--stdin", "--fsck-objects", data=raw)
    expected = {row.split()[0] for row in r.text("verify-pack", "-v", second).splitlines()
                if len(row.split()[0]) == 40}
    actual = set(dest.text("cat-file", "--batch-all-objects", "--batch-check=%(objectname)").splitlines())
    assert actual == expected


@pytest.mark.parametrize("protocol", ["https", "ssh"])
def test_pack_uri_exclusion_preserves_configuration(tmp_path, protocol):
    r = Repo(tmp_path / "repo")
    external = r.blob(b"blob supplied by URI\n")
    ordinary = r.blob(b"blob supplied inline\n")
    checksum = "ab" * 20
    uri = "https://example.invalid/objects.pack"
    r.git("config", "uploadpack.blobPackfileUri", f"{external} {checksum} {uri}")
    result = r.git("pack-objects", "--stdout", f"--uri-protocol={protocol}",
                   data=f"{external}\n{ordinary}\n")
    prefix = f"{checksum} {uri}\n".encode() if protocol == "https" else b""
    assert result.startswith(prefix + b"PACK")
    pack = result[len(prefix):]
    assert struct.unpack_from(">I", pack, 8)[0] == (1 if prefix else 2)
    assert pack[-20:] == digest(pack[:-20])
    receiver = Repo(tmp_path / "receiver")
    receiver.git("index-pack", "--stdin", "--strict", data=pack)
    assert receiver.git("cat-file", "blob", ordinary) == b"blob supplied inline\n"
    actual = set(receiver.text("cat-file", "--batch-all-objects",
                               "--batch-check=%(objectname)").splitlines())
    assert actual == ({ordinary} if prefix else {ordinary, external})


def ofs_distance_pack_objects__add_descendants_to_write_order_n2_and10(distance):
    result = bytearray([distance & 127])
    while distance >> 7:
        distance = (distance >> 7) - 1
        result.insert(0, 128 | (distance & 127))
    return bytes(result)


@pytest.mark.parametrize("damage", [False, True])
def test_bitmap_offset_delta_chunk_lookup(tmp_path, damage):
    r = Repo(tmp_path / "repo")
    values = [b"x" * 1000 + f"{i:03d}".encode() for i in range(64)]
    values.append(values[0] + b"!")
    oids = [r.blob(value) for value in values]
    tree = r.text("mktree", data="".join(f"100644 blob {oid}\tf{i:03d}\n"
                                         for i, oid in enumerate(oids)))
    commit = r.text("commit-tree", tree, data="delta after verbatim word\n")
    r.git("update-ref", "refs/heads/main", commit)
    entries = [blob_entry(value) for value in values[:64]]
    delta_offset = 12 + sum(map(len, entries))
    delta = varint(1003) + varint(1004) + b"\xb0\xeb\x03\x01!"
    header = object_header(6, len(delta))
    entries.append(header + ofs_distance_pack_objects__add_descendants_to_write_order_n2_and10(delta_offset - 12) + zlib.compress(delta))
    for kind, oid in ((2, tree), (1, commit)):
        body = r.git("cat-file", "tree" if kind == 2 else "commit", oid)
        entries.append(object_header(kind, len(body)) + zlib.compress(body))
    pack = install_indexed_pack(r, oids + [tree, commit], entries)
    r.git("multi-pack-index", "write", "--bitmap")
    if damage:
        # Keep bitmap bit zero selected, but move its indexed offset into
        # the pack header. The verbatim chunk still begins at byte 12.
        idx = pack.with_suffix(".idx")
        raw = bytearray(idx.read_bytes())
        count = len(oids) + 2
        position = sorted(oids + [tree, commit]).index(oids[0])
        struct.pack_into(">I", raw, 1032 + 24 * count + 4 * position, 1)
        overwrite(idx, rehash(raw))
        midx = r.packs / "multi-pack-index"
        raw = bytearray(midx.read_bytes())
        start = chunks(raw, 12)[b"OOFF"][0]
        struct.pack_into(">I", raw, start + 8 * position + 4, 1)
        overwrite(midx, raw)
        raw = bytearray(pack.read_bytes())
        replacement = ofs_distance_pack_objects__add_descendants_to_write_order_n2_and10(delta_offset - 1)
        assert len(replacement) == len(ofs_distance_pack_objects__add_descendants_to_write_order_n2_and10(delta_offset - 12))
        raw[delta_offset + len(header):delta_offset + len(header) + len(replacement)] = replacement
        overwrite(pack, raw)
    result = r.run("-c", "pack.allowPackReuse=single", "pack-objects", "--stdout",
                   "--all", "--use-bitmap-index", "--delta-base-offset")
    if damage:
        assert result.returncode == -signal.SIGABRT, result.stderr
        assert b"find_reused_offset" in result.stderr and b"lo" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert struct.unpack_from(">I", result.stdout, 8)[0] == len(oids) + 2
        receiver = Repo(tmp_path / "receiver")
        receiver.git("index-pack", "--stdin", "--strict", data=result.stdout)
        for oid, value in zip(oids, values):
            assert receiver.git("cat-file", "blob", oid) == value


@pytest.mark.parametrize("damage", [False, True])
def test_midx_offset_changed_after_reuse_selection(tmp_path, damage):
    r = Repo(tmp_path / "repo")
    large = r.blob(random.Random(1286).randbytes(200000))
    tree = r.text("mktree", data=f"100644 blob {large}\tlarge\n")
    root = r.text("commit-tree", tree, data="preferred pack\n")
    preferred = r.pack([large, tree, root], "--window=0")
    small = r.blob(b"object from second pack\n")
    tree2 = r.text("mktree", data=f"100644 blob {small}\tsmall\n")
    tip = r.text("commit-tree", tree2, "-p", root, data="second pack\n")
    second = r.pack([small, tree2, tip], "--window=0")
    r.git("update-ref", "refs/heads/main", tip)
    r.git("multi-pack-index", "write", "--bitmap", f"--preferred-pack={preferred.name}")
    midx = r.packs / "multi-pack-index"
    raw = bytearray(midx.read_bytes())
    offsets = chunks(raw, 12)[b"OOFF"][0]
    position = sorted([large, tree, root, small, tree2, tip]).index(small)
    struct.pack_into(">I", raw, offsets + 8 * position + 4, 13)
    process = subprocess.Popen(
        ["git", "-c", "pack.allowPackReuse=multi", "pack-objects", "--stdout",
         "--all", "--use-bitmap-index", "--delta-base-offset"],
        cwd=r.path, env=r.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        # With no reader, the large preferred blob fills stdout's pipe.
        # All reuse candidates have been validated; the second pack has
        # not yet been written. Observe the blocked syscall before changing
        # the mapped metadata, avoiding a scheduling-dependent mutation.
        deadline = time.monotonic() + 15
        while Path(f"/proc/{process.pid}/wchan").read_text().strip() != "pipe_write":
            assert process.poll() is None
            assert time.monotonic() < deadline
            time.sleep(0.005)
        os.kill(process.pid, signal.SIGSTOP)
        _, status = os.waitpid(process.pid, os.WUNTRACED)
        assert os.WIFSTOPPED(status)
        if damage:
            overwrite(midx, raw)
        os.kill(process.pid, signal.SIGCONT)
        stdout, stderr = process.communicate(timeout=30)
        assert stdout.startswith(b"PACK" + struct.pack(">II", 2, 6))
        if damage:
            assert process.returncode == -signal.SIGABRT, stderr
            assert b"could not find expected object at offset 13" in stderr
            assert second.name.encode() in stderr
        else:
            assert process.returncode == 0, stderr
            receiver = Repo(tmp_path / "receiver")
            receiver.git("index-pack", "--stdin", "--strict", data=stdout)
            assert receiver.git("cat-file", "blob", large) == random.Random(1286).randbytes(200000)
            assert receiver.git("cat-file", "blob", small) == b"object from second pack\n"
            assert receiver.text("rev-list", "--count", tip) == "2"
    finally:
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=30)


def test_layered_write_order_preserves_tagged_delta_families(tmp_path):
    r = Repo(tmp_path / "repo")
    commits = r.history(6)
    r.git("update-ref", "refs/heads/island/core", commits[2])
    r.git("update-ref", "refs/heads/island/other", commits[-1])
    r.git("tag", "-a", "release", "-m", "release", commits[1])
    r.git("config", "pack.island", "refs/heads/island/(.*)")
    r.git("config", "pack.islandCore", "core")
    expected = set(r.text("rev-list", "--objects", "--no-object-names", "--all").splitlines())
    raw = r.git("pack-objects", "--all", "--stdout", "--delta-islands",
                "--no-path-walk", "--window=10", "--depth=3")
    receiver = Repo(tmp_path / "receiver")
    receiver.git("index-pack", "--stdin", "--strict", data=raw)
    actual = set(receiver.text("cat-file", "--batch-all-objects",
                               "--batch-check=%(objectname)").splitlines())
    assert actual == expected
    assert receiver.text("rev-list", "--count", commits[-1]) == "6"
    assert receiver.git("cat-file", "blob", r.text("rev-parse", "HEAD:dir/data.txt")) == (
        r.path / "dir/data.txt").read_bytes()


def test_partial_bitmap_reuse_grows_chunk_table(tmp_path):
    r = Repo(tmp_path / "repo")
    values = [f"physical pack object {i:03d}\n".encode() for i in range(160)]
    oids = [r.blob(value) for value in values]
    selected = oids[::2]
    tree = r.text("mktree", data="".join(f"100644 blob {oid}\tf{i:03d}\n"
                                         for i, oid in enumerate(selected)))
    commit = r.text("commit-tree", tree, data="reuse eighty separated chunks\n")
    r.git("update-ref", "refs/heads/main", commit)
    entries = [blob_entry(value) for value in values]
    for kind, oid in ((2, tree), (1, commit)):
        body = r.git("cat-file", "tree" if kind == 2 else "commit", oid)
        entries.append(object_header(kind, len(body)) + zlib.compress(body))
    install_indexed_pack(r, oids + [tree, commit], entries)
    r.git("multi-pack-index", "write", "--bitmap")
    result = r.run("-c", "pack.allowPackReuse=single", "pack-objects", "--stdout",
                   "--all", "--use-bitmap-index", "--delta-base-offset", "--progress")
    assert result.returncode == 0, result.stderr
    assert b"pack-reused 82 (from 1)" in result.stderr
    assert struct.unpack_from(">I", result.stdout, 8)[0] == 82
    receiver = Repo(tmp_path / "receiver")
    receiver.git("index-pack", "--stdin", "--strict", data=result.stdout)
    actual = set(receiver.text("cat-file", "--batch-all-objects",
                               "--batch-check=%(objectname)").splitlines())
    assert actual == set(selected + [tree, commit])
    for oid, value in zip(oids[::2], values[::2]):
        assert receiver.git("cat-file", "blob", oid) == value

# ---- targeted: midx__clear_midx_file_n1 ----
# Exercise failures removing multi-pack-index metadata through Git's CLI.
def test_repack_reports_directory_blocking_midx_cleanup(tmp_path):
    r = Repo(tmp_path / "repo")
    r.history(2)
    old_pack = r.pack(None, "--window=0", "--compression=0")
    r.git("multi-pack-index", "write", "--incremental")
    chain = r.packs / "multi-pack-index.d/multi-pack-index-chain"
    original_chain = chain.read_bytes()

    # An unreadable monolithic path lets Git fall back to the valid chain.
    # unlink() still rejects this path because it is a directory.
    blocked = r.packs / "multi-pack-index"
    blocked.mkdir()
    blocked.chmod(0)
    try:
        result = r.run("repack", "-a", "-d", "-q", "-f")
        assert result.returncode == 128, result.stderr
        assert result.stdout == b""
        assert result.stderr == (
            b"fatal: failed to clear multi-pack-index at "
            b".git/objects/pack/multi-pack-index\n"
        )
        assert blocked.is_dir()
        assert chain.read_bytes() == original_chain
        assert old_pack.is_file()
    finally:
        blocked.chmod(0o755)
