import struct

import pytest

from test_r1_documents import dcm
from test_r1_edges import dicom_tag
from test_r1_profiles import mat_matrix
from test_r1_rasters import viff
from test_r1_roundtrip import ok, pixels
from test_r2_matrices_miff import miff_header, compressed_mat, check_rejected
from test_r6_policy_limits import policy_env


@pytest.mark.parametrize('storage,rows', [(1, 257), (2, 129), (4, 65), (5, 65), (7, 33)])
def test_viff_map_allocation_exceeds_memory_policy(run_cli, tmp_path, storage, rows):
    data = bytearray(viff())[:1024]
    for field, value in ((13, 1), (14, storage), (15, rows), (16, 65536)):
        struct.pack_into('>I', data, 520 + field * 4, value)
    size = 65536 * rows * {1: 1, 2: 2, 4: 4, 5: 4, 7: 8}[storage]
    path = tmp_path / 'huge-map.viff'
    path.write_bytes(data)
    with path.open('r+b') as stream:
        stream.truncate(1024 + size + 4)
    result = run_cli('identify', '+ping', '-debug', 'Coder', str(path), env=policy_env(tmp_path))
    assert result.exit_code == 1
    assert 'MemoryAllocationFailed' in result.stderr


@pytest.mark.parametrize('width,depth,compression', [(1500000, 32, 'None'),
    (1400000, 32, 'RLE'), (5600000, 8, 'Zip')])
def test_miff_reader_scanline_request_exceeds_memory_policy(run_cli, tmp_path, width, depth, compression):
    path = tmp_path / 'wide.miff'
    path.write_bytes(miff_header(columns=width, rows=1, depth=depth, compression=compression))
    result = run_cli('identify', '+ping', '-debug', 'Coder', '-limit', 'width', 'unlimited',
                     str(path), env=policy_env(tmp_path))
    assert result.exit_code == 1
    assert 'MemoryAllocationFailed' in result.stderr


@pytest.mark.parametrize('depth', [8, 32])
def test_miff_writer_scanline_request_exceeds_memory_policy(run_cli, tmp_path, depth):
    width = 5600000 if depth == 8 else 1500000
    path = tmp_path / 'wide.miff'
    result = run_cli('-debug', 'Coder', '-limit', 'width', 'unlimited', '-size', f'{width}x1',
                     'xc:red', '-depth', str(depth), '-compress', 'RLE', str(path),
                     env=policy_env(tmp_path))
    assert result.exit_code == 1
    assert 'MemoryAllocationFailed' in result.stderr


@pytest.mark.parametrize('maps', [False, True])
@pytest.mark.parametrize('stack', [False, True])
@pytest.mark.parametrize('vr,width', [('OB', 1), ('US', 2), ('UL', 4)])
def test_dicom_eof_after_scalar_with_live_decoder_state(run_cli, tmp_path, maps, stack, vr, width):
    first = dcm()[:-16]
    if maps:
        first += b''.join(dicom_tag(0x28, element, 'OW', bytes(32))
                          for element in (0x1200, 0x1201, 0x1202, 0x1203))
    if stack:
        first += dicom_tag(8, 0x1111, 'SQ', b'')[:-4] + b'\xff' * 4
    # Keep the outer frame loop's ten-byte lookahead from ignoring the tail.
    first += dicom_tag(0x7777, 2, 'CS', b'AB')
    tag = struct.pack('<HH', 0x7777, 1) + vr.encode()
    tag += bytes(2) + struct.pack('<I', width) if vr == 'OB' else struct.pack('<H', width)
    path = tmp_path / 'scalar-eof.dcm'
    path.write_bytes(first + tag)
    check_rejected(run_cli, path, 'UnexpectedEndOfFile', tmp_path, '-debug', 'Coder')


@pytest.mark.parametrize('compressed', [False, True])
@pytest.mark.parametrize('pack', ['f', 'd'])
@pytest.mark.parametrize('short', [0, 1, 4])
def test_mat_partial_complex_plane(run_cli, tmp_path, compressed, pack, short):
    data = bytearray(mat_matrix('complex', pack))
    offset = 184 + 16 * struct.calcsize(pack) + 8
    data = data[:offset + short]
    struct.pack_into('<I', data, 132, len(data) - 136)
    path = tmp_path / 'complex.mat'
    path.write_bytes(compressed_mat(data) if compressed else data)
    # The complex overlay loop stops on EOF and retains the real plane.
    assert ok(run_cli, 'MAT:' + str(path), '-format', '%w,%h,%n', 'info:').stdout == '4,4,1'


@pytest.mark.parametrize('compressed', [False, True])
@pytest.mark.parametrize('tail', [b'\x0e', struct.pack('<I', 14), struct.pack('<II', 14, 0)])
def test_mat_short_object_after_valid_matrix(run_cli, tmp_path, compressed, tail):
    data = mat_matrix('numeric')
    path = tmp_path / 'objects.mat'
    path.write_bytes((compressed_mat(data) if compressed else data) + tail)
    if len(tail) == 8:
        check_rejected(run_cli, 'MAT:' + str(path), 'MultidimensionalMatricesAreNotSupported', tmp_path, '-debug', 'Coder')
    else:
        assert pixels(run_cli, 'MAT:' + str(path), tmp_path, '-debug', 'Coder') == bytes(48)
