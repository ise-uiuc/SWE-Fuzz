import struct

import pytest

from test_r1_documents import dcm
from test_r1_edges import pcx_image
from test_r1_profiles import mat_matrix
from test_r1_rasters import bmp, viff
from test_r1_roundtrip import ok, pixels
from test_r1_validation import sgi_header
from test_r2_matrices_miff import check_rejected, compressed_mat, miff_header


def two_frames(fmt):
    if fmt == 'DCX':
        frame = pcx_image()
        return struct.pack('<1025I', 987654321, 4100, 4100 + len(frame), *([0] * 1022)) + frame * 2
    if fmt == 'DCM':
        return dcm(frames=2)
    if fmt == 'MAT':
        frame = mat_matrix()
        return frame + frame[128:]
    if fmt == 'MATZIP':
        frame = compressed_mat(mat_matrix())
        return frame + frame[128:]
    if fmt == 'MAT4':
        frame = struct.pack('<5I', 400, 4, 4, 0, 2) + b'M\0' + bytes(16)
        return frame * 2 + struct.pack('<I', 10000) + bytes(128)
    if fmt == 'MIFF':
        return (miff_header() + bytes(12)) * 2
    if fmt == 'VIFF':
        return viff() * 2
    if fmt == 'SGI':
        return sgi_header() * 2
    frame = bytearray(bmp(bits=24, raster=bytes(24)))
    second = bytearray(frame)
    second[54:54] = b'\0'
    struct.pack_into('<I', second, 10, 55)
    return frame + second


@pytest.mark.parametrize('fmt', ['DCX', 'DCM', 'MAT', 'MATZIP', 'MAT4', 'MIFF', 'VIFF', 'SGI', 'BMP'])
def test_multiframe_decoder_list_limit(run_cli, tmp_path, fmt):
    path = tmp_path / 'frames'
    path.write_bytes(two_frames(fmt))
    coder = 'MAT' if fmt.startswith('MAT') else fmt
    check_rejected(run_cli, coder + ':' + str(path), 'ListLengthExceedsLimit', tmp_path, '-limit', 'list-length', '1')


@pytest.mark.parametrize('compressed', [False, True])
@pytest.mark.parametrize('endian', ['<', '>'])
def test_mat_separate_objects_and_scene_selection(run_cli, tmp_path, compressed, endian):
    first = mat_matrix(endian=endian, dimensions=(8, 2))
    second = mat_matrix(endian=endian, dimensions=(16, 2))
    if compressed:
        first, second = compressed_mat(first, endian), compressed_mat(second, endian)
    path = tmp_path / 'objects.mat'
    path.write_bytes(first + second[128:])
    assert ok(run_cli, 'identify', '-format', '%w,%h,%s;', 'MAT:' + str(path)).stdout == '2,8,0;2,16,1;'
    assert ok(run_cli, 'identify', '-ping', '-format', '%w,%h;', 'MAT:' + str(path) + '[0]').stdout == '2,8;'
    # Compression consumes the logical flag as the flags-element length.
    assert pixels(run_cli, 'MAT:' + str(path) + '[1]', tmp_path) == bytes([1 if compressed else 255]) * 96


@pytest.mark.parametrize('pack,precision', [('f', 1), ('d', 0)])
@pytest.mark.parametrize('imaginary', [-1.0, 0.0, 1.0])
def test_mat_v4_complex_pixels(run_cli, tmp_path, pack, precision, imaginary):
    data = struct.pack('<5I', precision * 100, 4, 4, 1, 2) + b'M\0'
    data += struct.pack('<' + pack * 16, *([0] * 16))
    data += struct.pack('<' + pack * 16, *([imaginary] * 16))
    data += struct.pack('<I', 10000) + bytes(128)
    path = tmp_path / 'complex-v4.mat'
    path.write_bytes(data)
    assert ok(run_cli, 'MAT:' + str(path) + '[0]', '-format', '%w,%h,%n', 'info:').stdout == '4,4,1'


@pytest.mark.parametrize('mopt', [1, 10, 10000, 0xffffffff])
def test_mat_v4_nonimage_object_after_valid_frame(run_cli, tmp_path, mopt):
    data = struct.pack('<5I', 400, 4, 4, 0, 2) + b'M\0' + bytes(16)
    path = tmp_path / 'v4.mat'
    path.write_bytes(data + struct.pack('<I', mopt) + bytes(128))
    # V4 allocates the next frame before checking MOPT. The rejected object
    # leaves an empty frame, which CloneImage rejects during CLI conversion.
    result = run_cli('MAT:' + str(path), '-depth', '8', 'RGB:' + str(tmp_path / 'out.rgb'))
    assert result.exit_code == 1
    assert 'NegativeOrZeroImageSize' in result.stderr


@pytest.mark.parametrize('precision', [0, 1, 2, 3, 4])
@pytest.mark.parametrize('ping', [False, True])
def test_mat_v4_scene_ping(run_cli, tmp_path, precision, ping):
    pack = ['d', 'f', 'H', 'h', 'B'][precision]
    data = struct.pack('<5I', precision * 100, 4, 4, 0, 2) + b'M\0'
    data += struct.pack('<' + pack * 16, *([0] * 16)) + struct.pack('<I', 10000) + bytes(128)
    path = tmp_path / 'v4.mat'
    path.write_bytes(data)
    assert ok(run_cli, 'identify', *(['-ping'] if ping else ['+ping']), '-format', '%w,%h', 'MAT:' + str(path) + '[0]').stdout == '4,4'


@pytest.mark.parametrize('depth', [16, 32])
@pytest.mark.parametrize('compression', ['None', 'RLE', 'Zip'])
def test_miff_writer_deep_palette(run_cli, tmp_path, depth, compression):
    source = tmp_path / 'palette.miff'
    raw = miff_header(**{'class': 'PseudoClass'}, colors=2) + bytes(3) + b'\xff\0\0' + b'\1' * 4
    source.write_bytes(raw)
    path = tmp_path / 'deep.miff'
    ok(run_cli, source, '-depth', depth, '-compress', compression, path)
    data = path.read_bytes()
    assert b'class=PseudoClass' in data
    assert f'depth={depth}'.encode() in data
    # RLE imports only indices, with initialized zero color channels.
    assert pixels(run_cli, path, tmp_path) == bytes([0, 0, 0] if compression == 'RLE' else [255, 0, 0]) * 4


def test_miff_writer_montage_directory(run_cli, tmp_path):
    path = tmp_path / 'montage.miff'
    path.write_bytes(miff_header(montage='2x2') + b'one\ntwo\n\0' + bytes(12))
    target = tmp_path / 'rewrite.miff'
    ok(run_cli, path, target)
    assert b'montage=2x2' in target.read_bytes()
    assert b'one\ntwo\n\0' in target.read_bytes()
    assert pixels(run_cli, target, tmp_path) == bytes(12)

