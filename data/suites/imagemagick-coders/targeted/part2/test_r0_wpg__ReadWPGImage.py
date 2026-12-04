"""WPG parser regressions through the public magick CLI."""
import struct

import pytest

from test_r2_wpg import header, record
from test_r1_roundtrip import pixels


def source(tmp_path, raw):
    path = tmp_path / 'input.wpg'
    path.write_bytes(raw)
    return path


def identify(run_cli, path, *options):
    return run_cli('identify', '-debug', 'Coder', *options, '-format', '%w,%h,%s;', 'WPG:' + str(path))


def rejected(run_cli, path, message, *options):
    result = identify(run_cli, path, '+ping', *options)
    assert result.exit_code == 1, (result.stdout, result.stderr)
    assert message in result.stderr, result.stderr
    return result


@pytest.mark.parametrize('change,message', [
    ('missing', 'UnableToOpenBlob'), ('magic', 'ImproperImageHeader'),
    ('type', 'ImproperImageHeader'), ('encrypted', 'EncryptedWPGImageFileNotSupported'),
    ('version', 'DataEncodingSchemeIsNotSupported'),
])
def test_wpg_open_and_header_validation(run_cli, tmp_path, change, message):
    raw = bytearray(header(1))
    if change == 'magic':
        raw[0] = 0
    elif change == 'type':
        raw[9] = 0
    elif change == 'encrypted':
        raw[12] = 1
    elif change == 'version':
        raw[10] = 3
    path = tmp_path / 'missing.wpg' if change == 'missing' else source(tmp_path, raw)
    rejected(run_cli, path, message)


@pytest.mark.parametrize('version,kind', [(1, 0x0b), (1, 0x14), (2, 0x0e)])
@pytest.mark.parametrize('width,height', [(0, 2), (2, 0), (65535, 2), (2, 65535)])
def test_wpg_geometry_validation(run_cli, tmp_path, version, kind, width, height):
    raw = (struct.pack('<HHBB', width, height, 8, 0) if version == 2
           else struct.pack('<5H', width, height, 24, 470, 470))
    if kind == 0x14:
        raw = bytes(10) + raw
    rejected(run_cli, source(tmp_path, header(version) + record(version, kind, raw) + bytes(32)),
             'ImproperImageHeader' if not width or not height else 'InsufficientImageDataInFile')


@pytest.mark.parametrize('version,start,count,declared', [
    (1, 0, 100, 4), (1, 2, 1, 3), (2, 0, 100, 4), (2, 2, 2, 4),
])
def test_wpg_palette_validation(run_cli, tmp_path, version, start, count, declared):
    # A short declared record can still have readable palette fields following it.
    prefix = bytes([0, 0x0c, 0, declared]) if version == 2 else bytes([0x0e, declared])
    raw = prefix + struct.pack('<HH', start, count)
    rejected(run_cli, source(tmp_path, header(version) + raw + bytes(32)), 'InvalidColormapIndex')


@pytest.mark.parametrize('kind,depth,padding,message', [
    (0x0b, 8, 0, 'InsufficientImageDataInFile'),
    (0x14, 8, 0, 'InsufficientImageDataInFile'),
    (0x0b, 17, 131072, 'MemoryAllocationFailed'),
    (0x0b, 24, 0, 'UnableToDecompressImage'),
])
def test_wpg1_raster_and_colormap_errors(run_cli, tmp_path, kind, depth, padding, message):
    raw = struct.pack('<5H', 2, 2, depth, 470, 470)
    if kind == 0x14:
        raw = bytes(10) + raw
    rejected(run_cli, source(tmp_path, header(1) + record(1, kind, raw) + bytes(padding)), message)


@pytest.mark.parametrize('version,kind,skip', [(1, 0x11, 8), (1, 0x1b, 60), (2, 0x12, 0)])
def test_wpg_invalid_embedded_document(run_cli, tmp_path, version, kind, skip):
    raw = (struct.pack('<H', skip) if version == 2 else bytes(skip)) + b'unknown embedded document'
    rejected(run_cli, source(tmp_path, header(version) + record(version, kind, raw) + bytes(32)),
             'ImproperImageHeader')


@pytest.mark.parametrize('version', [1, 2])
def test_wpg_extent_resource_limit(run_cli, tmp_path, version):
    raw = (struct.pack('<HHBB', 2, 2, 8, 0) + bytes(12) if version == 2
           else struct.pack('<5H', 2, 2, 24, 470, 470) + b'\x8c\0')
    rejected(run_cli, source(tmp_path, header(version) + record(version, 0x0e if version == 2 else 0x0b, raw)),
             'WidthOrHeightExceedsLimit', '-limit', 'width', '1')


