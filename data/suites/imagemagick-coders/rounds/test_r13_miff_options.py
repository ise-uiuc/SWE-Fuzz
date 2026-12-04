"""MIFF parses unknown option values without replacing the previous value."""
import struct

import pytest

from test_r1_roundtrip import ok, pixels
from test_r2_matrices_miff import miff_header


@pytest.mark.parametrize('key,value,token', [
    ('alpha-trait', 'Blend', b'alpha-trait=Blend'),
    ('class', 'DirectClass', b'class=DirectClass'),
    ('colorspace', 'sRGB', b'colorspace=sRGB'),
    ('compression', 'None', b'compression=None'),
    ('dispose', 'Previous', b'dispose=Previous'),
    ('endian', 'LSB', b'endian=LSB'),
    ('gravity', 'Center', b'gravity=Center'),
    ('matte', 'True', b'matte=True'),
    ('orientation', 'TopRight', b'orientation=TopRight'),
    ('pixel-intensity', 'RMS', b'pixel-intensity=RMS'),
    ('quantum-format', 'Unsigned', b'depth=8'),
    ('quantum:format', 'Unsigned', b'depth=8'),
    ('rendering-intent', 'Perceptual', b'rendering-intent=Perceptual'),
    ('type', 'TrueColor', b'type=TrueColor'),
    ('units', 'PixelsPerInch', b'units=PixelsPerInch'),
])
def test_unknown_miff_enum_keeps_previous_value(run_cli, tmp_path, key, value, token):
    source = tmp_path / 'option.miff'
    target = tmp_path / 'rewritten.miff'
    alpha = key in ('alpha-trait', 'matte')
    raster = (b'\xff\0\0\xff' if alpha else b'\xff\0\0') * 4
    if key == 'endian':
        # Non-symmetric words distinguish LSB from MSB during raster import.
        raster = struct.pack('<3H', 0xff00, 0, 0) * 4
        # The CLI resets the output's endian option before writing.
        token = b'depth=16'
    source.write_bytes(miff_header(f'{key}={value} {key}=unrecognized-option',
                                  depth=16 if key == 'endian' else 8) + raster)
    ok(run_cli, source, '-compress', 'None', target)
    header = target.read_bytes().split(b'\x1a', 1)[0]
    assert token in header
    assert pixels(run_cli, source, tmp_path) == bytes([254 if key == 'endian' else 255, 0, 0]) * 4


@pytest.mark.parametrize('key', ['red-primary', 'green-primary', 'blue-primary', 'white-point'])
def test_miff_geometry_with_explicit_second_coordinate(run_cli, tmp_path, key):
    source = tmp_path / 'chromaticity.miff'
    target = tmp_path / 'rewritten.miff'
    source.write_bytes(miff_header('white-point=0.5,0.6 ' + key + '=0.25,0.75') + bytes(12))
    ok(run_cli, source, target)
    assert (key + '=0.25,0.75').encode() in target.read_bytes().split(b'\x1a', 1)[0]


@pytest.mark.parametrize('extra,expected', [
    (r'{left\{middle\}right\\end}', r'left{middle}right\end'),
    (r'custom={left\{middle\}right}', 'left{middle}right'),
    (r'custom={left\qright}', 'leftqright'),
    (r'custom=left\{middle\}right', 'left{middle}right'),
])
def test_miff_escaped_header_delimiters(run_cli, tmp_path, extra, expected):
    source = tmp_path / 'escaped.miff'
    source.write_bytes(miff_header(extra) + bytes(12))
    key = 'comment' if extra.startswith('{') else 'custom'
    assert ok(run_cli, source, '-format', '%[' + key + ']', 'info:').stdout == expected


@pytest.mark.parametrize('depth', [8, 16, 32])
def test_miff_short_colormap_after_whole_blob_size_checks(run_cli, tmp_path, depth):
    # The overall blob is larger than the six palette samples. Only two
    # samples follow the header, so the actual ReadBlob is short.
    source = tmp_path / 'short-colormap.miff'
    source.write_bytes(miff_header(**{'class': 'PseudoClass'}, colors=2, depth=depth)
                       + bytes(2 * (depth // 8)))
    result = run_cli('identify', '+ping', '-debug', 'Coder', str(source))
    assert result.exit_code == 1
    assert 'UnableToReadImageData' in result.stderr


def test_miff_profile_short_read_then_raster_eof(run_cli, tmp_path):
    source = tmp_path / 'profile.miff'
    source.write_bytes(miff_header('profile=custom') + struct.pack('>I', 64) + b'abc')
    result = run_cli('identify', '+ping', '-debug', 'Coder', str(source))
    assert result.exit_code == 1
    assert 'UnableToReadImageData' in result.stderr
