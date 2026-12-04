"""PICT opcode ordering, clip geometry and WPG palette expansion."""
import struct

import pytest

from test_r1_edges import pict_stream
from test_r1_roundtrip import pixels
from test_r2_pict import direct_payload, shorts
from test_r2_wpg import header, record


@pytest.mark.parametrize('code', [0x9a, 0x9b])
@pytest.mark.parametrize('components', [3, 4])
def test_pict_height_only_resizing(run_cli, tmp_path, code, components):
    source = tmp_path / 'taller.pict'
    source.write_bytes(pict_stream(code, direct_payload(32, components,
                                                       shorts(0, 0, 2, 4), code == 0x9b)))
    assert pixels(run_cli, 'PICT:' + str(source), tmp_path) == b'\xff\0\0' * 8


@pytest.mark.parametrize('axis', ['width', 'height'])
def test_pict_clipping_rectangle_exceeds_limit(run_cli, tmp_path, axis):
    source = tmp_path / 'clip.pict'
    rect = shorts(0, 0, 100 if axis == 'height' else 2, 100 if axis == 'width' else 4)
    source.write_bytes(pict_stream(1, shorts(10) + rect))
    result = run_cli('identify', '+ping', '-debug', 'Coder', '-limit', axis, '10',
                     'PICT:' + str(source))
    assert result.exit_code == 1
    assert 'WidthOrHeightExceedsLimit' in result.stderr


@pytest.mark.parametrize('code', [0x90, 0x91, 0x98, 0x99])
def test_pict_plain_bitmap_eof_after_tile_decode(run_cli, tmp_path, code):
    rect = shorts(0, 0, 1, 8)
    payload = shorts(1) + rect * 3 + shorts(0)
    if code in (0x91, 0x99):
        payload += shorts(10) + rect
    # No end opcode follows the single literal bitmap byte.
    source = tmp_path / 'eof.pict'
    source.write_bytes(pict_stream(code, payload + b'\xff')[:-3] + b'\xff')
    assert pixels(run_cli, 'PICT:' + str(source), tmp_path) == bytes(24)


@pytest.mark.parametrize('code', [0x9a, 0x9b])
def test_pict_embedded_marker_suppresses_following_bitmap(run_cli, tmp_path, code):
    raw = pict_stream(0x8200, struct.pack('>I', 0))[:-2]
    raw += shorts(code) + direct_payload(region=code == 0x9b) + shorts(0xff)
    source = tmp_path / 'quicktime.pict'
    source.write_bytes(raw)
    assert pixels(run_cli, 'PICT:' + str(source), tmp_path) == bytes(24)


@pytest.mark.parametrize('code', [0x0b, 0x14])
@pytest.mark.parametrize('depth', [17, 23])
def test_wpg1_existing_palette_cannot_expand_beyond_core_limit(run_cli, tmp_path, code, depth):
    palette = record(1, 0x0e, struct.pack('<HH', 0, 2) + bytes(6))
    bitmap = struct.pack('<5H', 2, 2, depth, 470, 470)
    if code == 0x14:
        bitmap = bytes(10) + bitmap
    source = tmp_path / 'expanded.wpg'
    source.write_bytes(header(1) + palette + record(1, code, bitmap) + bytes(128))
    result = run_cli('identify', '+ping', '-debug', 'Coder', str(source))
    assert result.exit_code == 1
    assert 'UnableToCreateColormap' in result.stderr
    assert 'MemoryAllocationFailed' in result.stderr


@pytest.mark.parametrize('version', [1, 2])
def test_wpg_empty_record_after_valid_bitmap(run_cli, tmp_path, version):
    if version == 1:
        bitmap = record(1, 0x0b, struct.pack('<5H', 2, 2, 24, 470, 470) + b'\x8c\0')
        tail = bytes([0x44])
    else:
        bitmap = record(2, 0x0e, struct.pack('<HHBB', 2, 2, 8, 0) + bytes(12))
        tail = b'\0\x44\0\xff'
    source = tmp_path / 'record-eof.wpg'
    source.write_bytes(header(version) + bitmap + tail)
    assert pixels(run_cli, source, tmp_path) == bytes(12)
