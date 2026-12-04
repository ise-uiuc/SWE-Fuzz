import struct

import pytest

from test_r1_documents import dcm
from test_r1_edges import dicom_tag
from test_r1_roundtrip import ok, pixels
from test_r2_embedded import encapsulated_dcm
from test_r2_matrices_miff import check_rejected


@pytest.mark.parametrize('explicit,big', [(False, False), (True, False), (True, True)])
@pytest.mark.parametrize('element,vr', [(4, 'CS'), (8, 'IS'), (0x1050, 'DS'), (0x1051, 'DS'),
                                     (0x1052, 'DS'), (0x1053, 'DS'), (0x1200, 'OW'),
                                     (0x1201, 'OW'), (0x1202, 'OW'), (0x1203, 'OW')])
def test_dicom_empty_optional_tags_preserve_existing_values(run_cli, tmp_path, explicit, big, element, vr):
    order = '>' if big else '<'
    data = dcm(explicit=explicit, big=big)
    offset = data.index(struct.pack(order + 'HH', 0x7fe0, 0x10))
    tag = dicom_tag(0x28, element, vr, b'', order, explicit)
    path = tmp_path / 'empty-tag.dcm'
    path.write_bytes(data[:offset] + tag + data[offset:])
    assert pixels(run_cli, path, tmp_path, '-debug', 'Coder') == b'\xff' * 12


@pytest.mark.parametrize('group,element', [(0x2050, 0x20), (0x2050, 0x7777), (2, 0x7777), (0x28, 0x7777)])
@pytest.mark.parametrize('raw', [b'', b'AB', b'\0\1', b'long\0text'])
def test_dicom_unused_tags_and_empty_presentation_shape(run_cli, tmp_path, group, element, raw):
    data = dcm()
    offset = data.index(b'\xe0\x7f\x10\0')
    path = tmp_path / 'unused.dcm'
    path.write_bytes(data[:offset] + dicom_tag(group, element, 'CS', raw) + data[offset:])
    result = ok(run_cli, '-verbose', '-debug', 'Coder', path, '-format', '%w,%h', 'info:')
    assert f'(0x{group:04x},0x{element:04x})' in result.stdout
    assert result.stdout.endswith('2,2')


@pytest.mark.parametrize('length', [0, 1, 2, 3, 4, 127, 128, 129, 131])
def test_dicom_short_preamble_with_coder_logging(run_cli, tmp_path, length):
    path = tmp_path / 'preamble.dcm'
    path.write_bytes(dcm()[:length])
    result = run_cli('identify', '+ping', '-debug', 'Coder', 'DCM:' + str(path))
    assert result.exit_code == 1
    if length < 128:
        assert 'ImproperImageHeader' in result.stderr
    else:
        assert result.stdout == ''
        assert 'ImproperImageHeader' not in result.stderr


@pytest.mark.parametrize('maps', [False, True])
@pytest.mark.parametrize('declared,raw', [(4, b'AB'), (20, b'AB'), (0x7fffffff, b'AB')])
def test_dicom_short_array_after_frame_and_palette_allocation(run_cli, tmp_path, maps, declared, raw):
    tags = b''
    if maps:
        tags = b''.join(dicom_tag(0x28, element, 'OW', bytes(32))
                        for element in (0x1200, 0x1201, 0x1202, 0x1203))
    tail = struct.pack('<HH2sHI', 0x7777, 1, b'OB', 0, declared) + raw
    path = tmp_path / 'short-array.dcm'
    path.write_bytes(dcm()[:-16] + tags + tail)
    result = run_cli('-verbose', '-debug', 'Coder', str(path), 'null:')
    assert result.exit_code == 1
    assert 'InsufficientImageDataInFile' in result.stderr
    if declared < 100:
        assert f'count=2 quantum=1 length={declared} group=30583\n' in result.stdout


@pytest.mark.parametrize('syntax', ['1.2.840.10008.1.2.4.50', '1.2.840.10008.1.2.5'])
@pytest.mark.parametrize('table', [False, True])
def test_dicom_second_encapsulation_replaces_offset_table(run_cli, tmp_path, syntax, table):
    # A native first frame leaves a scaling table and LUTs live. The second
    # pixel-data element then enters the encapsulation parser.
    first = dcm()[:-16]
    encoded = struct.pack('<16I', 1, 64, *([0] * 14)) + b'\xfd\xff'
    second = encapsulated_dcm(encoded, syntax, table=table)[132:]
    path = tmp_path / 'second-encapsulation.dcm'
    path.write_bytes(first + second)
    if syntax.endswith('.5'):
        assert pixels(run_cli, path, tmp_path, '-debug', 'Coder') == b'\xff' * 24
    else:
        check_rejected(run_cli, path, 'ImproperImageHeader', tmp_path, '-debug', 'Coder')


@pytest.mark.parametrize('samples', [2, 3, 4])
def test_dicom_planar_asymmetric_channels(run_cli, tmp_path, samples):
    frames = 1
    data = dcm(samples=samples, planar=1, frames=frames)
    offset = data.index(b'\xe0\x7f\x10\0') + 12
    raster = b''.join(bytes([value]) * 4 for value in [255, 0, 0, 128][:samples]) * frames
    path = tmp_path / 'planar.dcm'
    path.write_bytes(data[:offset] + raster + bytes(16))
    # Two-plane images leave the blue channel at the white background value.
    color = b'\xff\0\xff' if samples == 2 else b'\xff\0\0'
    assert pixels(run_cli, path, tmp_path, '-debug', 'Coder') == color * 4


@pytest.mark.parametrize('depth', [8, 16])
def test_dicom_absent_pixel_representation_defaults_to_unsigned(run_cli, tmp_path, depth):
    data = dcm(depth=depth)
    tag = dicom_tag(0x28, 0x103, 'US', bytes(2))
    path = tmp_path / 'unsigned.dcm'
    path.write_bytes(data.replace(tag, b''))
    assert pixels(run_cli, path, tmp_path) == b'\xff' * 12
