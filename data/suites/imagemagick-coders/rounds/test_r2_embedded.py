import struct

import pytest

from test_r1_documents import dcm
from test_r1_edges import dicom_tag, pict_stream
from test_r1_roundtrip import ok, pixels


def encapsulated_dcm(encoded, syntax, frames=1, table=True, tail=None):
    data = dcm(frames=frames).replace(b'1.2.840.10008.1.2.1\0', syntax.encode() + (b'\0' if len(syntax) % 2 else b''))
    # Update the explicit VR length after replacing a UID of different size.
    uid = data.index(b'UI')
    struct_data = bytearray(data)
    struct.pack_into('<H', struct_data, uid + 2, len(syntax) + len(syntax) % 2)
    data = bytes(struct_data)
    data = data[:data.index(b'\xe0\x7f\x10\0')]
    item = lambda raw: struct.pack('<HHI', 0xfffe, 0xe000, len(raw)) + raw
    offsets = struct.pack('<' + 'I' * frames, *[i * (8 + len(encoded)) for i in range(frames)]) if table else b''
    data += b'\xe0\x7f\x10\0OB\0\0\xff\xff\xff\xff' + item(offsets)
    data += item(encoded) * frames if tail is None else tail
    return data + struct.pack('<HHI', 0xfffe, 0xe0dd, 0) + bytes(16)


@pytest.mark.parametrize('syntax,fmt', [('1.2.840.10008.1.2.4.' + str(n), fmt) for n, fmt in [(50, 'JPEG'), (80, 'JPEG'), (81, 'JPEG'), (90, 'J2K'), (91, 'J2K'), (92, 'J2K'), (93, 'J2K')]])
@pytest.mark.parametrize('frames,table', [(1, False), (1, True), (2, False), (2, True)])
def test_dicom_encapsulated_format_detection(run_cli, tmp_path, syntax, fmt, frames, table):
    # Missing JPEG delegates let the wrapper detect this supported MIFF stream.
    encoded = tmp_path / ('white.' + fmt.lower())
    ok(run_cli, '-size', '2x2', 'xc:white', '-depth', '8', 'MIFF:' + str(encoded))
    path = tmp_path / 'embedded.dcm'
    path.write_bytes(encapsulated_dcm(encoded.read_bytes(), syntax, frames, table))
    result = run_cli(str(path), '-depth', '8', 'RGB:' + str(tmp_path / 'decoded.rgb'), env={'MAGICK_TMPDIR': str(tmp_path)})
    assert result.exit_code == 0, result.stderr
    assert (tmp_path / 'decoded.rgb').read_bytes() == bytes([255]) * (12 * frames)
    assert ok(run_cli, 'identify', '-format', "%w,%h|%[dcm:Patient'sName];", path).stdout == '2,2|Test^Patient;' * frames


@pytest.mark.parametrize('tail,message', [
    (struct.pack('<HHI', 0xfffe, 0xe000, 0xffffffff), 'InsufficientImageDataInFile'),
    (struct.pack('<HHI', 0x1234, 0x5678, 2) + b'xx', 'CorruptImageError'),
    (struct.pack('<HHI', 0xfffe, 0xe000, 8) + b'not jpeg', 'ImproperImageHeader'),
])
def test_dicom_encapsulation_failures(run_cli, tmp_path, tail, message):
    path = tmp_path / 'invalid.dcm'
    path.write_bytes(encapsulated_dcm(b'', '1.2.840.10008.1.2.4.50', tail=tail))
    result = run_cli('identify', str(path), env={'MAGICK_TMPDIR': str(tmp_path)})
    assert result.exit_code == 1
    assert message in result.stderr


