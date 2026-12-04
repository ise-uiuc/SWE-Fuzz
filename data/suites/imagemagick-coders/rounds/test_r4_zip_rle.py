import struct
import zlib

import pytest

from test_r1_roundtrip import pixels
from test_r2_embedded import encapsulated_dcm
from test_r2_matrices_miff import check_rejected


def zipped_layer(payload, declared=None, mask=False, depth=8, compression=2):
    header = b'8BPS' + struct.pack('>H', 1) + bytes(6)
    header += struct.pack('>HIIHH', 3, 2, 2, depth, 3)
    channels = [(i, bytes(2) + bytes(4 * (depth // 8))) for i in range(3)]
    if mask:
        channels.append((-2, struct.pack('>H', compression) + payload))
    if not mask:
        channels[0] = (0, struct.pack('>H', compression) + payload)
    record = struct.pack('>4IH', 0, 0, 2, 2, len(channels))
    for index, channel in channels:
        size = declared if index == (-2 if mask else 0) and declared is not None else len(channel)
        record += struct.pack('>hI', index, size)
    mask_record = struct.pack('>4I', 0, 0, 2, 2) + bytes(4) if mask else b''
    extra = struct.pack('>I', len(mask_record)) + mask_record + bytes(4) + b'\x03RGB'
    record += b'8BIMnorm\xff\0\0\0' + struct.pack('>I', len(extra)) + extra
    layer = struct.pack('>h', 1) + record + b''.join(c for _, c in channels)
    layer += bytes(len(layer) % 2)
    outer = struct.pack('>I', len(layer)) + layer + bytes(4)
    return header + bytes(8) + struct.pack('>I', len(outer)) + outer + bytes(2 + 12 * (depth // 8))


@pytest.mark.parametrize('mask', [False, True])
@pytest.mark.parametrize('compression', [2, 3])
@pytest.mark.parametrize('case,message', [
    ('empty', 'UnableToDecompressImage'),
    ('invalid', 'UnableToDecompressImage'),
    ('checksum', 'UnableToDecompressImage'),
    ('large', 'ImproperImageHeader'),
    ('short-read', 'UnexpectedEndOfFile'),
])
def test_psd_bad_zip_channels(run_cli, tmp_path, mask, compression, case, message):
    # A checksum error is seen before the four-pixel output buffer is filled.
    payload = zlib.compress(b'\xff')
    declared = None
    if case == 'empty':
        payload = b''
    elif case == 'invalid':
        payload = b'not a zlib stream'
    elif case == 'checksum':
        payload = payload[:-1] + bytes([payload[-1] ^ 1])
    elif case == 'large':
        declared = 10000
    elif case == 'short-read':
        declared = 100
    path = tmp_path / 'bad-channel.psd'
    path.write_bytes(zipped_layer(payload, declared, mask, compression=compression))
    check_rejected(run_cli, path, message, tmp_path)


@pytest.mark.parametrize('depth', [8, 16, 32])
@pytest.mark.parametrize('compression', [2, 3])
def test_psd_zip_empty_expansion_is_zero_filled(run_cli, tmp_path, depth, compression):
    path = tmp_path / 'empty-expansion.psd'
    path.write_bytes(zipped_layer(zlib.compress(b''), depth=depth, compression=compression))
    assert pixels(run_cli, str(path) + '[1]', tmp_path) == bytes(12)


def rgb_rle_dcm(depth, packets, segments=1, table=False):
    start = 72 if table and segments > 1 else 64
    encoded = struct.pack('<16I', segments, start, start + len(packets[0]), *([0] * 13))
    encoded += b''.join(packets)
    data = bytearray(encapsulated_dcm(encoded, '1.2.840.10008.1.2.5', table=table))
    for element, value in ((2, 3), (0x100, 16), (0x101, depth)):
        offset = data.index(struct.pack('<HH', 0x28, element))
        struct.pack_into('<H', data, offset + 8, value)
    if depth == 12:
        # The scaling table requires the blob to contain at least 4096 bytes.
        offset = data.index(b'\xe0\x7f\x10\0')
        data[offset:offset] = struct.pack('<HH', 0x7777, 1) + b'OB\0\0' + struct.pack('<I', 4096) + bytes(4096)
    return data


@pytest.mark.parametrize('depth', [12, 16])
@pytest.mark.parametrize('table', [False, True])
@pytest.mark.parametrize('literal', [False, True])
def test_dicom_rle_short_rgb_samples(run_cli, tmp_path, depth, table, literal):
    raw = bytes([255]) * 24
    packet = bytes([23]) + raw if literal else b'\xe9\xff'
    path = tmp_path / 'rgb-short.dcm'
    path.write_bytes(rgb_rle_dcm(depth, [packet], table=table))
    assert pixels(run_cli, path, tmp_path) == bytes([255]) * 12


@pytest.mark.parametrize('table', [False, True])
@pytest.mark.parametrize('fix_order', [False, True])
def test_dicom_rle_rgb_byte_plane_order(run_cli, tmp_path, table, fix_order):
    first = b'\x0b' + bytes([0x12, 0x34, 0x56]) * 4
    second = b'\x0b' + bytes([0x78, 0x9a, 0xbc]) * 4
    path = tmp_path / 'rgb-planes.dcm'
    path.write_bytes(rgb_rle_dcm(16, [first, second], segments=2, table=table))
    # ReadDCMPixels assembles two eight-bit planes with either byte order.
    expected = bytes([0x78, 0x9a, 0xbc] if fix_order else [0x12, 0x34, 0x56]) * 4
    assert pixels(run_cli, path, tmp_path, '-define', 'dcm:fix-byte-order=' + str(fix_order).lower()) == expected
