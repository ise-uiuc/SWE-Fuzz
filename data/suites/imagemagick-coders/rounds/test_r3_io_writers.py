import struct

import pytest

from test_r1_roundtrip import ok, pixels
from test_r1_rasters import bmp
from test_r2_matrices_miff import check_rejected, miff_header
from test_r2_pict import shorts


@pytest.mark.parametrize('fmt', ['PSD', 'PSB', 'XCF', 'DDS', 'BMP', 'TGA', 'PICT', 'WPG', 'SGI', 'PCX', 'DCX', 'MIFF', 'MAT', 'DCM', 'VIFF'])
def test_explicit_coder_missing_input(run_cli, tmp_path, fmt):
    path = tmp_path / 'does-not-exist'
    result = run_cli('identify', fmt + ':' + str(path))
    assert result.exit_code == 1
    assert 'UnableToOpenBlob' in result.stderr


@pytest.mark.parametrize('size,kind', [('65536x1', 'TrueColor'), ('1x65536', 'TrueColor'), ('9000x1', 'TrueColor'), ('32768x1', 'Palette'), ('8192x1', 'TrueColorAlpha')])
def test_pict_writer_scanline_and_dimension_limits(run_cli, tmp_path, size, kind):
    path = tmp_path / 'too-wide.pict'
    result = run_cli('-size', size, 'xc:red', '-alpha', 'on' if kind.endswith('Alpha') else 'off', '-type', kind, str(path))
    assert result.exit_code == 1
    assert 'WidthOrHeightExceedsLimit' in result.stderr


@pytest.mark.parametrize('space', ['sRGB', 'CMYK', 'Gray'])
@pytest.mark.parametrize('density,units,expected', [('0x0', 'PixelsPerInch', (72, 72)), ('100x50', 'PixelsPerCentimeter', (254, 127)), ('96x48', 'PixelsPerInch', (96, 48))])
def test_pict_writer_resolution_and_colorspace(run_cli, tmp_path, space, density, units, expected):
    path = tmp_path / 'resolution.pict'
    ok(run_cli, '-size', '4x2', 'xc:white', '-colorspace', space, '-density', density, '-units', units, str(path))
    data = path.read_bytes()
    assert struct.unpack_from('>H', data, 532)[0] == expected[0]
    assert struct.unpack_from('>H', data, 536)[0] == expected[1]
    assert pixels(run_cli, path, tmp_path) == bytes([255]) * 24


@pytest.mark.parametrize('profiles', [('icc',), ('iptc',), ('icc', 'iptc')])
def test_pict_writer_profile_comments(run_cli, tmp_path, profiles):
    icc = bytearray(132)
    struct.pack_into('>I', icc, 0, 132)
    icc[12:24] = b'mntrRGB XYZ '
    icc[36:40] = b'acsp'
    payloads = {'icc': bytes(icc), 'iptc': b'\x1c\x02\x05\0\4test\0'}
    raw = b''.join(struct.pack('>I', len(payloads[p])) + payloads[p] for p in profiles)
    source = tmp_path / 'profiles.miff'
    source.write_bytes(miff_header(' '.join('profile=' + p for p in profiles), columns=4) + raw + bytes([255, 0, 0]) * 8)
    path = tmp_path / 'profiles.pict'
    ok(run_cli, source, path)
    data = path.read_bytes()
    for p in profiles:
        assert shorts(0xa1, 0xe0 if p == 'icc' else 0x1f2, len(payloads[p]) + 4) in data
        assert payloads[p] in data
    assert ok(run_cli, 'identify', '-format', '%[profiles]', path).stdout == ','.join(sorted(profiles))
    assert pixels(run_cli, path, tmp_path) == bytes([255, 0, 0]) * 8


def test_pict_jpeg_writer_missing_delegate(run_cli, tmp_path):
    path = tmp_path / 'jpeg.pict'
    result = run_cli('-size', '4x2', 'xc:red', '-compress', 'JPEG', str(path))
    assert result.exit_code == 1
    assert 'NoEncodeDelegateForThisImageFormat' in result.stderr


@pytest.mark.parametrize('depth', [16, 32])
@pytest.mark.parametrize('compression', ['None', 'RLE', 'Zip'])
def test_miff_automatic_float_for_hdr(run_cli, tmp_path, depth, compression):
    path = tmp_path / 'hdr.miff'
    ok(run_cli, '-size', '2x2', 'xc:white', '-evaluate', 'multiply', '2', '-depth', depth, '-compress', compression, path)
    assert b'quantum:format=floating-point' in path.read_bytes()
    assert pixels(run_cli, path, tmp_path) == bytes([255]) * 12


@pytest.mark.parametrize('compression', ['None', 'RLE', 'Zip'])
def test_miff_float_quantum_downgraded_at_depth_eight(run_cli, tmp_path, compression):
    path = tmp_path / 'eight.miff'
    ok(run_cli, '-size', '2x2', 'xc:red', '-depth', '8', '-define', 'quantum:format=floating-point', '-compress', compression, path)
    assert b'quantum:format=floating-point' not in path.read_bytes()
    assert pixels(run_cli, path, tmp_path) == bytes([255, 0, 0]) * 4


@pytest.mark.parametrize('depth', [8, 16, 32])
@pytest.mark.parametrize('alpha', [False, True])
def test_miff_writer_meta_channels(run_cli, tmp_path, depth, alpha):
    raw = bytes([255, 0, 0] + ([255] if alpha else []) + [77]) * 4
    source = tmp_path / 'meta.miff'
    source.write_bytes(miff_header('number-meta-channels=1', matte=alpha, **{'number-channels': 4 if alpha else 3}) + raw)
    target = tmp_path / 'rewritten.miff'
    ok(run_cli, source, '-depth', depth, '-compress', 'Zip', target)
    assert b'number-meta-channels=1' in target.read_bytes()
    assert pixels(run_cli, target, tmp_path) == bytes([255, 0, 0]) * 4


@pytest.mark.parametrize('delta,size', [(-1, 132), (0, 10000), (10000, 132)])
def test_bmp_icc_offset_bounds(run_cli, tmp_path, delta, size):
    data = bytearray(bmp(bits=24, header_size=124, raster=bytes(24)))
    struct.pack_into('<I', data, 70, 0x4d424544)
    struct.pack_into('<II', data, 126, len(data) - 14 + delta, size)
    path = tmp_path / 'profile.bmp'
    path.write_bytes(data)
    check_rejected(run_cli, path, 'ImproperImageHeader', tmp_path)

