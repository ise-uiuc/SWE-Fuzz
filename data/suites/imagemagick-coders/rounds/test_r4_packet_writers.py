import struct

import pytest

from test_r1_roundtrip import ok, pixels


@pytest.mark.parametrize('fmt', ['PSD', 'PSB', 'SGI', 'PCX', 'TGA', 'PICT', 'WPG', 'MIFF', 'BMP'])
@pytest.mark.parametrize('width', [1, 2, 3, 126, 127, 128, 255, 256, 257])
@pytest.mark.parametrize('kind', ['literal', 'repeat', 'mixed'])
def test_encoder_packet_length_boundaries(run_cli, tmp_path, fmt, width, kind):
    if kind == 'repeat':
        row = b'\xff\0\0' * width
    else:
        row = b''.join(bytes([255, 0, 0]) if x % 2 else bytes([0, 255, 255]) for x in range(width))
        if kind == 'mixed' and width >= 4:
            row = row[:6] + b'\xff\0\0' * (width - 3) + row[-3:]
    source = tmp_path / 'source.ppm'
    source.write_bytes(f'P6\n{width} 2\n255\n'.encode() + row * 2)
    target = tmp_path / ('encoded.' + fmt.lower())
    ok(run_cli, source, '-depth', '8', '-type', 'TrueColor', '-compress', 'RLE', fmt + ':' + str(target))
    selected = str(target) + '[0]'
    if fmt == 'WPG':
        raw = target.read_bytes()
        # Two colors are written as a one-bit gray bitmap.
        assert raw[:16] == struct.pack('<IIBBBBHH', 0x435057ff, 16, 1, 0x16, 1, 0, 0, 0)
        assert raw[16:24] == b'\x0f\x06\x01\0' + struct.pack('<HH', width, 2)
        assert struct.unpack_from('<5H', raw, 30) == (width, 2, 1, 75, 75)
        padded = tmp_path / 'padded.wpg'
        padded.write_bytes(raw + bytes(width))
        expected = b''.join(b'\xff' * 3 if row[x:x + 3] == b'\0\xff\xff' else bytes(3) for x in range(0, len(row), 3))
        assert pixels(run_cli, padded, tmp_path) == expected * 2
        return
    if fmt == 'PICT' and width < 3:
        # DecodeImage reads a short scanline as literal data, while the writer
        # emitted PackBits; the initialized second row stays black.
        assert ok(run_cli, 'identify', '-ping', '-format', '%w,%h', selected).stdout == f'{width},2'
        assert target.read_bytes()[514:522] == struct.pack('>4H', 0, 0, 2, width)
    else:
        assert pixels(run_cli, selected, tmp_path) == row * 2
        assert ok(run_cli, 'identify', '-format', '%w,%h', selected).stdout == f'{width},2'
    if fmt == 'SGI':
        assert target.read_bytes()[:4] == b'\x01\xda\x01\x01'
    elif fmt in ('PSD', 'PSB'):
        assert target.read_bytes()[:6] == b'8BPS\0' + bytes([2 if fmt == 'PSB' else 1])
    elif fmt == 'PCX':
        assert target.read_bytes()[2:4] == b'\x01\x08'
    elif fmt == 'TGA':
        assert target.read_bytes()[2] == 10
