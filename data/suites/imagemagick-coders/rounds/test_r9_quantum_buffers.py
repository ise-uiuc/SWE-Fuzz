"""Force the large speculative quantum buffer to exhaust its file fallback."""
import struct

import pytest

from test_r1_profiles import mat_matrix
from test_r2_matrices_miff import compressed_mat, miff_header
from test_r6_policy_limits import policy_env


@pytest.mark.parametrize('axis', [0, 1])
def test_mat_quantum_buffer_allocation_failure(run_cli, tmp_path, axis):
    dimensions = (600001, 1) if axis == 0 else (1, 600001)
    raw = mat_matrix('logical', dimensions=dimensions)
    path = tmp_path / 'large.mat'
    path.write_bytes(raw)
    blocked = tmp_path / 'regular-file'
    blocked.write_bytes(b'x')
    env = policy_env(tmp_path)
    env['MAGICK_TMPDIR'] = str(blocked)
    result = run_cli('identify', '+ping', '-debug', 'Coder',
                     '-limit', 'width', 'unlimited', '-limit', 'height', 'unlimited',
                     '-define', 'registry:temporary-path=' + str(blocked),
                     'MAT:' + str(path), env=env)
    assert result.exit_code == 1
    assert 'MemoryAllocationFailed' in result.stderr


@pytest.mark.parametrize('axis', [0, 1])
@pytest.mark.parametrize('depth', [8, 16, 32])
def test_miff_reader_quantum_buffer_allocation_failure(run_cli, tmp_path, axis, depth):
    columns, rows = (400001, 1) if axis == 0 else (1, 400001)
    path = tmp_path / 'large.miff'
    path.write_bytes(miff_header(columns=columns, rows=rows, depth=depth))
    blocked = tmp_path / 'regular-file'
    blocked.write_bytes(b'x')
    env = policy_env(tmp_path)
    env['MAGICK_TMPDIR'] = str(blocked)
    result = run_cli('identify', '+ping', '-debug', 'Coder',
                     '-limit', 'width', 'unlimited', '-limit', 'height', 'unlimited',
                     str(path), env=env)
    assert result.exit_code == 1
    assert 'MemoryAllocationFailed' in result.stderr


@pytest.mark.parametrize('fmt', ['MIFF', 'MAT'])
@pytest.mark.parametrize('depth', [8, 16, 32])
def test_writer_quantum_buffer_allocation_failure(run_cli, tmp_path, fmt, depth):
    width = 400001
    blocked = tmp_path / 'regular-file'
    blocked.write_bytes(b'x')
    path = tmp_path / 'large.image'
    result = run_cli('-debug', 'Coder', '-limit', 'width', 'unlimited',
                     '-size', str(width) + 'x1', 'xc:red', '-depth', str(depth),
                     '-define', 'registry:temporary-path=' + str(blocked),
                     '-compress', 'None', fmt + ':' + str(path), env=policy_env(tmp_path))
    assert result.exit_code == 1
    assert 'MemoryAllocationFailed' in result.stderr


@pytest.mark.parametrize('compressed', [False, True])
@pytest.mark.parametrize('remaining', [0, 1, 2, 3])
def test_mat_eof_in_raster_element_size(run_cli, tmp_path, compressed, remaining):
    raw = bytearray(mat_matrix('numeric'))[:180 + remaining]
    struct.pack_into('<I', raw, 132, len(raw) - 136)
    path = tmp_path / 'short.mat'
    path.write_bytes(compressed_mat(raw) if compressed else raw)
    result = run_cli('identify', '+ping', '-debug', 'Coder', 'MAT:' + str(path))
    assert result.exit_code == 1
    assert 'ImproperImageHeader' in result.stderr
