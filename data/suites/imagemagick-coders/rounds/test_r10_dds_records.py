"""Exercise DDS decoder selection and mipmap state through magick."""
import struct

import pytest

from test_r1_rasters import dds
from test_r1_roundtrip import ok


def texture(kind, caps=0x401008, count=3, truncate=False):
    color = struct.pack('<HHI', 0xf800, 0, 0)
    specs = {
        'dxt3': (dict(fourcc=b'DXT3'), b'\xff' * 8 + color, (255, 0, 0, 255)),
        'bc5': (dict(fourcc=b'BC5U'), (b'\xff\0' + bytes(6)) * 2, (255, 255, 0, 255)),
        'bc7': (dict(dxgi=98), b'\xc0' + b'\xff' * 15, (255, 255, 255, 255)),
        'alpha': (dict(flags=2, bits=8, masks=(0, 0, 0, 255)), b'\x55', (0, 0, 0, 85)),
        'luminance': (dict(flags=0x20000, bits=8, masks=(255, 0, 0, 0)), b'\x55', (85, 85, 85, 255)),
        'luminance-alpha': (dict(flags=0x20001, bits=16, masks=(255, 0, 0, 0xff00)), b'\x55\xaa', (85, 85, 85, 170)),
    }
    options, unit, rgba = specs[kind]
    compressed = kind in ('dxt3', 'bc5', 'bc7')
    payload = unit * 3 if compressed else unit * (16 + 4 + 1)
    raw = bytearray(dds(payload, **options))[:-16]
    struct.pack_into('<I', raw, 28, count)
    struct.pack_into('<I', raw, 108, caps)
    if truncate:
        raw = raw[:(148 if kind == 'bc7' else 128) + (len(unit) if compressed else len(unit) * 16)]
    return bytes(raw), bytes(rgba)


@pytest.mark.parametrize('kind', ['dxt3', 'bc5', 'bc7', 'alpha', 'luminance', 'luminance-alpha'])
@pytest.mark.parametrize('skip', [False, True])
def test_dds_handwritten_mipmap_chains(run_cli, tmp_path, kind, skip):
    raw, rgba = texture(kind)
    path = tmp_path / 'mipmaps.dds'
    path.write_bytes(raw)
    options = ('-define', 'dds:skip-mipmaps=' + str(skip).lower())
    dimensions = '4,4;' if skip else '4,4;2,2;1,1;'
    assert ok(run_cli, 'identify', '+ping', *options, '-format', '%w,%h;', path).stdout == dimensions
    target = tmp_path / 'decoded.raw'
    # Alpha-only mipmaps leave RGB unwritten. Grayscale mipmaps acquire an
    # sRGB image and SetPixelGray writes only its red slot. Check the channel
    # each decoder actually assigns, independently of untouched cache bytes.
    if kind == 'alpha':
        ok(run_cli, *options, path, '-alpha', 'extract', '-depth', '8', 'GRAY:' + str(target))
        expected = b'\x55'
    elif kind == 'luminance':
        ok(run_cli, *options, path, '-channel', 'R', '-separate', '-depth', '8', 'GRAY:' + str(target))
        expected = b'\x55'
    else:
        ok(run_cli, *options, path, '-depth', '8', 'RGBA:' + str(target))
        expected = rgba
    assert target.read_bytes() == expected * (16 if skip else 21)


@pytest.mark.parametrize('kind', ['dxt3', 'bc5', 'bc7', 'alpha', 'luminance', 'luminance-alpha'])
def test_dds_mipmap_list_limit(run_cli, tmp_path, kind):
    raw, _ = texture(kind)
    path = tmp_path / 'limited.dds'
    path.write_bytes(raw)
    result = run_cli('identify', '+ping', '-limit', 'list-length', '2',
                     '-define', 'dds:skip-mipmaps=false', str(path))
    assert result.exit_code == 1
    assert 'ListLengthExceedsLimit' in result.stderr


@pytest.mark.parametrize('kind', ['dxt3', 'bc5', 'bc7', 'alpha', 'luminance', 'luminance-alpha'])
def test_dds_missing_lower_resolution_pixels(run_cli, tmp_path, kind):
    raw, _ = texture(kind, truncate=True)
    path = tmp_path / 'short.dds'
    path.write_bytes(raw)
    result = run_cli('identify', '+ping', '-define', 'dds:skip-mipmaps=false', str(path))
    # The pixel decoder returns false on EOF without setting an exception.
    assert (result.exit_code, result.stdout, result.stderr) == (1, '', '')


@pytest.mark.parametrize('masks,expected', [
    ((0x7c00, 0, 31, 0x8000), (255, 0, 255, 255)),
    ((0x7c00, 0x3e0, 0, 0), (255, 255, 0, 0)),
    ((0, 0x3e0, 31, 0), (0, 255, 255, 0)),
])
def test_dds_sixteen_bit_missing_channel_masks(run_cli, tmp_path, masks, expected):
    path = tmp_path / 'masks.dds'
    path.write_bytes(dds(b'\xff\xff' * 16, flags=0x41, bits=16, masks=masks))
    target = tmp_path / 'mask.rgba'
    ok(run_cli, path, '-depth', '8', 'RGBA:' + str(target))
    assert target.read_bytes() == bytes(expected) * 16


@pytest.mark.parametrize('caps', [0x400000, 0x400008])
@pytest.mark.parametrize('kind', ['dxt3', 'bc5', 'bc7', 'alpha'])
def test_dds_cubemap_mipmap_condition_without_texture_cap(run_cli, tmp_path, caps, kind):
    raw, rgba = texture(kind, caps=caps)
    raw = bytearray(raw)
    struct.pack_into('<I', raw, 112, 0x600)  # cubemap and +X face
    path = tmp_path / 'cube.dds'
    path.write_bytes(raw)
    target = tmp_path / 'cube.rgba'
    output = 'GRAY:' if kind == 'alpha' else 'RGBA:'
    extra = ('-alpha', 'extract') if kind == 'alpha' else ()
    ok(run_cli, '-define', 'dds:skip-mipmaps=false', path, *extra, '-depth', '8', output + str(target))
    assert target.read_bytes() == (b'\x55' if kind == 'alpha' else rgba) * 21
