import struct

import pytest

from test_r1_edges import pict_stream
from test_r1_roundtrip import ok, pixels
from test_r2_pict import shorts, longs, pixmap, direct_payload
from test_r2_matrices_miff import check_rejected


@pytest.mark.parametrize('code', [0x90, 0x91, 0x98, 0x99])
@pytest.mark.parametrize('bits,packed', [(1, 0xff), (2, 0x55), (4, 0x11), (8, 1)])
@pytest.mark.parametrize('sequential', [False, True])
def test_pict_explicit_color_table_indices_and_sequential_flag(run_cli, tmp_path, code, bits, packed, sequential):
    rect = shorts(0, 0, 1, 8)
    payload = shorts(0x8008) + rect + pixmap(bits, 1, bits)
    payload += longs(0) + shorts(0x8000 if sequential else 0, 1)
    # Opposite indices make sequential and indexed tables distinguishable.
    payload += shorts(1, 65535, 0, 0) + shorts(0, 0, 0, 65535)
    payload += rect * 2 + shorts(0)
    if code in (0x91, 0x99):
        payload += shorts(10) + rect
    payload += b'\x09\x07' + bytes([packed]) * 8
    data = pict_stream(code, payload)
    data[514:522] = rect
    path = tmp_path / 'indexed.pict'
    path.write_bytes(data)
    assert pixels(run_cli, 'PICT:' + str(path), tmp_path, '-debug', 'Coder') == (b'\0\0\xff' if sequential else b'\xff\0\0') * 8


@pytest.mark.parametrize('code', [0x90, 0x91, 0x98, 0x99])
def test_pict_eof_in_color_table(run_cli, tmp_path, code):
    payload = shorts(0x8008, 0, 0, 1, 8) + pixmap(8, 1, 8)
    payload += longs(0) + shorts(0, 3) + shorts(0, 65535)
    path = tmp_path / 'short-table.pict'
    path.write_bytes(pict_stream(code, payload)[:-2])
    check_rejected(run_cli, 'PICT:' + str(path), 'InsufficientImageDataInFile', tmp_path, '-debug', 'Coder')


@pytest.mark.parametrize('code', [0x91, 0x99, 0x9b])
def test_pict_eof_inside_region_before_raster(run_cli, tmp_path, code):
    if code == 0x9b:
        payload = direct_payload(region=False)[:68]
    else:
        rect = shorts(0, 0, 1, 8)
        payload = shorts(8) + rect * 3 + shorts(0)
    path = tmp_path / 'short-region.pict'
    path.write_bytes(pict_stream(code, payload + shorts(40) + b'xy')[:-2])
    check_rejected(run_cli, 'PICT:' + str(path), 'UnableToUncompressImage', tmp_path, '-debug', 'Coder')


@pytest.mark.parametrize('code', [0x01, 0x12, 0x13, 0x14, 0x70, 0x75, 0xc00, 0x8100, 0x7fff, 0x20])
def test_pict_truncated_skip_loop_with_debug(run_cli, tmp_path, code):
    payload = shorts(20) if code in (1, 0x70, 0x75, 0x8100) else shorts(2) if code in (0x12, 0x13, 0x14) else b''
    path = tmp_path / 'skip.pict'
    path.write_bytes(pict_stream(code, payload)[:-2])
    assert pixels(run_cli, 'PICT:' + str(path), tmp_path, '-debug', 'Coder') == bytes(24)


@pytest.mark.parametrize('version', [1, 2])
@pytest.mark.parametrize('offset,value', [(522, 0x12), (523, 3), (524, 0), (525, 0)])
def test_pict_version_errors_in_standard_header(run_cli, tmp_path, version, offset, value):
    data = pict_stream(0, b'', version=version)
    # Version 1 begins at byte 522; version 2 adds an alignment byte.
    if version == 1:
        offset = min(offset, 523)
    data[offset] = value
    path = tmp_path / 'version.pict'
    path.write_bytes(data)
    check_rejected(run_cli, 'PICT:' + str(path), 'ImproperImageHeader', tmp_path, '-debug', 'Coder')


@pytest.mark.parametrize('length', [0, 1, 2, 3, 4])
def test_pict_small_comment_lengths(run_cli, tmp_path, length):
    path = tmp_path / 'comment.pict'
    path.write_bytes(pict_stream(0xa1, shorts(0x111, length) + bytes(length)))
    assert ok(run_cli, 'identify', '-debug', 'Coder', '-format', '%w,%h,%[profiles]', 'PICT:' + str(path)).stdout == '4,2,'


@pytest.mark.parametrize('limit', ['width', 'height'])
def test_pict_resize_failure_retains_decoded_tile(run_cli, tmp_path, limit):
    dest = shorts(0, 0, 100 if limit == 'height' else 1, 100 if limit == 'width' else 4)
    path = tmp_path / 'resize.pict'
    path.write_bytes(pict_stream(0x9a, direct_payload(destination=dest)))
    result = run_cli('identify', '+ping', '-debug', 'Coder', '-limit', limit, '10', 'PICT:' + str(path))
    assert result.exit_code == 1
    assert 'WidthOrHeightExceedsLimit' in result.stderr


@pytest.mark.parametrize('code', [0x90, 0x98, 0x9a, 0x9b])
def test_pict_tile_area_larger_than_blob(run_cli, tmp_path, code):
    rect = shorts(0, 0, 100, 100)
    prefix = shorts(0, 0, 400) if code >= 0x9a else shorts(0x8008 if code == 0x98 else 8)
    payload = prefix + rect
    if code != 0x90:
        payload += pixmap(32 if code >= 0x9a else 8, 3 if code >= 0x9a else 1, 8)
    if code == 0x98:
        payload += longs(0) + shorts(0, 0) + shorts(0, 0, 0, 0)
    payload += rect * 2 + shorts(0)
    if code == 0x9b:
        payload += shorts(10) + rect
    path = tmp_path / 'oversize-tile.pict'
    path.write_bytes(pict_stream(code, payload))
    check_rejected(run_cli, 'PICT:' + str(path), 'InsufficientImageDataInFile', tmp_path, '-debug', 'Coder')


def test_pict_reserved_opcode_length_exceeds_bare_picture(run_cli, tmp_path):
    data = pict_stream(0x7fff, b'')[512:]
    struct.pack_into('>H', data, 0, len(data))
    path = tmp_path / 'bare.pict'
    path.write_bytes(data)
    check_rejected(run_cli, 'PICT:' + str(path), 'InsufficientImageDataInFile', tmp_path, '-debug', 'Coder')
