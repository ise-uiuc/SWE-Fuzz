import math
import struct

import pytest

from test_r1_documents import dcm
from test_r1_edges import dicom_tag
from test_r1_roundtrip import ok, pixels
from test_r2_matrices_miff import check_rejected


@pytest.mark.parametrize('explicit,big', [(False, False), (True, False), (True, True)])
@pytest.mark.parametrize('maps', [False, True])
@pytest.mark.parametrize('element,value,message', [
    (2, 0, 'ImproperImageHeader'), (2, 5, 'ImproperImageHeader'),
    (0x10, 0, 'ImproperImageHeader'), (0x11, 0, 'ImproperImageHeader'),
    (0x100, 0, 'ImproperImageHeader'), (0x100, 33, 'ImproperImageHeader'),
    (0x101, 0, 'ImproperImageHeader'), (0x101, 17, 'ImproperImageHeader'),
    (0x3002, 0, 'ImproperImageHeader'), (0x3002, 3, 'ImproperImageHeader'),
])
def test_dicom_invalid_parameters_after_palettes(run_cli, tmp_path, explicit, big, maps, element, value, message):
    order = '>' if big else '<'
    data = dcm(explicit=explicit, big=big)
    offset = data.index(struct.pack(order + 'HH', 0x7fe0, 0x10))
    tags = b''
    if maps:
        for kind in (0x1200, 0x1201, 0x1202, 0x1203):
            tags += dicom_tag(0x28, kind, 'OW', bytes(32), order, explicit)
    tags += dicom_tag(0x28, element, 'US', struct.pack(order + 'H', value), order, explicit)
    path = tmp_path / 'invalid.dcm'
    path.write_bytes(data[:offset] + tags + data[offset:])
    check_rejected(run_cli, path, message, tmp_path)


@pytest.mark.parametrize('depth', [9, 10, 12, 15])
def test_dicom_scale_table_size_guard(run_cli, tmp_path, depth):
    path = tmp_path / 'too-small.dcm'
    path.write_bytes(dcm(depth=depth))
    check_rejected(run_cli, path, 'InsufficientImageDataInFile', tmp_path)


@pytest.mark.parametrize('value', [b'1.2.840.10008.1.2.foo', b'1.2.840.10008.1.2.', b'1.2.840.10008.1.2.4.invalid'])
def test_dicom_invalid_transfer_syntax_suffix(run_cli, tmp_path, value):
    data = dcm()
    old = dicom_tag(2, 0x10, 'UI', b'1.2.840.10008.1.2.1')
    path = tmp_path / 'syntax.dcm'
    path.write_bytes(data.replace(old, dicom_tag(2, 0x10, 'UI', value)))
    # A parsed type 4 with no numeric subtype retains the JPEG default.
    check_rejected(run_cli, path, 'CorruptImageError' if value.endswith(b'.invalid') else 'ImproperImageHeader', tmp_path)


@pytest.mark.parametrize('maps', [False, True])
@pytest.mark.parametrize('length', [2, 4, 5])
def test_dicom_short_explicit_vr_after_valid_frame(run_cli, tmp_path, maps, length):
    data = dcm()[:-16]
    tags = b''
    if maps:
        for kind in (0x1200, 0x1201, 0x1202, 0x1203):
            tags += dicom_tag(0x28, kind, 'OW', bytes(32))
    # A second frame has inherited dimensions and a populated scaling table.
    path = tmp_path / 'short-vr.dcm'
    path.write_bytes(data + tags + struct.pack('<HH', 0x7777, 1) + b'OB\0\0' + struct.pack('<I', 2) + b'ab' + (struct.pack('<HH', 0x28, 4) + b'C')[:length])
    check_rejected(run_cli, path, 'ImproperImageHeader', tmp_path)


@pytest.mark.parametrize('signed', [0, 1, 2, 65535])
@pytest.mark.parametrize('polarity', [False, True])
def test_dicom_signed_word_pixels(run_cli, tmp_path, signed, polarity):
    data = bytearray(dcm(depth=16, mono='MONOCHROME1 ' if polarity else 'MONOCHROME2'))
    struct.pack_into('<H', data, data.index(struct.pack('<HH', 0x28, 0x103)) + 8, signed)
    offset = data.index(b'\xe0\x7f\x10\0')
    values = [0, 32767, 32768, 65535]
    data[offset + 12:offset + 20] = struct.pack('<4H', *values)
    path = tmp_path / 'signed.dcm'
    path.write_bytes(data)
    expected = []
    for value in values:
        value = value - 65536 if signed != 0 and value >= 32768 else value
        if polarity:
            value = 65535 - value
        # The header is read as a signed short: 65535 becomes size_t(-1).
        if signed == 1:
            value -= 32767
        expected.extend([math.floor((value & 65535) * 255 / 65535 + 0.5)] * 3)
    assert pixels(run_cli, path, tmp_path) == bytes(expected)


@pytest.mark.parametrize('window,center,width', [('128', 128, 128), ('x256', 0, 256), ('128x1', 128, 1), ('0x256', 0, 256)])
@pytest.mark.parametrize('rescale', [False, True])
def test_dicom_window_partial_geometry_and_thresholds(run_cli, tmp_path, window, center, width, rescale):
    data = bytearray(dcm())
    offset = data.index(b'\xe0\x7f\x10\0')
    values = [0, 64, 128, 255]
    data[offset + 12:offset + 16] = bytes(values)
    path = tmp_path / 'window.dcm'
    path.write_bytes(data)
    result = []
    for value in values:
        if rescale:
            low = math.ceil(center - (width - 1) / 2 - 0.5)
            high = math.floor(center + (width - 1) / 2 + 0.5)
            value = 0 if value <= low else 255 if value > high else int(255 * ((value - center - 0.5) / (width - 1) + 0.5))
        result.extend([value] * 3)
    assert pixels(run_cli, path, tmp_path, '-define', 'dcm:window=' + window,
                  '-define', 'dcm:rescale=' + str(rescale).lower()) == bytes(result)


@pytest.mark.parametrize('table', [False, True])
@pytest.mark.parametrize('change', ['wrong-tag', 'short-length', 'eof', 'huge-table', 'short-table'])
def test_dicom_invalid_rle_tables(run_cli, tmp_path, table, change):
    data = dcm().replace(b'1.2.840.10008.1.2.1', b'1.2.840.10008.1.2.5')
    data = data[:data.index(b'\xe0\x7f\x10\0')]
    item = lambda raw: struct.pack('<HHI', 0xfffe, 0xe000, len(raw)) + raw
    data += b'\xe0\x7f\x10\0OB\0\0\xff\xff\xff\xff'
    message = 'ImproperImageHeader'
    if change == 'huge-table':
        data += struct.pack('<HHI', 0xfffe, 0xe000, 0xffffffff)
        message = 'InsufficientImageDataInFile'
    elif change == 'short-table':
        data += struct.pack('<HHI', 0xfffe, 0xe000, 16) + bytes(4)
    else:
        data += item(struct.pack('<I', 0) if table else b'')
        if change == 'wrong-tag':
            data += struct.pack('<HHI', 0xfffe, 0xe0dd, 66) + bytes(66)
        elif change == 'short-length':
            data += item(bytes(64))
        else:
            data += b'\xfe\xff'
    path = tmp_path / 'invalid-rle.dcm'
    path.write_bytes(data)
    check_rejected(run_cli, path, message, tmp_path)
