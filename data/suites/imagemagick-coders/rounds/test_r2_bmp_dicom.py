import struct

import pytest

from test_r1_documents import dcm
from test_r1_edges import dicom_tag
from test_r1_rasters import bmp
from test_r1_roundtrip import ok, pixels
from test_r2_matrices_miff import check_rejected


@pytest.mark.parametrize('compression', [4, 5])
def test_bmp_embedded_picture(run_cli, tmp_path, compression):
    # This build has no JPEG/PNG delegates; BlobToImage falls back to BMP.
    nested = bmp(bits=24, raster=b'\0\0\xff' * 8)
    path = tmp_path / 'embedded.bmp'
    path.write_bytes(bmp(bits=24, compression=compression, raster=nested))
    assert pixels(run_cli, path, tmp_path) == bytes([255, 0, 0]) * 8


@pytest.mark.parametrize('header_size', [12, 40, 64])
def test_bmp_os2_color_icon(run_cli, tmp_path, header_size):
    data = bytearray(bmp(bits=24, header_size=header_size, raster=bytes(24)))
    data[:2] = b'CI'
    path = tmp_path / 'icon.bmp'
    path.write_bytes(data)
    assert pixels(run_cli, path, tmp_path) == bytes(24)


@pytest.mark.parametrize('header_size', [52, 56, 65, 68, 80, 120])
def test_bmp_less_common_dib_sizes(run_cli, tmp_path, header_size):
    path = tmp_path / 'dib.bmp'
    # Extra trailing bytes satisfy readers that consume extended color fields.
    path.write_bytes(bmp(bits=24, header_size=header_size, raster=bytes(128)))
    assert pixels(run_cli, path, tmp_path, '-define', 'bmp:ignore-filesize=true') == bytes(24)


@pytest.mark.parametrize('offset,value,message', [
    (14, 125, 'ImproperImageHeader'), (46, 10000, 'InsufficientImageDataInFile'),
    (10, 0xffffffff, 'InsufficientImageDataInFile'), (18, 100000, 'InsufficientImageDataInFile'),
])
def test_bmp_additional_validation(run_cli, tmp_path, offset, value, message):
    data = bytearray(bmp(bits=24, raster=bytes(24)))
    struct.pack_into('<I', data, offset, value)
    path = tmp_path / 'invalid.bmp'
    path.write_bytes(data)
    check_rejected(run_cli, path, message, tmp_path)


@pytest.mark.parametrize('compression', [1, 2, 4, 5, 6])
def test_bmp_topdown_compression_rejected(run_cli, tmp_path, compression):
    path = tmp_path / 'topdown.bmp'
    path.write_bytes(bmp(bits=32, compression=compression, raster=bytes(32), topdown=True))
    check_rejected(run_cli, path, 'CompressNotSupported', tmp_path)


@pytest.mark.parametrize('header_size', [52, 56, 108, 124])
def test_bmp_invalid_color_icon_dib_size(run_cli, tmp_path, header_size):
    data = bytearray(bmp(bits=24, header_size=header_size, raster=bytes(24)))
    data[:2] = b'CI'
    path = tmp_path / 'invalid.bmp'
    path.write_bytes(data)
    check_rejected(run_cli, path, 'ImproperImageHeader', tmp_path)


@pytest.mark.parametrize('bits,compression', [(8, 6), (24, 6), (16, 6), (32, 6)])
def test_bmp_alpha_bitfields(run_cli, tmp_path, bits, compression):
    masks = struct.pack('<4I', 0xff0000, 0xff00, 255, 0xff000000)
    data = bytearray(bmp(bits=bits, compression=compression, raster=masks + b'\0\0\xff\xff' * 8))
    path = tmp_path / 'alpha.bmp'
    path.write_bytes(data)
    if bits in (8, 16, 24, 32):
        check_rejected(run_cli, path, 'UnrecognizedImageCompression' if bits >= 16 and bits != 24 else 'UnsupportedBitsPerPixel', tmp_path)
    else:
        assert pixels(run_cli, path, tmp_path) == bytes([255, 0, 0]) * 8


