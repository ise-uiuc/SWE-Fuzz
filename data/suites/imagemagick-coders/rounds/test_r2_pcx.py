import struct

import pytest

from test_r1_edges import pcx_image
from test_r1_roundtrip import ok, pixels
from test_r2_matrices_miff import check_rejected


def dcx_frame(frame):
    return struct.pack('<I', 987654321) + struct.pack('<1024I', 4100, *([0] * 1023)) + frame


@pytest.mark.parametrize('wrapped', [False, True])
@pytest.mark.parametrize('change,message', [
    ('identifier', 'ImproperImageHeader'), ('bits', 'ImproperImageHeader'),
    ('left', 'ImproperImageHeader'), ('top', 'ImproperImageHeader'),
    ('planes-zero', 'ImproperImageHeader'), ('planes-seven', 'ImproperImageHeader'),
    ('stride-zero', 'ImproperImageHeader'), ('stride-short', 'ImproperImageHeader'),
    ('stride-huge', 'ImproperImageHeader'), ('huge-area', 'InsufficientImageDataInFile'),
    ('palette-short', 'UnexpectedEndOfFile'), ('raw-short', 'UnexpectedEndOfFile'),
    ('rle-short', 'UnexpectedEndOfFile'), ('rle-value-short', 'UnexpectedEndOfFile'),
    ('header-short', 'UnexpectedEndOfFile'), ('header-map-short', 'ImproperImageHeader'),
])
def test_pcx_and_dcx_reject_malformed_frames(run_cli, tmp_path, wrapped, change, message):
    data = bytearray(pcx_image())
    offsets = {'identifier': (0, 'B', 9), 'bits': (3, 'B', 3),
               'left': (4, 'H', 10), 'top': (6, 'H', 10),
               'planes-zero': (65, 'B', 0), 'planes-seven': (65, 'B', 7),
               'stride-zero': (66, 'H', 0), 'stride-short': (66, 'H', 1),
               'stride-huge': (66, 'H', 65535)}
    if change in offsets:
        offset, code, value = offsets[change]
        struct.pack_into('<' + code, data, offset, value)
    elif change == 'huge-area':
        struct.pack_into('<HH', data, 8, 65535, 65535)
    elif change == 'palette-short':
        data = data[:128 + 18 + 1 + 12]
    elif change == 'raw-short':
        data = data[:128]
    elif change.startswith('rle-'):
        data[2] = 1
        data = data[:128] + (b'\xc1' if change == 'rle-value-short' else b'')
    elif change == 'header-short':
        data = data[:12]
    else:
        data = data[:32]
    path = tmp_path / ('invalid.dcx' if wrapped else 'invalid.pcx')
    path.write_bytes(dcx_frame(data) if wrapped else data)
    if wrapped and change == 'stride-huge':
        # The page table makes the blob large enough to pass the size guard.
        message = 'UnexpectedEndOfFile'
    check_rejected(run_cli, path, message, tmp_path)


@pytest.mark.parametrize('bits,planes', [(1, 1), (1, 2), (1, 3), (1, 4), (1, 5), (1, 6), (2, 1), (4, 1), (8, 1)])
@pytest.mark.parametrize('width', [1, 8, 9, 17])
@pytest.mark.parametrize('version', [2, 3, 5])
def test_pcx_palette_bit_patterns(run_cli, tmp_path, bits, planes, width, version):
    data = bytearray(pcx_image(bits, planes, width, version=version))
    palette = bytes(v for i in range(256) for v in (i, 0, 0))
    data[16:64] = palette[:48]
    stride = (width * bits + 7) // 8
    data[128:128 + stride * planes * 2] = bytes([0xaa]) * (stride * planes * 2)
    data[-768:] = palette
    path = tmp_path / 'pattern.pcx'
    path.write_bytes(data)
    if bits == planes == 1:
        expected = bytes(v for x in range(width) for v in ([0] * 3 if x % 2 == 0 else [255] * 3))
    elif planes > 1:
        # The reader combines the same set bit from each plane into an index.
        index = (1 << planes) - 1
        # Old PCX versions retain the sixteen-entry header palette.
        if version == 2 and index >= 16:
            index = 0
        if index >= 16 and version == 3:
            expected = bytes(width * 3)  # unprovided entries are zero-filled
        else:
            expected = bytes(v for x in range(width) for v in (index if x % 2 == 0 else 0, 0, 0))
    else:
        index = {2: 2, 4: 10, 8: 170}[bits]
        if bits == 8 and version == 2:
            index = 0
        expected = bytes([0 if bits == 8 and version == 3 else index, 0, 0]) * width
    assert pixels(run_cli, path, tmp_path) == expected * 2


@pytest.mark.parametrize('fmt', ['PCX', 'DCX'])
@pytest.mark.parametrize('page', ['+2+3', '+65536+65536', '-2-3'])
@pytest.mark.parametrize('units,density,expected', [('PixelsPerInch', '72x96', (72, 96)), ('PixelsPerCentimeter', '100x50', (254, 127))])
def test_pcx_writer_page_and_resolution(run_cli, tmp_path, fmt, page, units, density, expected):
    path = tmp_path / ('resolution.' + fmt.lower())
    ok(run_cli, '-size', '3x2', 'xc:red', '-type', 'TrueColor', '-page', page,
       '-units', units, '-density', density, path)
    frame = path.read_bytes()[4100:] if fmt == 'DCX' else path.read_bytes()
    left, top = (2, 3) if page == '+2+3' else (0, 0)
    assert struct.unpack_from('<6H', frame, 4) == (left, top, left + 2, top + 1, *expected)
    assert pixels(run_cli, path, tmp_path) == bytes([255, 0, 0]) * 6
