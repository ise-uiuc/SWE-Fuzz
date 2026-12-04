"""Bitfield and palette states exercised through image files and magick."""
import struct

import pytest

from test_r1_rasters import bmp
from test_r1_roundtrip import ok, pixels
from test_r2_matrices_miff import miff_header


@pytest.mark.parametrize('mask,level', [(0, 0), (1, 128), (0x1ff, 255),
                                       (0x3ff, 255), (0xffff, 255)])
@pytest.mark.parametrize('alpha', [False, True])
def test_bmp_sixteen_bit_overlapping_masks(run_cli, tmp_path, mask, level, alpha):
    raw = bytearray(bmp(bits=16, compression=3, header_size=108,
                        raster=b'\xff\xff' * 8))
    struct.pack_into('<4I', raw, 54, mask, mask, mask, mask if alpha else 0)
    source = tmp_path / 'masks.bmp'
    source.write_bytes(raw)
    target = tmp_path / 'samples.rgba'
    ok(run_cli, source, '-depth', '8', 'RGBA:' + str(target))
    # The reader left-aligns a mask and replicates its top byte for masks
    # with <=8 bits. A one-bit all-set sample therefore becomes 0x8080.
    assert target.read_bytes() == bytes([level] * 3 +
                                       [level if alpha and mask else 255]) * 8


@pytest.mark.parametrize('pixel,alpha', [(0, 0), (0xffffffff, 255)])
def test_bmp_full_width_alpha_mask(run_cli, tmp_path, pixel, alpha):
    raw = bytearray(bmp(bits=32, compression=3, header_size=108,
                        raster=struct.pack('<I', pixel) * 8))
    struct.pack_into('<4I', raw, 54, 0, 0, 0, 0xffffffff)
    source = tmp_path / 'alpha.bmp'
    source.write_bytes(raw)
    target = tmp_path / 'samples.rgba'
    ok(run_cli, source, '-depth', '8', 'RGBA:' + str(target))
    assert target.read_bytes() == bytes([0, 0, 0, alpha]) * 8


@pytest.mark.parametrize('fmt', ['BMP', 'BMP2', 'BMP3', 'PCX', 'DCX'])
@pytest.mark.parametrize('alpha', [False, True])
def test_writer_palette_exceeds_eight_bit_index_space(run_cli, tmp_path, fmt, alpha):
    # Retain a 257-entry PseudoClass image with 16-bit palette indices.
    palette = bytes(256 * 6) + b'\xff\xff' + bytes(4)
    packet = b'\x01\x00' + (b'\xff\xff' if alpha else b'')
    source = tmp_path / 'large-palette.miff'
    source.write_bytes(miff_header(**{'class': 'PseudoClass'}, colors=257,
                                   depth=16, matte=alpha) + palette + packet * 4)
    target = tmp_path / 'encoded'
    ok(run_cli, source, '-compress', 'None', fmt + ':' + str(target))
    raw = target.read_bytes()
    if fmt.startswith('BMP'):
        assert struct.unpack_from('<H', raw, 24 if fmt == 'BMP2' else 28)[0] == (
            32 if fmt == 'BMP' and alpha else 24)
    else:
        frame = raw[4100:] if fmt == 'DCX' else raw
        assert (frame[3], frame[65]) == (8, 4 if alpha else 3)
    assert pixels(run_cli, fmt + ':' + str(target), tmp_path) == b'\xff\0\0' * 4


@pytest.mark.parametrize('extra,expected', [
    ('resolution=0x13', b'resolution=0x13\n'),
    ('page=0x5+0+7', b'page=2x5+0+7\n'),
    ('page=+0+7', b'page=2x2+0+7\n'),
    ('tile-offset=+0+9', b'tile-offset=+0+9\n'),
    ('gravity=South', b'gravity=South\n'),
])
def test_miff_metadata_with_only_second_coordinate(run_cli, tmp_path, extra, expected):
    source = tmp_path / 'metadata.miff'
    source.write_bytes(miff_header(extra) + b'\xff\0\0' * 4)
    target = tmp_path / 'rewritten.miff'
    ok(run_cli, source, target)
    assert expected in target.read_bytes().split(b'\x1a', 1)[0]
    assert pixels(run_cli, target, tmp_path) == b'\xff\0\0' * 4


@pytest.mark.parametrize('axis', ['x', 'y'])
@pytest.mark.parametrize('offset', [65534, 65535])
@pytest.mark.parametrize('fmt', ['PCX', 'DCX'])
def test_pcx_writer_page_offset_would_overflow_rectangle(run_cli, tmp_path, axis, offset, fmt):
    target = tmp_path / 'page'
    page = f'+{offset}+0' if axis == 'x' else f'+0+{offset}'
    ok(run_cli, '-size', '3x3', 'xc:red', '-type', 'TrueColor',
       '-page', page, fmt + ':' + str(target))
    frame = target.read_bytes()[4100:] if fmt == 'DCX' else target.read_bytes()
    assert struct.unpack_from('<4H', frame, 4) == (0, 0, 2, 2)
    assert pixels(run_cli, fmt + ':' + str(target), tmp_path) == b'\xff\0\0' * 9
