import struct

import pytest

from test_r1_roundtrip import pixels
from test_r2_matrices_miff import check_rejected
from test_r2_wpg import header, record
from test_r1_documents import wpg2


@pytest.mark.parametrize('precision', [0, 1])
@pytest.mark.parametrize('flags', [0, 1, 2, 4, 8, 0x10, 0x20, 0x40, 0x80])
def test_wpg2_independent_transform_fields(run_cli, tmp_path, precision, flags):
    fields = struct.pack('<H', flags)
    if flags & 0x80:
        fields += struct.pack('<I', 7)
    if flags & 0x20:
        fields += struct.pack('<I' if precision else '<H', 1)
    if flags & 0x10:
        fields += struct.pack('<i', 0)
    if flags & 0x18:
        fields += struct.pack('<ii', 65536, 65536)
    if flags & 0x14:
        fields += struct.pack('<ii', 0, 0)
    if flags & 2:
        fields += struct.pack('<iHiH', 1, 32768, -1, 32768)
    if flags & 1:
        fields += struct.pack('<4H', 0, 0, 0, 0)
    start = record(2, 1, struct.pack('<HHB', 470, 470, precision))
    transform = record(2, 0x1b, fields)
    rgb = bytes([255, 0, 0]) * 4
    bitmap = record(2, 0x0e, struct.pack('<HHBB', 2, 2, 8, 0) + rgb)
    path = tmp_path / 'fields.wpg'
    path.write_bytes(header(2) + start + transform + bitmap)
    assert pixels(run_cli, path, tmp_path) == rgb


@pytest.mark.parametrize('raster', [
    b'\x7d\x00', b'\x7d\x09', b'\x7d',
    b'\x7f', b'\xfd', b'\xfe', b'\xff',
    b'\x00\x01\xfe\x00',
])
def test_wpg2_invalid_sample_size_and_incomplete_tokens(run_cli, tmp_path, raster):
    path = tmp_path / 'tokens.wpg'
    bitmap = struct.pack('<HHBB', 2, 2, 4, 1) + raster
    path.write_bytes(header(2) + record(2, 0x0e, bitmap))
    check_rejected(run_cli, path, 'UnableToDecompressImage', tmp_path)
    if raster == b'\x00\x01\xfe\x00':
        result = run_cli('identify', '+ping', path)
        assert result.exit_code == 1
        assert 'Unsupported WPG2 unaligned token RST x=1' in result.stderr


@pytest.mark.parametrize('first_row', [False, True])
@pytest.mark.parametrize('token', ['black', 'white', 'repeat', 'extend', 'literal'])
def test_wpg2_xor_run_tokens(run_cli, tmp_path, first_row, token):
    # XOR complements each incoming byte. Toggle it either before the image
    # or after an ordinary black scanline to cover both decoder states.
    count = 1 if first_row else 3
    prefix = b'\x05' + bytes(6) if first_row else b''
    tokens = {
        'black': b'\x7f' + bytes([count]),
        'white': b'\xff' + bytes([count]),
        'repeat': bytes([0x80 | count, 0, 255, 0]),
        'extend': b'\xfd' + bytes([count]),
        'literal': bytes([count]) + bytes([0, 255, 0]) * (count + 1),
    }
    path = tmp_path / 'xor.wpg'
    path.write_bytes(wpg2(compression=1, raster=prefix + b'\x7e\x7d\x03' + tokens[token]))
    color = {
        'black': bytes([255, 255, 255]),
        'white': bytes(3),
        'repeat': bytes([255, 0, 255]),
        'extend': bytes([255, 255, 255]),
        'literal': bytes([255, 0, 255]),
    }[token]
    expected = bytes(6) + color * 2 if first_row else color * 4
    assert pixels(run_cli, path, tmp_path) == expected


def test_wpg2_row_repeat_clamps_to_last_row(run_cli, tmp_path):
    # RST repeats three rows in a two-row image; the third insertion targets
    # the last row. An initial RST repeats the zero-initialized scanline.
    path = tmp_path / 'repeat.wpg'
    path.write_bytes(wpg2(compression=1, raster=b'\xfe\x02'))
    assert pixels(run_cli, path, tmp_path) == bytes(12)
