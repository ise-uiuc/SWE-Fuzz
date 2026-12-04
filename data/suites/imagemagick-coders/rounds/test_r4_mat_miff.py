import struct
import zlib

import pytest

from test_r1_profiles import mat_matrix
from test_r1_roundtrip import ok, pixels
from test_r2_matrices_miff import check_rejected, compressed_mat, miff_header


@pytest.mark.parametrize('endian', ['<', '>'])
@pytest.mark.parametrize('offset,pack,value,message', [
    (140, 'I', 1, 'UnsupportedCellTypeInTheMatrix'),
    (170, 'H', 5, 'ImproperImageHeader'),
    (176, 'I', 8, 'UnsupportedCellTypeInTheMatrix'),
    (160, 'I', 0, 'ImproperImageHeader'),
    (164, 'I', 0, 'ImproperImageHeader'),
    (164, 'I', 10000, 'ImproperImageHeader'),
])
def test_compressed_mat_invalid_elements(run_cli, tmp_path, endian, offset, pack, value, message):
    data = bytearray(mat_matrix('numeric', endian=endian))
    struct.pack_into(endian + pack, data, offset, value)
    path = tmp_path / 'compressed-error.mat'
    path.write_bytes(compressed_mat(data, endian))
    check_rejected(run_cli, 'MAT:' + str(path), message, tmp_path, '-debug', 'Coder')


@pytest.mark.parametrize('compressed', [False, True])
@pytest.mark.parametrize('logging', [False, True])
@pytest.mark.parametrize('pack', ['f', 'd'])
def test_mat_partial_raster_scanline(run_cli, tmp_path, compressed, logging, pack):
    data = bytearray(mat_matrix('numeric', pack=pack))
    data = data[:184 + 13 * struct.calcsize(pack)]
    struct.pack_into('<I', data, 132, len(data) - 136)
    path = tmp_path / 'short-raster.mat'
    path.write_bytes(compressed_mat(data) if compressed else data)
    check_rejected(run_cli, 'MAT:' + str(path), 'UnexpectedEndOfFile', tmp_path,
                   *(['-debug', 'Coder'] if logging else []))


@pytest.mark.parametrize('compressed', [False, True])
@pytest.mark.parametrize('resource', ['width', 'height', 'cache', 'list-length'])
def test_mat_cleanup_after_resource_failure(run_cli, tmp_path, compressed, resource):
    data = mat_matrix('numeric', dimensions=(4, 4, 3, 2))
    path = tmp_path / 'limited.mat'
    path.write_bytes(compressed_mat(data) if compressed else data)
    options = ['-limit', resource, '1'] if resource != 'cache' else ['-limit', 'memory', '0', '-limit', 'map', '0', '-limit', 'disk', '0']
    message = 'CacheResourcesExhausted' if resource == 'cache' else 'ListLengthExceedsLimit' if resource == 'list-length' else 'WidthOrHeightExceedsLimit'
    check_rejected(run_cli, 'MAT:' + str(path), message, tmp_path, *options)


@pytest.mark.parametrize('dimensions', [(1024, 1), (1, 1024)])
def test_mat_compressed_dimensions_exceed_blob_length(run_cli, tmp_path, dimensions):
    path = tmp_path / 'large-compressed.mat'
    path.write_bytes(compressed_mat(mat_matrix('numeric', dimensions=dimensions)))
    check_rejected(run_cli, 'MAT:' + str(path), 'InsufficientImageDataInFile', tmp_path)


@pytest.mark.parametrize('endian', ['<', '>'])
@pytest.mark.parametrize('compressed', [False, True])
@pytest.mark.parametrize('name_length', [2, 3, 4])
def test_mat_small_name_tags(run_cli, tmp_path, endian, compressed, name_length):
    data = bytearray(mat_matrix('numeric', endian=endian))
    struct.pack_into(endian + 'H', data, 170, name_length)
    data[172:176] = b'NAME'[:name_length].ljust(4, b'\0')
    path = tmp_path / 'named.mat'
    path.write_bytes(compressed_mat(data, endian) if compressed else data)
    assert pixels(run_cli, 'MAT:' + str(path), tmp_path) == bytes(48)