@pytest.mark.parametrize('version,depth', [(1, 1), (1, 2), (1, 8), (2, 1), (2, 2), (2, 4)])
def test_wpg_indexed_bitmap_pixels(run_cli, tmp_path, version, depth):
    if version == 1:
        bitmap = struct.pack('<5H', 2, 2, depth, 470, 470) + (b'\x84\0' if depth == 8 else b'\x82\0')
    else:
        bitmap = struct.pack('<HHBB', 2, 2, depth, 0) + bytes(4 if depth == 4 else 2)
    path = source(tmp_path, header(version) + record(version, 0x0e if version == 2 else 0x0b, bitmap) + bytes(256))
    assert pixels(run_cli, path, tmp_path) == bytes(12)


@pytest.mark.parametrize('version', [1, 2])
def test_wpg_existing_palette_and_frame_sequence(run_cli, tmp_path, version):
    palette = record(version, 0x0c if version == 2 else 0x0e, struct.pack('<HH', 0, 2) + bytes(8 if version == 2 else 6))
    bitmap = (struct.pack('<HHBB', 2, 2, 4, 0) + bytes(4) if version == 2
              else struct.pack('<5H', 2, 2, 8, 470, 470) + b'\x84\0')
    frame = record(version, 0x0e if version == 2 else 0x0b, bitmap)
    path = source(tmp_path, header(version) + palette + frame * 2 + bytes(256))
    result = identify(run_cli, path, '+ping')
    assert (result.exit_code, result.stdout) == (0, '2,2,0;2,2,1;'), result.stderr
    if version == 1:
        result = identify(run_cli, str(path) + '[1]', '-ping')
        assert (result.exit_code, result.stdout) == (0, '2,2,1;'), result.stderr


@pytest.mark.parametrize('version', [1, 2])
def test_wpg_scene_list_limit(run_cli, tmp_path, version):
    raw = (struct.pack('<HHBB', 2, 2, 8, 0) + bytes(12) if version == 2
           else struct.pack('<5H', 2, 2, 24, 470, 470) + b'\x8c\0')
    path = source(tmp_path, header(version) + record(version, 0x0e if version == 2 else 0x0b, raw) * 2)
    rejected(run_cli, path, 'ListLengthExceedsLimit', '-limit', 'list-length', '1')


@pytest.mark.parametrize('version', [1, 2])
def test_wpg_parser_reads_past_short_record(run_cli, tmp_path, version):
    raw = b'\x0e\x03' + struct.pack('<HH', 0, 1) if version == 1 else record(2, 1, bytes(2))
    rejected(run_cli, source(tmp_path, header(version) + raw), 'ImageFileDoesNotContainAnyImageData')


def test_wpg1_large_default_palette_ping(run_cli, tmp_path):
    raw = struct.pack('<5H', 2, 2, 9, 470, 470)
    path = source(tmp_path, header(1) + record(1, 0x0b, raw) + bytes(512))
    result = identify(run_cli, path, '-ping')
    assert (result.exit_code, result.stdout) == (0, '2,2,0;'), result.stderr


# Oversized trace records block on a small stderr pipe, allowing a resource
# limit to be changed at a named public operation, before it resumes.
import os
import resource
import select
import signal
import subprocess
import time


