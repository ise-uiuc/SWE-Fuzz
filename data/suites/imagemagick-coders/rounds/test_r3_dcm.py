import struct

import pytest

from test_r1_documents import dcm
from test_r1_edges import dicom_tag
from test_r1_roundtrip import pixels
from test_r2_embedded import encapsulated_dcm
from test_r2_matrices_miff import check_rejected


@pytest.mark.parametrize('explicit,big', [(False, False), (True, False), (True, True)])
@pytest.mark.parametrize('group,element,vr,pack,description', [
    (9, 0x2e, 'FD', 'd', 'Distance Prescribed'),
    (9, 0x23, 'SL', 'i', 'Initiation Type'),
    (0x10, 0, 'UL', 'I', 'Patient Group Length'),
    (0x70, 0x10, 'FL', 'f', 'Bounding Box TLHC'),
    (0x6000, 0x50, 'SS', 'h', 'Overlay Origin'),
    (0x18, 0x1310, 'US', 'H', 'Acquisition Matrix'),
])
@pytest.mark.parametrize('count', [0, 1, 2, 4])
def test_dicom_dictionary_numeric_vr(run_cli, tmp_path, explicit, big, group, element, vr, pack, description, count):
    order = '>' if big else '<'
    data = dcm(explicit=explicit, big=big)
    offset = data.index(struct.pack(order + 'HH', 0x7fe0, 0x10))
    # Dictionary VR controls the size of scalar and array reads, independently
    # of the explicit VR stored in the stream.
    tag = dicom_tag(group, element, vr, struct.pack(order + pack * count, *([0] * count)), order, explicit)
    path = tmp_path / 'numeric.dcm'
    path.write_bytes(data[:offset] + tag + data[offset:])
    result = run_cli('-verbose', str(path), '-format', '%w,%h', 'info:', env={'MAGICK_TMPDIR': str(tmp_path)})
    assert result.exit_code == 0, result.stderr
    assert f'(0x{group:04x},0x{element:04x}) {description}: ' in result.stdout
    assert result.stdout.endswith('2,2')
    assert pixels(run_cli, path, tmp_path) == bytes([255]) * 12


@pytest.mark.parametrize('explicit,big', [(False, False), (True, False), (True, True)])
@pytest.mark.parametrize('kind', [0x1200, 0x1201, 0x1202, 0x1203])
@pytest.mark.parametrize('depth', [8, 16])
def test_dicom_palette_replacement(run_cli, tmp_path, explicit, big, kind, depth):
    order = '>' if big else '<'
    data = dcm(depth=depth, explicit=explicit, big=big)
    offset = data.index(struct.pack(order + 'HH', 0x7fe0, 0x10))
    # Repeated LUT tags replace an allocated palette; all entries are black.
    tags = dicom_tag(0x28, 0x3002, 'US', struct.pack(order + 'H', 2), order, explicit)
    tags += dicom_tag(0x28, kind, 'OW', bytes(1024), order, explicit) * 2
    data = data[:offset] + tags + data[offset:]
    pixel_offset = data.index(struct.pack(order + 'HH', 0x7fe0, 0x10)) + (12 if explicit else 8)
    data = data[:pixel_offset] + bytes(4 * (depth // 8)) + bytes(16)
    path = tmp_path / 'lut.dcm'
    path.write_bytes(data)
    # Only the selected channel has a LUT, and sample zero is black in every
    # remaining linear-ramp channel as well.
    assert pixels(run_cli, path, tmp_path) == bytes(12)


@pytest.mark.parametrize('depth', [8, 16])
@pytest.mark.parametrize('table', [False, True])
def test_dicom_multiple_rle_segments(run_cli, tmp_path, depth, table):
    # The reader seeks relative to the item header when an offset table exists.
    start = 72 if table else 64
    encoded = struct.pack('<16I', 2, start, start + 2, *([0] * 13)) + b'\xfd\xff\xfd\xff'
    data = encapsulated_dcm(encoded, '1.2.840.10008.1.2.5', table=table)
    if depth == 16:
        data = bytearray(data)
        for element in (0x100, 0x101):
            offset = data.index(struct.pack('<HH', 0x28, element))
            struct.pack_into('<H', data, offset + 8, 16)
    path = tmp_path / 'segments.dcm'
    path.write_bytes(data)
    assert pixels(run_cli, path, tmp_path) == bytes([255]) * 12


@pytest.mark.parametrize('tail,message', [
    (b'\xfe\xff', 'CorruptImageError'),
    (struct.pack('<HHI', 0xfffe, 0xe000, 100) + b'xx', 'UnexpectedEndOfFile'),
])
def test_dicom_encapsulated_empty_or_truncated_fragment(run_cli, tmp_path, tail, message):
    data = encapsulated_dcm(b'', '1.2.840.10008.1.2.4.50', tail=tail)
    # No delimiter padding: make the fragment end at physical EOF.
    path = tmp_path / 'fragment.dcm'
    path.write_bytes(data[:-24])
    check_rejected(run_cli, path, message, tmp_path)


def test_dicom_zero_length_jpeg_fragment(run_cli, tmp_path):
    tail = struct.pack('<HHI', 0xfffe, 0xe000, 0)
    path = tmp_path / 'empty-fragment.dcm'
    path.write_bytes(encapsulated_dcm(b'', '1.2.840.10008.1.2.4.50', tail=tail)[:-24])
    result = run_cli('identify', '+ping', str(path), env={'MAGICK_TMPDIR': str(tmp_path)})
    # c retains EOF for an empty fragment, so ReadDCMImage returns no images
    # without setting an exception.
    assert (result.exit_code, result.stdout, result.stderr) == (1, '', '')

