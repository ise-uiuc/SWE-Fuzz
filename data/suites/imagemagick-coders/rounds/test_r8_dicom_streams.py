"""CLI checks for DICOM stream state carried between pixel-data elements."""
import struct

import pytest

from test_r1_documents import dcm
from test_r1_edges import dicom_tag
from test_r1_roundtrip import ok, pixels
from test_r2_embedded import encapsulated_dcm


RLE = '1.2.840.10008.1.2.5'
JPEG = '1.2.840.10008.1.2.4.50'


def item(raw):
    return struct.pack('<HHI', 0xfffe, 0xe000, len(raw)) + raw


@pytest.mark.parametrize('depth', [8, 16])
def test_dicom_sentinel_pixel_representation(run_cli, tmp_path, depth):
    path = tmp_path / 'sentinel.dcm'
    raw = dcm(depth=depth)
    raw = raw.replace(dicom_tag(0x28, 0x103, 'US', bytes(2)),
                      dicom_tag(0x28, 0x103, 'US', b'\xff\xff'))
    path.write_bytes(raw)
    # US scalar data is read through ReadBlobSignedShort: 0xffff becomes -1,
    # which is widened to size_t and does not equal the 0xffff sentinel.
    assert pixels(run_cli, path, tmp_path) == b'\xff' * 12


def test_dicom_sequence_stack_capacity(run_cli, tmp_path):
    path = tmp_path / 'deep-sequence.dcm'
    sequence = dicom_tag(8, 0x1111, 'SQ', b'')[:-4] + b'\xff' * 4
    path.write_bytes(dcm()[:-16] + sequence * 257 + bytes(16))
    result = run_cli('identify', '+ping', '-debug', 'Coder', str(path))
    assert result.exit_code == 1
    assert 'MemoryAllocationFailed' in result.stderr


@pytest.mark.parametrize('syntax', [JPEG, '1.2.840.10008.1.2.4.90'])
def test_dicom_embedded_image_temporary_directory_is_a_file(run_cli, tmp_path, syntax):
    encoded = tmp_path / 'white.miff'
    ok(run_cli, '-size', '2x2', 'xc:white', '-depth', '8', str(encoded))
    path = tmp_path / 'embedded.dcm'
    path.write_bytes(encapsulated_dcm(encoded.read_bytes(), syntax))
    blocked = tmp_path / 'regular-file'
    blocked.write_bytes(b'x')
    result = run_cli('identify', '+ping', '-debug', 'Coder', str(path),
                     env={'MAGICK_TMPDIR': str(blocked)})
    assert result.exit_code == 1
    assert 'UnableToCreateTemporaryFile' in result.stderr


@pytest.mark.parametrize('syntax', [RLE, JPEG])
@pytest.mark.parametrize('remaining', [0, 6])
def test_dicom_second_offset_table_and_remaining_fragment(run_cli, tmp_path, syntax, remaining):
    # First decode a white RLE frame. A subsequent pixel element replaces its
    # offset table, and skips any bytes still attributed to the old fragment.
    transition = dicom_tag(2, 0x10, 'UI', syntax.encode())
    transition += b'\xe0\x7f\x10\0OB\0\0' + b'\xff' * 4
    encoded = struct.pack('<16I', 1, 64, *([0] * 14)) + b'\xfd\xff'
    first = encapsulated_dcm(encoded, RLE, table=True)
    first = first[:-24]
    if remaining:
        # The parser consumes transition tags without updating RLE remaining.
        offset = first.index(encoded) - 4
        first = bytearray(first)
        struct.pack_into('<I', first, offset, len(encoded) + remaining)
        first = bytes(first)
    if syntax == JPEG:
        nested = tmp_path / 'nested.miff'
        ok(run_cli, '-size', '2x2', 'xc:white', '-depth', '8', str(nested))
        second = nested.read_bytes()
    else:
        second = encoded
    path = tmp_path / 'two-elements.dcm'
    # The RLE segment-table loop performs the remaining-byte skip again.
    segment_padding = bytes(remaining) if syntax == RLE else b''
    path.write_bytes(first + transition + bytes(remaining) + item(struct.pack('<I', 0))
                     + segment_padding + item(second) + bytes(16))
    result = run_cli(str(path), '-depth', '8', 'RGB:' + str(tmp_path / 'out.rgb'),
                     env={'MAGICK_TMPDIR': str(tmp_path)})
    assert result.exit_code == 0, result.stderr
    # The JPEG path returns the newly unpacked embedded image list.
    assert (tmp_path / 'out.rgb').read_bytes() == b'\xff' * (12 if syntax == JPEG else 24)


@pytest.mark.parametrize('syntax', [JPEG, '1.2.840.10008.1.2.4.90'])
def test_dicom_sequence_delimiter_in_place_of_fragment(run_cli, tmp_path, syntax):
    path = tmp_path / 'delimiter.dcm'
    path.write_bytes(encapsulated_dcm(b'', syntax, tail=struct.pack('<HHI', 0xfffe, 0xe0dd, 0)))
    result = run_cli('identify', '+ping', str(path), env={'MAGICK_TMPDIR': str(tmp_path)})
    assert (result.exit_code, result.stdout, result.stderr) == (1, '', '')


@pytest.mark.parametrize('stage', ['jpeg-offsets', 'rle-offsets', 'rle-segments'])
def test_dicom_eof_while_skipping_remaining_fragment(run_cli, tmp_path, stage):
    encoded = struct.pack('<16I', 1, 64, *([0] * 14)) + b'\xfd\xff'
    first = bytearray(encapsulated_dcm(encoded, RLE)[:-24])
    struct.pack_into('<I', first, first.index(encoded) - 4, len(encoded) + 1024)
    syntax = JPEG if stage == 'jpeg-offsets' else RLE
    transition = dicom_tag(2, 0x10, 'UI', syntax.encode())
    transition += b'\xe0\x7f\x10\0OB\0\0' + b'\xff' * 4
    tail = bytes(1024) + item(struct.pack('<I', 0)) if stage == 'rle-segments' else b'xy'
    path = tmp_path / 'skip-eof.dcm'
    path.write_bytes(first + transition + tail)
    result = run_cli('identify', '+ping', '-debug', 'Coder', str(path),
                     env={'MAGICK_TMPDIR': str(tmp_path)})
    assert result.exit_code == 1
    # Blob integer reads return zero on EOF; JPEG then rejects its absent
    # fragment, whereas RLE rejects the absent segment item header.
    assert ('CorruptImageError' if stage == 'jpeg-offsets' else
            'ImproperImageHeader') in result.stderr
