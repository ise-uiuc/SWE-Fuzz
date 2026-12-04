"""File truncation and decoder operations rejected by explicit resource limits."""
import struct

import pytest

from test_r1_documents import dcm
from test_r1_edges import dicom_tag, pict_stream
from test_r1_validation import sgi_header
from test_r2_pict import longs, pixmap, shorts
from test_r2_wpg import header, record
from test_r6_policy_limits import policy_env


@pytest.mark.parametrize('code', [0x98, 0x9a, 0x9b])
def test_pict_decoded_tile_buffer_exceeds_request_policy(run_cli, tmp_path, code):
    width, height = 16384, 513
    rect = shorts(0, 0, height, width)
    if code == 0x98:
        payload = shorts(0x8000 | width) + rect + pixmap(8, 1, 8)
        payload += longs(0) + shorts(0, 0) + shorts(0, 0, 0, 0)
    else:
        payload = shorts(0, 0, 0) + rect + pixmap(32, 3, 8)
    payload += rect * 2 + shorts(0)
    if code == 0x9b:
        payload += shorts(10) + rect
    source = tmp_path / 'large-tile.pict'
    source.write_bytes(pict_stream(code, payload))
    # A sparse blob passes the tile area guard; DecodeImage's buffer is
    # rows * (columns | 0x8000), or rows * (4*columns | 0x8000).
    with source.open('r+b') as stream:
        stream.truncate(width * height // 8 + 1024)
    result = run_cli('identify', '+ping', '-debug', 'Coder', '-limit', 'memory', '1MiB',
                     'PICT:' + str(source), env=policy_env(tmp_path))
    assert result.exit_code == 1
    assert 'UnableToUncompressImage' in result.stderr


@pytest.mark.parametrize('axis', ['width', 'height'])
@pytest.mark.parametrize('rotation', [45, 135, 225, 315])
def test_wpg_rotation_output_exceeds_size_limit(run_cli, tmp_path, axis, rotation):
    bitmap = struct.pack('<10H', rotation, 0, 0, 0, 0, 2, 2, 24, 470, 470) + b'\x8c\0'
    source = tmp_path / 'rotate.wpg'
    source.write_bytes(header(1) + record(1, 0x14, bitmap) + bytes(256))
    result = run_cli('identify', '+ping', '-debug', 'Coder', '-limit', axis, '2', str(source))
    assert result.exit_code == 1
    assert 'WidthOrHeightExceedsLimit' in result.stderr


@pytest.mark.parametrize('previous_frame', [False, True])
@pytest.mark.parametrize('remaining', [0, 1])
def test_dicom_eof_in_explicit_vr(run_cli, tmp_path, previous_frame, remaining):
    raw = dcm()
    raw = raw[:-16] if previous_frame else raw[:raw.index(b'\xe0\x7f\x10\0')]
    # A complete tag causes the inner group loop to read the incomplete
    # subsequent tag even though only four or five bytes remain.
    raw += dicom_tag(0x7777, 1, 'CS', b'ABCD')
    raw += struct.pack('<HH', 0x7777, 2) + b'U'[:remaining]
    source = tmp_path / 'short-vr.dcm'
    source.write_bytes(raw)
    result = run_cli('identify', '+ping', '-debug', 'Coder', str(source))
    assert result.exit_code == 1
    assert 'ImproperImageHeader' in result.stderr


@pytest.mark.parametrize('bytes_per_sample', [1, 2])
@pytest.mark.parametrize('short_at', [0, 2, 5])
def test_sgi_plane_order_rle_short_row_keeps_eof(run_cli, tmp_path, bytes_per_sample, short_at):
    raw = sgi_header()[:512]
    raw[2] = 1
    raw[3] = bytes_per_sample
    # Plane-major offsets turn the reader into its data_order == 1 path,
    # which leaves EOF set instead of seeking back to the table end.
    packet = b'\x02\xff\0' if bytes_per_sample == 1 else struct.pack('>3H', 2, 65535, 0)
    size = len(packet)
    raw += struct.pack('>6I', *(560 + i * size for i in range(6)))
    raw += struct.pack('>6I', *([size] * 6))
    raw += packet * short_at + packet[:1]
    source = tmp_path / 'plane-order.sgi'
    source.write_bytes(raw)
    result = run_cli('identify', '+ping', '-debug', 'Coder', str(source))
    assert result.exit_code == 1
    assert 'UnexpectedEndOfFile' in result.stderr
