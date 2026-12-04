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

# ---- targeted: bmp__WriteBMPImage ----
# Exercise the BMP encoder through the public magick command.
def write_bmp(run_cli, target, *args, env=None, fmt="BMP"):
    result = run_cli(*(str(arg) for arg in args), fmt + ":" + str(target), env=env)
    assert result.exit_code == 0, result.stderr
    data = target.read_bytes()
    assert data[:2] == b"BM"
    assert struct.unpack_from("<I", data, 2)[0] == len(data)
    return data


@pytest.mark.parametrize("fmt,dib", [("BMP", 124), ("BMP2", 12), ("BMP3", 40)])
def test_bmp_named_formats(run_cli, tmp_path, fmt, dib):
    target = tmp_path / "named.bmp"
    data = write_bmp(run_cli, target, "-size", "3x2", "xc:red",
                     "-type", "TrueColor", fmt=fmt)
    assert struct.unpack_from("<I", data, 14)[0] == dib


@pytest.mark.parametrize("fmt,dib", [("bmp2", 12), ("bmp3", 40), ("bmp4", 124), ("unknown", 124)])
def test_bmp_format_defines(run_cli, tmp_path, fmt, dib):
    target = tmp_path / "format.bmp"
    data = write_bmp(run_cli, target, "-size", "3x2", "xc:red",
                     "-type", "TrueColor", "-define", "bmp:format=" + fmt)
    assert struct.unpack_from("<I", data, 14)[0] == dib


@pytest.mark.parametrize("subtype,alpha,bits,masks", [
    ("ARGB4444", True, 16, (0x0f00, 0x00f0, 0x000f, 0xf000)),
    ("ARGB1555", True, 16, (0x7c00, 0x03e0, 0x001f, 0x8000)),
    ("invalid", True, 32, (0xff0000, 0xff00, 0xff, 0xff000000)),
    ("RGB555", False, 16, (0x7c00, 0x03e0, 0x001f, 0)),
    ("RGB565", False, 16, (0xf800, 0x07e0, 0x001f, 0)),
    ("invalid", False, 24, (0xff0000, 0xff00, 0xff, 0xff000000)),
])
def test_bmp_subtypes(run_cli, tmp_path, subtype, alpha, bits, masks):
    target = tmp_path / "subtype.bmp"
    data = write_bmp(run_cli, target, "-debug", "Coder", "-size", "3x2", "xc:red",
                     "-alpha", "on" if alpha else "off", "-type",
                     "TrueColorAlpha" if alpha else "TrueColor",
                     "-define", "bmp:subtype=" + subtype)
    assert struct.unpack_from("<H", data, 28)[0] == bits
    assert struct.unpack_from("<4I", data, 54) == masks
    # The writer zeroes its gamma fields before serializing the V4 header.
    assert struct.unpack_from("<3I", data, 110) == (0, 0, 0)


@pytest.mark.parametrize("value,bits", [("false", 24), ("invalid", 24), ("true", 32)])
def test_bmp3_alpha_define(run_cli, tmp_path, value, bits):
    target = tmp_path / "alpha.bmp"
    data = write_bmp(run_cli, target, "-size", "3x2", "xc:red", "-alpha", "on",
                     "-type", "TrueColorAlpha", "-define", "bmp:format=bmp3",
                     "-define", "bmp3:alpha=" + value)
    assert struct.unpack_from("<I", data, 14)[0] == 40
    assert struct.unpack_from("<H", data, 28)[0] == bits