@pytest.mark.parametrize('table_length', [0xffffffff, 10000])
def test_dicom_invalid_jpeg_offset_table(run_cli, tmp_path, table_length):
    data = encapsulated_dcm(b'xx', '1.2.840.10008.1.2.4.50', table=False)
    data = bytearray(data)
    offset = data.index(b'\xfe\xff\0\xe0')
    struct.pack_into('<I', data, offset + 4, table_length)
    path = tmp_path / 'table.dcm'
    path.write_bytes(data)
    result = run_cli('identify', str(path))
    assert result.exit_code == 1
    assert 'InsufficientImageDataInFile' in result.stderr


@pytest.mark.parametrize('ole', [False, True])
@pytest.mark.parametrize('resize', [False, True])
def test_pict_quicktime_nested_picture(run_cli, tmp_path, ole, resize):
    jpg = tmp_path / 'white.jpg'
    nested = pict_stream(0x1b, bytes(6))
    if resize:
        struct.pack_into('>H', nested, 520, 8)
    jpg.write_bytes(nested)
    # BlobToImage uses PICT again when the requested JPEG delegate is absent.
    rect = struct.pack('>4H', 0, 0, 2, 0)
    payload = bytes(24) + rect + bytes(122) + jpg.read_bytes()
    data = pict_stream(0x8200, struct.pack('>I', len(payload)) + payload)
    if ole:
        data = b'PICT' + data[512:]
    path = tmp_path / 'jpeg.pict'
    path.write_bytes(data)
    assert pixels(run_cli, 'PICT:' + str(path), tmp_path) == bytes(48 if resize else 24)


@pytest.mark.parametrize('code,payload', [
    (0, b''), (0x12, b'\0\2' + bytes(13)), (0x13, b'\0\2' + bytes(13)),
    (0x14, b'\0\2' + bytes(13)), (0x1b, struct.pack('>3H', 65535, 0, 0)),
    (0x01, b'\0\x04\0\0'), (0x01, struct.pack('>5H', 10, 0, 0, 1, 3)),
    (0x70, b'\0\4ab'), (0x77, b'\0\2'), (0xa1, b'\0\0\0\0'),
    (0xa1, b'\0\0\0\4abcd'), (0xa1, b'\0\0\0\x08abcdefgh'),
    (0xc00, bytes(24)), (0xb0, b''), (0xcf, b''), (0x8000, b''), (0x80ff, b''),
    (0xd0, b'\0\4abcd'), (0xfe, b'\0\0'), (0x8100, b'\0\2ab'),
    (0x100, b'ab'), (0x7fff, bytes(255)), (0x8200, bytes(4)), (0x28, bytes(2)),
])
@pytest.mark.parametrize('ping', [False, True])
def test_pict_remaining_opcodes(run_cli, tmp_path, code, payload, ping):
    path = tmp_path / 'opcode.pict'
    data = pict_stream(code, payload)
    # Also exercise PICT files whose first word is the exact picture size.
    data = data[512:]
    struct.pack_into('>H', data, 0, len(data))
    path.write_bytes(data)
    expected = '3,1' if code == 1 and len(payload) == 10 else '4,2'
    assert ok(run_cli, 'identify', *(['-ping'] if ping else []), '-format', '%w,%h', 'PICT:' + str(path)).stdout == expected


@pytest.mark.parametrize('kind', [0xe0, 0x1f2, 0x111])
def test_pict_comment_profiles(run_cli, tmp_path, kind):
    # A valid, empty ICC profile, or a single IPTC application record.
    raw = bytearray(132) if kind == 0xe0 else bytearray(b'\x1c\x02\x05\0\4test')
    if kind == 0xe0:
        struct.pack_into('>I', raw, 0, 132)
        raw[12:24] = b'mntrRGB XYZ '
        raw[36:40] = b'acsp'
    path = tmp_path / 'comment.pict'
    path.write_bytes(pict_stream(0xa1, struct.pack('>HHI', kind, len(raw) + 4, 0) + raw))
    expected = 'icc' if kind == 0xe0 else 'iptc' if kind == 0x1f2 else ''
    assert ok(run_cli, 'identify', '-format', '%[profiles]', 'PICT:' + str(path)).stdout == expected
