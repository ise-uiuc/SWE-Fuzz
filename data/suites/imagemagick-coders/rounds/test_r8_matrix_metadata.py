import struct

import pytest

from test_r1_profiles import mat_matrix
from test_r1_roundtrip import ok, pixels
from test_r2_matrices_miff import miff_header, compressed_mat, check_rejected


@pytest.mark.parametrize('compressed', [False, True])
@pytest.mark.parametrize('endian', ['<', '>'])
@pytest.mark.parametrize('kind,pack,missing', [('logical', 'f', 4), ('numeric', 'f', 32),
                                            ('numeric', 'd', 32)])
def test_mat_raster_shorter_than_dimensions(run_cli, tmp_path, compressed, endian, kind, pack, missing):
    data = bytearray(mat_matrix(kind, pack, endian))[:-missing]
    struct.pack_into(endian + 'I', data, 132, len(data) - 136)
    path = tmp_path / 'missing-row.mat'
    path.write_bytes(compressed_mat(data, endian) if compressed else data)
    check_rejected(run_cli, 'MAT:' + str(path), 'UnexpectedEndOfFile', tmp_path, '-debug', 'Coder')


@pytest.mark.parametrize('page', ['+2-3', '+0+3', '-2+0'])
@pytest.mark.parametrize('timing', ['iterations=7', 'delay=9', 'ticks-per-second=17',
                                  'iterations=7 delay=9 ticks-per-second=17'])
def test_miff_single_frame_offsets_and_timing(run_cli, tmp_path, page, timing):
    source = tmp_path / 'single.miff'
    source.write_bytes(miff_header('page=' + page + ' ' + timing) + b'\xff\0\0' * 4)
    target = tmp_path / 'rewritten.miff'
    # Relative offsets avoid ResetImagePage's positive-offset canvas growth.
    ok(run_cli, source, '+repage', '-repage', '0x0' + page + '!', target)
    header = target.read_bytes().split(b'\x1a', 1)[0]
    assert ('page=' + page).encode() in header
    for field in timing.split():
        assert field.encode() in header
    assert pixels(run_cli, target, tmp_path) == b'\xff\0\0' * 4


def test_mat_decompression_cannot_create_temporary_stream(run_cli, tmp_path):
    path = tmp_path / 'compressed.mat'
    path.write_bytes(compressed_mat(mat_matrix('numeric')))
    blocked = tmp_path / 'regular-file'
    blocked.write_bytes(b'x')
    result = run_cli('identify', '+ping', '-debug', 'Coder', 'MAT:' + str(path),
                     env={'MAGICK_TMPDIR': str(blocked)})
    assert result.exit_code == 1
    assert 'Cannot create file stream for decompressed image' in result.stderr
    assert 'ImproperImageHeader' in result.stderr
