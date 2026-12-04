import struct
import zlib

import pytest

from test_r1_profiles import mat_matrix
from test_r1_roundtrip import ok, pixels


def check_rejected(run_cli, source, message, tmp_path, *options):
    result = run_cli('identify', '+ping', *options, str(source), env={'MAGICK_TMPDIR': str(tmp_path)})
    assert result.exit_code == 1, result.stdout
    assert message in result.stderr


def compressed_mat(data, endian='<'):
    raw = zlib.compress(data[128:])
    return data[:128] + struct.pack(endian + 'II', 15, len(raw)) + raw


@pytest.mark.parametrize('dimensions,message', [
    ((4, 4, 2), 'MultidimensionalMatricesAreNotSupported'),
    ((4, 4, 0), 'MultidimensionalMatricesAreNotSupported'),
    ((4, 4, 2, 1), 'MultidimensionalMatricesAreNotSupported'),
    ((4, 4, 3, 0), 'ImproperImageHeader'),
    ((4, 4, 3, 1, 1), 'MultidimensionalMatricesAreNotSupported'),
    ((0, 4), 'ImproperImageHeader'), ((4, 0), 'ImproperImageHeader'),
])
@pytest.mark.parametrize('compressed', [False, True])
@pytest.mark.parametrize('endian', ['<', '>'])
def test_mat_invalid_dimensions(run_cli, tmp_path, dimensions, message, compressed, endian):
    data = mat_matrix('numeric', endian=endian, dimensions=dimensions)
    path = tmp_path / 'dimensions.mat'
    path.write_bytes(compressed_mat(data, endian) if compressed else data)
    check_rejected(run_cli, 'MAT:' + str(path), message, tmp_path)


@pytest.mark.parametrize('offset,packing,value,message', [
    (126, '2s', b'XX', 'ImproperImageHeader'),
    (132, 'I', 0xffffffff, 'ImproperImageHeader'),
    (144, 'I', 1, 'UnsupportedCellTypeInTheMatrix'),
    (144, 'I', 2, 'UnsupportedCellTypeInTheMatrix'),
    (144, 'I', 3, 'UnsupportedCellTypeInTheMatrix'),
    (144, 'I', 5, 'UnsupportedCellTypeInTheMatrix'),
    (144, 'I', 16, 'UnsupportedCellTypeInTheMatrix'),
    (170, 'H', 5, 'ImproperImageHeader'),
    (176, 'I', 8, 'UnsupportedCellTypeInTheMatrix'),
    (176, 'I', 16, 'UnsupportedCellTypeInTheMatrix'),
    (160, 'I', 0xffffffff, 'ImproperImageHeader'),
    (164, 'I', 0xffffffff, 'ImproperImageHeader'),
])
@pytest.mark.parametrize('endian', ['<', '>'])
def test_mat_bad_elements(run_cli, tmp_path, offset, packing, value, message, endian):
    data = bytearray(mat_matrix('numeric', endian=endian))
    struct.pack_into(endian + packing, data, offset, value)
    path = tmp_path / 'element.mat'
    path.write_bytes(data)
    check_rejected(run_cli, 'MAT:' + str(path), message, tmp_path)


@pytest.mark.parametrize('payload', [b'', b'garbage', zlib.compress(b'not a matrix'), zlib.compress(bytes(10000))])
def test_mat_bad_compressed_blocks(run_cli, tmp_path, payload):
    header = mat_matrix()[:128]
    path = tmp_path / 'badzip.mat'
    path.write_bytes(header + struct.pack('<II', 15, len(payload)) + payload)
    check_rejected(run_cli, 'MAT:' + str(path), 'ImproperImageHeader', tmp_path)


@pytest.mark.parametrize('compressed', [False, True])
def test_mat_animation_list_limit(run_cli, tmp_path, compressed):
    data = mat_matrix('numeric', dimensions=(4, 4, 3, 2))
    path = tmp_path / 'animation.mat'
    path.write_bytes(compressed_mat(data) if compressed else data)
    check_rejected(run_cli, 'MAT:' + str(path), 'ListLengthExceedsLimit', tmp_path, '-limit', 'list-length', '1')


@pytest.mark.parametrize('name_size', [0, 2, 3, 4])
@pytest.mark.parametrize('class_id', [4, 9])
def test_mat_names_and_character_class(run_cli, tmp_path, name_size, class_id):
    data = bytearray(mat_matrix('logical', dimensions=(9, 2)))
    struct.pack_into('<I', data, 144, class_id | 0x200)
    if name_size == 0:
        # Full element form: miINT8, byte count, then eight-byte padded name.
        data[168:176] = struct.pack('<II', 1, 4) + b'name\0\0\0\0'
        struct.pack_into('<I', data, 132, len(data) - 136)
    else:
        struct.pack_into('<H', data, 170, name_size)
    path = tmp_path / 'named.mat'
    path.write_bytes(data)
    assert pixels(run_cli, 'MAT:' + str(path), tmp_path) == bytes([255]) * 54
    assert ok(run_cli, 'identify', '-ping', '-format', '%w,%h,%z', 'MAT:' + str(path) + '[0]').stdout == '2,9,1'