def controlled_cli(run_cli, path, trigger, action, restore=None, options=(), env=None):
    process = subprocess.Popen(
        [run_cli.binary, 'identify', '+ping', '-debug', 'Trace,Exception',
         '-log', '%m/%f:%e ' + 'x' * 16384, '-limit', 'thread', '1',
         *options, '-format', '%w,%h,%s;', 'WPG:' + str(path)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, pipesize=4096,
        env=dict(os.environ, **(env or {})),
        preexec_fn=lambda: signal.signal(signal.SIGXFSZ, signal.SIG_IGN),
    )
    received = bytearray()
    changed = restored = False
    deadline = time.monotonic() + 20
    try:
        while True:
            remaining = deadline - time.monotonic()
            assert remaining > 0, 'controlled CLI did not finish'
            ready, _, _ = select.select([process.stderr], [], [], remaining)
            assert ready, 'controlled CLI did not finish'
            chunk = os.read(process.stderr.fileno(), 4096)
            if not chunk:
                break
            received += chunk
            if not changed and trigger(received):
                action(process.pid)
                changed = True
            if changed and not restored and restore and restore[0] in received:
                restore[1](process.pid)
                restored = True
        stdout, stderr = process.communicate(timeout=5)
        received += stderr
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
    assert changed, received.replace(b'x' * 16384, b'')[-4000:].decode(errors='replace')
    if restore:
        assert restored, received.replace(b'x' * 16384, b'')[-4000:].decode(errors='replace')
    return process.returncode, stdout, bytes(received)


def cap_address_space(pid, extra=0):
    with open(f'/proc/{pid}/status') as status:
        current = next(int(line.split()[1]) * 1024 for line in status if line.startswith('VmSize:'))
    resource.prlimit(pid, resource.RLIMIT_AS, (current + extra, resource.RLIM_INFINITY))


def restore_address_space(pid):
    resource.prlimit(pid, resource.RLIMIT_AS, (resource.RLIM_INFINITY, resource.RLIM_INFINITY))


def test_wpg_input_removed_before_decoder_open(run_cli, tmp_path):
    path = source(tmp_path, header(1))
    # Forced format detection opens the file once; the second open is WPG's.
    code, stdout, stderr = controlled_cli(
        run_cli, path, lambda log: log.count(b'blob.c/OpenBlob:') >= 2,
        lambda pid: path.unlink(),
    )
    assert (code, stdout) == (1, b''), stderr[-2000:]
    assert b'UnableToOpenBlob' in stderr
    assert str(path).encode() in stderr


@pytest.mark.parametrize('version', [1, 2])
def test_wpg_colormap_allocation_refused(run_cli, tmp_path, version):
    # The palette fields are 16-bit; use its largest valid size to make
    # the colormap a separate allocation rather than reuse a small arena.
    count = 65535
    palette = record(version, 0x0c if version == 2 else 0x0e, struct.pack('<HH', count - 1, count) + bytes(4))
    path = source(tmp_path, header(version) + palette)
    code, stdout, stderr = controlled_cli(
        run_cli, path, lambda log: b'colormap.c/AcquireImageColormap:' in log,
        cap_address_space, (b'MemoryAllocationFailed', restore_address_space),
        env={'MALLOC_MMAP_THRESHOLD_': '262144', 'MALLOC_ARENA_MAX': '1'},
    )
    assert (code, stdout) == (1, b''), stderr[-2000:]
    assert f'ReadWPGImage/{1254 if version == 1 else 1420}'.encode() in stderr


@pytest.mark.parametrize('version', [1, 2])
@pytest.mark.parametrize('damaged', [False, True])
def test_wpg_gzip_seek_past_end(run_cli, tmp_path, version, damaged):
    import gzip
    import random
    raw = bytearray(header(version))
    struct.pack_into('<I', raw, 4, 100000)
    # Incompressible padding keeps header decoding ahead of trailer validation.
    raw += random.Random(12).randbytes(50000)
    data = bytearray(gzip.compress(raw, mtime=0))
    if damaged:
        data[-8] ^= 1
    path = tmp_path / 'seek.wpg.gz'
    path.write_bytes(data)
    rejected(run_cli, path, 'ImageFileDoesNotContainAnyImageData')




@pytest.mark.parametrize('version', [1, 2])
def test_wpg_seek_fails_after_palette_checksum_error(run_cli, tmp_path, version):
    import gzip
    import random
    count = 8000
    payload = struct.pack('<HH', 0, count) + random.Random(12).randbytes(count * (4 if version == 2 else 3))
    data = bytearray(gzip.compress(header(version) + record(version, 0x0c if version == 2 else 0x0e, payload), mtime=0))
    data[-8] ^= 1
    path = tmp_path / 'checksum.wpg.gz'
    path.write_bytes(data)
    rejected(run_cli, path, 'ImageFileDoesNotContainAnyImageData')


def transformed_bitmap(version, flip):
    if version == 1:
        return record(1, 0x14, struct.pack('<10H', 0x2000 if flip else 0x8000,
                     0, 0, 0, 0, 2, 2, 24, 470, 470) + b'\x8c\0')
    transform = record(2, 0x1b, struct.pack('<Hii', 8,
                       65536 if flip else -65536, -65536 if flip else 65536))
    return transform + record(2, 0x0e, struct.pack('<HHBB', 2, 2, 8, 0) + bytes(12))


@pytest.mark.parametrize('version', [1, 2])
@pytest.mark.parametrize('flip', [False, True])
def test_wpg_transform_cache_failure(run_cli, tmp_path, version, flip):
    path = source(tmp_path, header(version) + transformed_bitmap(version, flip))
    result = identify(run_cli, path, '+ping', '-limit', 'memory', '0',
                      '-limit', 'map', '0', '-limit', 'disk', '64')
    assert (result.exit_code, result.stdout) == (1, '2,2,0;'), result.stderr
    assert 'CacheResourcesExhausted' in result.stderr




def test_wpg2_disk_scanline_write_failure(run_cli, tmp_path):
    palette = record(2, 0x0c, struct.pack('<HH', 0, 2) + bytes(8))
    bitmap = record(2, 0x0e, struct.pack('<HHBB', 2, 2, 4, 0) + bytes(4))
    path = source(tmp_path, header(2) + palette + bitmap)
    def limit_file(pid):
        resource.prlimit(pid, resource.RLIMIT_FSIZE, (0, resource.RLIM_INFINITY))
    def restore_file(pid):
        resource.prlimit(pid, resource.RLIMIT_FSIZE, (resource.RLIM_INFINITY, resource.RLIM_INFINITY))
    code, stdout, stderr = controlled_cli(
        run_cli, path, lambda log: b'cache-view.c/DestroyCacheView:' in log,
        limit_file, (b'UnableToWritePixelCache', restore_file),
        options=('-limit', 'memory', '0', '-limit', 'map', '0'),
        env={'MAGICK_TMPDIR': str(tmp_path)},
    )
    assert (code, stdout) == (1, b''), stderr[-2000:]
    assert b'ReadWPGImage/1306' in stderr
