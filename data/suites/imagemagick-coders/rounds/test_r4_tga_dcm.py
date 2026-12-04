import struct

import pytest

from test_r1_documents import dcm
from test_r1_edges import dicom_tag
from test_r1_roundtrip import ok, pixels
from test_r2_matrices_miff import check_rejected


def tga_extension(alpha_type=3):
    extension = bytearray(495)
    struct.pack_into('<H', extension, 0, 495)
    extension[2:9] = b'Author\0'
    extension[43:51] = b'Comment\0'
    extension[426:435] = b'Software\0'
    extension[494] = alpha_type
    return bytes(extension)


@pytest.mark.parametrize('bits', [24, 32])
@pytest.mark.parametrize('alpha_type', [0, 1, 2, 3, 4])
def test_tga_extension_metadata_and_alpha(run_cli, tmp_path, bits, alpha_type):
    path = tmp_path / 'extension.tga'
    header = struct.pack('<BBBHHBHHHHBB', 0, 0, 2, 0, 0, 0, 0, 0, 1, 1, bits, 32)
    raw = b'\x00\x00\xff' + (b'\x80' if bits == 32 else b'')
    offset = len(header + raw)
    path.write_bytes(header + raw + tga_extension(alpha_type) + struct.pack('<II', offset, 0) + b'TRUEVISION-XFILE.\0')
    assert ok(run_cli, path, '-format', '%[tga:author]|%[tga:comment]|%[tga:software]|%[opaque]', 'info:').stdout == (
        'Author|Comment|Software|' + ('False' if bits == 32 and alpha_type == 3 else 'True'))
    out = tmp_path / 'rgba.raw'
    ok(run_cli, path, '-depth', '8', 'RGBA:' + str(out))
    assert out.read_bytes() == b'\xff\0\0' + (b'\x80' if bits == 32 and alpha_type == 3 else b'\xff')


@pytest.mark.parametrize('change', ['offset-zero', 'signature', 'size', 'past-eof'])
def test_tga_ignores_invalid_extension(run_cli, tmp_path, change):
    header = struct.pack('<BBBHHBHHHHBB', 0, 0, 2, 0, 0, 0, 0, 0, 1, 1, 24, 32)
    extension = bytearray(tga_extension())
    offset = 0 if change == 'offset-zero' else 10000 if change == 'past-eof' else 21
    signature = b'INVALIDION-XFILE.\0' if change == 'signature' else b'TRUEVISION-XFILE.\0'
    if change == 'size':
        struct.pack_into('<H', extension, 0, 494)
    path = tmp_path / 'invalid-extension.tga'
    path.write_bytes(header + b'\0\0\xff' + extension + struct.pack('<II', offset, 0) + signature)
    assert pixels(run_cli, path, tmp_path) == b'\xff\0\0'
    assert ok(run_cli, path, '-format', '%[property:tga:author]', 'info:').stdout == ''


@pytest.mark.parametrize('big,explicit', [(False, False), (False, True), (True, True)])
@pytest.mark.parametrize('element,vr', [(4, 'CS'), (8, 'IS'), (0x1050, 'DS'), (0x1051, 'DS'), (0x1052, 'DS'), (0x1053, 'DS'), (0x1200, 'OW'), (0x1201, 'OW'), (0x1202, 'OW'), (0x1203, 'OW'), (0x3006, 'OW')])
def test_dicom_empty_optional_tags(run_cli, tmp_path, big, explicit, element, vr):
    order = '>' if big else '<'
    data = dcm(big=big, explicit=explicit)
    offset = data.index(struct.pack(order + 'HH', 0x7fe0, 0x10))
    tag = dicom_tag(0x28, element, vr, b'', order, explicit)
    path = tmp_path / 'empty-tag.dcm'
    path.write_bytes(data[:offset] + tag + data[offset:])
    assert pixels(run_cli, path, tmp_path) == bytes([255]) * 12


