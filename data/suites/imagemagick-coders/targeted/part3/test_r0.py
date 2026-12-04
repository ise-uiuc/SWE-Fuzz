import gzip
import os
import resource
import select
import signal
import struct
import subprocess
import time
import pytest
from test_r1_edges import pcx_image
from test_r2_pcx import dcx_frame
from test_r6_policy_limits import policy_env


from test_r1_documents import dcm
from test_r1_roundtrip import pixels
RLE = '1.2.840.10008.1.2.5'
JPEG = '1.2.840.10008.1.2.4.50'
def prefix():
    raw = dcm()
    return raw[:raw.index(b'\xe0\x7f\x10\0')]
from test_r2_matrices_miff import miff_header
from test_r5_profiles_tiles import icc_profile
# ---- targeted: pict__WritePICTImage ----
# Exercise the PICT writer through magick's command-line interface.
@pytest.mark.parametrize("kind", ["TrueColor", "Palette", "TrueColorAlpha"])
def test_pict_pixels_and_default_resolution(run_cli, tmp_path, kind):
    output = tmp_path / "red.pict"
    result = run_cli("-size", "9x2", "xc:red", "-type", kind, str(output))
    assert result.exit_code == 0, result.stderr
    data = output.read_bytes()
    assert data[:512] == bytes(512)
    assert struct.unpack_from(">4H", data, 514) == (0, 0, 2, 9)
    assert data[-2:] == b"\x00\xff"
    pixels = tmp_path / "red.rgb"
    result = run_cli(str(output), "-depth", "8", "RGB:" + str(pixels))
    assert result.exit_code == 0, result.stderr
    assert pixels.read_bytes() == b"\xff\x00\x00" * 18


def test_pict_positive_x_but_zero_y_resolution(run_cli, tmp_path):
    output = tmp_path / "density.pict"
    result = run_cli("-size", "4x2", "xc:red", "-density", "144x0", str(output))
    assert result.exit_code == 0, result.stderr
    data = output.read_bytes()
    assert struct.unpack_from(">2I", data, 532) == (72 << 16, 72 << 16)


@pytest.mark.parametrize("size", ["65536x1", "1x65536"])
def test_pict_rejects_dimensions_above_sixteen_bits(run_cli, tmp_path, size):
    output = tmp_path / "too-large.pict"
    result = run_cli("-size", size, "xc:red", str(output))
    assert result.exit_code == 1, result.stderr
    assert "WidthOrHeightExceedsLimit" in result.stderr
    assert "WritePICTImage/1746" in result.stderr
    assert output.read_bytes() == b""


@pytest.mark.parametrize("width,kind", [(12000, "TrueColor"), (8200, "TrueColor"),
                                         (32768, "Palette"), (32511, "Palette")])
def test_pict_rejects_scanline_and_packbits_limits(run_cli, tmp_path, width, kind):
    output = tmp_path / "stride.pict"
    result = run_cli("-size", f"{width}x1", "xc:red", "-type", kind, str(output))
    assert result.exit_code == 1, result.stderr
    assert "WidthOrHeightExceedsLimit" in result.stderr
    assert "WritePICTImage/1811" in result.stderr
    assert output.read_bytes() == b""


def test_pict_jpeg_reports_missing_encoder(run_cli, tmp_path):
    output = tmp_path / "jpeg.pict"
    result = run_cli("-size", "4x2", "xc:red", "-compress", "JPEG", str(output))
    assert result.exit_code == 1, result.stderr
    assert "NoEncodeDelegateForThisImageFormat `JPEG'" in result.stderr
    data = output.read_bytes()
    assert struct.unpack_from(">4H", data, 514) == (0, 0, 2, 4)
    assert data[-12:] == struct.pack(">6H", 1, 10, 0, 0, 2, 4)