@pytest.mark.parametrize('masks,pixel,color', [
    ((0, 0, 0, 0), 0xffffffff, (0, 0, 0)),
    ((0xffffffff, 0, 0, 0), 0xffffffff, (255, 0, 0)),
    ((0, 0xffffffff, 0, 0), 0xffffffff, (0, 255, 0)),
    ((0, 0, 0xffffffff, 0), 0xffffffff, (0, 0, 255)),
    ((0x3ff00000, 0xffc00, 0x3ff, 0), 0xffffffff, (255, 255, 255)),
    ((0xff, 0xff00, 0xff0000, 0), 0xff, (255, 0, 0)),
])
def test_bmp_nonstandard_channel_masks(run_cli, tmp_path, masks, pixel, color):
    data = bytearray(bmp(bits=32, compression=3, header_size=108, raster=struct.pack('<I', pixel) * 8))
    struct.pack_into('<4I', data, 54, *masks)
    path = tmp_path / 'masks.bmp'
    path.write_bytes(data)
    assert pixels(run_cli, path, tmp_path) == bytes(color) * 8


@pytest.mark.parametrize('offset_mode', ['valid', 'backwards', 'past-end', 'truncated'])
def test_bmp_bitmap_array(run_cli, tmp_path, offset_mode):
    first = bytearray(bmp(bits=24, raster=b'\0\0\xff' * 8))
    struct.pack_into('<I', first, 10, 68)
    second = bytearray(bmp(bits=24, raster=b'\xff\0\0' * 8))
    struct.pack_into('<I', second, 10, 69)
    second[54:54] = b'\0'
    next_offset = len(first) + 14
    if offset_mode == 'backwards':
        next_offset = 1
    elif offset_mode == 'past-end':
        next_offset = 0xffffffff
    data = b'BA' + struct.pack('<III', len(first) + 14, next_offset, 0) + bytes(first)
    data += b'BA' + struct.pack('<III', len(second) + 14, 0, 0) + bytes(second)
    if offset_mode == 'truncated':
        data = data[:14]
    path = tmp_path / 'array.bmp'
    path.write_bytes(data)
    if offset_mode in ('backwards', 'truncated'):
        check_rejected(run_cli, path, 'ImproperImageHeader', tmp_path, '-define', 'bmp:ignore-filesize=true')
    else:
        assert ok(run_cli, 'identify', '-define', 'bmp:ignore-filesize=true', '-format', '%w,%h;', path).stdout == ('4,2;' if offset_mode == 'past-end' else '4,2;4,2;')
        assert pixels(run_cli, str(path) + '[0]', tmp_path, '-define', 'bmp:ignore-filesize=true') == bytes([255, 0, 0]) * 8