@pytest.mark.parametrize('vr', ['OB', 'OW', 'OF', 'SQ', 'UN', 'UT'])
@pytest.mark.parametrize('value', [b'', b'ab', b'abcd', b'abcdef'])
def test_dicom_explicit_long_vr_unknown_tags(run_cli, tmp_path, vr, value):
    data = dcm()
    offset = data.index(b'\xe0\x7f\x10\0')
    tag = struct.pack('<HH', 0x7777, 2) + vr.encode() + bytes(2) + struct.pack('<I', len(value)) + value
    path = tmp_path / 'long-vr.dcm'
    path.write_bytes(data[:offset] + tag + data[offset:])
    result = run_cli('-verbose', str(path), '-format', '%w,%h', 'info:')
    # The fallback xs VR becomes OF, whose four-byte units leave a trailing
    # partial value when the payload length is not divisible by four.
    if vr == 'OF' and len(value) % 4:
        assert result.exit_code == 1
        assert 'InsufficientImageDataInFile' in result.stderr
    else:
        assert result.exit_code == 0, result.stderr
        assert '(0x7777,0x0002): ' in result.stdout
        assert result.stdout.endswith('2,2')


@pytest.mark.parametrize('payload', [b'AB', b'ABC\0', b'abcde\0', bytes(6)])
def test_dicom_printable_and_binary_patient_property(run_cli, tmp_path, payload):
    data = dcm()
    old = dicom_tag(0x10, 0x10, 'PN', b'Test^Patient')
    path = tmp_path / 'property.dcm'
    path.write_bytes(data.replace(old, dicom_tag(0x10, 0x10, 'PN', payload)))
    result = run_cli('-verbose', str(path), '-format', "%[property:dcm:Patient'sName]|%w,%h", 'info:')
    assert result.exit_code == 0, result.stderr
    expected = payload.split(b'\0')[0].decode() if len(payload) > 4 or b'\0' not in payload else ''
    assert result.stdout.endswith(expected + '|2,2')


@pytest.mark.parametrize('verbose', [False, True])
@pytest.mark.parametrize('length', [10, 0x10000])
def test_dicom_short_tag_array(run_cli, tmp_path, verbose, length):
    path = tmp_path / 'short-array.dcm'
    data = dcm()
    offset = data.index(b'\xe0\x7f\x10\0')
    path.write_bytes(data[:offset] + struct.pack('<HH2sH', 0x10, 0x10, b'PN', length if length < 65536 else 32767) + b'abc')
    result = run_cli('identify', '+ping', *(['-verbose'] if verbose else []), str(path))
    assert result.exit_code == 1
    assert 'InsufficientImageDataInFile' in result.stderr


@pytest.mark.parametrize('nested', [1, 2, 3])
@pytest.mark.parametrize('terminated', [False, True])
def test_dicom_nested_sequences_after_frame(run_cli, tmp_path, nested, terminated):
    sequence = dicom_tag(8, 0x1111, 'SQ', b'')[:-4] + struct.pack('<I', 0xffffffff)
    delimiter = struct.pack('<HHI', 0xfffe, 0xe0dd, 0)
    # A preceding frame provides the scaling table copied onto the sequence stack.
    tags = sequence * nested + dicom_tag(0x28, 0x101, 'US', struct.pack('<H', 4))
    tags += delimiter * nested if terminated else b''
    path = tmp_path / 'nested.dcm'
    path.write_bytes(dcm()[:-16] + tags + dicom_tag(0x7fe0, 0x10, 'OB', b'\xff' * 4) + bytes(16))
    assert ok(run_cli, path, '-format', '%w,%h,%z;', 'info:').stdout == ('2,2,8;2,2,8;' if terminated else '2,2,8;2,2,4;')
    # The second image retains the first image's 256-entry palette; masking
    # samples to four significant bits selects palette entry 15.
    assert pixels(run_cli, path, tmp_path) == b'\xff' * 12 + bytes([255 if terminated else 15]) * 12