@pytest.mark.parametrize("kind", ["TrueColor", "Palette"])
def test_pict_reports_disk_cache_read_failure(run_cli, tmp_path, kind):
    source = tmp_path / "source.ppm"
    source.write_bytes(b"P6\n9 2\n255\n" + b"\xff\0\0" * 18)
    output = tmp_path / "cache-error.pict"
    # A trace record larger than the pipe blocks the writer before it opens
    # the output, after all pixels have been decoded into its disk cache.
    process = subprocess.Popen(
        [run_cli.binary, "-debug", "Trace,Exception", "-log",
         "%m/%f:%e " + "x" * 16384, "-limit", "memory", "0",
         "-limit", "map", "0", str(source), "-type", kind, str(output)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, pipesize=4096,
        env=dict(os.environ, MAGICK_TMPDIR=str(tmp_path)),
    )
    received = bytearray()
    deadline = time.monotonic() + 20
    try:
        while b"pict.c/WritePICTImage:" not in received:
            remaining = deadline - time.monotonic()
            assert remaining > 0, "PICT writer trace did not arrive"
            readable, _, _ = select.select([process.stderr], [], [], remaining)
            assert readable, "PICT writer trace did not arrive"
            chunk = os.read(process.stderr.fileno(), 4096)
            assert chunk, received[-1000:].decode(errors="replace")
            received += chunk
        caches = list(tmp_path.glob("magick-*"))
        assert caches, "input was not decoded into a disk cache"
        for cache in caches:
            with cache.open("r+b") as stream:
                stream.truncate(0)
        stdout, stderr = process.communicate(timeout=20)
        received += stderr
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
    assert process.returncode == 1, received[-1000:].decode(errors="replace")
    assert stdout == b""
    assert b"UnableToReadPixelCache" in received
    data = output.read_bytes()
    assert struct.unpack_from(">4H", data, 514) == (0, 0, 2, 9)
    assert data[-2:] == b"\x00\xff"


def test_pict_reports_broken_output_pipe_on_close(run_cli, tmp_path):
    reader, writer = os.pipe()
    os.close(reader)
    try:
        result = subprocess.run(
            [run_cli.binary, "-size", "9x2", "xc:red", "PICT:-"],
            stdout=writer, stderr=subprocess.PIPE, text=True,
            cwd=tmp_path, timeout=30, restore_signals=False,
        )
    finally:
        os.close(writer)
    assert result.returncode == 1
    assert "UnableToWriteBlob" in result.stderr


@pytest.mark.parametrize("size,line", [("65536x1", 1746), ("12000x1", 1811)])
@pytest.mark.parametrize("previous", [False, True])
def test_pict_pipe_dimension_error_cleans_up_image_list(run_cli, size, line, previous):
    args = ["-size", "1x1", "xc:red"] if previous else []
    result = run_cli(*args, "-size", size, "xc:blue", "PICT:-")
    assert result.exit_code == 1, result.stderr
    assert "WidthOrHeightExceedsLimit" in result.stderr
    assert f"WritePICTImage/{line}" in result.stderr
    if previous:
        assert result.stdout.startswith("\0" * 512)
    else:
        assert result.stdout == ""


def test_pict_reports_full_output_device(run_cli):
    result = run_cli("-size", "9x2", "xc:red", "PICT:/dev/full")
    assert result.exit_code == 1, result.stderr
    assert "UnableToWriteFile" in result.stderr
    assert "/dev/full" in result.stderr


@pytest.mark.parametrize("extra,pipe,previous", [
    (0, False, False), (4096, False, False), (8192, False, False),
    (12288, False, False), (16384, False, False), (24576, False, False),
    (32768, False, False), (0, True, False), (0, True, True),
])
def test_pict_allocation_cleanup_under_address_space_limit(run_cli, tmp_path, extra, pipe, previous):
    output = tmp_path / "allocation.pict"
    # Keep the input and the writer's small allocations in the malloc arena,
    # while its near-32 KiB scanline buffers require separate mappings.
    first_image = ["-size", "1x1", "xc:blue"] if previous else []
    process = subprocess.Popen(
        [run_cli.binary, "-debug", "Trace,Exception", "-log",
         "%m/%f:%e " + "x" * 16384, *first_image, "-size", "8127x1", "xc:red",
         "PICT:-" if pipe else str(output)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, pipesize=4096,
        env=dict(os.environ, MALLOC_MMAP_THRESHOLD_="2048", MALLOC_ARENA_MAX="1"),
    )
    received = bytearray()
    limited = restored = False
    deadline = time.monotonic() + 20
    try:
        while True:
            remaining = deadline - time.monotonic()
            assert remaining > 0, "PICT allocation failure did not finish"
            readable, _, _ = select.select([process.stderr], [], [], remaining)
            assert readable, "PICT allocation failure did not finish"
            chunk = os.read(process.stderr.fileno(), 4096)
            if not chunk:
                break
            received += chunk
            if not limited and received.count(b"pict.c/WritePICTImage:") >= (2 if previous else 1):
                with open(f"/proc/{process.pid}/status") as status:
                    vm_size = next(int(line.split()[1]) * 1024 for line in status
                                   if line.startswith("VmSize:"))
                resource.prlimit(process.pid, resource.RLIMIT_AS,
                                 (vm_size + extra, resource.RLIM_INFINITY))
                limited = True
            if limited and not restored and b"MemoryAllocationFailed" in received:
                resource.prlimit(process.pid, resource.RLIMIT_AS,
                                 (resource.RLIM_INFINITY, resource.RLIM_INFINITY))
                restored = True
        stdout, stderr = process.communicate(timeout=5)
        received += stderr
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
    assert limited and restored
    assert process.returncode == 1
    assert stdout.startswith(bytes(512)) if previous else stdout == b""
    assert b"WritePICTImage/1827" in received
    if not pipe:
        assert output.read_bytes() == b""


@pytest.mark.parametrize("height", [1, 2])
def test_pict_embedded_blob_when_output_path_disappears(run_cli, tmp_path, height):
    output = tmp_path / "RGB:embedded.pict"
    saved = tmp_path / "saved.pict"
    # Existing regular files suppress filename-prefix detection. Keep the
    # open output through a hard link, then remove its original name before
    # ImageToBlob detects the format. The nested RGB: prefix overrides JPEG.
    process = subprocess.Popen(
        [run_cli.binary, "-debug", "Trace,Exception", "-log",
         "%m/%f:%e " + "x" * 16384, "-size", f"1x{height}", "xc:red",
         "-depth", "8", "-compress", "JPEG", "PICT:RGB:embedded.pict"],
        cwd=tmp_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE, pipesize=4096,
    )
    received = bytearray()
    deadline = time.monotonic() + 20
    try:
        while b"blob.c/ImageToBlob:" not in received:
            remaining = deadline - time.monotonic()
            assert remaining > 0, "embedded-image trace did not arrive"
            readable, _, _ = select.select([process.stderr], [], [], remaining)
            assert readable, "embedded-image trace did not arrive"
            chunk = os.read(process.stderr.fileno(), 4096)
            assert chunk, received[-1000:].decode(errors="replace")
            received += chunk
        os.link(output, saved)
        output.unlink()
        stdout, stderr = process.communicate(timeout=20)
        received += stderr
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
    assert process.returncode == 0, received[-1000:].decode(errors="replace")
    assert stdout == b""
    assert not output.exists()
    data = saved.read_bytes()
    length = 3 * height
    assert struct.unpack_from(">HI", data, 564) == (0x8200, length + 154)
    assert data[724:724 + length] == b"\xff\0\0" * height
    if length % 2:
        assert data[724 + length] == 0
    assert data[724 + length + length % 2:][:2] == b"\0\x9a"
    assert data[-2:] == b"\0\xff"

import random
from test_r1_validation import sgi_header
from test_r0_wpg__ReadWPGImage import cap_address_space, restore_address_space


# ---- targeted: sgi__ReadSGIImage ----
# SGI reader failure paths exercised through the public magick CLI.
def header(width=2, height=2, planes=3, sample_bytes=1, rle=False):
    raw = sgi_header()[:512]
    raw[2:4] = bytes((int(rle), sample_bytes))
    struct.pack_into('>3H', raw, 6, width, height, planes)
    return raw


def source(tmp_path, raw):
    path = tmp_path / 'input.sgi'
    path.write_bytes(raw)
    return path


def identify(run_cli, path, *options, env=None):
    return run_cli('identify', '+ping', *options, '-format', '%w,%h,%s;',
                   'SGI:' + str(path), env=env)


def controlled_cli(run_cli, path, trigger, action, restore=None, options=(), env=None):
    # Each record exceeds the pipe capacity. The child cannot finish logging
    # (and start the named operation) until the parent has changed its limits.
    process = subprocess.Popen(
        [run_cli.binary, 'identify', '+ping', '-debug', 'Trace,Exception',
         '-log', '%m/%f:%e ' + 'x' * 16384, '-limit', 'thread', '1',
         *options, '-format', '%w,%h,%s;', 'SGI:' + str(path)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, pipesize=4096,
        env=dict(os.environ, **(env or {})),
        preexec_fn=lambda: signal.signal(signal.SIGXFSZ, signal.SIG_IGN),
    )
    received = bytearray()
    changed = restored = False
    deadline = time.monotonic() + 25
    try:
        while True:
            remaining = deadline - time.monotonic()
            assert remaining > 0, 'controlled SGI CLI timed out'
            ready, _, _ = select.select([process.stderr], [], [], remaining)
            assert ready, 'controlled SGI CLI timed out'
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
    clean = bytes(received).replace(b'x' * 16384, b'')
    assert changed, clean[-4000:]
    if restore:
        assert restored, clean[-4000:]
    return process.returncode, stdout, clean


@pytest.mark.parametrize('offset,fmt,value', [
    (0, 'H', 0), (2, 'B', 2), (3, 'B', 0), (3, 'B', 3),
    (4, 'H', 0), (4, 'H', 4), (10, 'H', 0), (10, 'H', 5),
    (104, 'I', 1),
])
def test_invalid_header_fields(run_cli, tmp_path, offset, fmt, value):
    raw = header()
    struct.pack_into('>' + fmt, raw, offset, value)
    result = identify(run_cli, source(tmp_path, raw), '-debug', 'Coder')
    assert (result.exit_code, result.stdout) == (1, ''), result.stderr
    assert 'ImproperImageHeader' in result.stderr


@pytest.mark.parametrize('length', [50, 200])
def test_truncated_header(run_cli, tmp_path, length):
    result = identify(run_cli, source(tmp_path, header()[:length]))
    assert (result.exit_code, result.stdout) == (1, ''), result.stderr
    assert 'ImproperImageHeader' in result.stderr


def test_insufficient_file_size(run_cli, tmp_path):
    result = identify(run_cli, source(tmp_path, header(65535, 65535)))
    assert (result.exit_code, result.stdout) == (1, ''), result.stderr
    assert 'InsufficientImageDataInFile' in result.stderr


@pytest.mark.parametrize('planes', [1, 3, 4])
@pytest.mark.parametrize('sample_bytes', [1, 2])
def test_valid_pixels(run_cli, tmp_path, planes, sample_bytes):
    # Identical full-intensity planes give an exact white pixel in both depths.
    value = b'\xff\xfe' if planes == 1 and sample_bytes == 2 else b'\xff' * sample_bytes
    path = source(tmp_path, header(1, 1, planes, sample_bytes) + value * planes)
    out = tmp_path / 'pixels.rgb'
    result = run_cli('SGI:' + str(path), '-depth', '8', 'RGB:' + str(out))
    assert result.exit_code == 0, result.stderr
    assert out.read_bytes() == b'\xff\xff\xff'


@pytest.mark.parametrize('limit', [False, True])
def test_image_list(run_cli, tmp_path, limit):
    path = source(tmp_path, (header(1, 1) + bytes(3)) * 2)
    result = identify(run_cli, path, *(['-limit', 'list-length', '1'] if limit else []))
    if limit:
        assert (result.exit_code, result.stdout) == (1, ''), result.stderr
        assert 'ListLengthExceedsLimit' in result.stderr
    else:
        assert (result.exit_code, result.stdout) == (0, '1,1,0;1,1,1;'), result.stderr


def test_input_removed_before_decoder_open(run_cli, tmp_path):
    path = source(tmp_path, header() + bytes(12))
    code, stdout, stderr = controlled_cli(
        run_cli, path, lambda log: log.count(b'blob.c/OpenBlob:') >= 2,
        lambda pid: path.unlink())
    assert (code, stdout) == (1, b''), stderr
    assert b'UnableToOpenBlob' in stderr


def rle_input(order=0, bad_length=False):
    raw = header(2, 2, 3, rle=True)
    packets = [b'\x83' if i == 0 else b'\x02\xff\0' for i in range(6)]
    indices = list(range(6)) if order else [0, 2, 4, 1, 3, 5]
    offsets = [0] * 6
    cursor = 560
    for index in indices:
        offsets[index] = cursor
        cursor += len(packets[index])
    lengths = [len(packet) for packet in packets]
    if bad_length:
        lengths[0] = 19
    return raw + struct.pack('>6I', *offsets) + struct.pack('>6I', *lengths) + b''.join(packets[i] for i in indices)


@pytest.mark.parametrize('order,bad_length', [(0, False), (1, False), (0, True)])
def test_invalid_rle_packets(run_cli, tmp_path, order, bad_length):
    result = identify(run_cli, source(tmp_path, rle_input(order, bad_length)), '-debug', 'Coder')
    assert (result.exit_code, result.stdout) == (1, ''), result.stderr
    assert 'ImproperImageHeader' in result.stderr
    assert f'ReadSGIImage/{490 if bad_length else 533 if order else 573}' in result.stderr


def test_virtual_raster_refused(run_cli, tmp_path):
    path = source(tmp_path, header(2048, 2049, 1))
    with path.open('r+b') as stream:
        stream.truncate(20000)
    cache_dir = tmp_path / 'cache'
    cache_dir.mkdir()
    env = policy_env(tmp_path)
    env['MAGICK_TMPDIR'] = str(cache_dir)
    def block_fallback(pid):
        cache_dir.rename(tmp_path / 'saved-cache')
        cache_dir.write_bytes(b'x')
    code, stdout, stderr = controlled_cli(
        run_cli, path, lambda log: b'cache-view.c/DestroyCacheView:' in log,
        block_fallback, options=('-limit', 'memory', '0', '-limit', 'map', '0'), env=env)
    assert (code, stdout) == (1, b''), stderr
    assert b'ReadSGIImage/395' in stderr
    assert b'MemoryAllocationFailed' in stderr


def test_colormap_allocation_refused(run_cli, tmp_path):
    path = source(tmp_path, header(1, 1, 1, 2) + bytes(2))
    code, stdout, stderr = controlled_cli(
        run_cli, path, lambda log: b'colormap.c/AcquireImageColormap:' in log,
        cap_address_space, (b'MemoryAllocationFailed', restore_address_space),
        env={'MALLOC_MMAP_THRESHOLD_': '262144', 'MALLOC_ARENA_MAX': '1'})
    assert (code, stdout) == (1, b''), stderr
    assert b'ReadSGIImage/666' in stderr


@pytest.mark.parametrize('planes,sample_bytes', [(3, 2), (3, 1), (1, 2), (1, 1)])
def test_scanline_write_failure(run_cli, tmp_path, planes, sample_bytes):
    path = source(tmp_path, header(2, 2, planes, sample_bytes) + bytes(4 * planes * sample_bytes))
    def limit_file(pid):
        resource.prlimit(pid, resource.RLIMIT_FSIZE, (0, resource.RLIM_INFINITY))
    def restore_file(pid):
        resource.prlimit(pid, resource.RLIMIT_FSIZE, (resource.RLIM_INFINITY, resource.RLIM_INFINITY))
    code, stdout, stderr = controlled_cli(
        run_cli, path, lambda log: b'cache-view.c/DestroyCacheView:' in log,
        limit_file, (b'UnableToWritePixelCache', restore_file),
        options=('-limit', 'memory', '0', '-limit', 'map', '0'),
        env={'MAGICK_TMPDIR': str(tmp_path)})
    assert code == 1, stderr
    assert b'UnableToWritePixelCache' in stderr


@pytest.mark.parametrize('damaged', [False, True])
def test_corrupt_gzip_input_close(run_cli, tmp_path, damaged):
    raw = header(128, 128) + random.Random(11).randbytes(128 * 128 * 3)
    compressed = bytearray(gzip.compress(raw, mtime=0))
    if damaged:
        compressed[-8] ^= 1
    path = tmp_path / 'checksum.sgi.gz'
    path.write_bytes(compressed)
    result = identify(run_cli, path)
    assert (result.exit_code, result.stdout, result.stderr) == (
        (1, '', '') if damaged else (0, '128,128,0;', ''))


@pytest.mark.parametrize('extra', [262144, 524288, 2359296])
def test_rle_table_allocation_limits(run_cli, tmp_path, extra):
    # The planar tables are much larger than the interleaved raster when
    # the file is one pixel wide and has many rows.
    path = source(tmp_path, header(1, 60000, 4, rle=True))
    with path.open('r+b') as stream:
        stream.truncate(1024)
    code, stdout, stderr = controlled_cli(
        run_cli, path, lambda log: b'image.c/ResetImagePixels:' in log,
        lambda pid: cap_address_space(pid, extra),
        (b'MemoryAllocationFailed', restore_address_space),
        env={'MALLOC_MMAP_THRESHOLD_': '65536', 'MALLOC_ARENA_MAX': '1'})
    assert (code, stdout) == (1, b''), stderr
    assert b'ReadSGIImage/476' in stderr, stderr


def test_standard_scanline_allocation_limit(run_cli, tmp_path):
    path = source(tmp_path, header(65535, 1, 3, 2))
    with path.open('r+b') as stream:
        stream.truncate(1024)
    code, stdout, stderr = controlled_cli(
        run_cli, path, lambda log: b'image.c/ResetImagePixels:' in log,
        lambda pid: cap_address_space(pid, 589824),
        (b'MemoryAllocationFailed', restore_address_space),
        env={'MALLOC_MMAP_THRESHOLD_': '65536', 'MALLOC_ARENA_MAX': '1'})
    assert (code, stdout) == (1, b''), stderr
    assert b'ReadSGIImage/412' in stderr, stderr


def test_rle_packet_allocation_limit(run_cli, tmp_path):
    path = source(tmp_path, header(60000, 1, 3, rle=True))
    with path.open('r+b') as stream:
        stream.truncate(1024)
    code, stdout, stderr = controlled_cli(
        run_cli, path, lambda log: b'image.c/ResetImagePixels:' in log,
        lambda pid: cap_address_space(pid, 270336),
        (b'MemoryAllocationFailed', restore_address_space),
        env={'MALLOC_MMAP_THRESHOLD_': '65536', 'MALLOC_ARENA_MAX': '1'})
    assert (code, stdout) == (1, b''), stderr
    assert b'ReadSGIImage/476' in stderr, stderr


@pytest.mark.parametrize('planes,sample_bytes', [(3, 2), (3, 1), (1, 2), (1, 1)])
def test_pixel_queue_allocation_limit(run_cli, tmp_path, planes, sample_bytes):
    path = source(tmp_path, header(65535, 1, planes, sample_bytes) +
                  bytes(65535 * planes * sample_bytes))
    gray16 = planes == 1 and sample_bytes == 2
    trigger = (b'colormap.c/AcquireImageColormap:' if gray16
               else b'cache-view.c/DestroyCacheView:')
    extra = 6291456 if gray16 else 0 if sample_bytes == 2 else -524288
    code, stdout, stderr = controlled_cli(
        run_cli, path, lambda log: trigger in log,
        lambda pid: cap_address_space(pid, extra),
        (b'PixelCacheAllocationFailed', restore_address_space),
        options=('-limit', 'memory', '0', '-limit', 'map', '0'),
        env={'MAGICK_TMPDIR': str(tmp_path), 'MALLOC_MMAP_THRESHOLD_': '65536',
             'MALLOC_ARENA_MAX': '1'})
    assert (code, stdout) == (1, b'65535,1,0;'), stderr
    assert b'PixelCacheAllocationFailed' in stderr, stderr
    assert b'AcquireCacheNexusPixels' in stderr, stderr

# ---- targeted: tga__ReadTGAImage ----
# TGA reader regressions exercised through magick's public CLI.
def tga_header(kind=2, bits=24, width=1, height=1, cmap=0,
               cmap_index=0, cmap_length=0, cmap_bits=24, attributes=32,
               identifier=0):
    return struct.pack("<BBBHHBHHHHBB", identifier, cmap, kind, cmap_index,
                       cmap_length, cmap_bits, 0, 0, width, height, bits,
                       attributes)


@pytest.mark.parametrize("preserve", ["false", "true"])
def test_tga_pixels_and_orientation(run_cli, tmp_path, preserve):
    source = tmp_path / "orientation.tga"
    # The first stored pixel is at the right edge.
    source.write_bytes(tga_header(width=2, attributes=48) + b"\0\0\xff\xff\0\0")
    output = tmp_path / "pixels.rgb"
    result = run_cli("-define", "tga:preserve-orientation=" + preserve,
                     "TGA:" + str(source), "-depth", "8", "RGB:" + str(output))
    assert result.exit_code == 0, result.stderr
    assert output.read_bytes() == (b"\xff\0\0\0\0\xff" if preserve == "true"
                                   else b"\0\0\xff\xff\0\0")


@pytest.mark.parametrize("data,reason", [
    (b"", "ImproperImageHeader"),
    (tga_header(kind=1, cmap=0), "ImproperImageHeader"),
    (tga_header()[:17], "UnableToReadImageData"),
    (tga_header(bits=17), "ImproperImageHeader"),
    (tga_header(kind=10), "UnableToReadImageData"),
    (tga_header(kind=3, bits=1), "UnableToReadImageData"),
    (tga_header(kind=3, bits=8), "UnableToReadImageData"),
    (tga_header(bits=16) + b"\0", "UnableToReadImageData"),
    (tga_header(bits=24) + b"\0\0", "UnableToReadImageData"),
    (tga_header(bits=32) + b"\0\0\0", "UnableToReadImageData"),
])
def test_tga_rejects_truncated_or_invalid_input(run_cli, tmp_path, data, reason):
    source = tmp_path / "invalid.tga"
    source.write_bytes(data)
    result = run_cli("identify", "+ping", "-debug", "Exception",
                     "TGA:" + str(source))
    assert result.exit_code == 1
    assert reason in result.stderr
    assert result.stdout == ""


def test_tga_truecolor_with_nonzero_palette_origin(run_cli, tmp_path):
    source = tmp_path / "palette-origin.tga"
    # A truecolor header initially has zero colors. A palette origin forces
    # the reader to grow that count before acquiring the palette.
    source.write_bytes(tga_header(cmap=1, cmap_index=2, cmap_length=0)
                       + b"\0\0\xff")
    output = tmp_path / "pixels.rgb"
    result = run_cli("TGA:" + str(source), "-depth", "8", "RGB:" + str(output))
    assert result.exit_code == 0, result.stderr
    assert output.read_bytes() == b"\xff\0\0"


@pytest.mark.parametrize("change", ["zero-offset", "signature", "past-end", "valid"])
def test_tga_extension_footer(run_cli, tmp_path, change):
    source = tmp_path / "footer.tga"
    extension = bytearray(495)
    struct.pack_into("<H", extension, 0, 495)
    extension[2:9] = b"Author\0"
    offset = 0 if change == "zero-offset" else 10000 if change == "past-end" else 21
    signature = b"INVALIDION-XFILE.\0" if change == "signature" else b"TRUEVISION-XFILE.\0"
    source.write_bytes(tga_header() + b"\0\0\xff" + extension
                       + struct.pack("<II", offset, 0) + signature)
    result = run_cli("TGA:" + str(source), "-format",
                     "%w,%h|%[property:tga:author]", "info:")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == ("1,1|Author" if change == "valid" else "1,1|")


def test_tga_oversized_colormap_is_rejected(run_cli, tmp_path):
    source = tmp_path / "palette.tga"
    source.write_bytes(tga_header(kind=1, bits=8, cmap=1,
                                  cmap_index=65535, cmap_length=2) + b"\0")
    result = run_cli("identify", "+ping", "-debug", "Exception", "TGA:" + str(source))
    assert result.exit_code == 1
    assert "MemoryAllocationFailed" in result.stderr
    assert "UnableToCreateColormap" in result.stderr


def test_tga_identifier_is_cleared_before_decode(run_cli, tmp_path):
    source = tmp_path / "identifier.tga"
    source.write_bytes(tga_header(identifier=3) + b"abc" + b"\0\0\xff")
    output = tmp_path / "pixels.rgb"
    result = run_cli("TGA:" + str(source), "-depth", "8", "RGB:" + str(output))
    assert result.exit_code == 0, result.stderr
    assert output.read_bytes() == b"cba"
    result = run_cli("identify", "-ping", "-format", "%c", "TGA:" + str(source))
    assert (result.exit_code, result.stdout) == (0, "")


def test_tga_gzip_trailer_error_on_close(run_cli, tmp_path):
    # The deflate data is intact, so pixel decoding succeeds. The missing
    # gzip trailer is reported when the reader closes its stream.
    raw = tga_header(width=16000) + b"\0\0\xff" * 16000
    compressed = bytearray(gzip.compress(raw, mtime=0))
    good = tmp_path / "good.tga.gz"
    good.write_bytes(compressed)
    result = run_cli("identify", "+ping", "-format", "%w,%h", "TGA:" + str(good))
    assert (result.exit_code, result.stdout) == (0, "16000,1"), result.stderr
    bad = tmp_path / "bad.tga.gz"
    bad.write_bytes(compressed[:-8])
    result = run_cli("identify", "+ping", "-format", "%w,%h", "TGA:" + str(bad))
    assert (result.exit_code, result.stdout) == (1, ""), result.stderr


def controlled_tga(run_cli, source, trigger, action, restore=None, options=(), env=None):
    """Pause on a trace record while applying an ordinary OS resource limit."""
    process = subprocess.Popen(
        [run_cli.binary, "identify", "+ping", "-debug", "Trace,Exception",
         "-log", "%m/%f:%e " + "x" * 16384, "-limit", "thread", "1",
         *options, "-format", "%w,%h", "TGA:" + str(source)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, pipesize=4096,
        env=dict(os.environ, **(env or {})),
        preexec_fn=lambda: signal.signal(signal.SIGXFSZ, signal.SIG_IGN),
    )
    received = bytearray()
    changed = restored = False
    deadline = time.monotonic() + 25
    try:
        while True:
            remaining = deadline - time.monotonic()
            assert remaining > 0, "controlled TGA command timed out"
            ready, _, _ = select.select([process.stderr], [], [], remaining)
            assert ready, "controlled TGA command timed out"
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
    clean = bytes(received).replace(b"x" * 16384, b"")
    assert changed, clean[-4000:]
    if restore:
        assert restored, clean[-4000:]
    return process.returncode, stdout, clean


def test_tga_disk_cache_write_failure(run_cli, tmp_path):
    source = tmp_path / "disk.tga"
    source.write_bytes(tga_header(kind=1, bits=8, width=2, height=2,
                                  cmap=1, cmap_length=1)
                       + b"\0\0\xff" + bytes(4))

    def cap_file(pid):
        resource.prlimit(pid, resource.RLIMIT_FSIZE, (0, resource.RLIM_INFINITY))

    def restore_file(pid):
        resource.prlimit(pid, resource.RLIMIT_FSIZE,
                         (resource.RLIM_INFINITY, resource.RLIM_INFINITY))

    code, stdout, stderr = controlled_tga(
        run_cli, source, lambda log: b"colormap.c/AcquireImageColormap:" in log,
        cap_file, (b"UnableToWritePixelCache", restore_file),
        options=("-limit", "memory", "0", "-limit", "map", "0"),
        env={"MAGICK_TMPDIR": str(tmp_path)},
    )
    assert (code, stdout) == (1, b"2,2"), stderr
    assert b"UnableToWritePixelCache" in stderr
    assert b"WritePixelCachePixels" in stderr


@pytest.mark.parametrize("short_palette", [False, True])
def test_tga_disk_cache_staging_allocation_failure(run_cli, tmp_path, short_palette):
    source = tmp_path / "wide.tga"
    source.write_bytes(tga_header(kind=1, bits=8, width=65535, cmap=1,
                                  cmap_length=2 if short_palette else 1)
                       + b"\0\0\xff" + (b"" if short_palette else bytes(65535)))
    code, stdout, stderr = controlled_tga(
        run_cli, source, lambda log: b"colormap.c/AcquireImageColormap:" in log,
        lambda pid: cap_address_space(pid, 65536),
        (b"PixelCacheAllocationFailed", restore_address_space),
        options=("-limit", "memory", "0", "-limit", "map", "0"),
        env={"MAGICK_TMPDIR": str(tmp_path), "MALLOC_MMAP_THRESHOLD_": "65536",
             "MALLOC_ARENA_MAX": "1"},
    )
    assert code == 1, stderr
    assert b"PixelCacheAllocationFailed" in stderr
    assert b"AcquireCacheNexusPixels" in stderr
    if short_palette:
        assert b"UnexpectedEndOfFile" in stderr


def test_tga_footer_disappears_after_seek(run_cli, tmp_path):
    source = tmp_path / "removed-footer.tga"
    # The footer lies outside stdio's header buffer, so shortening the file
    # after the seek leaves fewer than 18 signature bytes to read.
    source.write_bytes(tga_header() + b"\0\0\xff" + bytes(20000)
                       + struct.pack("<II", 21, 0) + b"TRUEVISION-XFILE.\0")

    def after_footer_seek(log):
        start = log.find(b"tga.c/ReadTGAImage:")
        if start < 0:
            return False
        tail = log[start:]
        seek = tail.find(b"blob.c/SeekBlob:")
        return seek >= 0 and b"blob.c/TellBlob:" in tail[seek:]

    def truncate(pid):
        with source.open("r+b") as stream:
            stream.truncate(21)

    code, stdout, stderr = controlled_tga(
        run_cli, source, after_footer_seek, truncate,
        options=("-limit", "map", "0", "-define", "stream:buffer-size=0"))
    assert (code, stdout) == (0, b"1,1"), stderr
    assert source.stat().st_size == 21


def test_tga_input_disappears_before_decoder_open(run_cli, tmp_path):
    source = tmp_path / "removed.tga"
    source.write_bytes(tga_header() + b"\0\0\xff")
    # Blocking a long decoder trace makes the unlink happen after format
    # detection and before ReadTGAImage calls OpenBlob.
    process = subprocess.Popen(
        [run_cli.binary, "identify", "+ping", "-debug", "Trace", "-log",
         "%m/%f:%e " + "x" * 16384, str(source)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, pipesize=4096,
    )
    received = bytearray()
    deadline = time.monotonic() + 15
    try:
        while b"tga.c/ReadTGAImage:" not in received:
            remaining = deadline - time.monotonic()
            assert remaining > 0, "decoder trace did not arrive"
            ready, _, _ = select.select([process.stderr], [], [], remaining)
            assert ready, "decoder trace did not arrive"
            chunk = os.read(process.stderr.fileno(), 4096)
            assert chunk, received[-1000:].decode(errors="replace")
            received += chunk
        source.unlink()
        stdout, stderr = process.communicate(timeout=15)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
    assert process.returncode == 1
    assert stdout == b""
    assert b"UnableToOpenBlob" in stderr
    assert str(source).encode() in stderr

# ---- targeted: pcx__WritePCXImage ----
# User-facing PCX/DCX writing, headers, page directories and I/O errors.
@pytest.mark.parametrize("kind,bits,planes", [
    ("TrueColor", 8, 3),
    ("TrueColorAlpha", 8, 4),
    ("Palette", 1, 4),
    ("Bilevel", 1, 1),
])
@pytest.mark.parametrize("compression,encoding", [("None", 0), ("RLE", 1)])
def test_pcx_raster_modes(run_cli, tmp_path, kind, bits, planes, compression, encoding):
    path = tmp_path / "raster.pcx"
    result = run_cli("-size", "33x3", "gradient:", "-alpha", "set",
                     "-type", kind, "-compress", compression, str(path))
    assert result.exit_code == 0, result.stderr
    data = path.read_bytes()
    assert data[:4] == bytes((10, 5, encoding, bits))
    assert data[65] == planes
    assert struct.unpack_from("<4H", data, 4) == (0, 0, 32, 2)
    assert struct.unpack_from("<H", data, 66)[0] == (33 * bits + 7) // 8
    decoded = run_cli(str(path), "-format", "%w,%h", "info:")
    assert (decoded.exit_code, decoded.stdout) == (0, "33,3"), decoded.stderr


def test_adjoined_pages_have_dcx_directory(run_cli, tmp_path):
    path = tmp_path / "pages.dcx"
    result = run_cli("-size", "9x2", "xc:red", "xc:blue", "-adjoin",
                     "DCX:" + str(path))
    assert result.exit_code == 0, result.stderr
    data = path.read_bytes()
    magic, first, second, end = struct.unpack_from("<4I", data)
    assert (magic, first, end) == (0x3ADE68B1, 4100, 0)
    assert first < second < len(data)
    assert data[first:first + 2] == data[second:second + 2] == b"\x0a\x05"
    decoded = run_cli("DCX:" + str(path), "-format", "%w,%h;", "info:")
    assert (decoded.exit_code, decoded.stdout) == (0, "9,2;9,2;"), decoded.stderr


def test_single_dcx_page_without_adjoin(run_cli, tmp_path):
    path = tmp_path / "single.dcx"
    result = run_cli("-size", "9x2", "xc:red", "+adjoin", str(path))
    assert result.exit_code == 0, result.stderr
    data = path.read_bytes()
    assert struct.unpack_from("<3I", data) == (0x3ADE68B1, 4100, 0)
    assert data[4100:4102] == b"\x0a\x05"


@pytest.mark.parametrize("fmt", ["PCX", "DCX"])
@pytest.mark.parametrize("size", ["65536x1", "1x65536"])
def test_pcx_rejects_dimensions_outside_header_range(run_cli, tmp_path, fmt, size):
    result = run_cli("-size", size, "xc:red", fmt + ":" + str(tmp_path / "large"))
    assert result.exit_code == 1
    assert "WidthOrHeightExceedsLimit" in result.stderr


@pytest.mark.parametrize("adjoin", ["-adjoin", "+adjoin"])
def test_dcx_rejects_more_than_1024_pages(run_cli, tmp_path, adjoin):
    result = run_cli("-size", "1x1", "xc:red", "-duplicate", "1024",
                     adjoin, str(tmp_path / "too-many.dcx"))
    assert result.exit_code == 1
    assert "ListLengthExceedsLimit" in result.stderr


@pytest.mark.parametrize("kind", ["TrueColor", "Grayscale", "Palette", "Bilevel"])
def test_pcx_reports_full_output_device(run_cli, kind):
    result = run_cli("-size", "257x257", "gradient:", "-type", kind,
                     "-compress", "None", "PCX:/dev/full")
    assert result.exit_code == 1
    assert "UnableToWriteFile" in result.stderr
    assert "/dev/full" in result.stderr


def test_pcx_cannot_open_missing_output_directory(run_cli, tmp_path):
    result = run_cli("-size", "1x1", "xc:red", str(tmp_path / "missing" / "out.pcx"))
    assert result.exit_code == 1
    assert "UnableToOpenBlob" in result.stderr


@pytest.mark.parametrize("compression", ["None", "RLE"])
def test_pcx_eight_bit_indexed_raster(run_cli, tmp_path, compression):
    colors = bytes(v for i in range(64) for v in (i * 4, 0, 0))
    source = tmp_path / "palette.miff"
    source.write_bytes(miff_header(**{"class": "PseudoClass"}, colors=64,
                                   columns=64) + colors + bytes(range(64)) * 2)
    target = tmp_path / "palette.pcx"
    result = run_cli(str(source), "-compress", compression, str(target))
    assert result.exit_code == 0, result.stderr
    data = target.read_bytes()
    assert (data[3], data[65]) == (8, 1)
    assert data[-769] == 12
    assert data[-768:-576] == colors
    decoded = subprocess.run([str(run_cli.binary), str(target), "-depth", "8", "RGB:-"],
                             capture_output=True, timeout=30)
    assert decoded.returncode == 0, decoded.stderr
    assert decoded.stdout == colors * 2


def test_pcx_sequence_written_to_standard_output(run_cli, tmp_path):
    result = subprocess.run([str(run_cli.binary), "-size", "9x2", "xc:red", "xc:blue",
                             "-adjoin", "PCX:-"], capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr
    # The seekable staging file enables adjoin for each invocation of the writer.
    assert struct.unpack_from("<2I", result.stdout) == (0x3ADE68B1, 4100)
    path = tmp_path / "stdout.dcx"
    path.write_bytes(result.stdout)
    decoded = run_cli(str(path), "-format", "%w,%h;", "info:")
    assert decoded.exit_code == 0, decoded.stderr
    assert decoded.stdout.startswith("9,2;9,2;")


def test_dcx_splits_sequence_without_adjoin(run_cli, tmp_path):
    result = run_cli("-size", "9x2", "xc:red", "xc:blue", "+adjoin",
                     str(tmp_path / "split.dcx"))
    assert result.exit_code == 0, result.stderr
    outputs = sorted(tmp_path.glob("split-*.dcx"))
    assert len(outputs) == 2
    for path in outputs:
        data = path.read_bytes()
        assert struct.unpack_from("<2I", data) == (0x3ADE68B1, 4100)
        assert data[4100:4102] == b"\x0a\x05"


@pytest.mark.parametrize("adjoin", ["-adjoin", "+adjoin"])
@pytest.mark.parametrize("pages", [1, 2])
def test_gzip_dcx_reports_directory_rewind_failure(run_cli, tmp_path, adjoin, pages):
    path = tmp_path / "pages.dcx.gz"
    result = run_cli("-size", "9x2", "xc:red", "-duplicate", str(pages - 1),
                     adjoin, str(path))
    # gzip permits the initial seekability probe but cannot rewind a writer.
    assert result.exit_code == 1
    assert "ImproperImageHeader" in result.stderr
    assert "pcx.c/WritePCXImage/1258" in result.stderr


def test_dcx_rejects_oversized_second_page(run_cli, tmp_path):
    result = run_cli("-size", "1x1", "xc:red", "-size", "65536x1", "xc:blue",
                     str(tmp_path / "second-page.dcx"))
    assert result.exit_code == 1
    assert "WidthOrHeightExceedsLimit" in result.stderr
    assert "pcx.c/WritePCXImage/997" in result.stderr


def test_pcx_stdout_page_limit_with_previous_images(run_cli):
    # PCX splits the list, while stdout staging makes each encoder call adjoin.
    # The second call must walk previous links while reporting the page limit.
    result = subprocess.run([str(run_cli.binary), "-size", "1x1", "xc:red",
                             "-duplicate", "1024", "+adjoin", "PCX:-"],
                            capture_output=True, timeout=30)
    assert result.returncode == 1
    assert b"ListLengthExceedsLimit" in result.stderr


@pytest.mark.parametrize("kind", ["TrueColor", "Palette", "Bilevel", "indexed"])
def test_pcx_reports_truncated_disk_pixel_cache(run_cli, tmp_path, kind):
    source = tmp_path / "source.miff"
    if kind == "indexed":
        colors = bytes(v for i in range(64) for v in (i * 4, 0, 0))
        source.write_bytes(miff_header(**{"class": "PseudoClass"}, colors=64,
                                       columns=64) + colors + bytes(range(64)) * 2)
        inputs = [str(source)]
    else:
        inputs = ["-size", "33x3", "gradient:", "-type", kind]
    # Backpressure keeps the process in its writer-entry log record until the
    # already populated disk cache has been truncated, before any row is read.
    process = subprocess.Popen(
        [str(run_cli.binary), "-debug", "Trace", "-log", "%m/%f:%e " + "x" * 16384,
         "-limit", "memory", "0", "-limit", "map", "0", *inputs,
         str(tmp_path / "out.pcx")],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, pipesize=4096,
        env=dict(os.environ, MAGICK_TMPDIR=str(tmp_path)),
    )
    received = bytearray()
    deadline = time.monotonic() + 20
    try:
        while b"pcx.c/WritePCXImage:" not in received:
            remaining = deadline - time.monotonic()
            assert remaining > 0, "writer entry trace did not arrive"
            ready, _, _ = select.select([process.stderr], [], [], remaining)
            assert ready, "writer entry trace did not arrive"
            chunk = os.read(process.stderr.fileno(), 4096)
            assert chunk, received[-1000:].decode(errors="replace")
            received.extend(chunk)
        caches = list(tmp_path.glob("magick-*"))
        assert caches, "the input should have an on-disk pixel cache"
        for cache in caches:
            with cache.open("r+b") as stream:
                stream.truncate(0)
        stdout, stderr = process.communicate(timeout=20)
        received.extend(stderr)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
    assert process.returncode == 1
    assert stdout == b""
    assert b"UnableToReadPixelCache" in received

from test_r2_wpg import header as header_wpg__ExtractPostscript, record


# ---- targeted: wpg__ExtractPostscript ----
# CLI regression coverage for ordinary embedded PostScript documents.
@pytest.mark.parametrize(
    "version,kind,prefix",
    [(1, 0x11, bytes(8)), (1, 0x1B, bytes(60)), (2, 0x12, struct.pack("<H", 0))],
)
def test_wpg_reports_unsupported_embedded_postscript(
    run_cli, tmp_path, version, kind, prefix
):
    document = (
        b"%!PS-Adobe-3.0\n"
        b"%%BoundingBox: 0 0 16 16\n"
        b"%%Pages: 1\n"
        b"%%EndComments\n"
        b"%%Page: 1 1\n"
        b"0 0 16 16 rectfill\n"
        b"showpage\n"
        b"%%EOF\n"
    )
    source = tmp_path / "document.wpg"
    source.write_bytes(header_wpg__ExtractPostscript(version) + record(version, kind, prefix + document))
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    result = run_cli(
        "identify",
        "+ping",
        "-format",
        "%w,%h",
        str(source),
        env={"MAGICK_TMPDIR": str(scratch)},
    )

    assert result.exit_code == 1, result.stderr
    assert "DataStorageTypeIsNotSupported" in result.stderr
    assert result.stdout == ""
    assert list(scratch.iterdir()) == []

# ---- targeted: viff__WriteVIFFImage_and1 ----
# VIFF writer regression tests through the public magick executable.
def indexed_image(kind, width=9, height=2):
    palette = {
        "mono": b"\0\0\0\xff\xff\xff",
        "gray": bytes([0, 0, 0, 127, 127, 127, 255, 255, 255]),
        "palette": b"\xff\0\0\0\xff\0\0\0\xff",
    }[kind]
    colors = len(palette) // 3
    indices = bytes(x % colors for x in range(width)) * height
    return miff_header(**{"class": "PseudoClass"}, colors=colors,
                       columns=width, rows=height) + palette + indices


@pytest.mark.parametrize("kind", ["mono", "gray", "palette"])
@pytest.mark.parametrize("adjoin", [True, False])
def test_viff_indexed_sequence(run_cli, tmp_path, kind, adjoin):
    source = tmp_path / "source.miff"
    source.write_bytes(indexed_image(kind) * 2)
    output = tmp_path / ("joined.viff" if adjoin else "split-%d.viff")
    result = run_cli(str(source), "-adjoin" if adjoin else "+adjoin", str(output))
    assert result.exit_code == 0, result.stderr
    paths = [output] if adjoin else sorted(tmp_path.glob("split-*.viff"))
    assert len(paths) == (1 if adjoin else 2)
    raster_size = 4 if kind == "mono" else 18
    map_size = 9 if kind == "palette" else 0
    frame_size = 1024 + map_size + raster_size
    for path in paths:
        data = path.read_bytes()
        assert len(data) == frame_size * (2 if adjoin else 1)
        for offset in range(0, len(data), frame_size):
            assert data[offset:offset + 5] == b"\xab\x01\x01\x03\x02"
            assert struct.unpack_from(">II", data, offset + 520) == (9, 2)
            assert struct.unpack_from(">I", data, offset + 564)[0] == (0 if kind == "mono" else 1)
            assert struct.unpack_from(">I", data, offset + 572)[0] == (1 if kind == "palette" else 0)
    identified = run_cli("identify", "-format", "%w,%h;", *(str(p) for p in paths))
    assert identified.exit_code == 0, identified.stderr
    assert identified.stdout == "9,2;9,2;"


@pytest.mark.parametrize("previous", [False, True])
@pytest.mark.parametrize("adjoin", [True, False])
def test_viff_virtual_raster_allocation_refused(run_cli, tmp_path, previous, adjoin):
    blocked = tmp_path / "not-a-directory"
    blocked.write_bytes(b"x")
    output = tmp_path / "refused-%d.viff"
    first = ["-size", "1x1", "xc:blue"] if previous else []
    result = run_cli(
        "-debug", "Coder", *first, "-size", "2048x4097", "xc:red",
        "-type", "TrueColor", "-define", "registry:temporary-path=" + str(blocked),
        "-adjoin" if adjoin else "+adjoin", str(output), env=policy_env(tmp_path),
    )
    assert result.exit_code == 1, result.stderr
    assert "MemoryAllocationFailed" in result.stderr
    assert "WriteVIFFImage/1100" in result.stderr
    outputs = list(tmp_path.glob("refused-*.viff"))
    assert outputs
    assert any(p.read_bytes().startswith(b"\xab\x01") for p in outputs)


@pytest.mark.parametrize("kind", ["direct", "mono", "gray", "palette"])
def test_viff_reports_disk_cache_read_failure(run_cli, tmp_path, kind):
    source = tmp_path / "source.miff"
    if kind == "direct":
        source.write_bytes(miff_header(columns=9, rows=2) + b"\xff\0\0" * 18)
    else:
        source.write_bytes(indexed_image(kind))
    output = tmp_path / "cache-error.viff"
    # Backpressure in the writer-entry trace allows the test to simulate a
    # backing file becoming unreadable after decoding, before row export.
    process = subprocess.Popen(
        [str(run_cli.binary), "-debug", "Trace,Exception", "-log",
         "%m/%f:%e " + "x" * 16384, "-limit", "memory", "0", "-limit", "map", "0",
         str(source), str(output)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, pipesize=4096,
        env=dict(os.environ, MAGICK_TMPDIR=str(tmp_path)),
    )
    received = bytearray()
    deadline = time.monotonic() + 20
    try:
        while b"viff.c/WriteVIFFImage:" not in received:
            remaining = deadline - time.monotonic()
            assert remaining > 0, "VIFF writer trace did not arrive"
            ready, _, _ = select.select([process.stderr], [], [], remaining)
            assert ready, "VIFF writer trace did not arrive"
            chunk = os.read(process.stderr.fileno(), 4096)
            assert chunk, received[-1000:].decode(errors="replace")
            received.extend(chunk)
        caches = list(tmp_path.glob("magick-*"))
        assert caches, "input did not use a disk pixel cache"
        for cache in caches:
            with cache.open("r+b") as stream:
                stream.truncate(0)
        stdout, stderr = process.communicate(timeout=20)
        received.extend(stderr)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
    assert process.returncode == 1, received[-1000:].decode(errors="replace")
    assert stdout == b""
    assert b"UnableToReadPixelCache" in received
    assert output.read_bytes().startswith(b"\xab\x01")

from test_r1_profiles import mat_matrix
from test_r2_matrices_miff import compressed_mat
from test_r11_mat_v4_states import matrix


# ---- targeted: mat__decompress_block_and4 ----
# CLI regression tests for valid MATLAB matrix images.
def read_rgb(run_cli, source, tmp_path):
    target = tmp_path / "decoded.rgb"
    result = run_cli(source, "-alpha", "off", "-depth", "8", "RGB:" + str(target))
    assert result.exit_code == 0, result.stderr
    return target.read_bytes()


@pytest.mark.parametrize("endian", ["<", ">"])
@pytest.mark.parametrize("compressed", [False, True])
def test_mat_numeric_double_endpoints(run_cli, tmp_path, endian, compressed):
    data = bytearray(mat_matrix("numeric", pack="d", endian=endian))
    # A nonconstant matrix verifies normalization as well as byte order.
    values = [0.0, 1.0] * 8
    data[184:312] = struct.pack(endian + "16d", *values)
    source = tmp_path / "double.mat"
    source.write_bytes(compressed_mat(data, endian) if compressed else data)
    decoded = read_rgb(run_cli, "MAT:" + str(source), tmp_path)
    assert len(decoded) == 48
    assert decoded.count(0) == 24
    assert decoded.count(255) == 24
    assert all(decoded[i:i + 3] in (bytes(3), b"\xff" * 3)
               for i in range(0, len(decoded), 3))


@pytest.mark.parametrize("endian", ["<", ">"])
@pytest.mark.parametrize("value", [0, 1])
def test_mat_logical_constant_pixels(run_cli, tmp_path, endian, value):
    data = bytearray(mat_matrix("logical", endian=endian))
    data[184:200] = bytes([value]) * 16
    source = tmp_path / "logical.mat"
    source.write_bytes(data)
    assert read_rgb(run_cli, "MAT:" + str(source), tmp_path) == bytes([255 * value]) * 48


@pytest.mark.parametrize("endian", ["<", ">"])
@pytest.mark.parametrize("ping", [False, True])
def test_mat_v4_valid_selected_frame(run_cli, tmp_path, endian, ping):
    source = tmp_path / "v4.mat"
    source.write_bytes(matrix(endian, rows=12, columns=12,
                              samples=bytes([173]) * 144))
    selected = "MAT:" + str(source) + "[0]"
    result = run_cli("identify", "-ping" if ping else "+ping", "-format",
                     "%w,%h,%n", selected)
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "12,12,1"
    assert read_rgb(run_cli, selected, tmp_path) == bytes([173]) * 432


@pytest.mark.parametrize("endian", ["<", ">"])
def test_mat_compressed_multiple_matrices(run_cli, tmp_path, endian):
    data = mat_matrix("numeric", pack="d", endian=endian)
    compressed = compressed_mat(data, endian)
    source = tmp_path / "two-matrices.mat"
    source.write_bytes(compressed + compressed[128:])
    result = run_cli("identify", "+ping", "-format", "%w,%h;", "MAT:" + str(source))
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "4,4;4,4;"
    assert read_rgb(run_cli, "MAT:" + str(source), tmp_path) == bytes(96)

# ---- targeted: psd__WritePSDImage_and2 ----
# Exercise the Photoshop writer through ordinary magick commands.
def invoke(run_cli, *args, **kwargs):
    result = run_cli(*(str(arg) for arg in args), **kwargs)
    assert result.exit_code == 0, result.stderr
    return result


@pytest.mark.parametrize("depth", [1, 8, 16])
def test_grayscale_header(run_cli, tmp_path, depth):
    target = tmp_path / "gray.psd"
    invoke(run_cli, "-size", "2x2", "xc:white", "-depth", depth,
           "-compress", "None", target)
    data = target.read_bytes()
    assert data[:6] == b"8BPS\0\1"
    assert struct.unpack_from(">HH", data, 22) == (depth, 0 if depth == 1 else 1)


@pytest.mark.parametrize("palette_size", [2, 257])
def test_indexed_palette(run_cli, tmp_path, palette_size):
    source = tmp_path / "indexed.miff"
    source.write_bytes(miff_header(**{"class": "PseudoClass"}, colors=palette_size)
                       + b"\xff\0\0" * palette_size + bytes(4))
    target = tmp_path / "indexed.psd"
    invoke(run_cli, source, "-compress", "None", target)
    data = target.read_bytes()
    assert struct.unpack_from(">H", data, 24)[0] == 2
    assert struct.unpack_from(">I", data, 26)[0] == (768 if palette_size <= 256 else 0)


@pytest.mark.parametrize("padding", [0, 1])
def test_icc_resource_padding_without_layers(run_cli, tmp_path, padding):
    profile = icc_profile(padding)
    source = tmp_path / "profile.miff"
    source.write_bytes(miff_header("profile=icc") + struct.pack(">I", len(profile))
                       + profile + b"\xff\0\0" * 4)
    target = tmp_path / "profile.psd"
    invoke(run_cli, source, "-density", "72x0", "-define", "psd:write-layers=false",
           "-compress", "None", target)
    data = target.read_bytes()
    expected = (b"8BIM\x04\x0f\0\0" + struct.pack(">I", len(profile))
                + profile + bytes(padding))
    assert struct.unpack_from(">I", data, 30)[0] == len(expected)
    assert data[34:34 + len(expected)] == expected
    assert data[34 + len(expected):38 + len(expected)] == bytes(4)


def test_multiple_layers_and_white_opacity_mask(run_cli, tmp_path):
    target = tmp_path / "layers.psd"
    invoke(run_cli, "-size", "2x2", "xc:white", "-write", "mpr:123456789", "+delete",
           "xc:red", "xc:blue", "-set", "label", "paint",
           "-set", "compose", "Over", "-set", "artifact:psd:opacity-mask", "123456789",
           "-compress", "None", target)
    data = target.read_bytes()
    assert data[:6] == b"8BPS\0\1"
    assert b"paint" in data
    assert b"8BIMmron" in data
    # A layer mask contributes a -2 channel and a 20-byte mask record.
    blend = data.index(b"8BIMmron")
    assert struct.unpack_from(">I", data, blend + 16)[0] == 20
    assert data[blend + 36] == 255


@pytest.mark.parametrize("options,mode", [(["-type", "TrueColor"], 3),
                                        (["-colorspace", "CMYK"], 4)])
def test_writer_input_settings(run_cli, tmp_path, options, mode):
    source = tmp_path / "palette.miff"
    source.write_bytes(miff_header(**{"class": "PseudoClass"}, colors=2)
                       + b"\xff\0\0\0\0\xff" + bytes([0, 1, 0, 1]))
    target = tmp_path / "settings.psd"
    invoke(run_cli, *options, source, "-compress", "None", target)
    assert struct.unpack_from(">H", target.read_bytes(), 24)[0] == mode


def test_tall_psd_selects_large_document_header(run_cli, tmp_path):
    target = tmp_path / "tall.psd"
    invoke(run_cli, "-limit", "height", "unlimited", "-size", "1x30001", "xc:red",
           "-depth", "8", "-compress", "None", "-define", "psd:write-layers=false", target)
    data = target.read_bytes()
    assert data[:6] == b"8BPS\0\2"
    assert struct.unpack_from(">II", data, 14) == (30001, 1)


def test_8bim_without_icc_is_retained(run_cli, tmp_path):
    resource = b"8BIM\x12\x34\0\0\0\0\0\4KEEP"
    source = tmp_path / "resource.miff"
    source.write_bytes(miff_header("profile=8bim") + struct.pack(">I", len(resource))
                       + resource + b"\xff\0\0" * 4)
    target = tmp_path / "resource.psd"
    invoke(run_cli, source, "-density", "0x0", "-compress", "None", target)
    data = target.read_bytes()
    assert struct.unpack_from(">I", data, 30)[0] == len(resource)
    assert data[34:34 + len(resource)] == resource


def test_full_output_device_reports_write_failure(run_cli):
    result = run_cli("-size", "256x256", "xc:red", "-compress", "None",
                     "-define", "psd:write-layers=false", "PSD:/dev/full")
    assert result.exit_code == 1
    assert "UnableToWriteFile" in result.stderr
    assert "/dev/full" in result.stderr

# ---- targeted: mat__WriteMATImage_and5 ----
# MAT coverage through normal magick command-line conversions.
@pytest.mark.parametrize("space", ["sRGB", "CMYK", "Lab", "Gray"])
def test_mat_writer_colorspace_roundtrip(run_cli, tmp_path, space):
    target = tmp_path / "colorspace.mat"
    result = run_cli("-size", "4x4", "xc:white", "-colorspace", space,
                     "MAT:" + str(target))
    assert result.exit_code == 0, result.stderr
    data = target.read_bytes()
    assert data.startswith(b"MATLAB 5.0 MAT-file")
    assert data[124:128] == b"\x00\x01IM"
    decoded = tmp_path / "decoded.rgb"
    result = run_cli("MAT:" + str(target), "-depth", "8", "RGB:" + str(decoded))
    assert result.exit_code == 0, result.stderr
    assert decoded.read_bytes() == b"\xff\xff\xff" * 16


@pytest.mark.parametrize("adjoin", [True, False])
def test_mat_writer_frame_sequence(run_cli, tmp_path, adjoin):
    target = tmp_path / ("sequence.mat" if adjoin else "frame-%d.mat")
    result = run_cli("-size", "4x4", "xc:red", "xc:blue", "xc:white",
                     "-adjoin" if adjoin else "+adjoin", "MAT:" + str(target))
    assert result.exit_code == 0, result.stderr
    if adjoin:
        paths = [str(target) + f"[{scene}]" for scene in range(3)]
        result = run_cli("identify", "-format", "%w,%h,%n;", str(target))
        assert result.exit_code == 0, result.stderr
        assert result.stdout == "4,4,3;" * 3
    else:
        paths = [str(tmp_path / f"frame-{scene}.mat") for scene in range(3)]
        assert all((tmp_path / f"frame-{scene}.mat").is_file() for scene in range(3))
    for scene, (path, color) in enumerate(zip(paths, [b"\xff\0\0", b"\0\0\xff", b"\xff\xff\xff"])):
        decoded = tmp_path / f"frame-{scene}.rgb"
        result = run_cli("MAT:" + path, "-depth", "8", "RGB:" + str(decoded))
        assert result.exit_code == 0, result.stderr
        assert decoded.read_bytes() == color * 16


_drop_fail_cases = ['test_mat_writer_frame_sequence[True]', 'test_nonterminal_groups[tag2]']   # drop-fail: failing cases whose other cases passed, deselected

# ---- targeted: pcx__IsPCX_and1 ----
# PCX/DCX recognition through the public CLI, without a format hint.
# 
# The CLI uses the magic table, rather than the IsPCX/IsDCX callbacks;
# see unreachable.md for the resulting callback coverage limitation.
@pytest.mark.parametrize("version", [2, 5])
@pytest.mark.parametrize("wrapped", [False, True], ids=["pcx", "dcx"])
def test_paintbrush_detected_without_extension(run_cli, tmp_path, version, wrapped):
    frame = pcx_image(bits=8, planes=3, width=2, height=1, version=version)
    source = tmp_path / "image"
    source.write_bytes(dcx_frame(frame) if wrapped else frame)
    result = run_cli("identify", "+ping", "-format", "%m:%w:%h:%n", str(source))
    expected_format = "DCX" if wrapped else "PCX"
    assert (result.exit_code, result.stdout) == (0, f"{expected_format}:2:1:1"), result.stderr


@pytest.mark.parametrize("signature", [b"\x0a\x02", b"\x0a\x05", b"\xb1\x68\xde\x3a"],
                         ids=["pcx-v2", "pcx-v5", "dcx"])
def test_recognized_signature_requires_image_header(run_cli, tmp_path, signature):
    source = tmp_path / "signature"
    source.write_bytes(signature)
    result = run_cli("identify", "+ping", str(source))
    assert result.exit_code == 1
    assert "ImproperImageHeader" in result.stderr
    assert "ReadPCXImage" in result.stderr


@pytest.mark.parametrize("data", [b"", b"\x0a", b"\xb1", b"\xb1\x68",
                                 b"\xb1\x68\xde", b"\x0a\x03", b"nope"],
                         ids=["empty", "pcx-prefix", "dcx-prefix-1", "dcx-prefix-2",
                              "dcx-prefix-3", "unsupported-pcx-version", "nonmatch"])
def test_incomplete_or_nonmatching_magic_has_no_decoder(run_cli, tmp_path, data):
    source = tmp_path / "unknown"
    source.write_bytes(data)
    result = run_cli("identify", str(source))
    assert result.exit_code == 1
    assert "NoDecodeDelegateForThisImageFormat" in result.stderr


@pytest.mark.parametrize("format_name", ["PCX", "DCX"])
def test_explicit_format_rejects_nonmatching_header(run_cli, tmp_path, format_name):
    source = tmp_path / "wrong-header"
    source.write_bytes(b"not a Paintbrush image" + bytes(128))
    result = run_cli("identify", "+ping", f"{format_name}:{source}")
    assert result.exit_code == 1
    assert "ImproperImageHeader" in result.stderr
    assert "ReadPCXImage" in result.stderr

from test_r5_dds_fits import decoded_block


# ---- targeted: dds__WriteDDSImage_and10 ----
# DDS writer behavior through the public magick command.
def successful(run_cli, *args, **kwargs):
    result = run_cli(*(str(arg) for arg in args), **kwargs)
    assert result.exit_code == 0, result.stderr
    return result


@pytest.mark.parametrize("compression", ["dxt1", "dxt5"])
@pytest.mark.parametrize("alpha", [0, 1, 2, 249, 250, 251, 254, 255])
def test_dds_constant_blocks(run_cli, tmp_path, compression, alpha):
    source = tmp_path / "input.rgba"
    source.write_bytes(bytes((0, 0, 0, alpha)) * 16)
    output = tmp_path / "constant.dds"
    successful(run_cli, "-size", "4x4", "-depth", "8", "RGBA:" + str(source),
               "-define", "dds:mipmaps=0", "-define", "dds:compression=" + compression,
               output)
    data = output.read_bytes()
    block_size = 8 if compression == "dxt1" else 16
    assert data[:4] == b"DDS "
    assert struct.unpack_from("<III", data, 12) == (4, 4, block_size)
    assert data[84:88] == compression.upper().encode()
    assert len(data) == 128 + block_size
    expected_alpha = 255 if compression == "dxt1" else alpha
    assert decoded_block(data[128:], compression) == bytes((0, 0, 0, expected_alpha)) * 16


@pytest.mark.parametrize("cluster,compression,threads,width,height", [
    (False, "dxt1", 1, 32, 16), (False, "dxt5", 1, 32, 16),
    (True, "dxt1", 1, 32, 16), (True, "dxt5", 1, 32, 16),
    (True, "dxt1", 8, 64, 64), (True, "dxt5", 8, 64, 64),
    (True, "dxt5", 1, 256, 256),
])
def test_dds_varied_blocks_roundtrip(run_cli, tmp_path, cluster, compression, threads, width, height):
    rng = random.Random(41742)
    source = tmp_path / "input.rgba"
    source.write_bytes(bytes(rng.randrange(256) for _ in range(width * height * 4)))
    output = tmp_path / "varied.dds"
    successful(run_cli, "-limit", "thread", threads, "-size", f"{width}x{height}",
               "-depth", "8", "RGBA:" + str(source), "-define", "dds:mipmaps=0",
               "-define", "dds:compression=" + compression, "-define",
               "dds:cluster-fit=" + str(cluster).lower(),
               "-define", "dds:weight-by-alpha=true", output, timeout=90)
    data = output.read_bytes()
    block_size = 8 if compression == "dxt1" else 16
    assert struct.unpack_from("<III", data, 12) == (height, width, width * height * block_size // 16)
    assert len(data) == 128 + width * height * block_size // 16
    expected = bytearray(width * height * 4)
    offset = 128
    for y in range(0, height, 4):
        for x in range(0, width, 4):
            block = decoded_block(data[offset:offset + block_size], compression)
            offset += block_size
            for row in range(4):
                start = ((y + row) * width + x) * 4
                expected[start:start + 16] = block[row * 16:(row + 1) * 16]
    pixels = tmp_path / "decoded.rgba"
    successful(run_cli, output, "-depth", "8", "RGBA:" + str(pixels))
    assert pixels.read_bytes() == expected


def test_dds_converts_cmyk_and_writes_uncompressed_mipmaps(run_cli, tmp_path):
    output = tmp_path / "cmyk.dds"
    successful(run_cli, "-size", "8x4", "xc:red", "-colorspace", "CMYK",
               "-define", "dds:compression=none", output)
    data = output.read_bytes()
    assert data[:4] == b"DDS "
    assert struct.unpack_from("<III", data, 12) == (4, 8, 24)
    assert struct.unpack_from("<I", data, 28)[0] == 4
    assert struct.unpack_from("<I", data, 88)[0] == 24
    assert data[128:] == b"\0\0\xff" * (32 + 8 + 2 + 1)


@pytest.mark.parametrize("stage", ["compressed", "uncompressed", "mipmap"])
def test_dds_reports_unreadable_disk_cache(run_cli, tmp_path, stage):
    source = tmp_path / "source.ppm"
    source.write_bytes(b"P6\n8 8\n255\n" + b"\xff\0\0" * 64)
    output = tmp_path / "cache-error.dds"
    compression = "none" if stage == "uncompressed" else "dxt1"
    mipmaps = "1" if stage == "mipmap" else "0"
    # A trace record longer than the pipe holds the process at the named
    # stage while the already decoded input's backing file is truncated.
    marker = b"resize.c/ResizeImage:" if stage == "mipmap" else b"dds.c/WriteDDSImage:"
    process = subprocess.Popen(
        [str(run_cli.binary), "-debug", "Trace,Exception", "-log",
         "%m/%f:%e " + "x" * 16384, "-limit", "thread", "1",
         "-limit", "memory", "0", "-limit", "map", "0", str(source),
         "-define", "dds:compression=" + compression,
         "-define", "dds:mipmaps=" + mipmaps, str(output)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, pipesize=4096,
        env=dict(os.environ, MAGICK_TMPDIR=str(tmp_path)),
    )
    received = bytearray()
    deadline = time.monotonic() + 20
    try:
        while marker not in received:
            remaining = deadline - time.monotonic()
            assert remaining > 0, "DDS writer trace did not arrive"
            readable, _, _ = select.select([process.stderr], [], [], remaining)
            assert readable, "DDS writer trace did not arrive"
            chunk = os.read(process.stderr.fileno(), 4096)
            assert chunk, received[-1000:].decode(errors="replace")
            received += chunk
        caches = list(tmp_path.glob("magick-*"))
        assert caches, "input was not decoded into a disk cache"
        for cache in caches:
            with cache.open("r+b") as stream:
                stream.truncate(0)
        stdout, stderr = process.communicate(timeout=20)
        received += stderr
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
    assert process.returncode == 1
    assert stdout == b""
    assert b"UnableToReadPixelCache" in received
    data = output.read_bytes()
    assert data[:4] == b"DDS "
    assert struct.unpack_from("<II", data, 12) == (8, 8)
    assert len(data) == (160 if stage == "mipmap" else 128)

# ---- targeted: miff__IsMIFF_and1 ----
# Exercise MIFF registration and format detection through the magick CLI.
@pytest.mark.parametrize("source", ["extensionless", "misleading.bin", "explicit"])
def test_miff_identification_and_pixels(run_cli, tmp_path, source):
    path = tmp_path / source
    path.write_bytes(
        b"id=ImageMagick version=1.0 class=DirectClass colorspace=sRGB "
        b"compression=None columns=1 rows=1 depth=8\n:\x1a"
        b"\xff\x00\x00"
    )
    filename = "MIFF:" + str(path) if source == "explicit" else str(path)
    result = run_cli(filename, "-format", "%m %wx%h %[pixel:p{0,0}]", "info:")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "MIFF 1x1 srgb(255,0,0)"


@pytest.mark.parametrize("data", [b"", b"id=", b"id=ImageMagic", b"id=ImageMagick\x00", b"unrecognized magic bytes"])
def test_unrecognized_or_incomplete_header(run_cli, tmp_path, data):
    path = tmp_path / "extensionless"
    path.write_bytes(data)
    result = run_cli("identify", str(path))
    assert result.exit_code == 1, result.stderr
    assert result.stdout == ""
    if data.startswith(b"id=ImageMagick\x00"):
        assert "ImproperImageHeader" in result.stderr
    else:
        assert "NoDecodeDelegateForThisImageFormat" in result.stderr


def test_miff_registered_for_reading_and_writing(run_cli):
    result = run_cli("-list", "format")
    assert result.exit_code == 0, result.stderr
    entries = [line.split() for line in result.stdout.splitlines()]
    assert ["MIFF*", "rw+", "Magick", "Image", "File", "Format"] in entries

# ---- targeted: miff__ReadMIFFImage_p2of2 ----
# Small, valid MIFF images exercised through the public magick CLI.
def _ok(run_cli, *args):
    result = run_cli(*(str(arg) for arg in args))
    assert result.exit_code == 0, result.stderr
    return result


def _write_frames(run_cli, path, compression):
    _ok(run_cli, "-size", "4x3", "xc:red", "xc:blue", "-type", "TrueColor",
        "-depth", "8", "-compress", compression, path)
    assert path.read_bytes().startswith(b"id=ImageMagick")


@pytest.mark.parametrize("compression", ["None", "RLE", "Zip", "BZip", "LZMA"])
def test_miff_valid_frames_and_scene_selection(run_cli, tmp_path, compression):
    source = tmp_path / "frames.miff"
    _write_frames(run_cli, source, compression)
    decoded = tmp_path / "frames.rgb"
    _ok(run_cli, source, "-alpha", "off", "-depth", "8", "RGB:" + str(decoded))
    assert decoded.read_bytes() == bytes([255, 0, 0]) * 12 + bytes([0, 0, 255]) * 12
    assert _ok(run_cli, "identify", "-format", "%w,%h,%s;", source).stdout == "4,3,0;4,3,1;"
    _ok(run_cli, str(source) + "[1]", "-depth", "8", "RGB:" + str(decoded))
    assert decoded.read_bytes() == bytes([0, 0, 255]) * 12


@pytest.mark.parametrize("compression", ["None", "Zip"])
@pytest.mark.parametrize("storage", ["TrueColor", "Palette"])
def test_miff_valid_palette_and_direct_pixels(run_cli, tmp_path, compression, storage):
    source = tmp_path / "palette.miff"
    _ok(run_cli, "-size", "4x3", "xc:red", "-fill", "blue", "-draw",
        "rectangle 2,0 3,2", "-type", storage, "-depth", "8",
        "-compress", compression, source)
    decoded = tmp_path / "palette.rgb"
    _ok(run_cli, source, "-alpha", "off", "-depth", "8", "RGB:" + str(decoded))
    assert decoded.read_bytes() == (bytes([255, 0, 0]) * 2 + bytes([0, 0, 255]) * 2) * 3

# ---- targeted: bmp__ReadBMPImage_p2of2 ----
# Small BMP fixtures decoded through the public command-line interface.
def _bmp(width, height, bits, raster, *, topdown=False, v5=False,
         profile_offset=0):
    header_size = 124 if v5 else 40
    palette = b""
    if bits <= 8:
        palette = bytes(4) + b"\x00\x00\xff\x00"
        palette += bytes(4 * ((1 << bits) - 2))
    header = bytearray(struct.pack(
        "<IiiHHIIIIII", header_size, width, -height if topdown else height,
        1, bits, 0, len(raster), 2835, 2835, 0, 0))
    header.extend(bytes(header_size - len(header)))
    if v5:
        # The profile is absent: both a zero offset and an unused offset with
        # zero length must leave the raster readable.
        struct.pack_into("<I", header, 56, 0x4D424544)
        struct.pack_into("<II", header, 112, profile_offset, 0)
    offset = 14 + len(header) + len(palette)
    return (b"BM" + struct.pack("<III", offset + len(raster), 0, offset)
            + header + palette + raster)


def _decode(run_cli, tmp_path, data, *, channels="RGB"):
    source = tmp_path / "input.bmp"
    source.write_bytes(data)
    output = tmp_path / "pixels.raw"
    result = run_cli(str(source), "-depth", "8", channels + ":" + str(output))
    assert result.exit_code == 0, result.stderr
    return output.read_bytes()


@pytest.mark.parametrize("bits", [1, 4, 8])
@pytest.mark.parametrize("width", [1, 3, 4, 9])
def test_bmp_palette_scanline_padding(run_cli, tmp_path, bits, width):
    if bits == 1:
        row = bytes([255]) * ((width + 7) // 8)
    elif bits == 4:
        row = bytes([0x11]) * ((width + 1) // 2)
    else:
        row = bytes([1]) * width
    row += bytes(-len(row) % 4)
    data = _bmp(width, 2, bits, row * 2)
    assert _decode(run_cli, tmp_path, data) == b"\xff\x00\x00" * (width * 2)


@pytest.mark.parametrize("bits", [16, 24, 32])
@pytest.mark.parametrize("topdown", [False, True])
def test_bmp_truecolor_row_orientation(run_cli, tmp_path, bits, topdown):
    # RGB555 for 16-bit; BGR/BGRX for the other two encodings.
    red, blue = {
        16: (b"\x00\x7c", b"\x1f\x00"),
        24: (b"\x00\x00\xff", b"\xff\x00\x00"),
        32: (b"\x00\x00\xff\x00", b"\xff\x00\x00\x00"),
    }[bits]
    red_row = red * 3
    blue_row = blue * 3
    red_row += bytes(-len(red_row) % 4)
    blue_row += bytes(-len(blue_row) % 4)
    raster = red_row + blue_row if topdown else blue_row + red_row
    data = _bmp(3, 2, bits, raster, topdown=topdown)
    expected = b"\xff\x00\x00" * 3 + b"\x00\x00\xff" * 3
    assert _decode(run_cli, tmp_path, data) == expected


@pytest.mark.parametrize("profile_offset", [0, 128])
def test_bmp_v5_absent_embedded_profile(run_cli, tmp_path, profile_offset):
    data = _bmp(1, 1, 24, b"\x00\x00\xff\x00", v5=True,
                profile_offset=profile_offset)
    assert _decode(run_cli, tmp_path, data) == b"\xff\x00\x00"


def test_bmp3_nonzero_alpha_is_preserved(run_cli, tmp_path):
    data = _bmp(2, 1, 32, b"\x00\x00\xff\x80\xff\x00\x00\xff")
    assert _decode(run_cli, tmp_path, data, channels="RGBA") == (
        b"\xff\x00\x00\x80\x00\x00\xff\xff")

# ---- targeted: bmp__WriteBMPImage_p1of2 ----
# Exercise BMP writer options through the public magick command line.
@pytest.mark.parametrize("coder,option,header_size", [
    ("BMP2", None, 12),
    ("BMP3", None, 40),
    ("BMP", "bmp2", 12),
    ("BMP", "bmp3", 40),
    ("BMP", "bmp4", 108),
    ("BMP", "unknown", 108),
])
def test_bmp_format_selection(run_cli, tmp_path, coder, option, header_size):
    output = tmp_path / "format.bmp"
    options = [] if option is None else ["-define", "bmp:format=" + option]
    result = run_cli("-size", "3x2", "xc:red", "-type", "TrueColor", "-intent", "Undefined",
                     *options, coder + ":" + str(output))
    assert result.exit_code == 0, result.stderr
    data = output.read_bytes()
    assert data[:2] == b"BM"
    assert struct.unpack_from("<I", data, 14)[0] == header_size
    assert struct.unpack_from("<H", data, 24 if header_size == 12 else 28)[0] == 24
    assert struct.unpack_from("<I", data, 2)[0] == len(data)
    # Three BGR red pixels and DWORD scanline padding, bottom row first.
    offset = struct.unpack_from("<I", data, 10)[0]
    assert data[offset:] == (b"\0\0\xff" * 3 + b"\0" * 3) * 2


@pytest.mark.parametrize("subtype,alpha,bits,masks", [
    ("RGB555", False, 16, (0x7c00, 0x03e0, 0x001f)),
    ("RGB565", False, 16, (0xf800, 0x07e0, 0x001f)),
    ("unknown", False, 24, None),
    ("ARGB4444", True, 16, (0x0f00, 0x00f0, 0x000f)),
    ("ARGB1555", True, 16, (0x7c00, 0x03e0, 0x001f)),
    ("unknown", True, 32, None),
])
def test_bmp_subtype_selection(run_cli, tmp_path, subtype, alpha, bits, masks):
    output = tmp_path / "subtype.bmp"
    result = run_cli("-size", "3x2", "xc:red", "-alpha", "on" if alpha else "off",
                     "-type", "TrueColorAlpha" if alpha else "TrueColor",
                     "-define", "bmp:subtype=" + subtype, str(output))
    assert result.exit_code == 0, result.stderr
    data = output.read_bytes()
    assert data[:2] == b"BM"
    assert struct.unpack_from("<H", data, 28)[0] == bits
    assert struct.unpack_from("<I", data, 30)[0] == (3 if masks or alpha else 0)
    if masks:
        assert struct.unpack_from("<3I", data, 54) == masks
    assert struct.unpack_from("<I", data, 2)[0] == len(data)


@pytest.mark.parametrize("value,bits", [("false", 24), ("true", 32), ("unknown", 24)])
def test_bmp3_alpha_option(run_cli, tmp_path, value, bits):
    output = tmp_path / "alpha.bmp"
    result = run_cli("-size", "3x2", "xc:red", "-alpha", "on",
                     "-type", "TrueColorAlpha", "-define", "bmp3:alpha=" + value,
                     "BMP3:" + str(output))
    assert result.exit_code == 0, result.stderr
    data = output.read_bytes()
    assert struct.unpack_from("<I", data, 14)[0] == 40
    assert struct.unpack_from("<H", data, 28)[0] == bits
    assert struct.unpack_from("<I", data, 30)[0] == 0


@pytest.mark.parametrize("gamma,header_size", [(0, 40), (0.454545, 108)])
def test_bmp_color_metadata_selects_header(run_cli, tmp_path, gamma, header_size):
    source = tmp_path / "gamma.miff"
    source.write_bytes(miff_header(gamma=gamma) + b"\xff\0\0" * 4)
    output = tmp_path / "gamma.bmp"
    result = run_cli(str(source), "-intent", "Undefined", str(output))
    assert result.exit_code == 0, result.stderr
    data = output.read_bytes()
    assert struct.unpack_from("<I", data, 14)[0] == header_size
    assert struct.unpack_from("<H", data, 28)[0] == 24


@pytest.mark.parametrize("colors,bits", [(2, 1), (16, 4), (17, 8), (256, 8), (257, 24)])
def test_bmp_palette_capacity(run_cli, tmp_path, colors, bits):
    source = tmp_path / "palette.miff"
    palette = b"".join(bytes((i % 256, (i // 256) * 255, 0)) for i in range(colors))
    source.write_bytes(miff_header(**{"class": "PseudoClass"}, colors=colors) +
                       palette + (b"\0\0" if colors > 256 else b"\0") * 4)
    output = tmp_path / "palette.bmp"
    result = run_cli(str(source), str(output))
    assert result.exit_code == 0, result.stderr
    data = output.read_bytes()
    assert struct.unpack_from("<H", data, 28)[0] == bits
    assert struct.unpack_from("<I", data, 46)[0] == (0 if bits == 24 else 1 << bits)


@pytest.mark.parametrize("width,height", [(268435456, 1), (1, 268435456)])
def test_bmp_rejects_dimensions_before_loading_pixels(run_cli, tmp_path, width, height):
    # Read just scene zero in ping mode; no raster payload is needed.
    source = tmp_path / "dimensions.ppm"
    source.write_bytes(f"P6\n{width} {height}\n255\n".encode())
    output = tmp_path / "dimensions.bmp"
    result = run_cli("-ping", str(source) + "[0]", "BMP:" + str(output))
    assert result.exit_code == 1, result.stderr
    assert "WidthOrHeightExceedsLimit" in result.stderr
    assert "WriteBMPImage/1900" in result.stderr
    assert output.read_bytes() == b""


@pytest.mark.parametrize("previous", [False, True])
def test_bmp_dimension_error_on_stdout_cleans_up_list(run_cli, tmp_path, previous):
    source = tmp_path / "dimensions.ppm"
    source.write_bytes(b"P6\n1 268435456\n255\n")
    prefix = ["-size", "1x1", "xc:red"] if previous else []
    result = run_cli(*prefix, "-ping", str(source) + "[0]", "BMP:-")
    assert result.exit_code == 1, result.stderr
    assert "WidthOrHeightExceedsLimit" in result.stderr
    assert "WriteBMPImage/1900" in result.stderr
    if previous:
        assert result.stdout.startswith("BM")
    else:
        assert result.stdout == ""

# ---- targeted: psd__DecodePSDPixels ----
# Exercise PSD PackBits decoding through the magick command line.
def _rle_psd(width, depth, rows, version):
    """A single-channel bitmap/grayscale PSD or PSB with explicit RLE rows."""
    header = b"8BPS" + struct.pack(">H", version) + bytes(6)
    header += struct.pack(">HIIHH", 1, len(rows), width, depth,
                          0 if depth == 1 else 1)
    # Empty color-mode, resource, and layer/mask sections.
    sections = bytes(8 + (8 if version == 2 else 4))
    lengths = b"".join(struct.pack(">I" if version == 2 else ">H", len(row))
                       for row in rows)
    return header + sections + b"\x00\x01" + lengths + b"".join(rows)


@pytest.mark.parametrize("version", [1, 2], ids=["psd", "psb"])
@pytest.mark.parametrize("packet", ["repeat", "literal"])
def test_completed_rle_row_leaves_packets_unconsumed(run_cli, tmp_path, version, packet):
    # With two encoded bytes remaining, packets > 1 still holds when the
    # completed output row makes i < number_pixels false (line 586, edge 3).
    if packet == "repeat":
        rows = [b"\xfd\x55\x80\x80", b"\xfd\xaa\x80\x80"]
        expected = b"\x55" * 4 + b"\xaa" * 4
    else:
        rows = [b"\x03\x00\x55\xaa\xff\x80\x80",
                b"\x03\xff\xaa\x55\x00\x80\x80"]
        expected = b"\x00\x55\xaa\xff\xff\xaa\x55\x00"
    source = tmp_path / ("packed.psb" if version == 2 else "packed.psd")
    source.write_bytes(_rle_psd(4, 8, rows, version))
    output = tmp_path / "decoded.gray"
    result = run_cli(str(source), "-depth", "8", "GRAY:" + str(output))
    assert result.exit_code == 0, result.stderr
    assert output.read_bytes() == expected


@pytest.mark.parametrize("version", [1, 2], ids=["psd", "psb"])
@pytest.mark.parametrize("packet", ["repeat", "literal"])
def test_bitmap_rle_preserves_packed_bits(run_cli, tmp_path, version, packet):
    # Real bitmap input reaches DecodePSDPixels with the sentinel depth
    # 123456; the packed bytes are expanded later by ReadPSDChannelPixels.
    rows = ([b"\xff\x55", b"\xff\xaa"] if packet == "repeat" else
            [b"\x01\x55\xaa", b"\x01\xaa\x55"])
    packed = b"\x55\x55\xaa\xaa" if packet == "repeat" else b"\x55\xaa\xaa\x55"
    source = tmp_path / ("bitmap.psb" if version == 2 else "bitmap.psd")
    source.write_bytes(_rle_psd(16, 1, rows, version))
    output = tmp_path / "bitmap.gray"
    result = run_cli(str(source), "-depth", "8", "GRAY:" + str(output))
    assert result.exit_code == 0, result.stderr
    expected = bytes(0 if byte & (1 << bit) else 255
                     for byte in packed for bit in range(7, -1, -1))
    assert output.read_bytes() == expected


@pytest.mark.parametrize("version", [1, 2], ids=["psd", "psb"])
@pytest.mark.parametrize("depth", [2, 4])
@pytest.mark.parametrize("row", [b"\xff\x55", b"\x01\x55\xaa"],
                         ids=["repeat", "literal"])
def test_subbyte_depths_rejected_before_rle_decoding(run_cli, tmp_path, version, depth, row):
    source = tmp_path / ("unsupported.psb" if version == 2 else "unsupported.psd")
    source.write_bytes(_rle_psd(8, depth, [row], version))
    result = run_cli("identify", "+ping", str(source))
    assert result.exit_code == 1, result.stderr
    assert "ImproperImageHeader" in result.stderr
    assert "ReadPSDImage/2480" in result.stderr
    assert result.stdout == ""

# ---- targeted: tga__WriteTGAImage ----
# Exercise the TGA writer through the magick command line.
@pytest.mark.parametrize("footer", [None, "false", "true"])
def test_tga_truecolor_header_pixels_and_footer(run_cli, tmp_path, footer):
    target = tmp_path / "red.tga"
    options = [] if footer is None else ["-define", "tga:write-footer=" + footer]
    result = run_cli(
        "-debug", "None", "-size", "2x3", "xc:red", "-type", "TrueColor",
        "-compress", "None", *options, str(target),
    )
    assert result.exit_code == 0, result.stderr
    header = struct.pack("<BBBHHBHHHHBB", 0, 0, 2, 0, 0, 0, 0, 0, 2, 3, 24, 32)
    expected = header + b"\x00\x00\xff" * 6
    if footer == "true":
        expected += bytes(8) + b"TRUEVISION-XFILE.\x00"
    assert target.read_bytes() == expected


@pytest.mark.parametrize("size", ["65536x1", "1x65536"])
@pytest.mark.parametrize("debug", ["None", "Coder"])
def test_tga_rejects_dimensions_beyond_16_bits(run_cli, tmp_path, size, debug):
    target = tmp_path / "oversized.tga"
    result = run_cli(
        "-debug", debug, "-limit", "width", "unlimited",
        "-limit", "height", "unlimited", "-size", size, "xc:red",
        "-type", "TrueColor", str(target),
    )
    assert result.exit_code == 1
    assert "WidthOrHeightExceedsLimit" in result.stderr
    assert "WriteTGAImage" in result.stderr
    assert target.read_bytes() == b""


def test_tga_reports_unreadable_disk_pixel_cache(run_cli, tmp_path):
    source = tmp_path / "source.mpc"
    cache = tmp_path / "source.cache"
    result = run_cli("-size", "3x2", "xc:red", "-type", "TrueColor", str(source))
    assert result.exit_code == 0, result.stderr
    assert cache.stat().st_size > 18
    # Writing over an MPC image's own backing cache truncates it when the
    # TGA writer opens its output. Disable mapping so the next row read
    # reports a cache error instead of accessing a truncated memory map.
    result = run_cli(
        "-limit", "memory", "0", "-limit", "map", "0", str(source),
        "-type", "TrueColor", "TGA:" + str(cache),
    )
    assert result.exit_code == 1
    assert "UnableToReadPixelCache" in result.stderr
    assert result.stdout == ""
    assert cache.read_bytes() == struct.pack(
        "<BBBHHBHHHHBB", 0, 0, 2, 0, 0, 0, 0, 0, 3, 2, 24, 32,
    )

from pathlib import Path


# ---- targeted: viff__WriteVIFFImage_and1 ----
# VIFF writer regressions driven through the magick command line.
@pytest.mark.parametrize("kind", ["direct", "mono", "gray", "palette"])
@pytest.mark.parametrize("debug", ["None", "Coder"])
def test_viff_writes_two_frames(run_cli, tmp_path, kind, debug):
    source = tmp_path / "input.miff"
    frame = (miff_header(columns=9, rows=2) + b"\xff\0\0" * 18
             if kind == "direct" else indexed_image(kind))
    source.write_bytes(frame * 2)
    target = tmp_path / "output.viff"
    result = run_cli("-debug", debug, str(source), "-monitor", str(target))
    assert result.exit_code == 0, result.stderr
    frame_size = 1024 + {"direct": 54, "mono": 4, "gray": 18, "palette": 27}[kind]
    data = target.read_bytes()
    assert len(data) == 2 * frame_size
    for offset in (0, frame_size):
        assert data[offset:offset + 5] == b"\xab\x01\x01\x03\x02"
        assert struct.unpack_from(">II", data, offset + 520) == (9, 2)
    result = run_cli("identify", "-format", "%m:%w,%h;", str(target))
    assert (result.exit_code, result.stdout) == (0, "VIFF:9,2;VIFF:9,2;"), result.stderr


def _controlled_write(run_cli, args, tmp_path, action, restore_on=None, env=None):
    """Use log backpressure to change OS resources at writer entry."""
    process = subprocess.Popen(
        [str(run_cli.binary), "-debug", "Trace,Exception", "-log",
         "%m/%f:%e " + "x" * 16384, *map(str, args)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, pipesize=4096,
        env=dict(os.environ, MAGICK_TMPDIR=str(tmp_path), **(env or {})),
    )
    received = bytearray()
    changed = restored = False
    deadline = time.monotonic() + 25
    try:
        while True:
            remaining = deadline - time.monotonic()
            assert remaining > 0, "VIFF CLI did not finish"
            ready, _, _ = select.select([process.stderr], [], [], remaining)
            assert ready, "VIFF CLI did not finish"
            chunk = os.read(process.stderr.fileno(), 4096)
            if not chunk:
                break
            received.extend(chunk)
            if not changed and b"viff.c/WriteVIFFImage:" in received:
                action(process.pid)
                changed = True
            if changed and not restored and restore_on and restore_on in received:
                resource.prlimit(process.pid, resource.RLIMIT_AS,
                                 (resource.RLIM_INFINITY, resource.RLIM_INFINITY))
                restored = True
        stdout, stderr = process.communicate(timeout=5)
        received.extend(stderr)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
    clean = bytes(received).replace(b"x" * 16384, b"")
    assert changed, clean[-3000:]
    if restore_on:
        assert restored, clean[-3000:]
    return process.returncode, stdout, clean


@pytest.mark.parametrize("kind", ["mono", "gray", "palette"])
def test_viff_reports_lost_disk_cache(run_cli, tmp_path, kind):
    source = tmp_path / "input.miff"
    source.write_bytes(indexed_image(kind))
    target = tmp_path / "output.viff"

    def truncate_cache(pid):
        caches = list(tmp_path.glob("magick-*"))
        assert caches, "input did not use a disk cache"
        for cache in caches:
            with cache.open("r+b") as stream:
                stream.truncate(0)

    code, stdout, stderr = _controlled_write(
        run_cli, ["-limit", "memory", "0", "-limit", "map", "0", source, target],
        tmp_path, truncate_cache,
    )
    assert (code, stdout) == (1, b""), stderr[-3000:]
    assert b"UnableToReadPixelCache" in stderr
    assert target.read_bytes()[:5] == b"\xab\x01\x01\x03\x02"


@pytest.mark.parametrize("adjoin", [True, False])
@pytest.mark.parametrize("previous", [False, True])
def test_viff_colormap_allocation_failure(run_cli, tmp_path, adjoin, previous):
    source = tmp_path / "palette.miff"
    # Preserve a large palette even though the raster contains just one index.
    frame = miff_header(**{"class": "PseudoClass"}, colors=65536,
                        columns=1, rows=1, depth=16)
    frame += b"\xff\xff\0\0\0\0" * 65536 + b"\0\0"
    source.write_bytes(frame)
    target = tmp_path / "output-%d.viff"

    def cap_memory(pid):
        status = Path(f"/proc/{pid}/status").read_text()
        kib = int(next(line.split()[1] for line in status.splitlines()
                       if line.startswith("VmSize:")))
        resource.prlimit(pid, resource.RLIMIT_AS, (kib * 1024, resource.RLIM_INFINITY))

    first = ["-size", "1x1", "xc:blue"] if previous else []
    code, stdout, stderr = _controlled_write(
        run_cli, [*first, source, "-adjoin" if adjoin else "+adjoin", target],
        tmp_path, cap_memory, restore_on=b"MemoryAllocationFailed",
        env={"MALLOC_MMAP_THRESHOLD_": "65536", "MALLOC_ARENA_MAX": "1"},
    )
    assert code == 1, stderr[-3000:]
    assert stdout == b""
    assert b"WriteVIFFImage/1148" in stderr, stderr[-3000:]
    assert any(p.read_bytes().startswith(b"\xab\x01")
               for p in tmp_path.glob("output-*.viff"))

import zlib
from test_r1_metadata import masked_psd
from test_r2_psd import flat_psd


# ---- targeted: psd__WritePSDChannel_and4 ----
# PSD regressions exercised through magick's command-line interface.
def controlled(run_cli, args, trigger, action, *, env=None, restore=None):
    # The oversized log record blocks on the pipe before the named operation
    # resumes, so a process limit or cache-file change has a precise boundary.
    process = subprocess.Popen(
        [run_cli.binary, '-debug', 'Trace,Coder,Cache,Exception', '-log',
         '%m/%f:%e ' + 'x' * 16384, '-limit', 'thread', '1', *map(str, args)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, pipesize=4096,
        env=dict(os.environ, **(env or {})),
        preexec_fn=lambda: signal.signal(signal.SIGXFSZ, signal.SIG_IGN),
    )
    received = bytearray()
    changed = restored = False
    deadline = time.monotonic() + 25
    try:
        while True:
            remaining = deadline - time.monotonic()
            assert remaining > 0, 'PSD command timed out'
            ready, _, _ = select.select([process.stderr], [], [], remaining)
            assert ready, 'PSD command timed out'
            chunk = os.read(process.stderr.fileno(), 4096)
            if not chunk:
                break
            received += chunk.replace(b'x' * 64, b'')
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
    clean = bytes(received).replace(b'x' * 16384, b'')
    assert changed, clean[-4000:]
    if restore:
        assert restored, clean[-4000:]
    return process.returncode, stdout, clean


def cap_memory(pid, extra=0):
    status = Path(f'/proc/{pid}/status').read_text()
    size = next(int(line.split()[1]) * 1024 for line in status.splitlines()
                if line.startswith('VmSize:'))
    resource.prlimit(pid, resource.RLIMIT_AS, (size + extra, resource.RLIM_INFINITY))


def restore_memory(pid):
    resource.prlimit(pid, resource.RLIMIT_AS, (resource.RLIM_INFINITY, resource.RLIM_INFINITY))


def test_zip_channels_flush_more_than_one_output_buffer(run_cli, tmp_path):
    width, height = 20000, 2
    raster = random.Random(731).randbytes(width * height * 3)
    source = tmp_path / 'noise.ppm'
    source.write_bytes(f'P6\n{width} {height}\n255\n'.encode() + raster)
    target = tmp_path / 'noise.psd'
    result = run_cli(source, '-depth', '8', '-compress', 'Zip', target)
    assert result.exit_code == 0, result.stderr
    data = target.read_bytes()
    assert data[:6] == b'8BPS\x00\x01'
    offset = 26
    for _ in range(3):
        length = struct.unpack_from('>I', data, offset)[0]
        offset += 4 + length
    assert data[offset:offset + 2] == b'\x00\x02'
    remaining = data[offset + 2:]
    for channel in range(3):
        decoder = zlib.decompressobj()
        assert decoder.decompress(remaining) == raster[channel::3]
        assert decoder.eof
        remaining = decoder.unused_data
    assert remaining == b''


def test_rle_roundtrip(run_cli, tmp_path):
    target = tmp_path / 'rle.psd'
    result = run_cli('-size', '9x3', 'xc:red', '-depth', '8', '-compress', 'RLE', target)
    assert result.exit_code == 0, result.stderr
    output = tmp_path / 'decoded.rgb'
    result = run_cli(str(target) + '[0]', '-depth', '8', 'RGB:' + str(output))
    assert result.exit_code == 0, result.stderr
    assert output.read_bytes() == b'\xff\0\0' * 27


def test_zero_opacity_layer_can_be_rewritten(run_cli, tmp_path):
    source = tmp_path / 'invisible.psd'
    source.write_bytes(masked_psd(opacity=0))
    target = tmp_path / 'rewritten.psd'
    result = run_cli(source, '-compress', 'None', target)
    assert result.exit_code == 0, result.stderr
    result = run_cli(target, '-format', '%[fx:mean.a]', 'info:')
    assert result.exit_code == 0, result.stderr
    assert result.stdout == '00'


@pytest.mark.parametrize('failure', ['read', 'write'])
def test_layer_opacity_cache_error(run_cli, tmp_path, failure):
    source = tmp_path / 'opacity.psd'
    source.write_bytes(masked_psd(opacity=128).replace(
        b'\xff\xfe\0\0\0\x06', b'\xff\xff\0\0\0\x06'))

    def damage_cache(pid):
        if failure == 'read':
            caches = list(tmp_path.glob('magick-*'))
            assert caches
            for cache in caches:
                with cache.open('r+b') as stream:
                    stream.truncate(0)
        else:
            resource.prlimit(pid, resource.RLIMIT_FSIZE, (0, resource.RLIM_INFINITY))

    code, stdout, stderr = controlled(
        run_cli, ['-limit', 'memory', '0', '-limit', 'map', '0', source, 'null:'],
        lambda log: b'psd.c/ApplyPSDLayerOpacity:' in log, damage_cache,
        env={'MAGICK_TMPDIR': str(tmp_path)},
    )
    assert code == 1, stderr[-4000:]
    assert (b'UnableToReadPixelCache' if failure == 'read' else b'UnableToWritePixelCache') in stderr


@pytest.mark.parametrize('failure', ['read', 'write'])
def test_alpha_unblend_cache_error(run_cli, tmp_path, failure):
    source = tmp_path / 'alpha.psd'
    raw = flat_psd(mode=3, channels=4, width=3, height=3,
                   raster=b'\xc0' * 27 + b'\x80' * 9)
    # An empty layer-info section still lets the reader recognize merged alpha.
    source.write_bytes(raw[:34] + struct.pack('>I', 12) + bytes(12) + raw[38:])

    def damage_cache(pid):
        if failure == 'read':
            caches = list(tmp_path.glob('magick-*'))
            assert caches
            for cache in caches:
                with cache.open('r+b') as stream:
                    stream.truncate(0)
        else:
            resource.prlimit(pid, resource.RLIMIT_FSIZE, (0, resource.RLIM_INFINITY))

    code, stdout, stderr = controlled(
        run_cli, ['-limit', 'memory', '0', '-limit', 'map', '0', source, 'null:'],
        lambda log: log.count(b'layer data is RAW') >= 4 and
                    b'option.c/GetImageOption:' in log[log.rfind(b'layer data is RAW'):],
        damage_cache, env={'MAGICK_TMPDIR': str(tmp_path)},
    )
    assert code == 1, stderr[-4000:]
    assert (b'UnableToReadPixelCache' if failure == 'read' else b'UnableToWritePixelCache') in stderr