@pytest.mark.parametrize('pack,precision', [('d', 0), ('f', 1), ('H', 2), ('h', 3), ('B', 4), ('B', 9)])
def test_mat_v4_big_endian_fields(run_cli, tmp_path, pack, precision):
    # The v4 parser reads MOPT little-endian but M=1 selects MSB fields.
    data = struct.pack('<I', 1000 + precision * 100) + struct.pack('>4I', 4, 4, 0, 2) + b'M\0'
    data += struct.pack('>' + pack * 16, *([0] * 16)) + bytes(128)
    path = tmp_path / 'v4.mat'
    path.write_bytes(data)
    assert pixels(run_cli, 'MAT:' + str(path) + '[0]', tmp_path) == bytes([255 if precision in (2, 3) else 0]) * 48


def miff_header(extra='', **values):
    header = dict(id='ImageMagick', **{'class': 'DirectClass'}, colorspace='sRGB', columns=2, rows=2, depth=8)
    header.update(values)
    return (' '.join(f'{k}={v}' for k, v in header.items()) + ' ' + extra + '\n:\x1a').encode()


@pytest.mark.parametrize('compression', ['Zip', 'LZW'])
@pytest.mark.parametrize('length,payload,message', [
    (0, b'', 'UnexpectedEndOfFile'),
    (0xffffffff, b'', 'UnableToReadImageData'),
    (10, b'ab', 'UnableToReadImageData'),
])
def test_miff_truncated_compression_blocks(run_cli, tmp_path, compression, length, payload, message):
    path = tmp_path / 'zip.miff'
    path.write_bytes(miff_header(compression=compression, version='1.0') + struct.pack('>I', length) + payload)
    check_rejected(run_cli, path, message, tmp_path)


@pytest.mark.parametrize('compression', ['None', 'RLE'])
@pytest.mark.parametrize('space', ['sRGB', 'Gray', 'CMYK'])
@pytest.mark.parametrize('alpha', [False, True])
def test_miff_short_pixel_packets(run_cli, tmp_path, compression, space, alpha):
    path = tmp_path / 'short.miff'
    path.write_bytes(miff_header(compression=compression, colorspace=space, matte=alpha) + b'\0')
    check_rejected(run_cli, path, 'UnableToReadImageData', tmp_path)


@pytest.mark.parametrize('version', [None, '0.0'])
@pytest.mark.parametrize('compression', ['Zip', 'LZW'])
def test_miff_legacy_zip_stream(run_cli, tmp_path, version, compression):
    path = tmp_path / 'old.miff'
    options = dict(compression=compression)
    if version is not None:
        options['version'] = version
    # Legacy MIFF asks for ZipMaxExtent(6)=19 bytes at a time.
    encoded = zlib.compress(bytes([255, 0, 0]) * 4)
    path.write_bytes(miff_header(**options) + encoded.ljust(19, b'\0'))
    assert pixels(run_cli, path, tmp_path) == bytes([255, 0, 0]) * 4


@pytest.mark.parametrize('length', [0, 10000, 6])
def test_miff_profile_length_validation(run_cli, tmp_path, length):
    path = tmp_path / 'profile.miff'
    data = struct.pack('>I', length)
    if length == 6:
        path.write_bytes(miff_header('profile=custom') + data + b'ab')
        check_rejected(run_cli, path, 'UnableToReadImageData', tmp_path)
    else:
        path.write_bytes(miff_header('profile=custom') + data + bytes([255, 0, 0]) * 4)
        assert pixels(run_cli, path, tmp_path) == bytes([255, 0, 0]) * 4


@pytest.mark.parametrize('colors,depth', [(10000, 8), (64, 32)])
def test_miff_palette_size_validation(run_cli, tmp_path, colors, depth):
    path = tmp_path / 'palette.miff'
    path.write_bytes(miff_header(**{'class': 'PseudoClass'}, colors=colors, depth=depth) + b'\0')
    check_rejected(run_cli, path, 'InsufficientImageDataInFile', tmp_path)


@pytest.mark.parametrize('long_part', ['comment', 'property', 'directory'])
def test_miff_long_header_buffers(run_cli, tmp_path, long_part):
    text = 'abcde' * 2000
    extra = '{' + text + '}' if long_part == 'comment' else 'custom={' + text + '}' if long_part == 'property' else 'montage=2x2'
    directory = (text + '\0').encode() if long_part == 'directory' else b''
    path = tmp_path / 'long.miff'
    path.write_bytes(miff_header(extra) + directory + bytes([255, 0, 0]) * 4)
    assert pixels(run_cli, path, tmp_path) == bytes([255, 0, 0]) * 4
    prop = '%c' if long_part == 'comment' else '%[custom]' if long_part == 'property' else '%w,%h'
    assert ok(run_cli, 'identify', '-format', prop, path).stdout == ('2,2' if long_part == 'directory' else text)


@pytest.mark.parametrize('change', ['class=Undefined', 'colorspace=Undefined', 'compression=Undefined'])
def test_miff_missing_required_enumeration(run_cli, tmp_path, change):
    path = tmp_path / 'enum.miff'
    path.write_bytes(miff_header(change, profile='custom') + bytes(12))
    check_rejected(run_cli, path, 'ImproperImageHeader', tmp_path)


def test_miff_second_image_invalid_header(run_cli, tmp_path):
    path = tmp_path / 'second.miff'
    path.write_bytes(miff_header() + bytes(12) + miff_header(rows=0) + bytes(12))
    check_rejected(run_cli, path, 'ImproperImageHeader', tmp_path)
