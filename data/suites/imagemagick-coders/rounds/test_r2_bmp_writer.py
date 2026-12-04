import struct

import pytest

from test_r1_roundtrip import ok, pixels


@pytest.mark.parametrize('fmt', ['bmp2', 'bmp3', 'bmp4', 'unknown'])
@pytest.mark.parametrize('kind', ['Palette', 'Bilevel', 'TrueColor'])
@pytest.mark.parametrize('width', [1, 3, 9])
@pytest.mark.parametrize('compression', ['None', 'RLE'])
def test_bmp_format_define_and_odd_width_palette(run_cli, tmp_path, fmt, kind, width, compression):
    colors = [(0, 0, 0), (255, 255, 255)] if kind == 'Bilevel' else [(255, 0, 0), (0, 255, 0), (0, 0, 255)]
    rgb = b''.join(bytes(colors[x % len(colors)]) for y in range(2) for x in range(width))
    source = tmp_path / 'source.ppm'
    source.write_bytes(f'P6\n{width} 2\n255\n'.encode() + rgb)
    target = tmp_path / 'image.bmp'
    ok(run_cli, source, '-type', kind, '-intent', 'Perceptual', '-compress', compression, '-define', 'bmp:format=' + fmt, target)
    data = target.read_bytes()
    dib = struct.unpack_from('<I', data, 14)[0]
    # A rendering intent upgrades format 4 to the 124-byte version 5 header.
    assert dib == {'bmp2': 12, 'bmp3': 40, 'bmp4': 124, 'unknown': 124}[fmt]
    expected_bits = 24 if kind == 'TrueColor' else 8 if compression == 'RLE' else 1 if kind == 'Bilevel' or width == 1 else 4
    assert struct.unpack_from('<H', data, 24 if dib == 12 else 28)[0] == expected_bits
    if dib != 12:
        assert struct.unpack_from('<I', data, 30)[0] == (1 if expected_bits == 8 and compression == 'RLE' else 0)
    assert struct.unpack_from('<I', data, 2)[0] == len(data)
    assert pixels(run_cli, target, tmp_path) == rgb


@pytest.mark.parametrize('value,bits', [('true', 32), ('false', 24), ('1', 32), ('invalid', 24)])
def test_bmp3_alpha_writer_option(run_cli, tmp_path, value, bits):
    path = tmp_path / 'alpha.bmp'
    ok(run_cli, '-size', '3x2', 'xc:red', '-alpha', 'on', '-type', 'TrueColorAlpha',
       '-define', 'bmp:format=bmp3', '-define', 'bmp3:alpha=' + value, path)
    data = path.read_bytes()
    assert struct.unpack_from('<I', data, 14)[0] == 40
    assert struct.unpack_from('<H', data, 28)[0] == bits
    assert pixels(run_cli, path, tmp_path) == bytes([255, 0, 0]) * 6


@pytest.mark.parametrize('intent,code', [('Saturation', 1), ('Relative', 2), ('Perceptual', 4), ('Absolute', 8)])
@pytest.mark.parametrize('units,density,ppm', [('PixelsPerInch', '254x127', (10000, 5000)), ('PixelsPerCentimeter', '100x50', (10000, 5000))])
def test_bmp_v5_intent_and_resolution(run_cli, tmp_path, intent, code, units, density, ppm):
    path = tmp_path / 'intent.bmp'
    ok(run_cli, '-size', '3x2', 'xc:red', '-intent', intent, '-units', units, '-density', density, path)
    data = path.read_bytes()
    assert struct.unpack_from('<I', data, 14)[0] == 124
    assert struct.unpack_from('<2I', data, 38) == ppm
    assert struct.unpack_from('<I', data, 122)[0] == code
    assert pixels(run_cli, path, tmp_path) == bytes([255, 0, 0]) * 6


@pytest.mark.parametrize('primary', ['0,0', '2,2', '-1,-1'])
def test_bmp_chromaticity_bounds(run_cli, tmp_path, primary):
    path = tmp_path / 'chromaticity.bmp'
    ok(run_cli, '-size', '1x1', 'xc:red', '-intent', 'Perceptual', '-red-primary', primary,
       '-green-primary', primary, '-blue-primary', primary, path)
    data = path.read_bytes()
    assert struct.unpack_from('<I', data, 14)[0] == 124
    assert struct.unpack_from('<9I', data, 74) == (0, 0, 1 << 30) * 3
    assert pixels(run_cli, path, tmp_path) == bytes([255, 0, 0])
