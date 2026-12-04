"""Exercise format dispatch and validate Photoshop ZIP channel streams."""
import struct
import zlib

import pytest

from test_r1_rasters import bmp
from test_r1_roundtrip import pixels
from test_r2_matrices_miff import miff_header
from test_r2_psd import flat_psd


@pytest.mark.parametrize('signature', [b'IC', b'PI', b'CP'])
def test_bmp_recognized_os2_signature_rejected_by_reader(run_cli, tmp_path, signature):
    source = tmp_path / 'os2.dat'
    bitmap = bmp(bits=24, raster=bytes(24))
    # PI also matches another format's magic. Put it after a normal bitmap
    # so the BMP reader itself tests the subsequent signature with IsBMP.
    source.write_bytes((bitmap if signature == b'PI' else b'') + signature + bitmap[2:])
    # No format prefix or extension: the bitmap signature selects the reader.
    result = run_cli('identify', '+ping', str(source))
    assert result.exit_code == 1
    assert 'ImproperImageHeader' in result.stderr
    assert 'ReadBMPImage' in result.stderr


@pytest.mark.parametrize('mode', [5, 6, 10, 65535])
def test_psd_unknown_color_mode_retains_rgb_channels(run_cli, tmp_path, mode):
    source = tmp_path / 'unknown.psd'
    source.write_bytes(flat_psd(mode=mode, channels=3, width=2, height=2,
                               raster=b'\xff' * 4 + bytes(8)))
    result = run_cli('identify', '+ping', '-debug', 'Coder', '-format', '%w,%h', str(source))
    assert (result.exit_code, result.stdout) == (0, '2,2')
    assert 'channels=3, depth=8, mode=unknown' in result.stderr
    assert pixels(run_cli, source, tmp_path) == b'\xff\0\0' * 4


@pytest.mark.parametrize('version', [1, 2])
@pytest.mark.parametrize('depth', [8, 16, 32])
def test_psd_lab_planes_preserve_colorspace_and_samples(run_cli, tmp_path, version, depth):
    source = tmp_path / 'lab.psd'
    plane = {8: [b'\xff', b'\x80', b'\x80'],
             16: [b'\xff\xff', b'\x80\x80', b'\x80\x80'],
             32: [struct.pack('>f', x) for x in (1.0, 0.5, 0.5)]}[depth]
    source.write_bytes(flat_psd(mode=9, channels=3, width=2, height=2,
                               depth=depth, version=version,
                               raster=b''.join(sample * 4 for sample in plane)))
    result = run_cli(str(source), '-debug', 'Coder', '-format',
                     '%[colorspace],%[fx:round(255*r)],%[fx:round(255*g)],%[fx:round(255*b)]',
                     'info:')
    # The public colorspace option table names LabColorspace "CIELab".
    assert (result.exit_code, result.stdout) == (0, 'CIELab,255,128,128')
    assert 'mode=L*A*B' in result.stderr


@pytest.mark.parametrize('version', [1, 2])
def test_psd_float_rgb_skips_nonempty_color_mode_data(run_cli, tmp_path, version):
    source = tmp_path / 'float.psd'
    source.write_bytes(flat_psd(mode=3, channels=3, width=2, height=2, depth=32,
                               version=version, colormap=b'arbitrary ignored color-mode data',
                               raster=struct.pack('>4f', *([1.0] * 4)) + bytes(32)))
    assert pixels(run_cli, source, tmp_path) == b'\xff\0\0' * 4


@pytest.mark.parametrize('depth', [8, 16, 32])
def test_miff_palette_exceeds_supported_color_count(run_cli, tmp_path, depth):
    source = tmp_path / 'palette.miff'
    source.write_bytes(miff_header(**{'class': 'PseudoClass'}, colors=65537, depth=depth)
                       + bytes(65537 * 3 * (depth // 8)))
    result = run_cli('identify', '+ping', str(source))
    assert result.exit_code == 1
    assert 'UnableToCreateColormap' in result.stderr
    assert 'MemoryAllocationFailed' in result.stderr


@pytest.mark.parametrize('version', [1, 2])
@pytest.mark.parametrize('quality', [0, 1, 9, 10])
def test_psd_zip_quality_controls_layer_zlib_header(run_cli, tmp_path, version, quality):
    source = tmp_path / 'red.ppm'
    source.write_bytes(b'P6\n8 2\n255\n' + b'\xff\0\0' * 16)
    target = tmp_path / ('quality.psb' if version == 2 else 'quality.psd')
    result = run_cli(str(source), '-type', 'TrueColor', '-depth', '8',
                     '-compress', 'Zip', '-quality', str(quality),
                     '-define', 'psd:write-layers=true', str(target))
    assert result.exit_code == 0, result.stderr
    raw = target.read_bytes()
    assert raw[:6] == b'8BPS\0' + bytes([version])
    # Skip the color-mode and resource sections, then enter layer info.
    at = 26
    for _ in range(2):
        at += 4 + struct.unpack_from('>I', raw, at)[0]
    size_width = 4 if version == 1 else 8
    at += 2 * size_width
    count = struct.unpack_from('>h', raw, at)[0]
    assert abs(count) == 1
    at += 2
    assert struct.unpack_from('>4i', raw, at) == (0, 0, 2, 8)
    at += 16
    count = struct.unpack_from('>H', raw, at)[0]
    assert count == 3
    at += 2
    lengths = []
    for channel in range(count):
        assert struct.unpack_from('>h', raw, at)[0] == channel
        lengths.append(int.from_bytes(raw[at + 2:at + 2 + size_width], 'big'))
        at += 2 + size_width
    assert raw[at:at + 8] == b'8BIMnorm'
    at += 12
    at += 4 + struct.unpack_from('>I', raw, at)[0]
    # Zlib's FLG encodes the compression level group; qualities outside
    # 1..9 use Z_DEFAULT_COMPRESSION (level 6).
    flg = {0: 0x9c, 1: 0x01, 9: 0xda, 10: 0x9c}[quality]
    for channel, length in enumerate(lengths):
        encoded = raw[at:at + length]
        assert encoded[:4] == bytes([0, 2, 0x78, flg])
        assert zlib.decompress(encoded[2:]) == bytes([255 if channel == 0 else 0]) * 16
        at += length
    assert pixels(run_cli, str(target) + '[1]', tmp_path) == b'\xff\0\0' * 16
