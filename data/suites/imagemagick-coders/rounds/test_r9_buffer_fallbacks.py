import struct

import pytest

from test_r6_policy_limits import policy_env


@pytest.mark.parametrize('endian', ['<', '>'])
@pytest.mark.parametrize('precision,width', [(0, 100001), (1, 200001), (2, 300001)])
def test_mat_v4_quantum_buffer_allocation_failure(run_cli, tmp_path, endian, precision, width):
    # MOPT's hundreds digit selects double, float, or 16-bit unsigned data.
    mopt = (1000 if endian == '>' else 0) + precision * 100
    path = tmp_path / 'matrix.mat'
    path.write_bytes(struct.pack('<I', mopt) + struct.pack(endian + '4I', width, 1, 0, 2) + b'M\0')
    with path.open('r+b') as stream:
        stream.truncate(22 + width * {0: 8, 1: 4, 2: 2}[precision])
    blocked = tmp_path / 'regular-file'
    blocked.write_bytes(b'x')
    env = policy_env(tmp_path)
    env['MAGICK_TMPDIR'] = str(blocked)
    result = run_cli('identify', '+ping',
                     '-limit', 'width', 'unlimited', 'MAT:' + str(path), env=env)
    assert result.exit_code == 1
    if precision == 2:
        # Initial AcquireQuantumInfo failure returns NULL without an exception;
        # double/float instead fail when growing the already allocated buffer.
        assert (result.stdout, result.stderr) == ('', '')
    else:
        assert 'MemoryAllocationFailed' in result.stderr


@pytest.mark.parametrize('fmt', ['PSD', 'PSB'])
@pytest.mark.parametrize('compression', ['None', 'RLE', 'Zip'])
def test_photoshop_writer_channel_buffer_failure_leaves_only_header(run_cli, tmp_path, fmt, compression):
    width = 250001
    source = tmp_path / 'pixels.rgb'
    source.write_bytes(b'\xff\xfe\0\0\0\0' * width)
    target = tmp_path / 'header.psb'
    blocked = tmp_path / 'regular-file'
    blocked.write_bytes(b'x')
    ok_result = run_cli('-debug', 'Coder', '-limit', 'width', 'unlimited',
                        '-size', str(width) + 'x1', '-depth', '16', '-endian', 'MSB',
                        'RGB:' + str(source), '-type', 'TrueColor',
                        '-define', 'psd:write-layers=false',
                        '-define', 'registry:temporary-path=' + str(blocked),
                        '-compress', compression, fmt + ':' + str(target), env=policy_env(tmp_path))
    # WritePSDChannel returns zero without an exception; the compression
    # header still contributes a positive byte count to WritePSDChannels.
    assert ok_result.exit_code == 0, ok_result.stderr
    data = target.read_bytes()
    assert data[:6] == b'8BPS\0\2'
    assert struct.unpack_from('>HIIHH', data, 12) == (3, 1, width, 16, 3)
    offset = 34 + struct.unpack_from('>I', data, 30)[0]
    suffix = bytes(8) + struct.pack('>H', {'None': 0, 'RLE': 1, 'Zip': 2}[compression])
    if compression == 'RLE':
        suffix += bytes(12)  # one 32-bit row-length entry per channel
    assert data[offset:] == suffix
    result = run_cli('identify', '+ping', '-debug', 'Coder', str(target))
    assert result.exit_code == 1
    assert 'InsufficientImageDataInFile' in result.stderr
