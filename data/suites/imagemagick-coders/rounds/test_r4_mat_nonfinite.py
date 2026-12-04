import struct

import pytest

from test_r1_profiles import mat_matrix
from test_r1_roundtrip import ok


@pytest.mark.parametrize('pack', ['f', 'd'])
@pytest.mark.parametrize('endian', ['<', '>'])
@pytest.mark.parametrize('values', [
    [float('inf')] * 4,
    [float('-inf')] * 4,
    [float('nan')] * 4,
    [float('inf'), float('-inf'), float('nan'), 0.0],
])
def test_mat_complex_nonfinite_overlay(run_cli, tmp_path, pack, endian, values):
    data = bytearray(mat_matrix('complex', pack, endian))
    offset = 184 + 16 * struct.calcsize(pack) + 8
    data[offset:] = struct.pack(endian + pack * 16, *(values * 4))
    path = tmp_path / 'nonfinite.mat'
    path.write_bytes(data)
    # Decode the real and imaginary planes before reporting the dimensions
    # and frame count from this single 4x4 matrix (without -ping).
    assert ok(run_cli, 'MAT:' + str(path), '-format', '%w,%h,%n', 'info:').stdout == '4,4,1'