@pytest.mark.parametrize('endian', ['<', '>'])
@pytest.mark.parametrize('compressed', [False, True])
def test_mat_character_class_numeric_storage(run_cli, tmp_path, endian, compressed):
    data = bytearray(mat_matrix('logical', endian=endian))
    struct.pack_into(endian + 'I', data, 144, 4)
    path = tmp_path / 'char.mat'
    path.write_bytes(compressed_mat(data, endian) if compressed else data)
    assert pixels(run_cli, 'MAT:' + str(path), tmp_path) == bytes([1]) * 48


@pytest.mark.parametrize('space,count', [('sRGB', 3), ('Gray', 1), ('CMYK', 4)])
@pytest.mark.parametrize('alpha', [False, True])
@pytest.mark.parametrize('depth', [16, 32])
def test_miff_deep_rle_channels(run_cli, tmp_path, space, count, alpha, depth):
    # PushRunlengthPacket consumes network-order integer quantum samples.
    raw = b'\xff' * (depth // 8 * (count + int(alpha))) + b'\x03'
    path = tmp_path / 'deep-rle.miff'
    path.write_bytes(miff_header(compression='RLE', colorspace=space, matte=alpha, depth=depth) + raw)
    expected = 0 if space == 'CMYK' else 255
    assert pixels(run_cli, path, tmp_path) == bytes([expected]) * 12


@pytest.mark.parametrize('depth', [8, 16, 32])
@pytest.mark.parametrize('alpha', [False, True])
def test_miff_rle_palette_with_alpha(run_cli, tmp_path, depth, alpha):
    width = depth // 8
    palette = bytes(3 * width) + b'\xff' * width + bytes(2 * width)
    raw = (1).to_bytes(width, 'big') + (b'\xff' * width if alpha else b'') + b'\x03'
    path = tmp_path / 'rle-palette.miff'
    path.write_bytes(miff_header(**{'class': 'PseudoClass'}, colors=2, depth=depth, matte=alpha, compression='RLE') + palette + raw)
    # The RLE reader assigns palette indices; +repage leaves pixel channels
    # initialized until -colorspace requests palette synchronization.
    assert pixels(run_cli, path, tmp_path) == bytes(12)
    assert ok(run_cli, path, '-format', '%w,%h', 'info:').stdout == '2,2'


@pytest.mark.parametrize('quantum', ['Unsigned', 'Signed', 'Undefined', 'floating-point'])
def test_miff_quantum_colon_alias(run_cli, tmp_path, quantum):
    path = tmp_path / 'quantum.miff'
    path.write_bytes(miff_header('quantum:format=' + quantum) + bytes(12))
    assert pixels(run_cli, path, tmp_path) == bytes(12)


@pytest.mark.parametrize('extra,expected', [
    ('custom={left \\{ middle \\} right}', 'left { middle } right'),
    ('custom={brace \\x tail}', 'brace x tail'),
    ('!@#$ custom=value', 'value'),
    ('number-unknown=9 custom=value', 'value'),
    ('CLASS=DirectClass COLORSPACE=sRGB COMPRESSION=None custom=value', 'value'),
])
def test_miff_header_escape_and_skipped_characters(run_cli, tmp_path, extra, expected):
    path = tmp_path / 'escaped.miff'
    path.write_bytes(miff_header(extra) + bytes(12))
    assert ok(run_cli, path, '-format', '%[custom]', 'info:').stdout == expected


@pytest.mark.parametrize('data', [b'', b'{unterminated', b'id', b'id=', b'id=ImageMagick class=DirectClass columns=1 rows=1 depth=8 custom={unterminated'])
def test_miff_eof_in_header(run_cli, tmp_path, data):
    path = tmp_path / 'short.miff'
    path.write_bytes(data)
    check_rejected(run_cli, 'MIFF:' + str(path), 'ImproperImageHeader' if data[:1] != b'i' or data in (b'id', b'id=') else 'UnableToReadImageData', tmp_path)


@pytest.mark.parametrize('compression', ['Zip', 'LZW'])
@pytest.mark.parametrize('chunk_size', [1, 2, 3, 7])
def test_miff_compressed_stream_split_across_packets(run_cli, tmp_path, compression, chunk_size):
    encoded = zlib.compress(bytes([255, 0, 0]) * 4)
    packets = b''.join(struct.pack('>I', len(encoded[i:i + chunk_size])) + encoded[i:i + chunk_size] for i in range(0, len(encoded), chunk_size))
    path = tmp_path / 'packets.miff'
    path.write_bytes(miff_header(compression=compression, version='1.0') + packets)
    assert pixels(run_cli, path, tmp_path) == b'\xff\0\0' * 4
