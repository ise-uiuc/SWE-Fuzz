import struct

import pytest

from test_r1_documents import dcm
from test_r2_matrices_miff import miff_header
from test_r5_cli_paths import success


@pytest.mark.parametrize('value', [0, 65, 255])
@pytest.mark.parametrize('group', [2, 0x7777])
def test_dicom_single_byte_explicit_scalar(run_cli, tmp_path, value, group):
    data = dcm()
    offset = data.index(b'\xe0\x7f\x10\0')
    # Deliberately unpadded one-byte OB reaches the scalar-byte reader; the
    # usual even-length DICOM helper would turn it into an array instead.
    tag = struct.pack('<HH2sHI', group, 0x7777, b'OB', 0, 1) + bytes([value])
    path = tmp_path / 'scalar.dcm'
    path.write_bytes(data[:offset] + tag + data[offset:])
    result = success(run_cli, '-verbose', path, '-format', '%w,%h', 'info:')
    assert f'(0x{group:04x},0x7777): {value}\n' in result.stdout
    assert result.stdout.endswith('2,2')


def test_dicom_implicit_length_with_uppercase_first_byte(run_cli, tmp_path):
    path = tmp_path / 'implicit.dcm'
    tag = struct.pack('<HHI', 0x7777, 1, 65) + b'x' * 65
    # Keep the file larger than the reader's 256-entry scale table guard.
    path.write_bytes(tag + dcm(explicit=False)[132:] + bytes(256))
    result = success(run_cli, '-verbose', 'DCM:' + str(path), '-format', '%w,%h', 'info:')
    assert 'xs- (0x7777,0x0001): ' + 'x' * 65 + '\n' in result.stdout
    assert result.stdout.endswith('2,2')


@pytest.mark.parametrize('keyword', ['green-primary', 'white-point'])
def test_miff_one_coordinate_chromaticity(run_cli, tmp_path, keyword):
    source = tmp_path / 'coordinate.miff'
    source.write_bytes(miff_header('white-point=0.5,0.5 ' + keyword + '=0.25') + b'\xff\0\0' * 4)
    target = tmp_path / 'rewritten.miff'
    success(run_cli, source, target)
    # With SigmaValue absent, ReadMIFFImage copies x into y.
    assert (keyword + '=0.25,0.25').encode() in target.read_bytes()
    assert success(run_cli, 'identify', '-format', '%w,%h', target).stdout == '2,2'
