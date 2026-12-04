"""Exercise MATLAB v4 object boundaries using the public CLI."""
import struct

import pytest

from test_r1_roundtrip import ok, pixels


def matrix(endian='<', rows=2, columns=2, imaginary=0, name_length=2,
           name=b'M\0', samples=None):
    # The reader's v4 MOPT word is always little-endian. M selects the
    # endianness of the remaining words and the unsigned byte raster.
    raw = struct.pack('<I', 400 + (1000 if endian == '>' else 0))
    raw += struct.pack(endian + '4I', rows, columns, imaginary, name_length) + name
    return raw + (bytes(rows * columns) if samples is None else samples)


@pytest.mark.parametrize('endian', ['<', '>'])
@pytest.mark.parametrize('field', ['rows', 'columns', 'name_length'])
def test_mat_v4_header_returns_no_image(run_cli, tmp_path, endian, field):
    values = {field: 65536 if field == 'name_length' else 0}
    raw = matrix(endian, **values)
    source = tmp_path / 'invalid.mat'
    source.write_bytes(raw.ljust(128, b'\0'))
    result = run_cli('identify', '+ping', 'MAT:' + str(source))
    # These guards destroy the list without adding an exception.
    assert (result.exit_code, result.stdout, result.stderr) == (1, '', '')


@pytest.mark.parametrize('endian', ['<', '>'])
@pytest.mark.parametrize('axis', ['rows', 'columns'])
def test_mat_v4_dimensions_exceed_blob(run_cli, tmp_path, endian, axis):
    raw = matrix(endian, **{axis: 129}, samples=b'')
    source = tmp_path / 'dimensions.mat'
    source.write_bytes(raw.ljust(128, b'\0'))
    result = run_cli('identify', '+ping', 'MAT:' + str(source))
    assert result.exit_code == 1
    assert 'InsufficientImageDataInFile' in result.stderr


@pytest.mark.parametrize('endian', ['<', '>'])
@pytest.mark.parametrize('ping', [False, True])
def test_mat_v4_name_ends_at_eof(run_cli, tmp_path, endian, ping):
    source = tmp_path / 'short-name.mat'
    source.write_bytes(matrix(endian, name_length=200, samples=b'').ljust(124, b'x'))
    result = run_cli('identify', '-ping' if ping else '+ping', 'MAT:' + str(source))
    assert result.exit_code == 1
    assert 'UnexpectedEndOfFile' in result.stderr


@pytest.mark.parametrize('endian', ['<', '>'])
@pytest.mark.parametrize('imaginary', [2, 0xffffffff])
def test_mat_v4_invalid_imaginary_flag_after_valid_object(run_cli, tmp_path, endian, imaginary):
    source = tmp_path / 'flag.mat'
    source.write_bytes(matrix(endian) + matrix(endian, imaginary=imaginary) + bytes(128))
    result = run_cli('MAT:' + str(source), '-depth', '8', 'RGB:' + str(tmp_path / 'out.rgb'))
    assert result.exit_code == 1
    assert 'NegativeOrZeroImageSize' in result.stderr


@pytest.mark.parametrize('endian', ['<', '>'])
@pytest.mark.parametrize('retained', [0, 1, 2, 3])
def test_mat_v4_eof_in_second_mopt(run_cli, tmp_path, endian, retained):
    # The first raster alone fills the initial 124-byte detection read.
    raw = matrix(endian, rows=12, columns=12)
    source = tmp_path / 'tail.mat'
    source.write_bytes(raw + struct.pack('<I', 400)[:retained])
    # The decoder allocates an empty next frame before probing its MOPT.
    result = run_cli('MAT:' + str(source), '-depth', '8', 'RGB:' + str(tmp_path / 'out.rgb'))
    assert result.exit_code == 1
    assert 'NegativeOrZeroImageSize' in result.stderr
    assert pixels(run_cli, 'MAT:' + str(source) + '[0]', tmp_path) == bytes(12 * 12 * 3)
    assert ok(run_cli, 'identify', '+ping', '-format', '%w,%h,%n',
              'MAT:' + str(source) + '[0]').stdout == '12,12,1'