@pytest.mark.parametrize('bits,compression', [(8, 1), (4, 2)])
@pytest.mark.parametrize('count', [3, 5, 6, 7])
def test_bmp_rle_absolute_padding(run_cli, tmp_path, bits, compression, count):
    raw = bytes([1]) * count if bits == 8 else bytes([0x11]) * ((count + 1) // 2)
    # The raster spans two rows; the reader bounds an absolute run to 8 pixels.
    raw += bytes(len(raw) % 2)
    path = tmp_path / 'absolute.bmp'
    path.write_bytes(bmp(bits, compression, raster=bytes([0, count]) + raw + bytes([8 - count, 0]) + b'\0\1'))
    assert pixels(run_cli, path, tmp_path) == bytes([255, 0, 0]) * max(count - 4, 0) + bytes(3 * (4 - max(count - 4, 0))) + bytes([255, 0, 0]) * min(count, 4) + bytes(3 * (4 - min(count, 4)))


@pytest.mark.parametrize('raster', [b'\0\2', b'\0\2\1'])
def test_bmp_truncated_rle_delta(run_cli, tmp_path, raster):
    path = tmp_path / 'delta.bmp'
    path.write_bytes(bmp(8, 1, raster=raster))
    check_rejected(run_cli, path, 'UnableToRunlengthDecodeImage', tmp_path)


def test_bmp_rle_delta_skips_pixels(run_cli, tmp_path):
    path = tmp_path / 'delta.bmp'
    path.write_bytes(bmp(8, 1, raster=b'\0\2\1\1\3\1\0\1'))
    assert pixels(run_cli, path, tmp_path) == bytes(3) + bytes([255, 0, 0]) * 3 + bytes(12)


def test_dicom_sequence_restores_pixel_parameters(run_cli, tmp_path):
    first = dcm()[:-16]
    sequence = dicom_tag(8, 0x1111, 'SQ', b'')[:-4] + struct.pack('<I', 0xffffffff)
    sequence += struct.pack('<HHI', 0xfffe, 0xe000, 0xffffffff)
    sequence += dicom_tag(0x28, 0x101, 'US', struct.pack('<H', 4))
    sequence += struct.pack('<HHI', 0xfffe, 0xe00d, 0) + struct.pack('<HHI', 0xfffe, 0xe0dd, 0)
    pixel = dicom_tag(0x7fe0, 0x10, 'OB', bytes([255]) * 4)
    path = tmp_path / 'sequence.dcm'
    path.write_bytes(first + sequence + pixel + bytes(16))
    assert pixels(run_cli, path, tmp_path) == bytes([255]) * 24
    assert ok(run_cli, 'identify', '-format', '%w,%h,%z;', path).stdout == '2,2,8;2,2,8;'


@pytest.mark.parametrize('big', [False, True])
def test_dicom_scalar_meta_numeric_values(run_cli, tmp_path, big):
    data = dcm(big=big)
    # Meta information is always little-endian, independent of pixel endian.
    meta = dicom_tag(2, 1, 'OB', b'\1\0') + dicom_tag(2, 0, 'UL', struct.pack('<I', 0))
    meta += dicom_tag(2, 0x0100, 'US', struct.pack('<H', 7))
    path = tmp_path / 'meta.dcm'
    path.write_bytes(data[:132] + meta + data[132:])
    result = run_cli('-verbose', str(path), '-format', '%w,%h', 'info:')
    assert result.exit_code == 0, result.stderr
    assert '(0x0002,0x0000) Meta Element Group Length: 0\n' in result.stdout
    assert result.stdout.endswith('2,2')


@pytest.mark.parametrize('element', [4, 8, 0x1050, 0x1051, 0x1052, 0x1053, 0x1200, 0x1201, 0x1202, 0x1203])
def test_dicom_empty_optional_values(run_cli, tmp_path, element):
    data = dcm()
    offset = data.index(b'\xe0\x7f\x10\0')
    vr = 'OW' if element >= 0x1200 else 'DS' if element >= 0x1050 else 'CS' if element == 4 else 'IS'
    path = tmp_path / 'empty-value.dcm'
    path.write_bytes(data[:offset] + dicom_tag(0x28, element, vr, b'') + data[offset:])
    assert pixels(run_cli, path, tmp_path) == bytes([255]) * 12


@pytest.mark.parametrize('depth', [4, 12])
def test_dicom_subword_pixel_depth(run_cli, tmp_path, depth):
    data = bytearray(dcm(depth=16))
    for element in (0x100, 0x101):
        struct.pack_into('<H', data, data.index(struct.pack('<HH', 0x28, element)) + 8, depth)
    marker = data.index(b'\xe0\x7f\x10\0')
    # Packed 12-bit samples: 0x00f0 gives 15 then low nibble 0 + byte 0.
    raster = b'\xf0\0\0' * 2 if depth == 12 else bytes([15]) * 4
    path = tmp_path / 'packed.dcm'
    path.write_bytes(data[:marker + 12] + raster + bytes(5000))
    expected = [1, 0, 1, 0] if depth == 12 else [255] * 4
    assert pixels(run_cli, path, tmp_path) == b''.join(bytes([v]) * 3 for v in expected)


@pytest.mark.parametrize('table', [False, True])
@pytest.mark.parametrize('fix_order', [False, True])
def test_dicom_two_rle_segments(run_cli, tmp_path, table, fix_order):
    data = dcm(depth=16).replace(b'1.2.840.10008.1.2.1', b'1.2.840.10008.1.2.5')
    data = data[:data.index(b'\xe0\x7f\x10\0')]
    item = lambda raw: struct.pack('<HHI', 0xfffe, 0xe000, len(raw)) + raw
    data += b'\xe0\x7f\x10\0OB\0\0\xff\xff\xff\xff' + item(struct.pack('<I', 8) if table else b'')
    data += item(struct.pack('<16I', 2, 64, 66, *([0] * 13)) + b'\xfd\0\xfd\0') + bytes(16)
    path = tmp_path / 'segments.dcm'
    path.write_bytes(data)
    assert pixels(run_cli, path, tmp_path, '-define', 'dcm:fix-byte-order=' + str(fix_order).lower()) == bytes(12)