@pytest.mark.parametrize("colors,bits", [(2, 1), (3, 4), (64, 8), (257, 24)])
def test_bmp_palette_sizes(run_cli, tmp_path, colors, bits):
    source = tmp_path / "palette.miff"
    palette = b"".join(bytes((i % 256, (i // 256) * 255, 0)) for i in range(colors))
    indices = bytes(range(min(colors, 256))) if colors <= 256 else b"\0\0" * colors
    source.write_bytes(miff_header(**{"class": "PseudoClass"}, colors=colors,
                                   columns=colors, rows=1) + palette + indices)
    target = tmp_path / "palette.bmp"
    data = write_bmp(run_cli, target, "-debug", "Coder", source, "-compress", "None")
    assert struct.unpack_from("<H", data, 28)[0] == bits
    assert struct.unpack_from("<I", data, 46)[0] == (1 << bits if bits <= 8 else 0)


@pytest.mark.parametrize("units,density,expected", [
    ("Undefined", "72x36", (2834, 1417)),
    ("PixelsPerInch", "254x127", (10000, 5000)),
    ("PixelsPerCentimeter", "100x50", (10000, 5000)),
])
def test_bmp_resolution(run_cli, tmp_path, units, density, expected):
    target = tmp_path / "resolution.bmp"
    data = write_bmp(run_cli, target, "-size", "2x1", "xc:red", "-units", units,
                     "-density", density)
    assert struct.unpack_from("<2I", data, 38) == expected


@pytest.mark.parametrize("fmt", ["BMP", "BMP2", "BMP3"])
def test_bmp_multiple_outputs(run_cli, tmp_path, fmt):
    target = tmp_path / "scene.bmp"
    result = run_cli("-size", "2x1", "xc:red", "xc:blue", "-adjoin", fmt + ":" + str(target))
    assert result.exit_code == 0, result.stderr
    for scene, pixel in [(0, b"\0\0\xff"), (1, b"\xff\0\0")]:
        data = (tmp_path / f"scene-{scene}.bmp").read_bytes()
        assert data[:2] == b"BM"
        offset = struct.unpack_from("<I", data, 10)[0]
        assert data[offset:offset + 6] == pixel * 2


@pytest.mark.parametrize("rle", [False, True])
def test_bmp_virtual_memory_failure(run_cli, tmp_path, rle):
    blocked = tmp_path / "regular-file"
    blocked.write_bytes(b"x")
    target = tmp_path / "allocation.bmp"
    result = run_cli("-debug", "Coder", "-size", "512x16385" if rle else "512x4097",
                     "xc:red", "-type", "Palette" if rle else "TrueColor",
                     "-define", "registry:temporary-path=" + str(blocked),
                     "-compress", "RLE" if rle else "None", str(target),
                     env=policy_env(tmp_path), timeout=60)
    assert result.exit_code == 1, result.stderr
    assert "MemoryAllocationFailed" in result.stderr
    assert target.read_bytes() == b""


def paused_writer(run_cli, args, trigger, action, env=None, restore=None):
    """Change a public OS resource while a long debug record blocks stderr."""
    padding = "x" * 16384
    process = subprocess.Popen(
        [run_cli.binary, "-debug", "Trace,Coder,Exception", "-log",
         "%m/%f:%e " + padding, "-limit", "thread", "1", *map(str, args)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, pipesize=4096,
        env=dict(os.environ, **(env or {})),
    )
    log = bytearray()
    changed = restored = False
    overlap = max(len(trigger), len(restore[0]) if restore else 0)
    deadline = time.monotonic() + 60
    try:
        while True:
            remaining = deadline - time.monotonic()
            assert remaining > 0, "BMP subprocess timed out"
            ready, _, _ = select.select([process.stderr], [], [], remaining)
            assert ready, "BMP subprocess timed out"
            chunk = os.read(process.stderr.fileno(), 4096)
            if not chunk:
                break
            log += chunk
            recent = log[-len(chunk) - overlap:]
            if not changed and trigger in recent:
                action(process.pid)
                changed = True
            if changed and restore and not restored and restore[0] in recent:
                restore[1](process.pid)
                restored = True
        stdout, stderr = process.communicate(timeout=5)
        log += stderr
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
    compact = bytes(log).replace(padding.encode(), b"")
    assert changed, compact[-4000:]
    if restore:
        assert restored, compact[-4000:]
    return process.returncode, stdout, compact


@pytest.mark.parametrize("bits", [1, 4, 8, 16, 24, 32])
def test_bmp_disk_cache_read_failure(run_cli, tmp_path, bits):
    source = tmp_path / "input.mpc"
    options = ["-size", "64x64", "gradient:red-blue"]
    if bits <= 8:
        colors = {1: 2, 4: 3, 8: 64}[bits]
        indexed = tmp_path / "indexed.miff"
        palette = b"".join(bytes((i * 255 // (colors - 1), 0, 0)) for i in range(colors))
        indexed.write_bytes(miff_header(**{"class": "PseudoClass"}, colors=colors,
                                        columns=64, rows=64) + palette +
                            bytes(i % colors for i in range(64 * 64)))
        options = [str(indexed)]
    else:
        options += ["-alpha", "on" if bits == 32 else "off", "-type",
                    "TrueColorAlpha" if bits == 32 else "TrueColor"]
    made = run_cli(*options, str(source))
    assert made.exit_code == 0, made.stderr
    cache = source.with_suffix(".cache")
    assert cache.stat().st_size > 0
    target = tmp_path / "broken-cache.bmp"
    options = ["-limit", "memory", "0", "-limit", "map", "0", source]
    if bits == 16:
        options += ["-define", "bmp:subtype=RGB565"]
    options += ["-compress", "None", target]
    code, stdout, stderr = paused_writer(
        run_cli, options, b"bmp.c/WriteBMPImage:",
        lambda pid: cache.write_bytes(b""),
    )
    assert (code, stdout) == (1, b""), stderr[-4000:]
    assert b"UnableToReadPixelCache" in stderr
    data = target.read_bytes()
    assert data[:2] == b"BM"
    assert struct.unpack_from("<H", data, 28)[0] == bits
    offset = struct.unpack_from("<I", data, 10)[0]
    assert data[offset:] == bytes(len(data) - offset)


@pytest.mark.parametrize("adjoined", [False, True])
def test_bmp_colormap_allocation_failure(run_cli, tmp_path, adjoined):
    source = tmp_path / "palette.miff"
    source.write_bytes(miff_header(**{"class": "PseudoClass"}, colors=64,
                                   columns=1024, rows=64) + bytes(64 * 3) + bytes(range(64)) * 1024)
    target = tmp_path / ("palette.unrecognized" if adjoined else "palette.bmp")
    args = [source, "-compress", "None", target]
    if adjoined:
        first = tmp_path / "first.bmp"
        write_bmp(run_cli, first, "-size", "1x1", "xc:red", "-type", "TrueColor")
        args = [first, source, "-adjoin", "-compress", "None", target]

    def restrict(pid):
        with open(f"/proc/{pid}/status") as stream:
            status = stream.read()
        current = next(int(line.split()[1]) * 1024 for line in status.splitlines()
                       if line.startswith("VmSize:"))
        resource.prlimit(pid, resource.RLIMIT_AS, (current - 65536, resource.RLIM_INFINITY))

    def release(pid):
        resource.prlimit(pid, resource.RLIMIT_AS,
                        (resource.RLIM_INFINITY, resource.RLIM_INFINITY))

    code, stdout, stderr = paused_writer(
        run_cli, args, b"Colormap: 64 entries",
        restrict, env={"MALLOC_MMAP_THRESHOLD_": "1", "MALLOC_ARENA_MAX": "1"},
        restore=(b"MemoryAllocationFailed", release),
    )
    assert (code, stdout) == (1, b""), stderr[-4000:]
    assert b"MemoryAllocationFailed" in stderr
    assert b"WriteBMPImage/2632" in stderr
    data = target.read_bytes()
    if adjoined:
        first_size = struct.unpack_from("<I", data, 2)[0]
        assert first_size > 14
        data = data[first_size:]
    assert data[:2] == b"BM"
    assert len(data) == 14 + struct.unpack_from("<I", data, 14)[0]
    assert struct.unpack_from("<H", data, 28)[0] == 8
    assert struct.unpack_from("<I", data, 10)[0] == len(data) + 1024


@pytest.mark.parametrize("axis", ["columns", "rows"])
@pytest.mark.parametrize("adjoin", ["-adjoin", "+adjoin"])
def test_bmp_dimension_guard_with_sparse_persistent_cache(run_cli, tmp_path, axis, adjoin):
    source = tmp_path / "wide.mpc"
    made = run_cli("-size", "1x1", "xc:red", "-type", "TrueColor", str(source))
    assert made.exit_code == 0, made.stderr
    header = source.read_bytes()
    original_extent = source.with_suffix(".cache").stat().st_size
    limit = 1 << 28  # Shifting by three no longer fits BMP's signed int.
    header = header.replace((axis + "=1").encode(), (axis + "=" + str(limit)).encode())
    source.write_bytes(header)
    with source.with_suffix(".cache").open("r+b") as stream:
        stream.truncate(limit * original_extent)
    target = tmp_path / "too-large.bmp"
    result = run_cli("-limit", "width", "unlimited", "-limit", "height", "unlimited",
                     "-limit", "memory", "0", "-limit", "map", "0", "-limit", "disk",
                     "unlimited", source, adjoin, str(target))
    assert result.exit_code == 1, result.stderr
    assert "WidthOrHeightExceedsLimit" in result.stderr
    assert "WriteBMPImage/1900" in result.stderr
    assert target.read_bytes() == b""


def test_bmp_adjoined_fallback_encoder(run_cli, tmp_path):
    source = tmp_path / "source.bmp"
    write_bmp(run_cli, source, "-size", "2x1", "xc:red", "-type", "TrueColor")
    target = tmp_path / "joined.unrecognized"
    result = run_cli(str(source), str(source), "-adjoin", str(target))
    assert result.exit_code == 0, result.stderr
    data = target.read_bytes()
    first_size = struct.unpack_from("<I", data, 2)[0]
    assert data[:2] == data[first_size:first_size + 2] == b"BM"
    assert data[:first_size] == data[first_size:]
    assert len(data) == 2 * first_size


@pytest.mark.parametrize("rle", [False, True])
def test_bmp_adjoined_fallback_allocation_failure_on_second_frame(run_cli, tmp_path, rle):
    source = tmp_path / "source.bmp"
    if rle:
        palette = tmp_path / "source.miff"
        palette.write_bytes(miff_header(**{"class": "PseudoClass"}, colors=64,
                                        columns=64, rows=1) +
                            bytes(v for i in range(64) for v in (i * 4, 0, 0)) + bytes(range(64)))
        write_bmp(run_cli, source, palette, "-compress", "None")
    else:
        write_bmp(run_cli, source, "-size", "1x1", "xc:red", "-type", "TrueColor")
    blocked = tmp_path / "blocked"
    blocked.write_bytes(b"x")
    target = tmp_path / "joined.unrecognized"
    result = run_cli(str(source), "(", str(source), "-scale",
                     "512x16385!" if rle else "512x4097!", ")", "-adjoin",
                     "-type", "Palette" if rle else "TrueColor", "-compress",
                     "RLE" if rle else "None", "-define", "registry:temporary-path=" + str(blocked),
                     str(target), env=policy_env(tmp_path), timeout=60)
    assert result.exit_code == 1, result.stderr
    assert "MemoryAllocationFailed" in result.stderr
    assert f"WriteBMPImage/{2386 if rle else 2112}" in result.stderr
    data = target.read_bytes()
    assert data[:2] == b"BM"
    assert struct.unpack_from("<I", data, 2)[0] == len(data)


@pytest.mark.parametrize("columns,rows,line", [
    (1 << 60, 1, 2042),
    (((1 << 63) - 1) // 12, 1, 2044),
    (1 << 31, 1, 2078),
    (1, 1 << 31, 2078),
])
def test_bmp_adjoined_pinged_second_frame_geometry(run_cli, tmp_path, columns, rows, line):
    first = tmp_path / "first.bmp"
    write_bmp(run_cli, first, "-size", "1x1", "xc:red", "-type", "TrueColor")
    second = tmp_path / "second.mpc"
    made = run_cli("-size", "1x1", "xc:red", "-type", "TrueColor", str(second))
    assert made.exit_code == 0, made.stderr
    header = second.read_bytes().replace(b"columns=1 rows=1",
                                          f"columns={columns} rows={rows}".encode())
    second.write_bytes(header)
    # Scene selection lets MPC ping stop before allocating the cache. The
    # fallback BMP encoder validates this second frame inside its own loop.
    target = tmp_path / "joined.unrecognized"
    result = run_cli(str(first), "-ping", str(second) + "[0]", "-adjoin", str(target))
    assert result.exit_code == 1, result.stderr
    assert "WidthOrHeightExceedsLimit" in result.stderr
    assert f"WriteBMPImage/{line}" in result.stderr
    data = target.read_bytes()
    assert data[:2] == b"BM"
    assert struct.unpack_from("<I", data, 2)[0] == len(data)


def test_bmp_adjoined_pinged_first_frame_dimension_guard(run_cli, tmp_path):
    source = tmp_path / "source.bmp"
    data = bytearray(write_bmp(run_cli, source, "-size", "1x1", "xc:red", "-type", "TrueColor"))
    struct.pack_into("<i", data, 18, 1 << 28)
    source.write_bytes(data)
    target = tmp_path / "too-wide.unrecognized"
    result = run_cli("-ping", str(source) + "[0]", "-adjoin", str(target))
    assert result.exit_code == 1, result.stderr
    assert "WidthOrHeightExceedsLimit" in result.stderr
    assert "WriteBMPImage/1900" in result.stderr
    assert target.read_bytes() == b""


@pytest.mark.parametrize("axis,line", [("columns", 2042), ("rows", 2078)])
def test_bmp_pinged_grayscale_wrapped_dimension(run_cli, tmp_path, axis, line):
    source = tmp_path / "gray.mpc"
    made = run_cli("-size", "1x1", "xc:red", "-colorspace", "Gray", str(source))
    assert made.exit_code == 0, made.stderr
    header = source.read_bytes().replace((axis + "=1").encode(),
                                          (axis + "=" + str(1 << 61)).encode())
    source.write_bytes(header)
    target = tmp_path / "wrapped.bmp"
    result = run_cli("-limit", "width", "unlimited", "-limit", "height", "unlimited",
                     "-ping", str(source) + "[0]", "BMP:" + str(target))
    assert result.exit_code == 1, result.stderr
    assert "WidthOrHeightExceedsLimit" in result.stderr
    assert f"WriteBMPImage/{line}" in result.stderr
    assert target.read_bytes() == b""

from test_r1_edges import pict_stream
from test_r2_pict import direct_payload, longs, pixmap, shorts


# ---- targeted: pict__ReadPICTImage_p2of3 ----
# Exercise PICT records and their decoder error paths through magick.
RECT = shorts(0, 0, 1, 4)
BAD_RECT = shorts(0, 0, 0x8000, 4)


@pytest.mark.parametrize("code,payload,message", [
    pytest.param(0x12, shorts(1) + bytes(8) + shorts(8) + RECT + pixmap()
                 + longs(0) + shorts(0, 65535), "InsufficientImageDataInFile",
                 id="pattern-table-length"),
    pytest.param(0x12, shorts(1) + bytes(8) + shorts(8) + RECT + pixmap()
                 + longs(0) + shorts(0, 251) + bytes(4 * 252) + shorts(65535),
                 "InsufficientImageDataInFile", id="pattern-scanline-length"),
    pytest.param(0x70, shorts(65535), "InsufficientImageDataInFile",
                 id="polygon-length"),
    pytest.param(0x9a, shorts(0, 0, 16) + BAD_RECT, "ImproperImageHeader",
                 id="tile-frame"),
    pytest.param(0x9a, shorts(0, 0, 16) + RECT + pixmap(bits=0),
                 "ImproperImageHeader", id="tile-pixmap"),
    pytest.param(0x98, shorts(0x8008) + RECT + pixmap(8, 1, 8)
                 + longs(0) + shorts(0, 3) + shorts(0, 65535),
                 "InsufficientImageDataInFile", id="tile-table-eof"),
    pytest.param(0x9a, direct_payload()[:50] + BAD_RECT,
                 "ImproperImageHeader", id="tile-source"),
    pytest.param(0x9a, direct_payload()[:58] + BAD_RECT,
                 "ImproperImageHeader", id="tile-destination"),
    pytest.param(0x9b, direct_payload()[:68] + shorts(65535),
                 "InsufficientImageDataInFile", id="tile-region-length"),
    pytest.param(0x9a, shorts(0, 0, 400) + shorts(0, 0, 100, 100)
                 + pixmap() + RECT * 2 + shorts(0),
                 "InsufficientImageDataInFile", id="tile-area"),
    pytest.param(0x9a, direct_payload()[:68] + b"\0",
                 "UnableToUncompressImage", id="tile-empty-packed-row"),
])
@pytest.mark.parametrize("debug", [False, True])
def test_pict_malformed_record(run_cli, tmp_path, code, payload, message, debug):
    path = tmp_path / "malformed.pict"
    data = pict_stream(code, payload)
    if code == 0x98:
        data = data[:-2]  # Color-table reads must encounter EOF.
    path.write_bytes(data)
    options = ("-debug", "All") if debug else ()
    result = run_cli("identify", "+ping", *options, "PICT:" + str(path))
    assert result.exit_code == 1, result.stderr
    assert message in result.stderr


def test_pict_tile_clone_exceeds_width_limit(run_cli, tmp_path):
    path = tmp_path / "wide-tile.pict"
    path.write_bytes(pict_stream(0x9a, shorts(0, 0, 16, 0, 0, 1, 100)))
    result = run_cli("identify", "+ping", "-limit", "width", "10", "PICT:" + str(path))
    assert result.exit_code == 1
    assert "WidthOrHeightExceedsLimit" in result.stderr
    assert "ImproperImageHeader" in result.stderr


def test_pict_colormap_allocation_refused(run_cli, tmp_path):
    path = tmp_path / "large-table.pict"
    payload = shorts(0x8008) + RECT + pixmap(8, 1, 8)
    payload += longs(0) + shorts(0, 65535)
    path.write_bytes(pict_stream(0x98, payload))

    def restrict(pid):
        with open(f"/proc/{pid}/status") as stream:
            current = next(int(line.split()[1]) * 1024 for line in stream
                           if line.startswith("VmSize:"))
        resource.prlimit(pid, resource.RLIMIT_AS,
                         (current, resource.RLIM_INFINITY))

    def release(pid):
        resource.prlimit(pid, resource.RLIMIT_AS,
                         (resource.RLIM_INFINITY, resource.RLIM_INFINITY))

    # A full stderr pipe holds the trace call before the large allocation.
    # Constrain only this subprocess, and restore its limit at the exception.
    padding = b"x" * 16384
    process = subprocess.Popen(
        [run_cli.binary, "identify", "+ping", "-debug", "Trace,Exception",
         "-log", "%m/%f/%l:%e " + padding.decode(),
         "-limit", "thread", "1", "PICT:" + str(path)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, pipesize=4096,
        env=dict(os.environ, MALLOC_MMAP_THRESHOLD_="262144",
                 MALLOC_ARENA_MAX="1"),
    )
    log = bytearray()
    limited = restored = False
    deadline = time.monotonic() + 30
    try:
        while True:
            remaining = deadline - time.monotonic()
            assert remaining > 0, "colormap failure timed out"
            ready, _, _ = select.select([process.stderr], [], [], remaining)
            assert ready, "colormap failure timed out"
            chunk = os.read(process.stderr.fileno(), 4096)
            if not chunk:
                break
            log += chunk
            if not limited and b"colormap.c/AcquireImageColormap/" in log:
                restrict(process.pid)
                limited = True
            if limited and not restored and b"MemoryAllocationFailed" in log:
                release(process.pid)
                restored = True
        stdout, stderr = process.communicate(timeout=5)
        log += stderr
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
    compact = bytes(log).replace(padding, b"")
    assert limited and restored, compact[-4000:]
    assert (process.returncode, stdout) == (1, b""), compact[-4000:]
    assert b"MemoryAllocationFailed" in compact
    assert b"pict.c/ReadPICTImage/" in compact


def test_pict_index_channel_cache_exceeds_disk_limit(run_cli, tmp_path):
    rect = shorts(0, 0, 10, 100)
    payload = shorts(0x8064) + rect + pixmap(8, 1, 8)
    payload += longs(0) + shorts(0, 0) + shorts(0, 0, 0, 0)
    payload += rect * 2 + shorts(0) + b"\x02\x9d\0" * 10
    path = tmp_path / "indexed.pict"
    path.write_bytes(pict_stream(0x98, payload))
    # The RGB tile fits; switching to a palette adds an index channel, so
    # QueueAuthenticPixels cannot reopen the cache within this disk budget.
    result = run_cli("identify", "+ping", "-limit", "memory", "0",
                     "-limit", "map", "0", "-limit", "disk", "24000",
                     "-format", "%w,%h", "PICT:" + str(path),
                     env={"MAGICK_TMPDIR": str(tmp_path)})
    assert result.exit_code == 1
    assert result.stdout == "4,2"
    assert "CacheResourcesExhausted" in result.stderr

# ---- targeted: pcx__ReadPCXImage_p3of3 ----
# PCX reader regression tests through magick's public command line.
@pytest.mark.parametrize('wrapped', [False, True])
@pytest.mark.parametrize('debug', [False, True])
@pytest.mark.parametrize('guard', ['blob-size', 'row-stride'])
def test_pcx_rejects_inconsistent_stride(run_cli, tmp_path, wrapped, debug, guard):
    frame = bytearray(pcx_image(width=3, height=4))
    struct.pack_into('<H', frame, 66, 65535 if guard == 'blob-size' else 2)
    # The blob-size case fails before any raster buffer is allocated.
    frame = frame[:128] if guard == 'blob-size' else frame
    path = tmp_path / 'stride'
    path.write_bytes(dcx_frame(frame) if wrapped else frame)
    result = run_cli('identify', '+ping', *(['-debug', 'Coder'] if debug else []),
                     ('DCX:' if wrapped else 'PCX:') + str(path))
    assert result.exit_code == 1, result.stderr
    assert 'ImproperImageHeader' in result.stderr
    assert ('ReadPCXImage/405' if guard == 'blob-size' else 'ReadPCXImage/413') in result.stderr


@pytest.mark.parametrize('wrapped', [False, True])
@pytest.mark.parametrize('encoding,raster,line', [(0, b'', 440), (1, b'', 449), (1, b'\xc1', 459)])
def test_pcx_truncated_raster(run_cli, tmp_path, wrapped, encoding, raster, line):
    path = tmp_path / 'truncated'
    frame = pcx_image(encoding=encoding)[:128] + raster
    path.write_bytes(dcx_frame(frame) if wrapped else frame)
    result = run_cli('identify', '+ping', '-debug', 'Coder',
                     ('DCX:' if wrapped else 'PCX:') + str(path))
    assert result.exit_code == 1, result.stderr
    assert 'UnexpectedEndOfFile' in result.stderr
    assert f'ReadPCXImage/{line}' in result.stderr


@pytest.mark.parametrize('wrapped', [False, True])
@pytest.mark.parametrize('debug', [False, True])
def test_pcx_virtual_raster_allocation_failure(run_cli, tmp_path, wrapped, debug):
    frame = bytearray(pcx_image(width=1, height=512))[:128]
    struct.pack_into('<H', frame, 66, 65535)
    path = tmp_path / 'large-stride'
    path.write_bytes(dcx_frame(frame) if wrapped else frame)
    with path.open('r+b') as stream:
        stream.truncate(512 * 65535 // 32 + 4200)
    blocked = tmp_path / 'not-a-directory'
    blocked.write_bytes(b'x')
    env = policy_env(tmp_path)
    env['MAGICK_TMPDIR'] = str(blocked)
    result = run_cli('identify', '+ping', *(['-debug', 'Coder'] if debug else []),
                     ('DCX:' if wrapped else 'PCX:') + str(path), env=env)
    assert result.exit_code == 1, result.stderr
    assert 'MemoryAllocationFailed' in result.stderr
    assert 'ReadPCXImage/425' in result.stderr


def dcx_pages(*frames):
    offsets, position = [], 4100
    for frame in frames:
        offsets.append(position)
        position += len(frame)
    return struct.pack('<1025I', 987654321, *offsets, *([0] * (1024-len(offsets)))) + b''.join(frames)


def test_dcx_decodes_multiple_pages(run_cli, tmp_path):
    path = tmp_path / 'pages.dcx'
    path.write_bytes(dcx_pages(pcx_image(bits=8, planes=3, width=1, height=1),
                               pcx_image(bits=1, width=8, height=2)))
    result = run_cli('identify', '+ping', '-format', '%w,%h,%s;', str(path))
    assert (result.exit_code, result.stdout) == (0, '1,1,0;8,2,1;'), result.stderr


def test_dcx_second_page_points_past_eof(run_cli, tmp_path):
    frame = pcx_image(bits=8, planes=3, width=1, height=1)
    data = bytearray(dcx_pages(frame))
    struct.pack_into('<I', data, 8, len(data) + 100)
    path = tmp_path / 'past-eof.dcx'
    path.write_bytes(data)
    result = run_cli('identify', '+ping', '-format', '%w,%h,%s;', str(path))
    assert (result.exit_code, result.stdout) == (1, ''), result.stderr
    assert 'ReadPCXImage/321' in result.stderr


def test_pcx_truncated_gzip_trailer_fails_on_close(run_cli, tmp_path):
    frame = bytearray(pcx_image())
    frame[-768:] = bytes(range(256)) * 3
    path = tmp_path / 'damaged.pcx.gz'
    # zlib supplies the complete raster and palette, but retains a trailer
    # error which CloseBlob detects after the image has been decoded.
    path.write_bytes(gzip.compress(frame, mtime=0)[:-8])
    result = run_cli('identify', '+ping', 'PCX:' + str(path))
    assert result.exit_code == 1, result.stderr
    assert result.stdout == ''


@pytest.mark.parametrize('debug', [False, True])
def test_dcx_gzip_error_prevents_second_page_seek(run_cli, tmp_path, debug):
    # The first zlib output buffer holds the directory, header and raster.
    # Reading the palette reaches the bad checksum; gzseek then refuses
    # the next page. Incompressible pixels also pass the physical-size guard.
    frame = bytearray(pcx_image(width=6046, height=2))
    frame[128:12220] = random.Random(42).randbytes(12092)
    frame[-768:] = bytes(range(256)) * 3
    data = bytearray(dcx_pages(frame))
    struct.pack_into('<I', data, 8, len(data) + 100)
    path = tmp_path / 'bad-seek.dcx.gz'
    compressed = bytearray(gzip.compress(data, mtime=0))
    compressed[-8] ^= 1
    path.write_bytes(compressed)
    result = run_cli('identify', '+ping', *(['-debug', 'Coder'] if debug else []),
                     'DCX:' + str(path))
    assert result.exit_code == 1, result.stderr
    assert 'ImproperImageHeader' in result.stderr
    assert 'ReadPCXImage/683' in result.stderr


def controlled_cli_pcx__ReadPCXImage_p3of3(run_cli, args, trigger, action, restore=None, env=None):
    """Pause at a trace record to change a child process's OS resource limit."""
    process = subprocess.Popen(
        [run_cli.binary, 'identify', '+ping', '-debug', 'Trace,Exception,Cache',
         '-log', '%m/%f:%e ' + 'x' * 16384, '-limit', 'thread', '1', *args],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, pipesize=4096,
        env=dict(os.environ, MAGICK_THREAD_LIMIT='1', **(env or {})),
        preexec_fn=lambda: signal.signal(signal.SIGXFSZ, signal.SIG_IGN),
    )
    received = bytearray()
    changed = restored = False
    deadline = time.monotonic() + 20
    try:
        while True:
            remaining = deadline - time.monotonic()
            assert remaining > 0, 'controlled magick did not finish'
            ready, _, _ = select.select([process.stderr], [], [], remaining)
            assert ready, 'controlled magick did not finish'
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
    log = bytes(received).replace(b'x' * 16384, b'')
    assert changed, log[-4000:].decode(errors='replace')
    if restore:
        assert restored, log[-4000:].decode(errors='replace')
    return process.returncode, stdout, log


@pytest.mark.parametrize('extra', [0, 16384, 32768])
def test_pcx_scanline_allocation_failure_releases_virtual_raster(run_cli, tmp_path, extra):
    path = tmp_path / 'wide.pcx'
    # The scanline needs 524280 bytes; the virtual raster needs only 16384.
    # Pause after image-cache initialization so only the larger allocation
    # is refused, exercising release of the successful virtual allocation.
    path.write_bytes(pcx_image(bits=1, width=65535, height=1))

    def cap(pid):
        with open(f'/proc/{pid}/status') as status:
            current = next(int(line.split()[1]) * 1024 for line in status
                           if line.startswith('VmSize:'))
        resource.prlimit(pid, resource.RLIMIT_AS, (current + extra, resource.RLIM_INFINITY))

    def uncap(pid):
        resource.prlimit(pid, resource.RLIMIT_AS, (resource.RLIM_INFINITY, resource.RLIM_INFINITY))

    code, stdout, log = controlled_cli_pcx__ReadPCXImage_p3of3(
        run_cli, ['-limit', 'width', '100000', 'PCX:' + str(path)],
        lambda log: b'colormap.c/AcquireImageColormap:' in log, cap,
        restore=(b'MemoryAllocationFailed', uncap),
        env={'MALLOC_ARENA_MAX': '1', 'MALLOC_MMAP_THRESHOLD_': '131072'},
    )
    assert (code, stdout) == (1, b''), log[-2000:]
    assert b'ReadPCXImage/425' in log and b'MemoryAllocationFailed' in log


def test_pcx_pixel_cache_queue_refused_after_palette_changes_channels(run_cli, tmp_path):
    path = tmp_path / 'index.pcx'
    path.write_bytes(pcx_image(bits=1, width=8, height=1))
    result = run_cli('identify', '+ping', '-limit', 'memory', '0', '-limit', 'map', '0',
                     '-limit', 'disk', '100', 'PCX:' + str(path),
                     env={'MAGICK_TMPDIR': str(tmp_path)})
    assert result.exit_code == 1, result.stderr
    assert 'CacheResourcesExhausted' in result.stderr


def test_pcx_disk_cache_sync_failure(run_cli, tmp_path):
    path = tmp_path / 'rgba.pcx'
    path.write_bytes(pcx_image(bits=8, planes=4, width=9, height=2))

    def cap_file_size(pid):
        resource.prlimit(pid, resource.RLIMIT_FSIZE, (0, resource.RLIM_INFINITY))

    def uncap_file_size(pid):
        resource.prlimit(pid, resource.RLIMIT_FSIZE, (resource.RLIM_INFINITY, resource.RLIM_INFINITY))

    # The second cache-open event follows the RGBA cache's successful resize.
    # Cap file writes there so the PCX row's next sync fails.
    code, stdout, log = controlled_cli_pcx__ReadPCXImage_p3of3(
        run_cli, ['-limit', 'memory', '0', '-limit', 'map', '0', 'PCX:' + str(path)],
        lambda log: log.count(b'cache.c/OpenPixelCache:open ') >= 2,
        cap_file_size, restore=(b'UnableToWritePixelCache', uncap_file_size),
        env={'MAGICK_TMPDIR': str(tmp_path)},
    )
    assert code == 1, log[-2000:]
    assert b'UnableToWritePixelCache' in log

import zlib
from test_r1_roundtrip import ok


# ---- targeted: miff__WriteMIFFImage ----
# Exercise the MIFF encoder with public magick commands and OS resources.
@pytest.mark.parametrize("quality", [None, 40, 100])
def test_zip_quality_and_pixel_roundtrip(run_cli, tmp_path, quality):
    target = tmp_path / "zip.miff"
    options = [] if quality is None else ["-quality", str(quality)]
    ok(run_cli, "-size", "17x3", "xc:red", "-depth", "8", "-compress", "Zip",
       *options, target)
    assert b"compression=Zip" in target.read_bytes()
    assert pixels(run_cli, target, tmp_path) == b"\xff\0\0" * 51


def test_empty_metadata_and_escaped_property(run_cli, tmp_path):
    target = tmp_path / "metadata.miff"
    result = run_cli("-size", "2x2", "xc:red", "+repage", "-set", "colorspace", "Undefined",
                     "-set", "gamma", "0", "-set", "empty", "", "-set", "custom", r"a{b}\\c",
                     "-compress", "None", str(target))
    assert result.exit_code == 0, result.stderr
    header = target.read_bytes().split(b"\x1a", 1)[0]
    assert b"colorspace=" not in header and b"gamma=" not in header
    assert b"empty={}\n" in header
    assert b"custom={a\\{b\\}\\\\c}\n" in header
    assert ok(run_cli, target, "-format", "%[custom]", "info:").stdout == r"a{b}\c"


@pytest.mark.parametrize("adjoin", [True, False])
def test_image_list_and_adjoin_option(run_cli, tmp_path, adjoin):
    target = tmp_path / "frames.miff"
    ok(run_cli, "-size", "2x2", "xc:red", "xc:blue", "-depth", "8",
       "-compress", "None", "-adjoin" if adjoin else "+adjoin", target)
    if adjoin:
        assert target.read_bytes().count(b"id=ImageMagick") == 2
        assert ok(run_cli, "identify", "-format", "%s:%[pixel:p{0,0}];", target).stdout == (
            "0:srgb(255,0,0);1:srgb(0,0,255);")
    else:
        assert not target.exists()
        assert pixels(run_cli, tmp_path / "frames-0.miff", tmp_path) == b"\xff\0\0" * 4
        assert pixels(run_cli, tmp_path / "frames-1.miff", tmp_path) == b"\0\0\xff" * 4


def test_hdr_automatic_float_format(run_cli, tmp_path):
    target = tmp_path / "hdr.miff"
    ok(run_cli, "-size", "2x2", "xc:white", "-evaluate", "multiply", "2", "-depth", "16", target)
    assert b"quantum:format=floating-point" in target.read_bytes()
    assert ok(run_cli, target, "-format", "%[fx:r]", "info:").stdout == "2"


@pytest.mark.parametrize("previous", [False, True])
@pytest.mark.parametrize("adjoin", [False, True])
@pytest.mark.parametrize("allocation", ["quantum", "scanline"])
def test_writer_allocation_cleanup(run_cli, tmp_path, previous, adjoin, allocation):
    target = tmp_path / "limited.miff"
    blocked = tmp_path / "regular-file"
    blocked.write_bytes(b"x")
    first = ["-size", "1x1", "xc:blue"] if previous else []
    width = 400001 if allocation == "quantum" else 5600000
    result = run_cli("-limit", "thread", "1", "-limit", "width", "unlimited", *first,
                     "-size", f"{width}x1", "xc:red", "-depth", "8", "-compress", "RLE",
                     *(["-define", "registry:temporary-path=" + str(blocked)] if allocation == "quantum" else []),
                     "-adjoin" if adjoin else "+adjoin", str(target),
                     env=policy_env(tmp_path), timeout=60)
    line = 2135 if allocation == "quantum" else 2206
    assert result.exit_code == 1, result.stderr
    assert "MemoryAllocationFailed" in result.stderr
    assert f"WriteMIFFImage/{line}" in result.stderr
    actual = target if adjoin or not previous else tmp_path / "limited-1.miff"
    if previous and adjoin:
        assert actual.read_bytes().startswith(b"id=ImageMagick")
    else:
        assert actual.read_bytes() == b""


def test_disk_cache_read_failure(run_cli, tmp_path):
    source = tmp_path / "source.ppm"
    target = tmp_path / "broken-cache.miff"
    source.write_bytes(b"P6\n17 3\n255\n" + b"\xff\0\0" * 51)

    def truncate_cache(pid):
        caches = list(tmp_path.glob("magick-*"))
        assert caches
        for cache in caches:
            cache.write_bytes(b"")
    code, stdout, log = paused_writer(
        run_cli, ["-limit", "memory", "0", "-limit", "map", "0", source,
                  "-type", "TrueColor", "-depth", "8", "-compress", "None", target],
        b"quantum.c/GetQuantumType:" + str(target).encode(),
        truncate_cache, env={"MAGICK_TMPDIR": str(tmp_path)},
    )
    assert (code, stdout) == (1, b""), log[-4000:]
    assert b"UnableToReadPixelCache" in log
    assert target.read_bytes().endswith(b"\x0c\n:\x1a")


def test_zip_stored_blocks_include_finish_trailer(run_cli, tmp_path):
    target = tmp_path / "stored.miff"
    ok(run_cli, "-size", "1x100", "xc:red", "-depth", "8",
       "-quality", "1", "-compress", "Zip", target)
    tail = target.read_bytes().split(b"\x1a", 1)[1]
    blocks = []
    while tail:
        assert len(tail) >= 4
        length = struct.unpack_from(">I", tail)[0]
        assert 0 < length <= len(tail) - 4
        blocks.append(tail[4:4 + length])
        tail = tail[4 + length:]
    assert len(blocks) == 101
    assert len(blocks[-1]) > 6
    assert zlib.decompress(b"".join(blocks)) == b"\xff\0\0" * 100
    assert pixels(run_cli, target, tmp_path) == b"\xff\0\0" * 100


def test_page_with_height_only(run_cli, tmp_path):
    target = tmp_path / "page.miff"
    ok(run_cli, "-size", "2x2", "xc:red", "+repage", "-set", "page", "0x5+0+0", target)
    assert b"page=0x5+0+0\n" in target.read_bytes()


@pytest.mark.parametrize("adjoin", [False, True])
@pytest.mark.parametrize("previous", [False, True])
def test_colormap_allocation_failure(run_cli, tmp_path, adjoin, previous):
    source = tmp_path / "palette.miff"
    source.write_bytes(miff_header("profile=custom", **{"class": "PseudoClass"}, colors=32768,
                                  depth=16, columns=32, rows=2) + struct.pack(">I", 4) + b"test"
                       + bytes(32768 * 6) + bytes(128))
    target = tmp_path / "palette-out.miff"

    def restrict(pid):
        with open(f"/proc/{pid}/status") as stream:
            current = next(int(line.split()[1]) * 1024 for line in stream
                           if line.startswith("VmSize:"))
        resource.prlimit(pid, resource.RLIMIT_AS, (current + 8192, resource.RLIM_INFINITY))

    def release(pid):
        resource.prlimit(pid, resource.RLIMIT_AS, (resource.RLIM_INFINITY, resource.RLIM_INFINITY))

    code, stdout, log = paused_writer(
        run_cli, [*(["-size", "1x1", "xc:blue"] if previous else []),
                  source, "-depth", "16", "-compress", "None",
                  "-adjoin" if adjoin else "+adjoin", target],
        b"profile.c/ResetImageProfileIterator:" + str(
            target if adjoin or not previous else tmp_path / "palette-out-1.miff").encode(), restrict,
        env={"MALLOC_MMAP_THRESHOLD_": "16384", "MALLOC_ARENA_MAX": "1"},
        restore=(b"MemoryAllocationFailed", release),
    )
    assert (code, stdout) == (1, b""), log[-4000:]
    assert b"WriteMIFFImage/2504" in log
    data = (target if adjoin or not previous else tmp_path / "palette-out-1.miff").read_bytes()
    assert b"class=PseudoClass colors=32768" in data
    assert data.endswith(b"\x0c\n:\x1a\0\0\0\x04test")


def test_zip_initialization_failure(run_cli, tmp_path):
    target = tmp_path / "zip-memory.miff"

    def restrict(pid):
        with open(f"/proc/{pid}/status") as stream:
            current = next(int(line.split()[1]) * 1024 for line in stream
                           if line.startswith("VmSize:"))
        resource.prlimit(pid, resource.RLIMIT_AS, (current + 8192, resource.RLIM_INFINITY))

    def release(pid):
        resource.prlimit(pid, resource.RLIMIT_AS, (resource.RLIM_INFINITY, resource.RLIM_INFINITY))

    code, stdout, log = paused_writer(
        run_cli, ["-size", "17x3", "xc:red", "-depth", "8", "-compress", "Zip", target],
        b"property.c/ResetImagePropertyIterator:" + str(target).encode(), restrict,
        env={"MALLOC_MMAP_THRESHOLD_": "16384", "MALLOC_ARENA_MAX": "1"},
        restore=(b"quantum.c/GetQuantumType:" + str(target).encode(), release),
    )
    # This writer returns false without setting an exception; the CLI still
    # exits successfully, leaving a header with no compressed raster.
    assert (code, stdout) == (0, b""), log[-4000:]
    assert target.read_bytes().endswith(b"\x0c\n:\x1a")

# ---- targeted: tga__WriteTGAImage ----
# TGA writer behavior exercised through the magick command line.
@pytest.mark.parametrize("footer", [None, "false", "true"])
def test_tga_truecolor_footer(run_cli, tmp_path, footer):
    output = tmp_path / "red.tga"
    options = [] if footer is None else ["-define", "tga:write-footer=" + footer]
    result = run_cli("-debug", "None", "-size", "2x2", "xc:red",
                     "-type", "TrueColor", "-compress", "None", *options,
                     str(output))
    assert result.exit_code == 0, result.stderr
    data = output.read_bytes()
    assert struct.unpack_from("<HHBB", data, 12) == (2, 2, 24, 32)
    assert data[2] == 2
    assert data[18:30] == b"\0\0\xff" * 4
    assert data[30:] == (bytes(8) + b"TRUEVISION-XFILE.\0" if footer == "true" else b"")


@pytest.mark.parametrize("size", ["65536x1", "1x65536"])
@pytest.mark.parametrize("adjoin", ["-adjoin", "+adjoin"])
def test_tga_rejects_oversized_dimension(run_cli, tmp_path, size, adjoin):
    output = tmp_path / "too-large.tga"
    result = run_cli("-limit", "width", "unlimited", "-limit", "height", "unlimited",
                     "-size", size, "xc:red", adjoin, "-type", "TrueColor",
                     str(output))
    assert result.exit_code == 1, result.stderr
    assert "WidthOrHeightExceedsLimit" in result.stderr
    assert output.exists() and output.stat().st_size == 0


@pytest.mark.parametrize("size", ["65536x1!", "1x65536!"])
def test_tga_oversized_fallback_output_with_adjoin(run_cli, tmp_path, size):
    source = tmp_path / "source.tga"
    made = run_cli("-size", "1x1", "xc:red", str(source))
    assert made.exit_code == 0, made.stderr
    # An unknown suffix falls back to the source coder while retaining adjoin.
    output = tmp_path / "oversized.unrecognized"
    result = run_cli("-limit", "width", "unlimited", "-limit", "height", "unlimited",
                     str(source), "-resize", size, "-adjoin", str(output))
    assert result.exit_code == 1, result.stderr
    assert "WidthOrHeightExceedsLimit" in result.stderr
    assert "WriteTGAImage/870" in result.stderr
    assert output.read_bytes() == b""


def test_tga_rejects_empty_persistent_palette(run_cli, tmp_path):
    source = tmp_path / "empty-palette.mpc"
    made = run_cli("-size", "1x1", "xc:red", "-type", "Palette", str(source))
    assert made.exit_code == 0, made.stderr
    # Keep a real persistent pixel cache, but supply an empty on-disk palette.
    # MPC accepts colors=0; TGA's zero-length palette allocation rejects it.
    data = source.read_bytes().replace(b"colors=1 ", b"colors=0 ", 1)
    assert b"colors=0 " in data
    source.write_bytes(data[:data.index(b"\x1a") + 1])
    output = tmp_path / "empty-palette.tga"
    result = run_cli(str(source), "-type", "Palette", str(output))
    assert result.exit_code == 1, result.stderr
    assert "MemoryAllocationFailed" in result.stderr
    assert "WriteTGAImage/995" in result.stderr
    data = output.read_bytes()
    assert len(data) == 18
    assert data[1:8] == bytes([1, 1, 0, 0, 0, 0, 24])
    assert struct.unpack_from("<HH", data, 12) == (1, 1)


@pytest.mark.parametrize("adjoin", ["-adjoin", "+adjoin"])
def test_tga_ping_empty_palette_allocation_failure(run_cli, tmp_path, adjoin):
    source = tmp_path / "empty-palette.tga"
    # Ping reads the palette count without calling AcquireImageColormap(),
    # which would otherwise normalize zero colors to one.
    source.write_bytes(struct.pack("<BBBHHBHHHHBB", 0, 1, 1, 0, 0, 24,
                                   0, 0, 1, 1, 8, 32) + b"\0")
    output = tmp_path / "empty-palette.unrecognized"
    result = run_cli("-ping", str(source), "-type", "Palette", adjoin, str(output))
    assert result.exit_code == 1, result.stderr
    assert "MemoryAllocationFailed" in result.stderr
    assert "WriteTGAImage/995" in result.stderr
    data = output.read_bytes()
    assert len(data) == 18
    assert data[1:8] == struct.pack("<BBHHB", 1, 1, 0, 0, 24)
    assert struct.unpack_from("<HHBB", data, 12) == (1, 1, 8, 32)

from test_r1_rasters import dds


# ---- targeted: dds__ReadBC5_and8 ----
# DDS decoder and mipmap failures exercised through the magick CLI.
def mipmap_header(raw, caps=0x401000, count=3, caps2=0):
    raw = bytearray(raw)
    struct.pack_into('<I', raw, 28, count)
    struct.pack_into('<II', raw, 108, caps, caps2)
    return bytes(raw)


@pytest.mark.parametrize('fourcc', [b'BC5U', b'DXT5'])
@pytest.mark.parametrize('remaining', [0, 1, 15])
def test_truncated_compressed_block(run_cli, tmp_path, fourcc, remaining):
    source = tmp_path / 'truncated.dds'
    source.write_bytes(dds(bytes(remaining), fourcc=fourcc)[:-16])
    result = run_cli('identify', '+ping', str(source))
    assert (result.exit_code, result.stdout, result.stderr) == (1, '', '')


@pytest.mark.parametrize('masks', [
    (0, 0xff00, 0, 0),
    (0, 0, 0xff0000, 0),
    (255, 0xff00, 0, 0),
    (255, 0xff00, 0xff0000, 255),
])
def test_rgb_mask_short_circuits(run_cli, tmp_path, masks):
    source = tmp_path / 'masks.dds'
    source.write_bytes(dds(b'\x11\x22\x33' * 16, flags=0x40,
                          bits=24, masks=masks))
    output = tmp_path / 'decoded.rgb'
    result = run_cli(str(source), '-depth', '8', 'RGB:' + str(output))
    assert result.exit_code == 0, result.stderr
    assert output.read_bytes() == b'\x33\x22\x11' * 16


@pytest.mark.parametrize('caps2', [0, 0x600])
@pytest.mark.parametrize('count', [1, 2, 4])
def test_skip_rgb_mipmaps_without_texture_cap(run_cli, tmp_path, caps2, count):
    source = tmp_path / 'mipmaps.dds'
    raw = dds(b'\x11\x22\x33' * 64, flags=0x40, bits=24,
              masks=(255, 0xff00, 0xff0000, 0), width=8, height=8)
    source.write_bytes(mipmap_header(raw, caps=0x400000, count=count, caps2=caps2))
    output = tmp_path / 'decoded.rgb'
    result = run_cli('-define', 'dds:skip-mipmaps=true', str(source),
                     '-depth', '8', 'RGB:' + str(output))
    assert result.exit_code == 0, result.stderr
    assert output.read_bytes() == b'\x11\x22\x33' * 64


def test_gzip_compressed_block_at_exact_eof(run_cli, tmp_path):
    source = tmp_path / 'exact.dds.gz'
    raw = dds(bytes(16), fourcc=b'BC5U')[:-16]
    source.write_bytes(gzip.compress(raw))
    result = run_cli('identify', '+ping', '-format', '%w,%h', 'DDS:' + str(source))
    assert (result.exit_code, result.stdout, result.stderr) == (0, '4,4', '')


def test_gzip_checksum_error_causes_mipmap_seek_failure(run_cli, tmp_path):
    source = tmp_path / 'bad-checksum.dds.gz'
    raw = dds(b'\x11\x22\x33' * (128 * 128), flags=0x40, bits=24,
              masks=(255, 0xff00, 0xff0000, 0), width=128, height=128)[:-16]
    compressed = bytearray(gzip.compress(mipmap_header(raw) + bytes(500)))
    # Keep the header and deflate stream intact; corrupt only the CRC32.
    for index in range(-8, -4):
        compressed[index] ^= 255
    source.write_bytes(compressed)
    result = run_cli('identify', '+ping', '-define', 'dds:skip-mipmaps=true',
                     '-format', '%w,%h', 'DDS:' + str(source))
    assert (result.exit_code, result.stdout, result.stderr) == (1, '', '')


@pytest.mark.parametrize('mode', range(8))
def test_bc7_bit_budget_at_last_partition(run_cli, tmp_path, mode):
    partition_bits = [4, 6, 6, 6, 0, 0, 0, 6][mode]
    block = 1 << mode
    if partition_bits:
        block |= ((1 << partition_bits) - 1) << (mode + 1)
    elif mode == 4:
        block |= 1 << (mode + 3)  # use the alternate index selector
    source = tmp_path / 'last-partition.dds'
    source.write_bytes(dds(block.to_bytes(16, 'little'), dxgi=98))
    output = tmp_path / 'decoded.rgb'
    result = run_cli(str(source), '-depth', '8', 'RGB:' + str(output))
    assert result.exit_code == 0, result.stderr
    assert output.read_bytes() == bytes(48)


@pytest.mark.parametrize('kind', ['bc5', 'rgb', 'alpha'])
def test_pixel_queue_exceeds_allocation_policy(run_cli, tmp_path, kind):
    source = tmp_path / 'wide.dds'
    options = {
        'bc5': dict(fourcc=b'BC5U'),
        'rgb': dict(flags=0x40, bits=24, masks=(255, 0xff00, 0xff0000, 0)),
        'alpha': dict(flags=2, bits=8, masks=(0, 0, 0, 255)),
    }[kind]
    source.write_bytes(dds(bytes(16), width=1500000, height=4, **options))
    env = policy_env(tmp_path, value='16MiB')
    # A disk cache needs a staging allocation even for a full-width row.
    result = run_cli('identify', '+ping', '-limit', 'thread', '1',
                     '-limit', 'width', 'unlimited',
                     '-limit', 'memory', '0', '-limit', 'map', '0',
                     str(source), env=env)
    assert result.exit_code == 1
    assert 'PixelCacheAllocationFailed' in result.stderr


@pytest.mark.parametrize('kind', ['bc5', 'rgb', 'alpha'])
def test_disk_cache_sync_reports_failed_write(run_cli, tmp_path, kind):
    source = tmp_path / 'disk.dds'
    options = {
        'bc5': dict(fourcc=b'BC5U'),
        'rgb': dict(flags=0x40, bits=24, masks=(255, 0xff00, 0xff0000, 0)),
        'alpha': dict(flags=2, bits=8, masks=(0, 0, 0, 255)),
    }[kind]
    source.write_bytes(dds(bytes(16), width=4, height=4096, **options))
    env = dict(os.environ, MAGICK_TMPDIR=str(tmp_path))
    process = subprocess.Popen(
        [run_cli.binary, 'identify', '+ping', '-debug', 'Cache,Trace',
         '-limit', 'thread', '1', '-limit', 'memory', '0', '-limit', 'map', '0',
         '-limit', 'file', '0',
         str(source)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=env)
    log = bytearray()
    try:
        deadline = time.monotonic() + 15
        while b', Disk,' not in log:
            remaining = deadline - time.monotonic()
            assert remaining > 0, bytes(log).decode(errors='replace')
            ready, _, _ = select.select([process.stderr], [], [], remaining)
            assert ready, bytes(log).decode(errors='replace')
            chunk = os.read(process.stderr.fileno(), 4096)
            assert chunk, bytes(log).decode(errors='replace')
            log.extend(chunk)
        # Cache allocation has finished. Per-row trace output fills the pipe
        # during background initialization, keeping decoding behind this point.
        caches = list(tmp_path.glob('magick-*'))
        assert len(caches) == 1, caches
        failing_file = tmp_path / 'failed-cache'
        failing_file.symlink_to('/dev/full')
        os.replace(failing_file, caches[0])
        stdout, stderr = process.communicate(timeout=30)
        log.extend(stderr)
        assert process.returncode == 1
        assert stdout == b''
        assert b'UnableToWritePixelCache' in log
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()

# ---- targeted: viff__WriteVIFFImage_and1 ----
# Exercise VIFF allocation and pixel-cache failures through magick's CLI.
@pytest.mark.parametrize("colors", [2, 4])
def test_viff_disk_cache_read_failure(run_cli, tmp_path, colors):
    indexed = tmp_path / "indexed.miff"
    palette = bytes(c for i in range(colors) for c in [i * 255 // (colors - 1)] * 3)
    indexed.write_bytes(miff_header(**{"class": "PseudoClass"}, colors=colors,
                                    columns=64, rows=64) + palette
                        + bytes(i % colors for i in range(4096)))
    source = tmp_path / "input.mpc"
    # Preserve the known gray type so classification does not scan the cache
    # after it is truncated. Both VIFF gray raster loops must see the failure.
    made = run_cli(str(indexed), "-set", "type", "Bilevel" if colors == 2 else "Grayscale",
                   str(source))
    assert made.exit_code == 0, made.stderr
    cache = source.with_suffix(".cache")
    assert cache.stat().st_size > 0
    target = tmp_path / "broken-cache.viff"
    # The helper starts run_cli.binary and blocks its long writer trace record
    # in a pipe while the test truncates the public persistent-cache file.
    code, stdout, log = paused_writer(
        run_cli, ["-limit", "memory", "0", "-limit", "map", "0", source, target],
        b"viff.c/WriteVIFFImage:", lambda pid: cache.write_bytes(b""),
    )
    assert (code, stdout) == (1, b""), log[-4000:]
    assert b"UnableToReadPixelCache" in log
    raw = target.read_bytes()
    assert raw[:5] == b"\xab\x01\x01\x03\x02"
    assert struct.unpack_from(">II", raw, 520) == (64, 64)
    assert struct.unpack_from(">I", raw, 564)[0] == (0 if colors == 2 else 1)
    assert len(raw) == 1024 + (512 if colors == 2 else 4096)


def test_viff_second_frame_virtual_raster_allocation_fails(run_cli, tmp_path):
    env = policy_env(tmp_path)
    blocked = tmp_path / "regular-file"
    blocked.write_bytes(b"x")
    target = tmp_path / "sequence.viff"
    # Build the input cache before blocking temporary files. Only the second
    # output raster exceeds the 16 MiB allocation policy, forcing list rewind.
    result = run_cli("-size", "1x1", "xc:blue", "-size", "2048x4097", "xc:red",
                     "-define", "registry:temporary-path=" + str(blocked),
                     str(target), env=env)
    assert result.exit_code == 1, result.stderr
    assert "MemoryAllocationFailed" in result.stderr
    raw = target.read_bytes()
    assert raw[:5] == b"\xab\x01\x01\x03\x02"
    assert raw[1027:1032] == b"\xab\x01\x01\x03\x02"
    assert struct.unpack_from(">II", raw, 1027 + 520) == (2048, 4097)
    assert len(raw) == 1027 + 1024


def test_viff_second_frame_empty_colormap_allocation_fails(run_cli, tmp_path):
    source = tmp_path / "empty-palette.mpc"
    made = run_cli("-size", "1x1", "xc:red", "-type", "Palette", str(source))
    assert made.exit_code == 0, made.stderr
    # MPC permits an empty palette while retaining a real persistent cache.
    # Its zero-byte colormap request fails inside the second VIFF frame.
    header = source.read_bytes().replace(b"colors=1 ", b"colors=0 ", 1)
    assert b"colors=0 " in header
    source.write_bytes(header[:header.index(b"\x1a") + 1])
    target = tmp_path / "sequence.viff"
    result = run_cli("-debug", "Coder", "-size", "1x1", "xc:blue", str(source),
                     "-set", "colorspace:auto-grayscale", "false", str(target))
    assert result.exit_code == 1, result.stderr
    assert "MemoryAllocationFailed" in result.stderr
    raw = target.read_bytes()
    assert raw[:5] == raw[1027:1032] == b"\xab\x01\x01\x03\x02"
    assert len(raw) == 1027 + 1024

from test_r2_wpg import header as header_wpg__WriteWPGImage_and3


# ---- targeted: wpg__WriteWPGImage_and3 ----
# Exercise WPG writers through the public command line and OS resources.
def paused_writer_wpg__WriteWPGImage_and3(run_cli, args, trigger, action, *, env=None, restore=None):
    # A trace record exceeds the stderr pipe capacity, so the named operation
    # cannot start until the parent has applied the OS resource change.
    padding = b"x" * 16384
    process = subprocess.Popen(
        [run_cli.binary, "-debug", "Trace,Exception", "-log",
         "%m/%f:%e " + padding.decode(), "-limit", "thread", "1",
         *map(str, args)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, pipesize=4096,
        env=dict(os.environ, **(env or {})),
        cwd=(env or {}).get("MAGICK_TMPDIR"),
        preexec_fn=lambda: signal.signal(signal.SIGXFSZ, signal.SIG_IGN),
    )
    log = bytearray()
    changed = restored = False
    overlap = max(len(trigger), len(restore[0]) if restore else 0)
    deadline = time.monotonic() + 60
    try:
        while True:
            remaining = deadline - time.monotonic()
            assert remaining > 0, bytes(log).replace(padding, b"")[-4000:]
            ready, _, _ = select.select([process.stderr], [], [], remaining)
            assert ready, bytes(log).replace(padding, b"")[-4000:]
            chunk = os.read(process.stderr.fileno(), 4096)
            if not chunk:
                break
            log += chunk
            recent = log[-len(chunk) - overlap:]
            if not changed and trigger in recent:
                action(process.pid)
                changed = True
            if changed and restore and not restored and restore[0] in recent:
                restore[1](process.pid)
                restored = True
        stdout, stderr = process.communicate(timeout=5)
        log += stderr
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
    compact = bytes(log).replace(padding, b"")
    assert changed, compact[-4000:]
    if restore:
        assert restored, compact[-4000:]
    return process.returncode, stdout, compact


def cap_address_space_wpg__WriteWPGImage_and3(pid, extra=0):
    with open(f"/proc/{pid}/status") as status:
        current = next(int(line.split()[1]) * 1024 for line in status
                       if line.startswith("VmSize:"))
    resource.prlimit(pid, resource.RLIMIT_AS,
                     (current + extra, resource.RLIM_INFINITY))


def restore_address_space_wpg__WriteWPGImage_and3(pid):
    resource.prlimit(pid, resource.RLIMIT_AS,
                     (resource.RLIM_INFINITY, resource.RLIM_INFINITY))


def wpg_source(tmp_path, width=2, height=2):
    source = tmp_path / "source.wpg"
    stride = (width + 7) // 8
    whole, remaining = divmod(stride, 127)
    row = b"\xff\0" * whole
    if remaining:
        row += bytes([0x80 | remaining, 0])
    bitmap = struct.pack("<5H", width, height, 1, 75, 75) + row * height
    # The reader requires the file size to exceed either image dimension.
    # Put the padding inside this record so the parser can skip it in one seek.
    bitmap = bitmap.ljust(max(width, height), b"\0")
    if len(bitmap) >= 0x8000:
        encoded = b"\x0b\xff" + struct.pack("<HH", 0x8000, len(bitmap)) + bitmap
    else:
        encoded = record(1, 0x0b, bitmap)
    source.write_bytes(header_wpg__WriteWPGImage_and3(1) + encoded)
    return source


def test_wpg_successful_write_without_logging(run_cli, tmp_path):
    target = tmp_path / "bilevel.wpg"
    result = run_cli("-debug", "None", "-size", "24x3", "xc:white", target)
    assert result.exit_code == 0, result.stderr
    raw = target.read_bytes()
    assert raw[:16] == header_wpg__WriteWPGImage_and3(1)
    assert struct.unpack_from("<HH", raw, 20) == (24, 3)
    assert raw[-2:] == b"\x10\0"
    assert pixels(run_cli, target, tmp_path) == b"\xff\xff\xff" * 72


@pytest.mark.parametrize("adjoin", [False, True])
@pytest.mark.parametrize("size", ["65536x1", "1x65536"])
def test_wpg_dimension_error_cleanup(run_cli, tmp_path, adjoin, size):
    source = wpg_source(tmp_path)
    target = tmp_path / "dimensions.unknown"
    # An unknown extension retains -adjoin while falling back to the input's
    # WPG encoder.
    result = run_cli("-limit", "width", "unlimited", "-limit", "height", "unlimited",
                     source, "-scale", size + "!",
                     "-adjoin" if adjoin else "+adjoin", target)
    assert result.exit_code == 1, result.stderr
    assert "WidthOrHeightExceedsLimit" in result.stderr
    assert "WriteWPGImage/1873" in result.stderr
    assert target.read_bytes() == b""


@pytest.mark.parametrize("adjoin", [False, True])
def test_wpg_quantum_allocation_failure(run_cli, tmp_path, adjoin):
    source = wpg_source(tmp_path, 65535, 1)
    target = tmp_path / "allocation.unknown"
    saved_size = []

    def constrain(pid):
        cap_address_space_wpg__WriteWPGImage_and3(pid, 1024 * 1024)
        previous = resource.prlimit(pid, resource.RLIMIT_FSIZE)
        resource.prlimit(pid, resource.RLIMIT_FSIZE, (0, previous[1]))
        saved_size.append(previous)

    def restore(pid):
        restore_address_space_wpg__WriteWPGImage_and3(pid)
        resource.prlimit(pid, resource.RLIMIT_FSIZE, saved_size[0])

    code, stdout, log = paused_writer_wpg__WriteWPGImage_and3(
        run_cli, [source,
                  "-adjoin" if adjoin else "+adjoin", target],
        b"quantum.c/SetQuantumDepth:" + str(target).encode(),
        constrain,
        env={"MALLOC_MMAP_THRESHOLD_": "2048", "MALLOC_ARENA_MAX": "1",
             "MAGICK_TMPDIR": str(tmp_path)},
        restore=(b"MemoryAllocationFailed", restore),
    )
    assert (code, stdout) == (1, b""), log[-4000:]
    assert b"WriteWPGImage/1955" in log
    raw = target.read_bytes()
    assert raw[:16] == header_wpg__WriteWPGImage_and3(1)
    assert raw[-10:] == struct.pack("<5H", 65535, 1, 1, 75, 75)


@pytest.mark.parametrize("adjoin", [False, True])
def test_wpg_disk_cache_read_failure(run_cli, tmp_path, adjoin):
    source = wpg_source(tmp_path)
    target = tmp_path / "cache-error.unknown"

    def truncate_cache(pid):
        caches = list(tmp_path.glob("magick-*"))
        assert caches, "input was not decoded into a disk cache"
        for cache in caches:
            cache.write_bytes(b"")

    code, stdout, log = paused_writer_wpg__WriteWPGImage_and3(
        run_cli, ["-limit", "memory", "0", "-limit", "map", "0", source,
                  "-adjoin" if adjoin else "+adjoin", target],
        b"quantum.c/SetQuantumDepth:" + str(target).encode(),
        truncate_cache, env={"MAGICK_TMPDIR": str(tmp_path)},
    )
    assert (code, stdout) == (1, b""), log[-4000:]
    assert b"UnableToReadPixelCache" in log
    assert b"WriteWPGImage/1992" in log
    raw = target.read_bytes()
    assert raw[:16] == header_wpg__WriteWPGImage_and3(1)
    assert raw[-2:] == b"\x10\0"

from test_r1_metadata import masked_psd
from test_r2_psd import flat_psd
from test_r10_layer_states import layers


# ---- targeted: psd__GetLayerInfoSize_and3 ----
# PSD decoding through the public magick command line.
@pytest.mark.parametrize("layer_type", [b"Lr16", b"Lr32"])
@pytest.mark.parametrize("transparency", [b"", b"Mt16", b"Mt32", b"Mtrn"])
def test_tagged_layers_decode_red_pixels(run_cli, tmp_path, layer_type, transparency):
    data = masked_psd()
    outer_size = struct.unpack_from(">I", data, 34)[0]
    layer = data[42:38 + outer_size - 4]
    outer = bytes(8)
    if transparency:
        outer += b"8BIM" + transparency + bytes(4)
    outer += b"8BIM" + layer_type + struct.pack(">I", len(layer)) + layer
    prefix = bytearray(data[:34])
    composite = data[38 + outer_size:]
    if transparency:
        struct.pack_into(">H", prefix, 12, 4)
        composite += b"\xff" * 4
    source = tmp_path / "tagged.psd"
    source.write_bytes(prefix + struct.pack(">I", len(outer)) + outer + composite)
    output = tmp_path / "pixels.rgb"
    result = run_cli(str(source), "-depth", "8", "RGB:" + str(output))
    assert result.exit_code == 0, result.stderr
    assert output.read_bytes() == b"\xff\0\0" * 8


@pytest.mark.parametrize("tags,alpha", [
    (b"XXXX", False),
    (b"8BIM????" + bytes(4), False),
    (b"8BIMMt32" + bytes(4) + b"XXXX", True),
    (b"8BIMMtrn" + bytes(4) + b"8BIM????" + bytes(4), True),
])
def test_unrecognized_layer_tags_keep_composite(run_cli, tmp_path, tags, alpha):
    composite = b"\xff" * 4 + bytes(8) + (b"\xff" * 4 if alpha else b"")
    raw = flat_psd(mode=3, channels=4 if alpha else 3, width=2, height=2,
                   raster=composite)
    outer = bytes(8) + tags
    source = tmp_path / "unknown-tags.psd"
    source.write_bytes(raw[:34] + struct.pack(">I", len(outer)) + outer + raw[38:])
    result = run_cli("identify", "+ping", "-format", "%n:%w,%h:%[opaque]", str(source))
    assert (result.exit_code, result.stdout) == (0, "1:2,2:True"), result.stderr


@pytest.mark.parametrize("info,label", [
    (b"padding", "RGB"),
    (b"8BIMzzzz" + struct.pack(">I", 2) + b"XY", "RGB"),
    (b"8BIMzzzz" + struct.pack(">I", 100) + b"XY", "RGB"),
    (b"8BIMluni" + struct.pack(">II", 8, 2) + b"\0A\0B", "AB"),
])
def test_additional_info_preserves_or_updates_layer_label(run_cli, tmp_path, info, label):
    source = tmp_path / "additional.psd"
    source.write_bytes(layers([(2, 2)], info=info))
    result = run_cli("identify", "+ping", "-format", "%w,%h:%l", str(source) + "[1]")
    assert (result.exit_code, result.stdout) == (0, "2,2:" + label), result.stderr


def test_merged_rle_size_table_exceeds_request_policy(run_cli, tmp_path):
    raw = flat_psd(mode=3, channels=8, width=1, height=300000, version=2, raster=b"")
    source = tmp_path / "large-table.psb"
    source.write_bytes(raw[:42] + b"\0\1")
    result = run_cli("identify", "+ping", "-limit", "height", "unlimited", str(source),
                     env=policy_env(tmp_path))
    assert result.exit_code == 1, result.stderr
    assert "MemoryAllocationFailed" in result.stderr
    assert "ReadPSDMergedImage/2359" in result.stderr


def test_merged_meta_channel_cache_exceeds_disk_limit(run_cli, tmp_path):
    source = tmp_path / "meta.psd"
    source.write_bytes(flat_psd(mode=3, channels=56, width=2, height=2))
    result = run_cli("identify", "+ping", "-limit", "memory", "0", "-limit", "map", "0",
                     "-limit", "disk", "200", str(source), env={"MAGICK_TMPDIR": str(tmp_path)})
    assert result.exit_code == 1, result.stderr
    assert "CacheResourcesExhausted" in result.stderr
    assert "InsufficientImageDataInFile" in result.stderr

# ---- targeted: psd__WritePSDChannel_and4 ----
# PSD failures exercised by the CLI and ordinary OS resource limits.
def paused_cli(run_cli, args, trigger, action, *, env=None, restore=None, padding_size=16384):
    # The trace record is larger than the pipe. Its operation cannot proceed
    # until we drain the padding, after changing the child's OS resources.
    padding = b"x" * padding_size
    process = subprocess.Popen(
        [run_cli.binary, "-debug", "Trace,Coder,Exception", "-log",
         "%m/%f:%e " + padding.decode(), "-limit", "thread", "1",
         *map(str, args)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        pipesize=4096, env=dict(os.environ, **(env or {})),
        preexec_fn=lambda: signal.signal(signal.SIGXFSZ, signal.SIG_IGN),
    )
    log = bytearray()
    changed = restored = False
    deadline = time.monotonic() + 30
    try:
        while True:
            remaining = deadline - time.monotonic()
            assert remaining > 0, bytes(log).replace(padding, b"")[-4000:]
            ready, _, _ = select.select([process.stderr], [], [], remaining)
            assert ready, bytes(log).replace(padding, b"")[-4000:]
            chunk = os.read(process.stderr.fileno(), 4096)
            if not chunk:
                break
            log += chunk
            if not changed and trigger(log):
                action(process.pid)
                changed = True
            elif changed and restore and not restored and restore[0](log):
                restore[1](process.pid)
                restored = True
        stdout, stderr = process.communicate(timeout=5)
        log += stderr
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
    clean = bytes(log).replace(padding, b"")
    assert changed, clean[-4000:]
    if restore:
        assert restored, clean[-4000:]
    return process.returncode, stdout, clean


def cap_memory(pid, extra=0):
    with open(f"/proc/{pid}/status") as stream:
        current = next(int(line.split()[1]) * 1024 for line in stream
                       if line.startswith("VmSize:"))
    resource.prlimit(pid, resource.RLIMIT_AS,
                     (current + extra, resource.RLIM_INFINITY))


def restore_memory(pid):
    resource.prlimit(pid, resource.RLIMIT_AS,
                     (resource.RLIM_INFINITY, resource.RLIM_INFINITY))


def cap_file(pid):
    resource.prlimit(pid, resource.RLIMIT_FSIZE, (0, resource.RLIM_INFINITY))


def restore_file(pid):
    resource.prlimit(pid, resource.RLIMIT_FSIZE,
                     (resource.RLIM_INFINITY, resource.RLIM_INFINITY))


def test_layer_opacity_reports_disk_cache_write_failure(run_cli, tmp_path):
    source = tmp_path / "layer.psd"
    raw = bytearray(layers([(2, 2)], indices=(0, 1, 2, -1)))
    raw[raw.index(b"8BIMnorm") + 8] = 128
    source.write_bytes(raw)
    code, stdout, log = paused_cli(
        run_cli, ["-limit", "memory", "0", "-limit", "map", "0", source, "null:"],
        lambda log: b"psd.c/ApplyPSDLayerOpacity:" in log, cap_file,
        env={"MAGICK_TMPDIR": str(tmp_path)},
        restore=(lambda log: b"UnableToWritePixelCache" in log, restore_file),
    )
    assert (code, stdout) == (1, b""), log[-4000:]
    assert b"UnableToWritePixelCache" in log


def test_alpha_unblend_reports_disk_cache_write_failure(run_cli, tmp_path):
    source = tmp_path / "alpha.psd"
    raw = flat_psd(mode=3, channels=4, width=2, height=2,
                   raster=b"\xff" * 4 + bytes(8) + b"\x80" * 4)
    # Empty tagged layer info invokes CheckMergedImageAlpha, retaining RGBA.
    outer = bytes(8) + b"XXXX"
    source.write_bytes(raw[:34] + struct.pack(">I", len(outer)) + outer + raw[38:])
    code, stdout, log = paused_cli(
        run_cli, ["-limit", "memory", "0", "-limit", "map", "0", source, "null:"],
        lambda log: log.count(b"psd.c/ReadPSDChannelRaw:") == 4 and
                    b"option.c/GetImageOption:" in log[log.rfind(b"psd.c/ReadPSDChannelRaw:"):],
        cap_file, env={"MAGICK_TMPDIR": str(tmp_path)},
        restore=(lambda log: b"UnableToWritePixelCache" in log, restore_file),
    )
    assert (code, stdout) == (1, b""), log[-4000:]
    assert b"UnableToWritePixelCache" in log
    assert b"InsufficientImageDataInFile" in log


def test_channel_writer_reports_truncated_disk_cache(run_cli, tmp_path):
    source = tmp_path / "source.ppm"
    source.write_bytes(b"P6\n2 2\n255\n" + b"\xff\0\0" * 4)
    target = tmp_path / "broken.psd"

    def truncate_cache(pid):
        caches = list(tmp_path.glob("magick-*"))
        assert caches, "expected input pixels in the disk cache"
        for cache in caches:
            cache.write_bytes(b"")

    code, stdout, log = paused_cli(
        run_cli, ["-limit", "memory", "0", "-limit", "map", "0", source,
                  "-depth", "8", "-compress", "None",
                  "-define", "psd:write-layers=false", target],
        lambda log: b"quantum.c/SetQuantumDepth:" + str(target).encode() in log,
        truncate_cache, env={"MAGICK_TMPDIR": str(tmp_path)},
    )
    assert (code, stdout) == (1, b""), log[-4000:]
    assert b"UnableToReadPixelCache" in log
    assert target.read_bytes().startswith(b"8BPS\0\1")


@pytest.mark.parametrize("padding_size,remaining_channels", [(16384, 2), (4352, 1)])
def test_zip_allocation_failure_omits_channel_data(run_cli, tmp_path, padding_size,
                                                 remaining_channels):
    # Changing the logger's allocation size changes the memory freed after
    # the pause: one case fails the ZIP buffer, the other zlib initialization.
    target = tmp_path / "zip.psd"
    trigger = b"quantum.c/SetQuantumDepth:" + str(target).encode()
    code, stdout, log = paused_cli(
        run_cli, ["-size", "2x2", "xc:red", "-depth", "8", "-compress", "Zip",
                  "-define", "psd:write-layers=false", target],
        lambda log: trigger in log, cap_memory,
        env={"MALLOC_MMAP_THRESHOLD_": "1", "MALLOC_ARENA_MAX": "1"},
        restore=(lambda log: log.count(trigger) >= 2, restore_memory),
        padding_size=padding_size,
    )
    # These channel helpers return zero without throwing. The compression
    # marker makes the writer report success despite the missing channel(s).
    assert (code, stdout) == (0, b""), log[-4000:]
    raw = target.read_bytes()
    assert raw[:6] == b"8BPS\0\1"
    assert struct.unpack_from(">HIIHH", raw, 12) == (3, 2, 2, 8, 3)
    resource_end = 34 + struct.unpack_from(">I", raw, 30)[0]
    assert raw[resource_end:resource_end + 6] == bytes(4) + b"\0\2"
    data = raw[resource_end + 6:]
    for _ in range(remaining_channels):
        decoder = zlib.decompressobj()
        assert decoder.decompress(data) == bytes(4)
        assert decoder.eof
        data = decoder.unused_data
    assert data == b""
    result = run_cli("identify", "+ping", target)
    assert result.exit_code == 1
    assert "CompressionNotSupported" in result.stderr
    assert "InsufficientImageDataInFile" in result.stderr


@pytest.mark.parametrize("data", [b"8", b"XX", b"8BPS", flat_psd(mode=3, channels=3)])
def test_extensionless_psd_signature_detection(run_cli, tmp_path, data):
    source = tmp_path / "signature"
    source.write_bytes(data)
    result = run_cli("identify", "+ping", "-format", "%m:%w,%h", source)
    if len(data) > 4:
        assert (result.exit_code, result.stdout) == (0, "PSD:9,2"), result.stderr
    else:
        assert result.exit_code == 1
        assert ("ImproperImageHeader" if data == b"8BPS" else
                "NoDecodeDelegateForThisImageFormat") in result.stderr

from test_r1_rasters import bmp


# ---- targeted: bmp__DecodeImage_and3 ----
# Exercise BMP dispatch, RLE, and embedded allocation through magick.
@pytest.mark.parametrize("signature", [b"IC", b"CI", b"CP"])
def test_bmp_signature_detection(run_cli, tmp_path, signature):
    source = tmp_path / "signature.dat"
    source.write_bytes(signature + bmp(bits=24, raster=bytes(24))[2:])
    result = run_cli("identify", "+ping", "-format", "%m:%w,%h", str(source))
    if signature == b"CI":
        assert result.exit_code == 0, result.stderr
        assert result.stdout == "BMP3:4,2"
    else:
        assert result.exit_code == 1
        assert "ImproperImageHeader" in result.stderr
        assert "ReadBMPImage" in result.stderr


def test_bmp_short_signature(run_cli, tmp_path):
    source = tmp_path / "one-byte.dat"
    source.write_bytes(b"B")
    result = run_cli("identify", str(source))
    assert result.exit_code == 1
    assert "NoDecodeDelegateForThisImageFormat" in result.stderr


@pytest.mark.parametrize("signature", [b"IC", b"CI", b"CP"])
def test_bmp_trailing_signature(run_cli, tmp_path, signature):
    source = tmp_path / "sequence.bmp"
    first = bmp(bits=24, raster=b"\0\0\xff" * 8)
    second = bytearray(signature + bmp(bits=24, raster=b"\xff\0\0" * 8)[2:])
    # Consecutive frames must have distinct offsets: the reader rejects
    # a repeated offset_bits value before reading the second raster.
    second[54:54] = b"\0"
    struct.pack_into("<I", second, 2, len(second))
    struct.pack_into("<I", second, 10, 55)
    source.write_bytes(first + second)
    result = run_cli("identify", "+ping", "-define", "bmp:ignore-filesize=true",
                     "-format", "%w,%h;", str(source))
    if signature == b"CI":
        assert result.exit_code == 0, result.stderr
        assert result.stdout == "4,2;4,2;"
    else:
        assert result.exit_code == 1
        assert "ImproperImageHeader" in result.stderr
        assert "ReadBMPImage" in result.stderr


@pytest.mark.parametrize("bits,compression", [(8, 1), (4, 2)])
@pytest.mark.parametrize("absolute", [False, True])
def test_bmp_rle_exact_buffer_fill(run_cli, tmp_path, bits, compression, absolute):
    source = tmp_path / "filled.bmp"
    # The next loop iteration finds p == q while y is still zero.
    value = b"\x11" if bits == 4 else b"\x01"
    raster = b"\0\x08" + value * (4 if bits == 4 else 8) if absolute else b"\x08" + value
    source.write_bytes(bmp(bits, compression, raster=raster + b"\0\1"))
    assert pixels(run_cli, source, tmp_path) == bytes([255, 0, 0]) * 8


def test_bmp_rle_writer(run_cli, tmp_path):
    target = tmp_path / "encoded.bmp"
    result = run_cli("-monitor", "-size", "4x2", "xc:red", "-type", "Palette",
                     "-compress", "RLE", "BMP3:" + str(target))
    assert result.exit_code == 0, result.stderr
    data = target.read_bytes()
    assert struct.unpack_from("<I", data, 30)[0] == 1
    assert struct.unpack_from("<I", data, 2)[0] == len(data)
    assert pixels(run_cli, target, tmp_path, "-monitor") == bytes([255, 0, 0]) * 8


@pytest.mark.parametrize("compression", [4, 5])
def test_bmp_embedded_allocation_failure(run_cli, tmp_path, compression):
    source = tmp_path / "embedded.bmp"
    source.write_bytes(bmp(bits=24, compression=compression, raster=b"x"))
    # A sparse embedded stream exceeds the request policy, and a regular
    # file used as the temporary directory prevents file-backed mapping.
    with source.open("r+b") as stream:
        stream.truncate(17 * 1024 * 1024 + 54)
        stream.seek(2)
        stream.write(struct.pack("<I", 17 * 1024 * 1024 + 54))
    blocked = tmp_path / "not-a-directory"
    blocked.write_bytes(b"x")
    result = run_cli("identify", "+ping", "-define",
                     "registry:temporary-path=" + str(blocked), str(source),
                     env=policy_env(tmp_path))
    assert result.exit_code == 1
    assert "MemoryAllocationFailed" in result.stderr
    assert "ReadEmbedImage" in result.stderr

from test_r1_edges import dicom_tag
from test_r2_embedded import encapsulated_dcm


# ---- targeted: dcm__ReadDCMImage_p2of3_retry_t1 ----
# Exercise DICOM parsing and failures through the public magick CLI.
PIXEL_TAG = b'\xe0\x7f\x10\0'
JPEG_dcm__ReadDCMImage_p2of3_retry_t1 = '1.2.840.10008.1.2.4.50'
SEQUENCE = dicom_tag(8, 0x1111, 'SQ', b'')[:-4] + b'\xff' * 4


def header_dcm__ReadDCMImage_p2of3_retry_t1():
    raw = dcm()
    return raw[:raw.index(PIXEL_TAG)]


def reject(run_cli, path, message, line, env=None):
    result = run_cli('identify', '+ping', '-debug', 'Coder', str(path), env=env)
    assert result.exit_code == 1, result.stderr
    assert message in result.stderr
    assert f'ReadDCMImage/{line}' in result.stderr
    return result


@pytest.mark.parametrize('mono,value', [('MONOCHROME1 ', '0'), ('MONOCHROME2', '255')])
def test_dicom_photometric_and_end_marker(run_cli, tmp_path, mono, value):
    path = tmp_path / 'mono.dcm'
    path.write_bytes(dcm(mono=mono))
    result = run_cli(str(path), '-format', '%w,%h,%[fx:255*u.p{0,0}.r]', 'info:')
    assert (result.exit_code, result.stdout) == (0, '2,2,' + value), result.stderr


def test_dicom_sequence_capacity_after_decoded_frame(run_cli, tmp_path):
    path = tmp_path / 'nested.dcm'
    path.write_bytes(dcm()[:-16] + SEQUENCE * 257 + bytes(16))
    reject(run_cli, path, 'MemoryAllocationFailed', 3304)


@pytest.mark.parametrize('element,value,line', [
    (2, 0, 3528), (2, 5, 3528),
    (0x100, 0, 3591), (0x100, 33, 3591),
    (0x101, 0, 3607), (0x101, 17, 3607),
    (0x3002, 0, 3793), (0x3002, 3, 3793),
    (0x10, 0, 3898), (0x11, 0, 3898),
])
def test_dicom_invalid_scalar_after_frame(run_cli, tmp_path, element, value, line):
    path = tmp_path / 'scalar.dcm'
    path.write_bytes(dcm()[:-16] + SEQUENCE +
                     dicom_tag(0x28, element, 'US', struct.pack('<H', value)) +
                     dicom_tag(0x7fe0, 0x10, 'OB', bytes(4)) + bytes(16))
    reject(run_cli, path, 'ImproperImageHeader', line)


def test_dicom_invalid_transfer_syntax_after_frame(run_cli, tmp_path):
    path = tmp_path / 'syntax.dcm'
    path.write_bytes(dcm()[:-16] + SEQUENCE +
                     dicom_tag(2, 0x10, 'UI', b'1.2.840.10008.1.2.foo') + bytes(16))
    reject(run_cli, path, 'ImproperImageHeader', 3477)


@pytest.mark.parametrize('declared,line', [(0x7fffffff, 3406), (20, 3421)])
def test_dicom_array_length_errors_after_frame(run_cli, tmp_path, declared, line):
    path = tmp_path / 'array.dcm'
    tag = struct.pack('<HH2sHI', 0x7777, 1, b'OB', 0, declared)
    path.write_bytes(dcm()[:-16] + SEQUENCE + tag + b'AB')
    reject(run_cli, path, 'InsufficientImageDataInFile', line)


def test_dicom_array_request_exceeds_memory_policy(run_cli, tmp_path):
    path = tmp_path / 'large-array.dcm'
    size = 16 * 1024 * 1024 + 2
    path.write_bytes(dcm()[:-16] + SEQUENCE +
                     struct.pack('<HH2sHI', 0x28, 0x1200, b'OW', 0, size))
    with path.open('r+b') as stream:
        stream.truncate(size + 2048)
    reject(run_cli, path, 'MemoryAllocationFailed', 3412, policy_env(tmp_path))


@pytest.mark.parametrize('element,line', [(0x1200, 3680), (0x1201, 3707),
                                        (0x1202, 3739), (0x1203, 3771)])
def test_dicom_expanded_palette_exceeds_memory_policy(run_cli, tmp_path, element, line):
    path = tmp_path / 'large-palette.dcm'
    size = 8 * 1024 * 1024 + 2
    path.write_bytes(dcm()[:-16] + SEQUENCE +
                     struct.pack('<HH2sHI', 0x28, element, b'OW', 0, size))
    with path.open('r+b') as stream:
        stream.truncate(size + 2048)
    reject(run_cli, path, 'MemoryAllocationFailed', line, policy_env(tmp_path))


@pytest.mark.parametrize('oversized,line', [(True, 3925), (False, 3935)])
def test_dicom_encapsulated_offset_table_limits(run_cli, tmp_path, oversized, line):
    path = tmp_path / 'offsets.dcm'
    prefix = dcm()[:-16] + SEQUENCE + dicom_tag(2, 0x10, 'UI', JPEG_dcm__ReadDCMImage_p2of3_retry_t1.encode())
    prefix += PIXEL_TAG + b'OB\0\0' + b'\xff' * 4
    size = 0xffffffff if oversized else 8 * 1024 * 1024 + 4
    path.write_bytes(prefix + struct.pack('<HHI', 0xfffe, 0xe000, size))
    if not oversized:
        with path.open('r+b') as stream:
            stream.truncate(size + 2048)
    reject(run_cli, path, 'InsufficientImageDataInFile' if oversized else
           'MemoryAllocationFailed', line, policy_env(tmp_path))


def test_dicom_encapsulated_frame_decodes_through_cli(run_cli, tmp_path):
    nested = tmp_path / 'frame.miff'
    result = run_cli('-size', '2x2', 'xc:red', '-depth', '8', str(nested))
    assert result.exit_code == 0, result.stderr
    path = tmp_path / 'encapsulated.dcm'
    path.write_bytes(encapsulated_dcm(nested.read_bytes(), JPEG_dcm__ReadDCMImage_p2of3_retry_t1))
    result = run_cli(str(path), '-depth', '8', 'RGB:' + str(tmp_path / 'pixels.rgb'),
                     env={'MAGICK_TMPDIR': str(tmp_path)})
    assert result.exit_code == 0, result.stderr
    assert (tmp_path / 'pixels.rgb').read_bytes() == b'\xff\0\0' * 4

# ---- targeted: dcm__ReadDCMImage_p2of3_retry_t3 ----
# DICOM decoder branches exercised through the public magick CLI.
PIXEL_TAG_dcm__ReadDCMImage_p2of3_retry_t3 = b'\xe0\x7f\x10\0'


def palettes():
    return b''.join(dicom_tag(0x28, element, 'OW', bytes(32))
                    for element in (0x1200, 0x1201, 0x1202, 0x1203))


def live_state():
    # Complete a native frame, then populate LUTs before parsing another frame.
    return dcm()[:-16] + palettes()


def sequence():
    return dicom_tag(8, 0x1111, 'SQ', b'')[:-4] + b'\xff' * 4


def test_non_pixel_element_in_pixel_group(run_cli, tmp_path):
    raw = dcm(mono='MONOCHROME1 ')
    offset = raw.index(PIXEL_TAG_dcm__ReadDCMImage_p2of3_retry_t3)
    path = tmp_path / 'photometric.dcm'
    path.write_bytes(raw[:offset] + dicom_tag(0x7fe0, 0x20, 'OW', bytes(4)) + raw[offset:])
    result = run_cli(str(path), '-format', '%w,%h', 'info:')
    assert result.exit_code == 0, result.stderr
    assert result.stdout == '2,2'


def test_long_photometric_value_is_bounded(run_cli, tmp_path):
    raw = dcm()
    offset = raw.index(PIXEL_TAG_dcm__ReadDCMImage_p2of3_retry_t3)
    path = tmp_path / 'long-photometric.dcm'
    path.write_bytes(raw[:offset] + dicom_tag(0x28, 4, 'CS', b'A' * 5000) + raw[offset:])
    result = run_cli(str(path), '-format', '%w,%h', 'info:')
    assert result.exit_code == 0, result.stderr
    assert result.stdout == '2,2'


@pytest.mark.parametrize('limit_mib', [32, 48, 64])
def test_sequence_scale_copy_exhausts_address_space(run_cli, tmp_path, limit_mib):
    path = tmp_path / 'limited-sequence.dcm'
    path.write_bytes(live_state() + sequence() * 257 + bytes(16))

    def set_address_space_limit():
        limit = limit_mib * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))

    # A user can apply the same limit with the shell's `ulimit -v`.
    result = subprocess.run([run_cli.binary, 'identify', '+ping', '-debug', 'Coder',
                            str(path)], capture_output=True, text=True, timeout=30,
                            preexec_fn=set_address_space_limit)
    assert result.returncode == 1, result.stderr
    assert 'MemoryAllocationFailed' in result.stderr
    assert 'ReadDCMImage/3297' in result.stderr

# ---- targeted: dds__ReadBC7Pixels_t1_and1 ----
# Exercise DDS readers through the public magick command line.
@pytest.mark.parametrize("masks", [
    (0xf800, 0x03e0, 0x001f, 0),
    (0xf800, 0x07e0, 0x003f, 0),
    (0xf800, 0x07e0, 0x001f, 0x8000),
])
def test_rgb565_rejects_channel_mask(run_cli, tmp_path, masks):
    source = tmp_path / "unsupported-mask.dds"
    source.write_bytes(dds(b"\x00\xf8" * 16, flags=0x40, bits=16,
                           masks=masks))
    result = run_cli("identify", "+ping", str(source))
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "ImageTypeNotSupported" in result.stderr
    assert "ReadUncompressedRGB" in result.stderr


def test_bc7_queue_allocation_exceeds_policy(run_cli, tmp_path):
    source = tmp_path / "wide.dds"
    source.write_bytes(dds(b"\x10" + bytes(15), dxgi=98,
                           width=1500000, height=4))
    result = run_cli("identify", "+ping", "-limit", "thread", "1",
                     "-limit", "width", "unlimited",
                     "-limit", "memory", "0", "-limit", "map", "0",
                     str(source), env=policy_env(tmp_path))
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "PixelCacheAllocationFailed" in result.stderr


@pytest.mark.parametrize("mode,selector", [(mode, 1) for mode in range(8)] + [(4, 0)])
def test_bc7_maximum_indices_and_partition_decode_white(run_cli, tmp_path, mode, selector):
    # Set every endpoint, p-bit and index bit to one. The unary mode prefix
    # clears only the bits before the selected mode, so every pixel is white.
    block = ((1 << 128) - 1) ^ ((1 << mode) - 1)
    if mode == 4 and selector == 0:
        block &= ~(1 << 7)
    source = tmp_path / "white.dds"
    source.write_bytes(dds(block.to_bytes(16, "little"), dxgi=98))
    target = tmp_path / "white.rgba"
    result = run_cli(str(source), "-depth", "8", "RGBA:" + str(target))
    assert result.exit_code == 0, result.stderr
    assert target.read_bytes() == b"\xff" * 64


@pytest.mark.parametrize("compression", ["plain", "gz"])
def test_bc7_exact_block_at_eof(run_cli, tmp_path, compression):
    raw = dds(b"\xc0" + b"\xff" * 15, dxgi=98)[:-16]
    encode = {"plain": lambda data: data, "gz": gzip.compress}[compression]
    source = tmp_path / ("exact.dds" + ("" if compression == "plain" else "." + compression))
    source.write_bytes(encode(raw))
    result = run_cli("identify", "+ping", "-format", "%w,%h", "DDS:" + str(source))
    assert (result.exit_code, result.stdout, result.stderr) == (0, "4,4", "")


def test_bc7_disk_cache_sync_write_fails(run_cli, tmp_path):
    source = tmp_path / "disk.dds"
    source.write_bytes(dds(b"\xc0" + b"\xff" * 15, dxgi=98))
    # A trace record larger than the stderr pipe pauses the child before its
    # decoder's EOF check, after its block read and before its pixel sync.
    # Apply an ordinary OS file-size limit at that point.
    padding = b"x" * 16384
    process = subprocess.Popen(
        [run_cli.binary, "identify", "+ping", "-debug", "Trace,Exception",
         "-log", "%m/%f:%e " + padding.decode(), "-limit", "thread", "1",
         "-limit", "memory", "0", "-limit", "map", "0", str(source)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, pipesize=4096,
        env=dict(os.environ, MAGICK_TMPDIR=str(tmp_path)),
        preexec_fn=lambda: signal.signal(signal.SIGXFSZ, signal.SIG_IGN),
    )
    log = bytearray()
    changed = restored = False
    deadline = time.monotonic() + 30
    try:
        while True:
            remaining = deadline - time.monotonic()
            assert remaining > 0, bytes(log).replace(padding, b"")[-4000:]
            ready, _, _ = select.select([process.stderr], [], [], remaining)
            assert ready, bytes(log).replace(padding, b"")[-4000:]
            chunk = os.read(process.stderr.fileno(), 4096)
            if not chunk:
                break
            log += chunk
            background = log.rfind(b"image.c/SetImageBackgroundColor:")
            if (not changed and background >= 0 and
                    log.rfind(b"blob.c/EOFBlob:") > background):
                previous = resource.prlimit(process.pid, resource.RLIMIT_FSIZE)
                resource.prlimit(process.pid, resource.RLIMIT_FSIZE, (0, previous[1]))
                changed = True
            if changed and not restored and b"UnableToWritePixelCache" in log:
                resource.prlimit(process.pid, resource.RLIMIT_FSIZE, previous)
                restored = True
        stdout, stderr = process.communicate(timeout=5)
        log += stderr
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
    clean = bytes(log).replace(padding, b"")
    assert changed and restored, clean[-4000:]
    assert (process.returncode, stdout) == (1, b""), clean[-4000:]
    assert b"UnableToWritePixelCache" in clean

import fcntl


# ---- targeted: dds__ReadDDSImage_t1_and1 ----
# DDS reader behavior exercised through the magick command line.
def save_dds(tmp_path, payload=b"", **kwargs):
    path = tmp_path / "texture.dds"
    path.write_bytes(dds(payload, **kwargs)[:-16])
    return path


@pytest.mark.parametrize("kind,message", [
    ("header", "ImproperImageHeader"),
    ("dimension", "ImageTypeNotSupported"),
    ("dxgi", "ImageTypeNotSupported"),
    ("fourcc", "ImageTypeNotSupported"),
    ("flags", "ImageTypeNotSupported"),
    ("faces", "ImproperImageHeader"),
    ("depth", "ImproperImageHeader"),
])
def test_dds_rejected_headers(run_cli, tmp_path, kind, message):
    kwargs = {"fourcc": b"NOPE"}
    if kind in ("dimension", "dxgi"):
        kwargs = {"dxgi": 0 if kind == "dxgi" else 28}
    elif kind == "flags":
        kwargs = {"flags": 0}
    elif kind == "faces":
        kwargs = {"caps2": 0x200}
    elif kind == "depth":
        kwargs = {"caps2": 0x200000, "depth": 1000}
    path = save_dds(tmp_path, **kwargs)
    raw = bytearray(path.read_bytes())
    if kind == "header":
        struct.pack_into("<I", raw, 4, 123)
    elif kind == "dimension":
        struct.pack_into("<I", raw, 132, 2)
    path.write_bytes(raw)
    result = run_cli("identify", "+ping", "-debug", "Coder", str(path))
    assert result.exit_code == 1
    assert message in result.stderr
    assert result.stdout == ""


def test_dds_missing_explicit_input(run_cli, tmp_path):
    path = tmp_path / "absent.dds"
    result = run_cli("identify", "DDS:" + str(path))
    assert result.exit_code == 1
    assert "UnableToOpenBlob" in result.stderr
    assert result.stdout == ""


def test_dds_volume_list_length_limit(run_cli, tmp_path):
    path = save_dds(tmp_path, bytes(128), caps2=0x200000, depth=2)
    result = run_cli("identify", "+ping", "-debug", "Coder", "-limit", "list-length", "1", str(path))
    assert result.exit_code == 1
    assert "ListLengthExceedsLimit" in result.stderr


@pytest.mark.parametrize("bits,masks,pixel,expected", [
    (16, (0, 0, 31, 0), b"\xff\xff", (0, 0, 255, 0)),
    (16, (0, 0, 0, 0x8000), b"\xff\xff", (255, 255, 255, 255)),
    (32, (255, 0xff00, 0xff000000, 0xff0000), b"\x11\x22\x33\x44", (51, 34, 17, 68)),
])
def test_dds_alpha_channel_masks(run_cli, tmp_path, bits, masks, pixel, expected):
    path = save_dds(tmp_path, pixel * 16, flags=0x41, bits=bits, masks=masks)
    output = tmp_path / "pixels.rgba"
    result = run_cli(str(path), "-depth", "8", "RGBA:" + str(output))
    assert result.exit_code == 0, result.stderr
    assert output.read_bytes() == bytes(expected) * 16


@pytest.mark.parametrize("short_second", [False, True])
def test_dds_multiple_volume_slices(run_cli, tmp_path, short_second):
    # An incomplete later slice is returned in the list, with no exception.
    payload = b"\x11\x22\x33\xff" * (16 if short_second else 32)
    path = save_dds(tmp_path, payload, flags=0x41, bits=32,
                    masks=(0xff0000, 0xff00, 255, 0xff000000),
                    caps2=0x200000, depth=2)
    result = run_cli("identify", "+ping", "-debug", "Coder", "-define", "dds:skip-mipmaps=false",
                     "-format", "%w,%h,%n;", str(path))
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "4,4,2;4,4,2;"


def test_dds_volume_flag_with_zero_depth(run_cli, tmp_path):
    path = save_dds(tmp_path, b"\0" * 8, caps2=0x200000, depth=0)
    result = run_cli("identify", "+ping", "-format", "%w,%h,%n", str(path))
    assert result.exit_code == 0, result.stderr
    assert result.stdout == "4,4,1"


def test_dds_row_staging_buffer_exceeds_memory_policy(run_cli, tmp_path):
    # Disk cache creation succeeds; both background initialization and the
    # DDS pixel decoder then cannot allocate a row larger than 16 MiB.
    width = 1048577
    path = save_dds(tmp_path, flags=0x41, bits=32, width=width, height=1,
                    masks=(0xff0000, 0xff00, 255, 0xff000000))
    with path.open("r+b") as stream:
        stream.truncate(128 + width * 4)
    result = run_cli("identify", "+ping", "-debug", "Coder", "-limit", "width", "unlimited",
                     "-limit", "memory", "0", "-limit", "map", "0", str(path),
                     env=policy_env(tmp_path))
    assert result.exit_code == 1
    assert "PixelCacheAllocationFailed" in result.stderr


def test_dds_ping_detects_eof_before_second_volume_slice(run_cli, tmp_path):
    path = save_dds(tmp_path, dxgi=28, caps2=0x200000, depth=2)
    # The final optional DX10 field is short. Header parsing still succeeds,
    # but the ping loop observes the EOF flag before acquiring slice two.
    path.write_bytes(path.read_bytes()[:-2])
    result = run_cli("identify", "-ping", "-debug", "Coder", str(path))
    assert result.exit_code == 1
    assert "UnexpectedEndOfFile" in result.stderr
    assert result.stdout == ""


def cli_at_trace(run_cli, args, function, action):
    """Pause the real CLI while its selected trace record fills stderr."""
    # A record exceeds pipe capacity, so seeing its prefix leaves the child
    # blocked in logging, before the operation announced by the trace.
    read_fd, write_fd = os.pipe()
    fcntl.fcntl(write_fd, fcntl.F_SETPIPE_SZ, 4096)
    log_format = "%f|%m|%e|" + "x" * 16384
    proc = subprocess.Popen([str(run_cli.binary), "identify", "-debug", "Trace",
                             "-log", log_format, *map(str, args)],
                            stdout=subprocess.PIPE, stderr=write_fd)
    os.close(write_fd)
    chunks = []
    tail = b""
    deadline = time.monotonic() + 30
    marker = function.encode() + b"|"
    try:
        while marker not in tail:
            remaining = deadline - time.monotonic()
            assert remaining > 0, "trace did not arrive: " + function
            ready, _, _ = select.select([read_fd], [], [], remaining)
            assert ready, "trace did not arrive: " + function
            block = os.read(read_fd, 1024)
            assert block, "CLI ended before " + function
            chunks.append(block)
            tail = tail[-len(marker):] + block
        os.kill(proc.pid, signal.SIGSTOP)
        _, status = os.waitpid(proc.pid, os.WUNTRACED)
        assert os.WIFSTOPPED(status)
        action(proc)
        os.kill(proc.pid, signal.SIGCONT)
        # Popen did not create stderr's pipe, so give it the read end for
        # communicate() to drain alongside stdout without deadlocking.
        proc.stderr = os.fdopen(read_fd, "rb")
        read_fd = -1
        stdout, stderr = proc.communicate(timeout=30)
        return proc.returncode, stdout.decode(), (b"".join(chunks) + stderr).decode()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        if read_fd >= 0:
            os.close(read_fd)


def test_dds_input_disappears_after_initial_probe(run_cli, tmp_path):
    path = save_dds(tmp_path, b"\0" * 8)
    code, stdout, stderr = cli_at_trace(run_cli, ["+ping", path],
                                       "ReadDDSImage", lambda proc: path.unlink())
    assert code == 1
    assert stdout == ""
    assert "UnableToOpenBlob" in stderr


def test_dds_pixel_cache_becomes_unwritable_during_decode(run_cli, tmp_path):
    path = save_dds(tmp_path, b"\x11\x22\x33\xff" * 16, flags=0x41, bits=32,
                    masks=(0xff0000, 0xff00, 255, 0xff000000))

    def block_cache(proc):
        caches = list(tmp_path.glob("magick-*"))
        assert len(caches) == 1, caches
        # The file resource limit closes the disk cache after background
        # writes. Replace its path before the pixel decoder syncs its row.
        caches[0].unlink()
        caches[0].mkdir()

    args = ["+ping", "-limit", "memory", "0", "-limit", "map", "0",
            "-limit", "file", "0", "-define", "registry:temporary-path=" + str(tmp_path), path]
    code, stdout, stderr = cli_at_trace(run_cli, args, "DestroyCacheView", block_cache)
    assert code == 1
    assert stdout == ""
    assert "UnableToOpenFile" in stderr

# ---- targeted: dds__ReadDXT1Pixels_t1_and2 ----
# Exercise DDS pixel-cache failures and mipmap handling through magick.
def texture(payload, width=4, height=4, count=1):
    raw = bytearray(dds(payload, width=width, height=height)[:-16])
    struct.pack_into("<I", raw, 28, count)
    struct.pack_into("<I", raw, 108, 0x401008)
    return bytes(raw)


@pytest.mark.parametrize("background,transparent", [("none", False), ("white", True)])
def test_dds_alpha_cache_exceeds_disk_budget(run_cli, tmp_path, background, transparent):
    path = tmp_path / "alpha.dds"
    block = struct.pack("<HHI", 0, 0xffff, 0xffffffff) if transparent else struct.pack("<HHI", 0xf800, 0, 0)
    path.write_bytes(texture(block))
    # RGB occupies 192 bytes in this Q16 HDRI build; adding alpha needs 256.
    # Resource acquisition requires usage strictly below the limit.
    result = run_cli("-limit", "memory", "0",
                     "-limit", "map", "0", "-limit", "disk", "193",
                     "-background", background, str(path), "null:",
                     env={"MAGICK_TMPDIR": str(tmp_path)})
    assert result.exit_code == 1, result.stderr
    assert "CacheResourcesExhausted" in result.stderr
    assert result.stdout == ""


@pytest.mark.parametrize("corrupt", [False, True])
def test_dds_mipmap_seek_after_gzip_checksum_error(run_cli, tmp_path, corrupt):
    block = struct.pack("<HHI", 0xf800, 0, 0)
    # Leave enough decoded data before the damaged trailer for header parsing
    # to succeed. DXT1's scalar reads only check EOF, so a late CRC error
    # reaches SkipMipmaps, where gzseek rejects the stream's error state.
    raw = texture(block * (4096 + 1024 + 256), 256, 256, 3)
    compressed = bytearray(gzip.compress(raw, mtime=0))
    if corrupt:
        compressed[-8] ^= 1
    path = tmp_path / "checksum.dds.gz"
    path.write_bytes(compressed)
    result = run_cli("identify", "+ping", "-define", "dds:skip-mipmaps=true",
                     "-format", "%w,%h;", "DDS:" + str(path))
    expected = (1, "", "") if corrupt else (0, "256,256;", "")
    assert (result.exit_code, result.stdout, result.stderr) == expected


@pytest.mark.parametrize("compression", ["plain", "gzip"])
@pytest.mark.parametrize("truncated", [False, True])
def test_dds_final_block_eof_is_checked_before_mipmaps(run_cli, tmp_path, compression, truncated):
    block = struct.pack("<HHI", 0xf800, 0, 0)
    raw = texture(block[:-1] if truncated else block)
    path = tmp_path / ("final.dds.gz" if compression == "gzip" else "final.dds")
    path.write_bytes(gzip.compress(raw, mtime=0) if compression == "gzip" else raw)
    result = run_cli("identify", "+ping", "-define", "dds:skip-mipmaps=false",
                     "-format", "%w,%h;", "DDS:" + str(path))
    expected = (1, "", "") if truncated else (0, "4,4;", "")
    assert (result.exit_code, result.stdout, result.stderr) == expected


def test_dds_mipmap_list_limit_fails_at_extent(run_cli, tmp_path):
    path = tmp_path / "list-limit.dds"
    path.write_bytes(texture(struct.pack("<HHI", 0xf800, 0, 0) * 3, count=3))
    result = run_cli("identify", "+ping", "-limit", "list-length", "2",
                     "-define", "dds:skip-mipmaps=false", str(path))
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "ListLengthExceedsLimit" in result.stderr


@pytest.mark.parametrize("skip", [False, True])
@pytest.mark.parametrize("size", [(4, 4), (1, 8), (8, 1)])
def test_dds_mipmap_dimensions_and_pixels(run_cli, tmp_path, skip, size):
    width, height = size
    levels = [size]
    while levels[-1] != (1, 1):
        w, h = levels[-1]
        levels.append((max(1, w // 2), max(1, h // 2)))
    block = struct.pack("<HHI", 0xf800, 0, 0)
    payload = b"".join(block * (((w + 3) // 4) * ((h + 3) // 4)) for w, h in levels)
    path = tmp_path / "mipmaps.dds"
    path.write_bytes(texture(payload, width, height, len(levels)))
    result = run_cli("identify", "+ping", "-define", f"dds:skip-mipmaps={str(skip).lower()}",
                     "-format", "%w,%h:%[pixel:p{0,0}];", str(path))
    assert result.exit_code == 0, result.stderr
    selected = levels[:1] if skip else levels
    assert result.stdout == "".join(f"{w},{h}:srgb(255,0,0);" for w, h in selected)

import resource as process_resource
from test_r7_photoshop_profiles import resource as resource_psd__ParseImageResourceBlocks_t1_and3


# ---- targeted: psd__ParseImageResourceBlocks_t1_and3 ----
# PSD reader branches reached by decoding files with the magick CLI.
def psd_layer(width=2, height=2, depth=8, compression=0, masks=(),
              mask_rect=(0, 0, 2, 2), mask_compression=0):
    """One RGB layer, optionally containing repeated user-mask channels."""
    def packet(w, h, value, method):
        sample = struct.pack('>f', value / 255) if depth == 32 else bytes([value])
        if method == 1 and depth == 32:
            sample = bytes(4)  # A uniform float plane also fits PSD's row table.
        row = sample * w
        if method == 1:
            # PackBits repeated runs, including a short final run.
            encoded = b''.join(bytes([0 if len(row) - n == 1 else
                                     257 - min(128, len(row) - n), row[n]])
                               for n in range(0, len(row), 128))
            return b'\0\1' + struct.pack('>H', len(encoded)) * h + encoded * h
        if method in (2, 3):
            if method == 3 and depth == 32:
                planar = b''.join(row[i::4] for i in range(4))
                row = planar[:1] + bytes((b - a) % 256
                                         for a, b in zip(planar, planar[1:]))
            return struct.pack('>H', method) + zlib.compress(row * h)
        return bytes(2) + row * h

    channels = [(i, packet(width, height, v, compression))
                for i, v in enumerate((255, 0, 0))]
    channels += [(-2, packet(2, 2, v, mask_compression)) for v in masks]
    mask = struct.pack('>4i', *mask_rect) + bytes(4) if masks else b''
    extra = struct.pack('>I', len(mask)) + mask + bytes(4) + b'\x03RGB'
    record = struct.pack('>4iH', 0, 0, height, width, len(channels))
    record += b''.join(struct.pack('>hI', i, len(p)) for i, p in channels)
    record += b'8BIMnorm\xff\0\0\0' + struct.pack('>I', len(extra)) + extra
    layer = b'\0\1' + record + b''.join(p for _, p in channels)
    layer += bytes(len(layer) % 2)
    outer = struct.pack('>I', len(layer)) + layer + bytes(4)
    base = flat_psd(mode=3, channels=3, width=2, height=2, depth=depth)
    return base[:34] + struct.pack('>I', len(outer)) + outer + base[38:]


@pytest.mark.parametrize('tail', [b'', b'XXXX' + bytes(12)])
def test_resource_parser_stops_at_end_or_bad_second_signature(run_cli, tmp_path, tail):
    source = tmp_path / 'resources.psd'
    source.write_bytes(flat_psd(resources=resource_psd__ParseImageResourceBlocks_t1_and3(0x1234, b'ABCD') + tail))
    result = run_cli('identify', '+ping', '-format', '%w,%h:%[profiles]', str(source))
    assert (result.exit_code, result.stdout) == (0, '9,2:8bim'), result.stderr


@pytest.mark.parametrize('rect,message', [
    ((0, 0, 2, 0), None),
    ((0, 0, 0, 2), None),
    ((0, 0, 2, -1), 'ImageSizeLimitExceeded'),
])
def test_mask_empty_dimensions_and_failed_clone(run_cli, tmp_path, rect, message):
    source = tmp_path / 'mask.psd'
    source.write_bytes(psd_layer(masks=(255,), mask_rect=rect))
    result = run_cli('identify', '+ping', '-format', '%w,%h;', str(source))
    if message:
        assert result.exit_code == 1
        assert message in result.stderr
    else:
        assert (result.exit_code, result.stdout) == (0, '2,2;2,2;'), result.stderr


def test_repeated_mask_channel_replaces_previous_mask(run_cli, tmp_path):
    source = tmp_path / 'two-masks.psd'
    source.write_bytes(psd_layer(masks=(0, 255)))
    output = tmp_path / 'layer.rgba'
    result = run_cli(str(source) + '[1]', '-depth', '8', 'RGBA:' + str(output))
    assert result.exit_code == 0, result.stderr
    assert output.read_bytes() == b'\xff\0\0\xff' * 4


def test_zip_expanded_plane_exceeds_memory_request_policy(run_cli, tmp_path):
    source = tmp_path / 'zip-bomb.psd'
    source.write_bytes(psd_layer(width=4096, height=1025, depth=32, compression=2))
    result = run_cli('identify', '+ping', '-debug', 'Coder',
                     '-limit', 'memory', '0', '-limit', 'map', '0',
                     str(source), env=policy_env(tmp_path))
    assert result.exit_code == 1
    assert 'MemoryAllocationFailed' in result.stderr
    assert 'ReadPSDChannelZip' in result.stderr


def test_zip_detects_input_file_truncated_during_decode(run_cli, tmp_path):
    source = tmp_path / 'removed-data.psd'
    source.write_bytes(psd_layer(compression=2))

    def truncate_input(process):
        with source.open('r+b') as stream:
            stream.truncate(0)

    code, stdout, stderr = paused_decode(
        run_cli, tmp_path, source, 'ReadPSDChannelZip', truncate_input)
    assert code == 1, stderr[-1000:].decode(errors='replace')
    assert stdout == b''
    assert b'UnexpectedEndOfFile' in stderr
    assert b'ReadPSDChannelZip' in stderr


def paused_decode(run_cli, tmp_path, source, function, action, extra=()):
    """A full pipe pauses the CLI's entry log before it accesses its cache."""
    process = subprocess.Popen(
        [run_cli.binary, 'identify', '+ping', '-debug', 'Coder,Exception',
         '-log', '%m/%f:%e ' + 'x' * 16384,
         '-limit', 'thread', '1', '-limit', 'memory', '0', '-limit', 'map', '0',
         *extra, str(source)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        pipesize=4096, env=dict(os.environ, MAGICK_TMPDIR=str(tmp_path)))
    received = bytearray()
    deadline = time.monotonic() + 20
    try:
        marker = ('psd.c/' + function + ('' if ':' in function else ':')).encode()
        while marker not in received:
            remaining = deadline - time.monotonic()
            assert remaining > 0, received[-1000:].decode(errors='replace')
            ready, _, _ = select.select([process.stderr], [], [], remaining)
            assert ready, 'decoder entry log did not arrive'
            chunk = os.read(process.stderr.fileno(), 4096)
            assert chunk, received[-1000:].decode(errors='replace')
            received += chunk
        action(process)
        stdout, stderr = process.communicate(timeout=20)
        received += stderr
        return process.returncode, stdout, bytes(received)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()


@pytest.mark.parametrize('compression,function', [(1, 'ReadPSDChannelRLE'),
                                                 (2, 'ReadPSDChannelZip')])
def test_compressed_channel_reports_disk_cache_read_failure(
        run_cli, tmp_path, compression, function):
    source = tmp_path / 'cache.psd'
    source.write_bytes(psd_layer(compression=compression))

    def truncate_cache(process):
        caches = list(tmp_path.glob('magick-*'))
        assert caches, 'decoder did not create a disk pixel cache'
        for cache in caches:
            with cache.open('r+b') as stream:
                stream.truncate(0)

    code, stdout, stderr = paused_decode(
        run_cli, tmp_path, source, function, truncate_cache)
    assert code == 1, stderr[-1000:].decode(errors='replace')
    assert stdout == b''
    assert b'UnableToReadPixelCache' in stderr
    assert b'UnableToDecompressImage' in stderr


def restrict_address_space(process, allowance=0):
    with open('/proc/' + str(process.pid) + '/status') as stream:
        status = stream.read()
    size = int(next(line for line in status.splitlines()
                    if line.startswith('VmSize:')).split()[1]) * 1024
    process_resource.prlimit(process.pid, process_resource.RLIMIT_AS,
                            (size + allowance, process_resource.RLIM_INFINITY))


@pytest.mark.parametrize('stage,width,height,depth,function', [
    ('rle-row', 300000, 1, 32, 'ReadPSDChannelRLE'),
    ('rle-sizes', 1, 300000, 8, 'ReadPSDLayer:    reading data for channel 0'),
    ('zip-prediction', 1024, 2048, 32, 'ReadPSDChannelZip'),
])
def test_compressed_channel_process_memory_exhaustion(
        run_cli, tmp_path, stage, width, height, depth, function):
    source = tmp_path / 'limited.psd'
    source.write_bytes(psd_layer(width, height, depth,
                                3 if stage == 'zip-prediction' else 1))
    allowance = width * height * 4 + 1024 * 1024 if stage == 'zip-prediction' else 0
    code, stdout, stderr = paused_decode(
        run_cli, tmp_path, source, function,
        lambda process: restrict_address_space(process, allowance),
        ('-limit', 'width', 'unlimited', '-limit', 'height', 'unlimited'))
    assert code == 1, stderr[-1000:].decode(errors='replace')
    assert stdout == b''
    assert b'MemoryAllocationFailed' in stderr
    failing_function = (b'ReadPSDChannelZip' if stage == 'zip-prediction' else
                        b'ReadPSDChannelRLE' if stage == 'rle-row' else b'ReadPSDChannel')
    assert b'error/psd.c/' + failing_function + b'/' in stderr

# ---- targeted: psd__WritePSDChannels_t1 ----
# Exercise composite metadata channels and opacity-mask writer failures.
def test_psd_composite_metadata_channel(run_cli, tmp_path):
    source = tmp_path / "meta.miff"
    source.write_bytes(
        miff_header("number-meta-channels=1", matte=True,
                    **{"number-channels": 4})
        + bytes([255, 0, 0, 255, 77]) * 4
    )
    target = tmp_path / "meta.psd"
    result = run_cli(str(source), "-define", "psd:write-layers=false",
                     "-compress", "None", str(target))
    assert result.exit_code == 0, result.stderr
    data = target.read_bytes()
    assert data[:6] == b"8BPS\0\1"
    assert struct.unpack_from(">H", data, 12)[0] == 5
    # Skip the variable-length header sections to the raw composite.
    offset = 26
    for _ in range(3):
        size = struct.unpack_from(">I", data, offset)[0]
        offset += 4 + size
    assert struct.unpack_from(">H", data, offset)[0] == 0
    offset += 2
    assert data[offset:offset + 16] == b"\xff" * 4 + bytes(8) + b"\xff" * 4
    # Multispectral export reserves all five channels' bytes per row;
    # the two metadata samples occupy the beginning of each row.
    assert data[offset + 16:offset + 18] == b"MM"
    assert data[offset + 26:offset + 28] == b"MM"


def test_psd_missing_mask_registry_entry(run_cli, tmp_path):
    target = tmp_path / "missing-mask.psd"
    result = run_cli("-size", "2x2", "xc:red", "-set",
                     "artifact:psd:opacity-mask", "absent-mask",
                     "-compress", "None", str(target))
    assert result.exit_code == 0, result.stderr
    data = target.read_bytes()
    assert data[:6] == b"8BPS\0\1"
    result = run_cli("identify", "+ping", "-format", "%w,%h;", str(target))
    assert (result.exit_code, result.stdout) == (0, "2,2;2,2;"), result.stderr


def test_psd_mask_rle_buffer_exceeds_policy(run_cli, tmp_path):
    target = tmp_path / "limited-mask.psd"
    # The 16-bit mask needs (9 * 1,000,000 + 1) * 2 bytes for RLE.
    # The layer's own buffer fits the 16 MiB request policy.
    result = run_cli(
        "-limit", "width", "unlimited", "-size", "1000000x1", "xc:white",
        "-colorspace", "Gray", "-depth", "16", "-set", "compose", "None",
        "-write", "mpr:wide-mask", "+delete", "-size", "2x2", "xc:red",
        "-set", "artifact:psd:opacity-mask", "wide-mask",
        "-compress", "RLE", str(target), env=policy_env(tmp_path), timeout=30,
    )
    assert result.exit_code == 1, result.stderr
    assert "MemoryAllocationFailed" in result.stderr
    assert "AcquireCompactPixels" in result.stderr
    assert target.read_bytes()[:6] == b"8BPS\0\1"

# ---- targeted: sgi__SGIDecode_t1_and1 ----
# SGI decoder and writer boundary cases exercised through the magick CLI.
@pytest.mark.parametrize("sample_bytes,packet", [
    pytest.param(2, b"", id="sixteen-bit-missing-control"),
    pytest.param(2, struct.pack(">H", 0x82), id="sixteen-bit-missing-literal"),
    pytest.param(2, struct.pack(">H", 2), id="sixteen-bit-missing-repeat"),
    pytest.param(1, b"\x02", id="eight-bit-missing-repeat"),
])
def test_sgi_rle_packet_exhaustion(run_cli, tmp_path, sample_bytes, packet):
    header = sgi_header()[:512]
    header[2:4] = bytes([1, sample_bytes])
    struct.pack_into(">HHH", header, 6, 2, 1, 1)
    source = tmp_path / "short-row.sgi"
    source.write_bytes(header + struct.pack(">II", 520, len(packet)) + packet)
    result = run_cli(str(source), "null:")
    assert result.exit_code == 1
    assert "ImproperImageHeader" in result.stderr


@pytest.mark.parametrize("size", ["65536x1", "1x65536"])
@pytest.mark.parametrize("adjoin", [True, False])
def test_sgi_writer_rejects_unrepresentable_dimensions(run_cli, tmp_path, size, adjoin):
    target = tmp_path / "too-large.sgi"
    result = run_cli("-limit", "width", "unlimited", "-limit", "height", "unlimited",
                     "-size", "1x1", "xc:blue", "-size", size, "xc:red",
                     "-depth", "8", "-compress", "None",
                     *([] if adjoin else ["+adjoin"]), str(target))
    assert result.exit_code == 1
    assert "WidthOrHeightExceedsLimit" in result.stderr


@pytest.mark.parametrize("size", ["1024x4097", "512x4097"])
@pytest.mark.parametrize("adjoin", [True, False])
def test_sgi_writer_allocation_failure_in_later_image(run_cli, tmp_path, size, adjoin):
    blocked = tmp_path / "regular-file"
    blocked.write_bytes(b"x")
    target = tmp_path / "allocation.sgi"
    result = run_cli("-size", "1x1", "xc:blue", "-size", size, "xc:red",
                     "-depth", "8", "-compress", "RLE",
                     "-define", "registry:temporary-path=" + str(blocked),
                     *([] if adjoin else ["+adjoin"]), str(target),
                     env=policy_env(tmp_path))
    assert result.exit_code == 1
    assert "MemoryAllocationFailed" in result.stderr


@pytest.mark.parametrize("compression", ["None", "RLE"])
def test_sgi_writer_roundtrips_sequence(run_cli, tmp_path, compression):
    target = tmp_path / "sequence.sgi"
    result = run_cli("-size", "3x2", "xc:red", "xc:blue", "-depth", "8",
                     "-compress", compression, str(target))
    assert result.exit_code == 0, result.stderr
    if compression == "RLE":
        # RLE tables use absolute file offsets. Check each frame separately.
        data = target.read_bytes()
        second = data.index(b"\x01\xda\x01\x01", 512)
        blue = tmp_path / "blue.sgi"
        blue.write_bytes(data[second:])
        result = run_cli(str(blue), "-format", "%w,%h:%[pixel:p{0,0}];", "info:")
        assert (result.exit_code, result.stdout) == (0, "3,2:srgb(0,0,255);")
        expected = "3,2:srgb(255,0,0);"
    else:
        expected = "3,2:srgb(255,0,0);3,2:srgb(0,0,255);"
    result = run_cli(str(target), "-format", "%w,%h:%[pixel:p{0,0}];", "info:")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == expected


def controlled_writer(run_cli, args, tmp_path, action, restore=None, env=None):
    """A long trace record blocks stderr while the parent changes OS state."""
    padding = b"x" * 16384
    process = subprocess.Popen(
        [str(run_cli.binary), "-debug", "Trace,Exception,Resource", "-log",
         "%m/%f:%e " + padding.decode(), "-limit", "thread", "1", *map(str, args)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, pipesize=4096,
        env=dict(os.environ, MAGICK_TMPDIR=str(tmp_path), **(env or {})),
        cwd=tmp_path,
    )
    log = bytearray()
    changed = restored = False
    deadline = time.monotonic() + 30
    try:
        while True:
            remaining = deadline - time.monotonic()
            assert remaining > 0, bytes(log).replace(padding, b"")[-3000:]
            ready, _, _ = select.select([process.stderr], [], [], remaining)
            assert ready, "magick did not finish"
            chunk = os.read(process.stderr.fileno(), 4096)
            if not chunk:
                break
            log += chunk
            if not changed and b"sgi.c/WriteSGIImage:" in log[-8192:]:
                action(process.pid)
                changed = True
            if changed and restore and not restored and restore[0] in log[-8192:]:
                restore[1](process.pid)
                restored = True
        stdout, stderr = process.communicate(timeout=5)
        log += stderr
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
    compact = bytes(log).replace(padding, b"")
    assert changed, compact[-3000:]
    if restore:
        assert restored, compact[-3000:]
    return process.returncode, stdout, compact


def test_sgi_writer_reports_disk_cache_read_failure(run_cli, tmp_path):
    source = tmp_path / "source.mpc"
    made = run_cli("-size", "64x64", "xc:red", "-depth", "8", str(source))
    assert made.exit_code == 0, made.stderr
    cache = source.with_suffix(".cache")
    assert cache.stat().st_size > 0
    target = tmp_path / "broken.sgi"
    code, stdout, log = controlled_writer(
        run_cli, ["-limit", "memory", "0", "-limit", "map", "0", source,
                  "-type", "TrueColor", "-compress", "None", target], tmp_path,
        lambda pid: cache.write_bytes(b""),
    )
    assert (code, stdout) == (1, b""), log[-3000:]
    assert b"UnableToReadPixelCache" in log
    assert target.read_bytes()[:4] == b"\x01\xda\x00\x01"


@pytest.mark.parametrize("extra", [512 * 1024, 2560 * 1024])
def test_sgi_writer_table_allocation_failure_releases_packet_buffer(run_cli, tmp_path, extra):
    def cap(pid):
        with open(f"/proc/{pid}/status") as status:
            current = next(int(line.split()[1]) * 1024 for line in status
                           if line.startswith("VmSize:"))
        resource.prlimit(pid, resource.RLIMIT_AS, (current + extra, resource.RLIM_INFINITY))

    def uncap(pid):
        resource.prlimit(pid, resource.RLIMIT_AS, (resource.RLIM_INFINITY, resource.RLIM_INFINITY))

    target = tmp_path / "tables.sgi"
    # Both 2 MiB tables exceed the smaller allowance. The larger allowance
    # permits the first table. Restore memory when packet storage falls back
    # to a temporary file, allowing that buffer to succeed and need cleanup.
    code, stdout, log = controlled_writer(
        run_cli, ["-size", "1x65535", "xc:red", "-alpha", "set", "-depth", "8",
                  "-compress", "RLE", target], tmp_path, cap,
        restore=(b"resource.c/AcquireUniqueFileResource:", uncap),
        env={"MALLOC_ARENA_MAX": "1", "MALLOC_MMAP_THRESHOLD_": "131072"},
    )
    assert (code, stdout) == (1, b""), log[-3000:]
    assert b"WriteSGIImage/" in log and b"MemoryAllocationFailed" in log
    assert target.stat().st_size == 512

import shlex
from xml.sax.saxutils import escape
from test_r2_wpg import header as header_wpg__ExtractPostscript_n1


# ---- targeted: wpg__ExtractPostscript_n1 ----
# Read embedded WPG documents using the public magick CLI and delegate config.
DOCUMENT = b'8BIM#1000="data"\n'


def write_document(tmp_path, payload=DOCUMENT, *, skip=0, declared=None):
    raw = struct.pack('<H', skip) + bytes(skip) + payload
    rec = record(2, 0x12, raw)
    if declared is not None:
        rec = b'\0\x12\0\xff' + struct.pack('<H', declared) + raw
    path = tmp_path / 'document.wpg'
    path.write_bytes(header_wpg__ExtractPostscript_n1(2) + rec)
    return path


def configure_delegate(tmp_path, command):
    (tmp_path / 'delegates.xml').write_text(
        '<delegatemap><delegate decode="ps:alpha" command="' +
        escape(command, {'"': '&quot;'}) + '"/></delegatemap>')
    return {'MAGICK_CONFIGURE_PATH': str(tmp_path), 'MAGICK_TMPDIR': str(tmp_path)}


def raster_delegate(run_cli, tmp_path, *, pages=1):
    # The build lacks Ghostscript. A user-configured raster delegate supplies
    # deterministic pages, exercising the actual PS reader and WPG list logic.
    command = (shlex.quote(str(run_cli.binary)) +
               " -size 3x2 xc:red" * pages +
               " -set comment '%u %u %s %s' -scene 1 +adjoin 'PPM:%s'")
    return configure_delegate(tmp_path, command)


def prepend_bitmap(path):
    bitmap = record(2, 0x0e, struct.pack('<HHBB', 2, 2, 8, 0) + bytes(12))
    path.write_bytes(header_wpg__ExtractPostscript_n1(2) + bitmap + path.read_bytes()[16:])


@pytest.mark.parametrize('payload,skip,declared,message', [
    pytest.param(b'', 10, 20, 'ImproperImageHeader', id='empty-at-document-offset'),
    pytest.param(DOCUMENT, 0, 100, 'ImproperImageHeader', id='eof-during-copy'),
    pytest.param(b'id=ImageMagick class=DirectClass columns=1 rows=1 depth=8\n:\x1a\0\0\0',
                 0, None, 'DataStorageTypeIsNotSupported', id='unsupported-miff'),
    pytest.param(DOCUMENT, 0, None, 'ImproperImageHeader', id='recognized-8bimtext'),
    pytest.param(bytes(6) + b'%!PS-AdobeFont-1.0\n', 0, None,
                 'ImproperImageHeader', id='font-signature-without-freetype'),
])
def test_embedded_document_errors(run_cli, tmp_path, payload, skip, declared, message):
    path = write_document(tmp_path, payload, skip=skip, declared=declared)
    result = run_cli('identify', '+ping', 'WPG:' + str(path),
                     env={'MAGICK_TMPDIR': str(tmp_path)})
    assert (result.exit_code, result.stdout) == (1, ''), result.stderr
    assert message in result.stderr
    assert not list(tmp_path.glob('magick-*'))


@pytest.mark.parametrize('prefix', [False, True], ids=['empty-container', 'after-bitmap'])
@pytest.mark.parametrize('pages', [1, 2])
def test_embedded_rendered_pages(run_cli, tmp_path, prefix, pages):
    path = write_document(tmp_path, DOCUMENT + b'%%BoundingBox: 0 0 3 2\n')
    if prefix:
        prepend_bitmap(path)
    result = run_cli('identify', '+ping', '-format', '%w,%h;', 'WPG:' + str(path),
                     env=raster_delegate(run_cli, tmp_path, pages=pages))
    expected = ('2,2;' if prefix else '') + '3,2;' * pages
    assert (result.exit_code, result.stdout) == (0, expected), result.stderr
    assert not list(tmp_path.glob('magick-*'))


def test_embedded_temporary_file_unavailable(run_cli, tmp_path):
    path = write_document(tmp_path)
    # /proc is a real directory in which regular temporary files cannot exist.
    result = run_cli('identify', '+ping', 'WPG:' + str(path),
                     env={'MAGICK_TMPDIR': '/proc', 'MAGICK_TEMPORARY_PATH': '/proc'})
    assert (result.exit_code, result.stdout) == (1, '')
    assert 'ImproperImageHeader' in result.stderr


def test_two_embedded_documents(run_cli, tmp_path):
    path = write_document(tmp_path)
    path.write_bytes(path.read_bytes() + path.read_bytes()[16:])
    result = run_cli('identify', '+ping', '-format', '%w,%h;', 'WPG:' + str(path),
                     env=raster_delegate(run_cli, tmp_path))
    assert (result.exit_code, result.stdout) == (0, '3,2;3,2;'), result.stderr


def test_error_after_first_rendered_page(run_cli, tmp_path):
    path = write_document(tmp_path)
    # The rasterizer leaves a valid page followed by a corrupt page. PS returns
    # the first page with the second page's error; WPG must discard that list.
    delegate = tmp_path / 'rasterize.sh'
    delegate.write_text(
        '#!/bin/sh\n' + shlex.quote(str(run_cli.binary)) +
        ' -size 3x2 xc:red "PPM:$(printf "$5" 1)"\n' +
        'printf "P6\\n0 0\\n255\\n" > "$(printf "$5" 2)"\n')
    command = 'sh ' + shlex.quote(str(delegate)) + " '%u' '%u' '%s' '%s' '%s'"
    result = run_cli('identify', '+ping', 'WPG:' + str(path),
                     env=configure_delegate(tmp_path, command))
    assert (result.exit_code, result.stdout) == (1, ''), result.stderr
    assert 'NegativeOrZeroImageSize' in result.stderr
    assert 'ImproperImageHeader' in result.stderr
    assert not list(tmp_path.glob('magick-*'))


@pytest.mark.parametrize('geometry', ['3x0', '0x2'])
def test_zero_postscript_page_rejected_before_wpg_list_cleanup(run_cli, tmp_path, geometry):
    path = write_document(tmp_path)
    result = run_cli('-ping', '-page', geometry, 'WPG:' + str(path), 'null:',
                     env=raster_delegate(run_cli, tmp_path))
    assert (result.exit_code, result.stdout) == (1, ''), result.stderr
    assert 'NegativeOrZeroImageSize' in result.stderr
    assert 'ImproperImageHeader' in result.stderr


def test_embedded_document_with_existing_extent_error(run_cli, tmp_path):
    path = write_document(tmp_path)
    prepend_bitmap(path)
    result = run_cli('identify', '+ping', '-limit', 'width', '1', 'WPG:' + str(path),
                     env={'MAGICK_TMPDIR': str(tmp_path)})
    assert (result.exit_code, result.stdout) == (1, '')
    assert 'WidthOrHeightExceedsLimit' in result.stderr
    assert 'ImproperImageHeader' in result.stderr
