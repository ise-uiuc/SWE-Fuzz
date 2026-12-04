import struct

import pytest

from test_r1_roundtrip import ok, pixels
from test_r2_matrices_miff import miff_header


BLEND_MODES = [
    ('ColorBurn', b'idiv'), ('ColorDodge', b'div '), ('Colorize', b'colr'),
    ('Darken', b'dark'), ('Difference', b'diff'), ('Dissolve', b'diss'),
    ('Exclusion', b'smud'), ('HardLight', b'hLit'), ('HardMix', b'hMix'),
    ('Hue', b'hue '), ('Lighten', b'lite'), ('LinearBurn', b'lbrn'),
    ('LinearDodge', b'lddg'), ('LinearLight', b'lLit'), ('Luminize', b'lum '),
    ('Multiply', b'mul '), ('Overlay', b'over'), ('PinLight', b'pLit'),
    ('Saturate', b'sat '), ('Screen', b'scrn'), ('SoftLight', b'sLit'),
    ('VividLight', b'vLit'), ('Over', b'norm'), ('Copy', b'norm'),
]


@pytest.mark.parametrize('compose,mode', BLEND_MODES)
@pytest.mark.parametrize('endian', ['MSB', 'LSB'])
@pytest.mark.parametrize('format', ['PSD', 'PSB'])
def test_photoshop_writer_blend_mode_bytes(run_cli, tmp_path, compose, mode, endian, format):
    source = tmp_path / 'layers.miff'
    source.write_bytes(miff_header(endian=endian) + b'\xff' * 12 +
                       miff_header(endian=endian) + b'\xff\0\0' * 4)
    target = tmp_path / 'layers'
    ok(run_cli, source, '-set', 'compose', compose, '-define', 'psd:write-layers=true',
       '-compress', 'None', format + ':' + str(target))
    data = target.read_bytes()
    assert data[:6] == b'8BPS' + struct.pack('>H', 1 if format == 'PSD' else 2)
    # The output image supplies the MSB signature, while the layer's endian
    # controls the blend-key spelling (CompositeOperatorToPSDBlendMode).
    assert b'8BIM' + (mode if endian == 'MSB' else mode[::-1]) in data


@pytest.mark.parametrize('format', ['BMP', 'MIFF'])
@pytest.mark.parametrize('colors', [257, 65536])
def test_palette_promoted_when_writer_cannot_encode_indices(run_cli, tmp_path, format, colors):
    source = tmp_path / 'many-colors.miff'
    source.write_bytes(miff_header(**{'class': 'PseudoClass'}, colors=colors, depth=8) +
                       b'\xff\0\0' * colors + bytes(4))
    target = tmp_path / 'promoted'
    ok(run_cli, source, '-depth', '8', format + ':' + str(target))
    data = target.read_bytes()
    if format == 'BMP':
        assert struct.unpack_from('<H', data, 28)[0] == 24
    else:
        assert b'class=DirectClass' in data
    assert pixels(run_cli, format + ':' + str(target), tmp_path) == b'\xff\0\0' * 4
