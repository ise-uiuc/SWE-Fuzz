import struct

import pytest

from test_r1_edges import pict_stream
from test_r1_roundtrip import ok, pixels
from test_r2_matrices_miff import check_rejected


def shorts(*values):
    return struct.pack('>' + 'H' * len(values), *values)


def longs(*values):
    return struct.pack('>' + 'I' * len(values), *values)


def pixmap(bits=32, components=3, size=8):
    return shorts(0, 0) + longs(0, 72 << 16, 72 << 16) + shorts(16, bits, components, size) + longs(0, 0, 0)


def direct_payload(bits=32, components=3, destination=None, region=False):
    rect = shorts(0, 0, 1, 4)
    payload = shorts(0, 0, 16) + rect + pixmap(bits, components, 5 if bits == 16 else 8)
    payload += rect + (destination or rect) + shorts(0)
    if region:
        payload += shorts(10) + rect
    if bits == 16:
        row = bytes([3]) + b'\x7f\xff' * 4
    else:
        raw = (bytes([128]) * 4 if components == 4 else b'') + bytes([255]) * 4 + bytes(8)
        row = bytes([len(raw) - 1]) + raw
    payload += bytes([len(row)]) + row
    return payload


@pytest.mark.parametrize('bits,components', [(16, 3), (32, 3), (32, 4)])
@pytest.mark.parametrize('code', [0x9a, 0x9b])
@pytest.mark.parametrize('resized', [False, True])
def test_pict_direct_literal_and_resize(run_cli, tmp_path, bits, components, code, resized):
    destination = shorts(0, 0, 1, 2) if resized else None
    path = tmp_path / 'direct.pict'
    path.write_bytes(pict_stream(code, direct_payload(bits, components, destination, code == 0x9b)))
    color = bytes([248]) * 3 if bits == 16 else bytes([255, 0, 0])
    assert pixels(run_cli, 'PICT:' + str(path), tmp_path) == color * (2 if resized else 4) + bytes(3 * (6 if resized else 4))


@pytest.mark.parametrize('code', [0x90, 0x91, 0x98, 0x99])
def test_pict_bitmap_unpack_literals(run_cli, tmp_path, code):
    rect = shorts(0, 0, 1, 8)
    payload = shorts(8) + rect + rect * 2 + shorts(0)
    if code in (0x91, 0x99):
        payload += shorts(10) + rect
    payload += b'\x02\0\0'
    path = tmp_path / 'bitmap.pict'
    # The unpaletted bitmap tile is DirectClass; decoded zero pixels are black.
    path.write_bytes(pict_stream(code, payload))
    assert pixels(run_cli, 'PICT:' + str(path), tmp_path) == bytes(24)


@pytest.mark.parametrize('field', [0, 1, 2, 3])
def test_pict_negative_frame_coordinate(run_cli, tmp_path, field):
    data = pict_stream(0, b'')
    struct.pack_into('>H', data, 514 + field * 2, 0x8000)
    path = tmp_path / 'coordinate.pict'
    path.write_bytes(data)
    check_rejected(run_cli, 'PICT:' + str(path), 'ImproperImageHeader', tmp_path)


@pytest.mark.parametrize('offset,value', [(522, 0x12), (523, 3), (524, 0), (518, 0), (520, 0)])
def test_pict_invalid_version_or_zero_frame(run_cli, tmp_path, offset, value):
    data = pict_stream(0, b'')[512:]
    # Bare PICT size must match the full file and have nonnegative char bytes.
    struct.pack_into('>H', data, 0, len(data))
    if offset in (518, 520):
        struct.pack_into('>H', data, offset - 512, value)
    else:
        data[offset - 512] = value
    path = tmp_path / 'header.pict'
    path.write_bytes(data)
    check_rejected(run_cli, 'PICT:' + str(path), 'ImproperImageHeader', tmp_path)


@pytest.mark.parametrize('code,payload,message', [
    (0x01, shorts(10, 0, 0, 0x8000, 4), 'ImproperImageHeader'),
    (0x12, shorts(1) + bytes(8) + shorts(0, 0, 0, 0x8000, 4), 'ImproperImageHeader'),
    (0x12, shorts(1) + bytes(8) + shorts(0, 0, 0, 1, 4) + pixmap(bits=0), 'ImproperImageHeader'),
    (0x12, shorts(1) + bytes(8) + shorts(0, 0, 0, 1, 4) + pixmap() + longs(0) + shorts(0, 0xffff), 'InsufficientImageDataInFile'),
    (0x9a, shorts(0, 0, 16, 0, 0, 0x8000, 4), 'ImproperImageHeader'),
    (0x98, shorts(0x8008, 0, 0, 1, 4) + pixmap(bits=0), 'ImproperImageHeader'),
    (0x99, shorts(8, 0, 0, 1, 4) + shorts(0, 0, 1, 4) * 2 + shorts(0, 65535), 'InsufficientImageDataInFile'),
    (0x9a, direct_payload()[:50] + shorts(0, 0, 0x8000, 4), 'ImproperImageHeader'),
    (0x9a, direct_payload()[:58] + shorts(0, 0, 0x8000, 4), 'ImproperImageHeader'),
    (0x9a, direct_payload()[:68] + b'\0', 'UnableToUncompressImage'),
    (0x9a, direct_payload()[:68] + b'\x10\0', 'UnableToUncompressImage'),
    (0xa1, shorts(0, 30) + bytes(4), 'UnableToReadImageData'),
    (0x8200, longs(65535), 'InsufficientImageDataInFile'),
    (0x8200, longs(300) + bytes(24) + shorts(0, 0, 0x8000, 4), 'ImproperImageHeader'),
    (0x8200, longs(300) + bytes(24) + shorts(0, 0, 1, 4) + bytes(122), 'ImproperImageHeader'),
])
def test_pict_invalid_opcode_data(run_cli, tmp_path, code, payload, message):
    path = tmp_path / 'invalid.pict'
    path.write_bytes(pict_stream(code, payload))
    check_rejected(run_cli, 'PICT:' + str(path), message, tmp_path)


@pytest.mark.parametrize('bits,components,size', [(0, 3, 8), (33, 3, 8), (32, 0, 8), (32, 5, 8), (32, 3, 0)])
def test_pict_bad_pixmap_fields(run_cli, tmp_path, bits, components, size):
    payload = shorts(0, 0, 16, 0, 0, 1, 4) + pixmap(bits, components, size)
    path = tmp_path / 'pixmap.pict'
    path.write_bytes(pict_stream(0x9a, payload))
    check_rejected(run_cli, 'PICT:' + str(path), 'ImproperImageHeader', tmp_path)
