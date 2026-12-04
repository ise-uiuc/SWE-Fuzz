import struct

import pytest

from test_r1_edges import pict_stream
from test_r1_profiles import mat_matrix
from test_r1_roundtrip import ok, pixels
from test_r2_matrices_miff import check_rejected, compressed_mat
from test_r2_pict import shorts, longs, pixmap


def integer_matrix(cell, pack, class_id, endian='<', logical=False):
    data = bytearray(mat_matrix('numeric', endian=endian, dimensions=(8, 2)))
    struct.pack_into(endian + 'I', data, 144, class_id | (0x200 if logical else 0))
    raw = struct.pack(endian + pack * 16, *([1 if logical else 0] * 16))
    data[176:] = struct.pack(endian + 'II', cell, len(raw)) + raw + bytes(-len(raw) % 8)
    struct.pack_into(endian + 'I', data, 132, len(data) - 136)
    return bytes(data)


@pytest.mark.parametrize('cell,pack,class_id', [(1, 'b', 8), (2, 'B', 9), (3, 'h', 10), (4, 'H', 11), (5, 'i', 12), (6, 'I', 13), (12, 'q', 14), (13, 'Q', 15)])
@pytest.mark.parametrize('endian', ['<', '>'])
@pytest.mark.parametrize('compressed', [False, True])
def test_mat_integer_types(run_cli, tmp_path, cell, pack, class_id, endian, compressed):
    data = integer_matrix(cell, pack, class_id, endian)
    path = tmp_path / 'integer.mat'
    path.write_bytes(compressed_mat(data, endian) if compressed else data)
    # In grayscale all three color accessors alias the gray sample, so
    # FixSignedValues adds half the quantum range three times and clips white.
    expected = 255 if cell in (1, 3, 5, 12) else 0
    assert pixels(run_cli, 'MAT:' + str(path), tmp_path) == bytes([expected]) * 48


@pytest.mark.parametrize('endian', ['<', '>'])
def test_mat_signed_logical_bytes(run_cli, tmp_path, endian):
    path = tmp_path / 'logical.mat'
    path.write_bytes(integer_matrix(1, 'b', 8, endian, logical=True))
    assert pixels(run_cli, 'MAT:' + str(path), tmp_path) == bytes([255]) * 48


@pytest.mark.parametrize('pack', ['f', 'd'])
@pytest.mark.parametrize('endian', ['<', '>'])
@pytest.mark.parametrize('value', [-2.0, 0.0, 2.0])
def test_mat_complex_constant_planes(run_cli, tmp_path, pack, endian, value):
    data = bytearray(mat_matrix('complex', pack, endian))
    count = 16
    offset = 184 + count * struct.calcsize(pack) + 8
    data[offset:] = struct.pack(endian + pack * count, *([value] * count))
    path = tmp_path / 'complex.mat'
    path.write_bytes(data)
    # Also execute the overlay on every row; a selected scene reports the
    # unambiguous dimensions even when the imaginary part changes color.
    assert ok(run_cli, 'MAT:' + str(path), '-format', '%w,%h,%n', 'info:').stdout == '4,4,1'


@pytest.mark.parametrize('compressed', [False, True])
@pytest.mark.parametrize('endian', ['<', '>'])
def test_mat_skips_nonmatrix_object(run_cli, tmp_path, compressed, endian):
    data = mat_matrix('numeric', endian=endian)
    nonmatrix = struct.pack(endian + 'II', 2, 8) + bytes(8)
    path = tmp_path / 'objects.mat'
    matrix = compressed_mat(data, endian)[128:] if compressed else data[128:]
    path.write_bytes(data[:128] + nonmatrix + matrix)
    assert pixels(run_cli, 'MAT:' + str(path), tmp_path) == bytes(48)


@pytest.mark.parametrize('code', [0x12, 0x13, 0x14])
@pytest.mark.parametrize('bits,length', [(8, 0), (8, 3), (8, 8), (8, 251), (16, 0), (32, 8)])
def test_pict_pattern_pixmap_skip(run_cli, tmp_path, code, bits, length):
    # Pattern opcodes carry their own pixmap and color table. ReadPICTImage
    # skips its scanlines and leaves the four-by-two frame black.
    payload = shorts(1) + bytes(8) + shorts(8, 0, 0, 1, 2) + pixmap(bits)
    payload += longs(0) + shorts(0, length) + bytes(4 * (length + 1))
    actual = length or (2 if bits == 16 else 1)
    if actual < 8:
        payload += bytes(actual * 2)
    else:
        payload += (shorts(2) if actual > 250 else b'\x02') + b'ab'
        payload += (shorts(0) if actual > 250 else b'\0')
    path = tmp_path / 'pattern.pict'
    path.write_bytes(pict_stream(code, payload))
    assert pixels(run_cli, 'PICT:' + str(path), tmp_path) == bytes(24)


@pytest.mark.parametrize('bits,length', [(8, 8), (8, 251)])
def test_pict_pattern_scanline_length_guard(run_cli, tmp_path, bits, length):
    payload = shorts(1) + bytes(8) + shorts(8, 0, 0, 1, 2) + pixmap(bits)
    payload += longs(0) + shorts(0, length) + bytes(4 * (length + 1))
    if length > 250:
        payload += shorts(65535)
        message = 'InsufficientImageDataInFile'
    else:
        # EOF within a pattern's literal bytes is eventually a truncated
        # opcode stream; the reader returns its initialized frame.
        payload += b'\xff'
        message = None
    path = tmp_path / 'short-pattern.pict'
    path.write_bytes(pict_stream(0x12, payload))
    if message:
        check_rejected(run_cli, 'PICT:' + str(path), message, tmp_path)
    else:
        assert pixels(run_cli, 'PICT:' + str(path), tmp_path) == bytes(24)

