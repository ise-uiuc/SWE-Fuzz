"""Exercise unusual file states through the public magick command line."""
import struct

import pytest

from test_r1_edges import pict_stream
from test_r1_rasters import bmp, viff
from test_r1_roundtrip import ok, pixels
from test_r1_validation import sgi_header
from test_r2_matrices_miff import check_rejected
from test_r2_pict import direct_payload, pixmap, shorts, longs
from test_r2_wpg import header, record


@pytest.mark.parametrize('kind', [1, 9])
@pytest.mark.parametrize('bits', [1, 8])
def test_tga_rejects_indexed_image_without_palette(run_cli, tmp_path, kind, bits):
    path = tmp_path / 'ramp.tga'
    raster = b'\xaa' if bits == 1 else bytes([0, 255, 0, 255, 0, 255, 0, 255])
    if kind == 9:
        raster = b'\x07' + raster
    path.write_bytes(struct.pack('<BBBHHBHHHHBB', 0, 0, kind, 0, 0, 0,
                                 0, 0, 8, 1, bits, 32) + raster + bytes(256))
    check_rejected(run_cli, path, 'ImproperImageHeader', tmp_path, '-debug', 'Coder')


def test_tga_implicit_palette_size_guard(run_cli, tmp_path):
    path = tmp_path / 'no-map.tga'
    path.write_bytes(struct.pack('<BBBHHBHHHHBB', 0, 0, 1, 0, 0, 0,
                                 0, 0, 1, 1, 16, 32) + bytes(2))
    check_rejected(run_cli, path, 'ImproperImageHeader', tmp_path, '-debug', 'Coder')


def test_tga_palette_exceeds_core_entry_limit(run_cli, tmp_path):
    path = tmp_path / 'map.tga'
    path.write_bytes(struct.pack('<BBBHHBHHHHBB', 0, 1, 1, 65535, 2, 24,
                                 0, 0, 1, 1, 8, 32) + bytes(7))
    check_rejected(run_cli, path, 'MemoryAllocationFailed', tmp_path, '-debug', 'Coder')


@pytest.mark.parametrize('field', range(4))
@pytest.mark.parametrize('location', ['clip', 'pattern', 'tile', 'source', 'destination', 'jpeg'])
def test_pict_negative_rectangles_with_coder_logging(run_cli, tmp_path, field, location):
    rect = bytearray(shorts(0, 0, 1, 4))
    struct.pack_into('>H', rect, field * 2, 0x8000)
    if location == 'clip':
        code, raw = 1, shorts(10) + rect
    elif location == 'pattern':
        code, raw = 0x12, shorts(1) + bytes(8) + shorts(0) + rect
    elif location == 'tile':
        code, raw = 0x9a, shorts(0, 0, 16) + rect
    elif location == 'jpeg':
        code, raw = 0x8200, longs(300) + bytes(24) + rect
    else:
        code, raw = 0x9a, bytearray(direct_payload())
        offset = 50 if location == 'source' else 58
        raw[offset:offset + 8] = rect
    path = tmp_path / 'rect.pict'
    path.write_bytes(pict_stream(code, raw))
    check_rejected(run_cli, 'PICT:' + str(path), 'ImproperImageHeader', tmp_path, '-debug', 'Coder')


@pytest.mark.parametrize('bits', [8, 16])
@pytest.mark.parametrize('length', [0, 7, 8, 251])
def test_pict_pattern_eof_inside_scanlines(run_cli, tmp_path, bits, length):
    raw = shorts(1) + bytes(8) + shorts(0, 0, 0, 2, 2) + pixmap(bits, 1, 8)
    raw += longs(0) + shorts(0, length) + longs(0) * (length + 1)
    if length >= 8:
        raw += shorts(10) if length > 250 else b'\x0a'
    path = tmp_path / 'pattern.pict'
    path.write_bytes(pict_stream(0x12, raw)[:-2])
    assert pixels(run_cli, 'PICT:' + str(path), tmp_path, '-debug', 'Coder') == bytes(24)


@pytest.mark.parametrize('length', [0, 1])
def test_bmp_short_signature(run_cli, tmp_path, length):
    path = tmp_path / 'short.bmp'
    path.write_bytes(b'B'[:length])
    check_rejected(run_cli, 'BMP:' + str(path), 'ImproperImageHeader', tmp_path, '-debug', 'Coder')


@pytest.mark.parametrize('bits,compression,message', [(24, 2, 'UnsupportedBitsPerPixel'),
    (8, 3, 'UnsupportedBitsPerPixel'), (24, 4, 'ImproperImageHeader'),
    (24, 5, 'ImproperImageHeader')])
def test_bmp_compression_guards_with_logging(run_cli, tmp_path, bits, compression, message):
    path = tmp_path / 'compression.bmp'
    path.write_bytes(bmp(bits=bits, compression=compression))
    check_rejected(run_cli, path, message, tmp_path, '-debug', 'Coder')


@pytest.mark.parametrize('version', [1, 2])
@pytest.mark.parametrize('part', ['kind', 'length', 'long-length'])
def test_wpg_eof_in_record_header(run_cli, tmp_path, version, part):
    tail = b'' if part == 'kind' else b'\x0b' if version == 1 else b'\0\x0e'
    if part == 'long-length':
        tail += (b'\xff\x01' if version == 1 else b'\xff')
    path = tmp_path / 'record.wpg'
    path.write_bytes(header(version) + tail)
    message = 'ImproperImageHeader' if version == 1 and part == 'long-length' else 'ImageFileDoesNotContainAnyImageData'
    check_rejected(run_cli, path, message, tmp_path, '-debug', 'Coder')


@pytest.mark.parametrize('kind', [0x0b, 0x14])
@pytest.mark.parametrize('density', [(0, 470), (470, 0), (0, 0)])
def test_wpg1_zero_resolution_component(run_cli, tmp_path, kind, density):
    raw = struct.pack('<5H', 2, 2, 24, *density)
    if kind == 0x14:
        raw = bytes(10) + raw
    path = tmp_path / 'density.wpg'
    path.write_bytes(header(1) + record(1, kind, raw + b'\x8c\0'))
    assert pixels(run_cli, path, tmp_path, '-debug', 'Coder') == bytes(12)
    # A zero component leaves both default resolution values unchanged.
    expected = '72,72' if kind == 0x0b else '28.346456692913385,28.346456692913385'
    assert ok(run_cli, 'identify', '+ping', '-format', '%x,%y', path).stdout == expected


@pytest.mark.parametrize('storage,pack', [(2, 'h'), (4, 'i'), (5, 'f')])
def test_viff_big_endian_map_swapping(run_cli, tmp_path, storage, pack):
    data = bytearray(viff())[:1024]
    for field, value in ((13, 1), (14, storage), (15, 3), (16, 2)):
        struct.pack_into('>I', data, 520 + 4 * field, value)
    data += struct.pack('>' + pack * 6, 0, 255, 0, 0, 0, 0) + bytes([1]) * 4
    path = tmp_path / 'map.viff'
    path.write_bytes(data)
    assert pixels(run_cli, path, tmp_path, '-debug', 'Coder') == b'\xff\0\0' * 4


@pytest.mark.parametrize('length', [24, 103, 108, 511])
def test_sgi_short_name_or_filler(run_cli, tmp_path, length):
    path = tmp_path / 'header.sgi'
    path.write_bytes(sgi_header()[:length])
    check_rejected(run_cli, path, 'ImproperImageHeader', tmp_path, '-debug', 'Coder')
