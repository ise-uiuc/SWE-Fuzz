import struct
import zlib

import pytest

from test_r1_documents import dcm
from test_r1_edges import dicom_tag, pict_stream
from test_r1_rasters import dds
from test_r1_roundtrip import ok, pixels
from test_r2_matrices_miff import check_rejected, miff_header
from test_r2_pict import shorts


@pytest.mark.parametrize('verbose', [False, True])
def test_dicom_retries_implicit_meta_header(run_cli, tmp_path, verbose):
    data = dcm()
    uid = dicom_tag(2, 0x10, 'UI', b'1.2.840.10008.1.2.1')
    # Bare DICOM, with an implicit, empty transfer-syntax tag. The first pass
    # assumes explicit meta VR; the retry reads its four-byte implicit length.
    path = tmp_path / 'retry.dcm'
    path.write_bytes(struct.pack('<HHI', 2, 0x10, 0) + data[132 + len(uid):] + bytes(256))
    result = run_cli(*(['-verbose'] if verbose else []), 'DCM:' + str(path), '-format', '%w,%h', 'info:')
    assert result.exit_code == 0, result.stderr
    assert result.stdout.endswith('2,2')
    if verbose:
        assert 'Corrupted image - trying explicit format\n' in result.stdout
    else:
        assert result.stdout == '2,2'
    assert pixels(run_cli, 'DCM:' + str(path), tmp_path) == bytes([255]) * 12


@pytest.mark.parametrize('syntax', ['1.2.840.10008.1.2.3', '1.2.840.10008.1.2.6', '2.16.840.1.113709.1.2.2'])
def test_dicom_unknown_transfer_syntax_defaults(run_cli, tmp_path, syntax):
    data = dcm()
    uid = dicom_tag(2, 0x10, 'UI', b'1.2.840.10008.1.2.1')
    path = tmp_path / 'syntax.dcm'
    path.write_bytes(data.replace(uid, dicom_tag(2, 0x10, 'UI', syntax.encode())))
    assert pixels(run_cli, path, tmp_path) == bytes([255]) * 12


@pytest.mark.parametrize('length', [0, 1, 2, 3, 4, 127, 128, 131])
def test_dicom_short_preamble(run_cli, tmp_path, length):
    path = tmp_path / 'short.dcm'
    path.write_bytes(dcm()[:length])
    if length < 128:
        check_rejected(run_cli, 'DCM:' + str(path), 'ImproperImageHeader', tmp_path)
    else:
        # A non-DICM preamble rewinds to the zero group terminator, returning
        # an empty image list without creating an exception.
        result = run_cli('identify', 'DCM:' + str(path))
        assert (result.exit_code, result.stdout, result.stderr) == (1, '', '')


@pytest.mark.parametrize('profiles', [False, True])
def test_miff_duplicate_identifier(run_cli, tmp_path, profiles):
    path = tmp_path / 'duplicate.miff'
    path.write_bytes(miff_header(('profile=custom ' if profiles else '') + 'id=ImageMagick') + bytes(12))
    check_rejected(run_cli, path, 'ImproperImageHeader', tmp_path)


@pytest.mark.parametrize('compression', ['Zip', 'LZW'])
@pytest.mark.parametrize('encoded', [b'not zlib', zlib.compress(bytes(3))])
def test_miff_invalid_or_incomplete_zip_stream(run_cli, tmp_path, compression, encoded):
    path = tmp_path / 'zip.miff'
    path.write_bytes(miff_header(compression=compression, version='1.0') + struct.pack('>I', len(encoded)) + encoded)
    result = run_cli('identify', '+ping', '-format', '%w,%h', str(path))
    assert result.exit_code == 1
    if encoded == b'not zlib':
        # Bad inflate status destroys the image without throwing an exception.
        assert (result.stdout, result.stderr) == ('', '')
    else:
        assert 'UnexpectedEndOfFile' in result.stderr


@pytest.mark.parametrize('code', [0x01, 0x12, 0x70, 0x77, 0xc00, 0x8100, 0x7fff])
def test_pict_eof_while_skipping_opcode(run_cli, tmp_path, code):
    payload = shorts(20) if code in (1, 0x70, 0x77, 0x8100) else shorts(2) if code == 0x12 else b''
    data = pict_stream(code, payload)[:-2]
    # The 512-byte header lets length validation pass while the payload itself
    # ends before the skip loop finishes.
    path = tmp_path / 'short-opcode.pict'
    path.write_bytes(data)
    assert pixels(run_cli, 'PICT:' + str(path), tmp_path) == bytes(24)


@pytest.mark.parametrize('code', [0x98, 0x9a, 0x9b])
def test_pict_tile_clone_width_limit(run_cli, tmp_path, code):
    payload = shorts(0, 0, 16) if code in (0x9a, 0x9b) else shorts(0x8008)
    payload += shorts(0, 0, 1, 100)
    path = tmp_path / 'tile.pict'
    path.write_bytes(pict_stream(code, payload))
    check_rejected(run_cli, 'PICT:' + str(path), 'ImproperImageHeader', tmp_path, '-limit', 'width', '10')


@pytest.mark.parametrize('fourcc,size', [(b'DXT1', 8), (b'DXT3', 16), (b'DXT5', 16), (b'BC5U', 16)])
def test_dds_truncated_second_cube_face(run_cli, tmp_path, fourcc, size):
    path = tmp_path / 'cube.dds'
    path.write_bytes(dds(bytes(size) + b'\0', fourcc=fourcc, caps2=0xe00))
    # Decoder failure after the first face returns the initialized image list.
    result = run_cli(str(path), '-format', '%w,%h;', 'info:')
    assert result.exit_code == 0, result.stderr
    assert result.stdout == '4,4;4,4;'

