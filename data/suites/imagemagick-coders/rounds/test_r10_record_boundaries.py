import struct

import pytest

from test_r1_edges import pict_stream, pcx_image
from test_r1_rasters import bmp
from test_r1_roundtrip import ok, pixels
from test_r2_pict import pixmap, shorts, longs
from test_r2_psd import flat_psd


@pytest.mark.parametrize('name', [b'a', b'ab', b'abc'])
@pytest.mark.parametrize('kind', [0x3ed, 0x421, 0x1234])
def test_psd_named_resource_records(run_cli, tmp_path, name, kind):
    value = b'ABCD'  # Too short to contain resolution or a merged-image flag.
    resource = b'8BIM' + shorts(kind) + bytes([len(name)]) + name
    resource += bytes((len(name) + 1) % 2) + longs(len(value)) + value
    path = tmp_path / 'named.psd'
    path.write_bytes(flat_psd(width=2, height=2, resources=resource))
    assert pixels(run_cli, path, tmp_path) == bytes(12)
    assert ok(run_cli, 'identify', '+ping', '-format', '%[profiles]', path).stdout == '8bim'


@pytest.mark.parametrize('name_length', [9, 10, 255])
def test_psd_resource_name_overruns_container(run_cli, tmp_path, name_length):
    resource = b'8BIM' + shorts(0x1234) + bytes([name_length]) + bytes(9)
    path = tmp_path / 'name.psd'
    path.write_bytes(flat_psd(width=2, height=2, resources=resource))
    # An incomplete name ends resource parsing, retaining the 8BIM container.
    assert ok(run_cli, 'identify', '+ping', '-format', '%[profiles]', path).stdout == '8bim'
    assert pixels(run_cli, path, tmp_path) == bytes(12)


@pytest.mark.parametrize('bits', [3, 5, 7, 9, 15, 24, 31])
@pytest.mark.parametrize('code', [0x9a, 0x9b])
def test_pict_nonstandard_unpack_depth(run_cli, tmp_path, bits, code):
    rect = shorts(0, 0, 1, 8)
    payload = shorts(0, 0, 8) + rect + pixmap(bits, 3, 8) + rect * 2 + shorts(0)
    if code == 0x9b:
        payload += shorts(10) + rect
    # UnpackScanline's default case returns its initially zeroed buffer.
    payload += b'\x09\x07' + b'\xff' * 8
    raw = pict_stream(code, payload)
    raw[514:522] = rect
    path = tmp_path / 'depth.pict'
    path.write_bytes(raw)
    assert pixels(run_cli, 'PICT:' + str(path), tmp_path) == bytes(24)


@pytest.mark.parametrize('bits', [1, 2, 4, 8])
def test_pict_uncompressed_scanline_exceeds_pixel_buffer(run_cli, tmp_path, bits):
    rect = shorts(0, 0, 4, 32767)
    payload = shorts(0x8001) + rect + pixmap(bits, 1, bits)
    payload += longs(0) + shorts(0, 0) + shorts(0, 0, 0, 0)
    payload += rect * 2 + shorts(0) + bytes(4)
    raw = pict_stream(0x98, payload)
    # Keep the tile-size-to-file-size check satisfied using trailing NOPs.
    raw += bytes(17000)
    path = tmp_path / 'stride.pict'
    path.write_bytes(raw)
    result = run_cli('identify', '+ping', '-limit', 'width', 'unlimited', 'PICT:' + str(path))
    assert result.exit_code == 1
    assert 'UnableToUncompressImage' in result.stderr


@pytest.mark.parametrize('retained', [2, 3])
@pytest.mark.parametrize('dcx', [False, True])
def test_pcx_eof_in_bits_per_pixel(run_cli, tmp_path, retained, dcx):
    raw = pcx_image()[:retained]
    if dcx:
        raw = struct.pack('<1025I', 987654321, 4100, *([0] * 1023)) + raw
    path = tmp_path / 'short.pcx'
    path.write_bytes(raw)
    result = run_cli('identify', '+ping', ('DCX:' if dcx else 'PCX:') + str(path))
    assert result.exit_code == 1
    assert 'ImproperImageHeader' in result.stderr


@pytest.mark.parametrize('bits', [16, 24, 32, 64])
def test_bmp_color_count_exceeds_entire_truecolor_file(run_cli, tmp_path, bits):
    raw = bytearray(bmp(bits=bits, raster=bytes(64)))
    struct.pack_into('<I', raw, 46, len(raw) + 1)
    path = tmp_path / 'colors.bmp'
    path.write_bytes(raw)
    result = run_cli('identify', '+ping', str(path))
    assert result.exit_code == 1
    assert 'InsufficientImageDataInFile' in result.stderr
