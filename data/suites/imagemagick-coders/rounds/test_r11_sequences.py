"""Write every channel layout as a later image in a CLI image sequence."""
import struct

import pytest

from test_r1_roundtrip import ok, pixels


@pytest.mark.parametrize('fmt', ['BMP', 'BMP2', 'BMP3', 'TGA', 'PICT', 'DCX', 'SGI', 'VIFF'])
@pytest.mark.parametrize('kind', ['mono', 'palette4', 'palette8', 'rgb', 'rgba'])
@pytest.mark.parametrize('compression', ['None', 'RLE'])
def test_second_image_writer_channel_layout(run_cli, tmp_path, fmt, kind, compression):
    width, height = 17, 2
    if kind == 'mono':
        colors = [bytes(3), b'\xff' * 3]
    elif kind == 'palette8':
        colors = [bytes([i * 15, 0, 255 - i * 15]) for i in range(17)]
    else:
        colors = [b'\xff\0\0', b'\0\xff\0', b'\0\0\xff']
    row = b''.join(colors[x % len(colors)] for x in range(width))
    data = row * height
    first, second = tmp_path / 'first.ppm', tmp_path / 'second.ppm'
    first.write_bytes(b'P6\n17 2\n255\n' + data)
    second.write_bytes(b'P6\n17 2\n255\n' + data)
    image_type = {'mono': 'Bilevel', 'palette4': 'Palette', 'palette8': 'Palette',
                  'rgb': 'TrueColor', 'rgba': 'TrueColorAlpha'}[kind]
    joined = fmt in ('DCX', 'SGI', 'VIFF')
    target = tmp_path / ('frames' if joined else 'frame-%d')
    ok(run_cli, first, second, '-alpha', 'set' if kind == 'rgba' else 'off',
       '-type', image_type, '-depth', '8', '-compress', compression,
       '-adjoin' if joined else '+adjoin', fmt + ':' + str(target))
    if joined:
        source = fmt + ':' + str(target)
        if fmt == 'SGI' and compression == 'RLE':
            # SGI's row-order RLE reader restores the table position, so it
            # stops before the appended frame. Each writer table uses offsets
            # relative to its own 512-byte header; extract that frame intact.
            assert ok(run_cli, 'identify', '+ping', '-format', '%w,%h;', source).stdout == '17,2;'
            assert pixels(run_cli, source, tmp_path) == data
            raw = target.read_bytes()
            count = height * struct.unpack_from('>H', raw, 10)[0]
            offsets = struct.unpack_from('>' + 'I' * count, raw, 512)
            lengths = struct.unpack_from('>' + 'I' * count, raw, 512 + 4 * count)
            second_start = max(offset + length for offset, length in zip(offsets, lengths))
            assert raw[second_start:second_start + 4] == b'\x01\xda\x01\x01'
            extracted = tmp_path / 'second.sgi'
            extracted.write_bytes(raw[second_start:])
            assert ok(run_cli, 'identify', '+ping', '-format', '%w,%h;', extracted).stdout == '17,2;'
            assert pixels(run_cli, extracted, tmp_path) == data
        else:
            assert ok(run_cli, 'identify', '+ping', '-format', '%w,%h;', source).stdout == '17,2;17,2;'
            assert pixels(run_cli, source + '[1]', tmp_path) == data
    else:
        for scene in range(2):
            source = fmt + ':' + str(tmp_path / f'frame-{scene}')
            assert ok(run_cli, 'identify', '+ping', '-format', '%w,%h', source).stdout == '17,2'
            assert pixels(run_cli, source, tmp_path) == data


@pytest.mark.parametrize('subtype,alpha,mask', [
    ('RGB555', False, (0x7c00, 0x3e0, 0x1f, 0)),
    ('RGB565', False, (0xf800, 0x7e0, 0x1f, 0)),
    ('ARGB4444', True, (0xf00, 0xf0, 0xf, 0xf000)),
    ('ARGB1555', True, (0x7c00, 0x3e0, 0x1f, 0x8000)),
])
def test_second_bmp_writer_bitfield_layout(run_cli, tmp_path, subtype, alpha, mask):
    target = tmp_path / 'mask-%d.bmp'
    ok(run_cli, '-size', '3x2', 'xc:red', 'xc:red',
       '-alpha', 'set' if alpha else 'off', '-type', 'TrueColorAlpha' if alpha else 'TrueColor',
       '-define', 'bmp:subtype=' + subtype, '+adjoin', str(target))
    second = tmp_path / 'mask-1.bmp'
    raw = second.read_bytes()
    assert struct.unpack_from('<4I', raw, 54) == mask
    assert struct.unpack_from('<H', raw, 28)[0] == 16
    assert pixels(run_cli, second, tmp_path) == bytes([240 if subtype == 'ARGB4444' else 255, 0, 0]) * 6
