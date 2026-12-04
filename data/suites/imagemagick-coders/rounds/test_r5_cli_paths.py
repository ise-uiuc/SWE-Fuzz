"""Exercise the ordinary CLI without enabling coder logging globally."""
import struct

import pytest

from test_r1_documents import dcm
from test_r1_edges import pict_stream
from test_r1_rasters import bmp, viff
from test_r2_matrices_miff import miff_header


def success(run_cli, *args, **kwargs):
    result = run_cli(*(str(a) for a in args), **kwargs)
    assert result.exit_code == 0, result.stderr
    return result


@pytest.mark.parametrize('fmt', ['PSD', 'PSB', 'DDS', 'BMP', 'BMP2', 'BMP3', 'TGA', 'SGI', 'PCX', 'DCX', 'PICT', 'MIFF', 'MAT', 'VIFF'])
@pytest.mark.parametrize('kind', ['TrueColor', 'Palette', 'Grayscale'])
def test_quiet_conversion_and_identification(run_cli, tmp_path, fmt, kind):
    target = tmp_path / 'encoded'
    success(run_cli, '-size', '8x2', 'xc:white', '-type', kind,
            '-depth', '8', '-compress', 'RLE', fmt + ':' + str(target))
    source = fmt + ':' + str(target) + '[0]'
    assert success(run_cli, 'identify', '+ping', '-format', '%w,%h', source).stdout == '8,2'
    output = tmp_path / 'pixels.rgb'
    success(run_cli, source, '-alpha', 'off', '-depth', '8', 'RGB:' + str(output))
    # MIFF indexed RLE imports indices into initially black pixel channels.
    expected = 0 if fmt == 'MIFF' and kind == 'Palette' else 255
    assert output.read_bytes() == bytes([expected]) * 48


@pytest.mark.parametrize('compression,bits,message', [
    (6, 32, 'UnrecognizedImageCompression'),
    (99, 24, 'UnrecognizedImageCompression'),
    (1, 24, 'UnsupportedBitsPerPixel'),
    (2, 24, 'UnsupportedBitsPerPixel'),
    (3, 8, 'UnsupportedBitsPerPixel'),
])
def test_bmp_debug_rejected_compression(run_cli, tmp_path, compression, bits, message):
    path = tmp_path / 'compression.bmp'
    path.write_bytes(bmp(bits=bits, compression=compression, raster=bytes(128)))
    result = run_cli('identify', '+ping', '-debug', 'Coder', str(path))
    assert result.exit_code == 1
    assert message in result.stderr
    label = {1: 'BI_RLE8', 2: 'BI_RLE4', 3: 'BI_BITFIELDS', 6: 'BI_ALPHABITFIELDS', 99: 'UNKNOWN (99)'}[compression]
    assert 'Compression: ' + label in result.stderr


@pytest.mark.parametrize('keyword', ['class', 'colorspace', 'compression', 'alpha-trait'])
def test_miff_invalid_enum_keeps_default(run_cli, tmp_path, keyword):
    path = tmp_path / 'enum.miff'
    path.write_bytes(miff_header(keyword + '=invalid-value') + b'\xff\0\0' * 4)
    assert success(run_cli, str(path), '-format', '%w,%h,%[pixel:p{0,0}]', 'info:').stdout == '2,2,srgb(255,0,0)'


@pytest.mark.parametrize('version', [1, 2])
def test_pict_selected_scene_ping_skips_opcodes(run_cli, tmp_path, version):
    path = tmp_path / 'ping.pict'
    # The malformed pattern is ignored by the scene-limited header-only path.
    path.write_bytes(pict_stream(0x12, b'\xff\xff', version=version))
    assert success(run_cli, 'identify', '-ping', '-format', '%w,%h', 'PICT:' + str(path) + '[0]').stdout == '4,2'
    result = run_cli('identify', '+ping', 'PICT:' + str(path))
    assert result.exit_code == 1
    assert 'UnknownPatternType' in result.stderr


@pytest.mark.parametrize('terminator', [0, 0xfffc])
def test_dicom_terminator_after_frame(run_cli, tmp_path, terminator):
    path = tmp_path / 'terminator.dcm'
    path.write_bytes(dcm()[:-16] + struct.pack('<HH', terminator, terminator) + bytes(16))
    assert success(run_cli, str(path), '-format', '%w,%h,%n', 'info:').stdout == '2,2,1'


@pytest.mark.parametrize('length', [2, 4, 6])
@pytest.mark.parametrize('explicit', [False, True])
def test_dicom_sequence_delimiter_payload(run_cli, tmp_path, length, explicit):
    data = dcm(explicit=explicit)
    offset = data.index(b'\xe0\x7f\x10\0')
    # Delimiter tags use the dictionary's special implicit-length VR.
    delimiter = struct.pack('<HHI', 0xfffe, 0xe0dd, length) + b'\0' * length
    path = tmp_path / 'delimiter.dcm'
    path.write_bytes(data[:offset] + delimiter + data[offset:])
    result = success(run_cli, '-verbose', str(path), '-format', '%w,%h', 'info:')
    assert '(0xfffe,0xe0dd)' in result.stdout
    assert result.stdout.endswith('2,2')


@pytest.mark.parametrize('storage,pack', [(2, 'h'), (4, 'i'), (5, 'f'), (7, 'd')])
@pytest.mark.parametrize('rows', [1, 3])
def test_viff_big_endian_numeric_colormap(run_cli, tmp_path, storage, pack, rows):
    data = bytearray(viff(endian='>'))[:1024]
    for field, value in ((13, 1), (14, storage), (15, rows), (16, 2)):
        struct.pack_into('>I', data, 520 + field * 4, value)
    # Double maps are read in host byte order, unlike short/long/float maps.
    order = '<' if storage == 7 else '>'
    data += struct.pack(order + pack * (2 * rows), *([0, 255] * rows)) + b'\1' * 4
    path = tmp_path / 'map.viff'
    path.write_bytes(data)
    output = tmp_path / 'map.rgb'
    success(run_cli, str(path), '-depth', '8', 'RGB:' + str(output))
    assert output.read_bytes() == b'\xff' * 12
