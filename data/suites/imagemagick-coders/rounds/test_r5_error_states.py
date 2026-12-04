import struct

import pytest

from test_r1_documents import dcm
from test_r1_edges import pcx_image, pict_stream, dicom_tag
from test_r1_rasters import bmp, viff
from test_r1_validation import sgi_header
from test_r2_matrices_miff import miff_header
from test_r2_pict import direct_payload, shorts


def rejected(run_cli, source, message, tmp_path, *options):
    result = run_cli('identify', '+ping', '-debug', 'Coder', *options, str(source),
                     env={'MAGICK_TMPDIR': str(tmp_path)})
    assert result.exit_code == 1, result.stdout
    assert message in result.stderr


@pytest.mark.parametrize('dcx', [False, True])
@pytest.mark.parametrize('offset,pack,value', [
    (0, 'B', 9), (3, 'B', 3), (4, 'H', 10), (6, 'H', 10),
    (65, 'B', 0), (65, 'B', 7), (66, 'H', 0), (66, 'H', 1),
])
def test_pcx_invalid_header_with_page_table(run_cli, tmp_path, dcx, offset, pack, value):
    frame = bytearray(pcx_image())
    struct.pack_into('<' + pack, frame, offset, value)
    data = struct.pack('<1025I', 987654321, 4100, *([0] * 1023)) + frame if dcx else frame
    path = tmp_path / 'invalid'
    path.write_bytes(data)
    rejected(run_cli, ('DCX:' if dcx else 'PCX:') + str(path), 'ImproperImageHeader', tmp_path)


@pytest.mark.parametrize('dcx', [False, True])
def test_pcx_stride_guard_after_packet_size_check(run_cli, tmp_path, dcx):
    # Four rows make the total packet-size check pass even though each row's
    # declared two-byte stride cannot hold three eight-bit samples.
    frame = bytearray(pcx_image(width=3, height=4))
    struct.pack_into('<H', frame, 66, 2)
    path = tmp_path / 'stride'
    path.write_bytes((struct.pack('<1025I', 987654321, 4100, *([0] * 1023)) if dcx else b'') + frame)
    rejected(run_cli, ('DCX:' if dcx else 'PCX:') + str(path), 'ImproperImageHeader', tmp_path)


@pytest.mark.parametrize('dcx', [False, True])
@pytest.mark.parametrize('encoding,raster', [(0, b''), (1, b''), (1, b'\xc1')])
def test_pcx_truncated_packets_with_page_table(run_cli, tmp_path, dcx, encoding, raster):
    frame = pcx_image(encoding=encoding)[:128] + raster
    path = tmp_path / 'packets'
    path.write_bytes((struct.pack('<1025I', 987654321, 4100, *([0] * 1023)) if dcx else b'') + frame)
    rejected(run_cli, ('DCX:' if dcx else 'PCX:') + str(path), 'UnexpectedEndOfFile', tmp_path)


@pytest.mark.parametrize('offset,pack,value,message', [
    (18, 'i', -1, 'NegativeOrZeroImageSize'), (22, 'i', 0, 'NegativeOrZeroImageSize'),
    (26, 'H', 0, 'StaticPlanesValueNotEqualToOne'), (28, 'H', 2, 'UnsupportedBitsPerPixel'),
    (46, 'I', 257, 'UnrecognizedNumberOfColors'), (10, 'I', 0, 'ImproperImageHeader'),
    (2, 'I', 99999, 'ImproperImageHeader'), (14, 'I', 125, 'ImproperImageHeader'),
])
def test_bmp_debug_header_errors(run_cli, tmp_path, offset, pack, value, message):
    data = bytearray(bmp())
    struct.pack_into('<' + pack, data, offset, value)
    path = tmp_path / 'invalid.bmp'
    path.write_bytes(data)
    rejected(run_cli, path, message, tmp_path)


@pytest.mark.parametrize('bits', [1, 4, 8])
@pytest.mark.parametrize('header_size', [12, 40, 64])
def test_bmp_short_palette_with_valid_filesize(run_cli, tmp_path, bits, header_size):
    data = bytearray(bmp(bits=bits, header_size=header_size))[:14 + header_size + 2]
    struct.pack_into('<I', data, 2, len(data))
    path = tmp_path / 'palette.bmp'
    path.write_bytes(data)
    rejected(run_cli, path, 'InsufficientImageDataInFile', tmp_path)


@pytest.mark.parametrize('code,payload,message', [
    (1, shorts(65535), 'InsufficientImageDataInFile'),
    (0x12, shorts(1) + bytes(8) + shorts(65535), 'InsufficientImageDataInFile'),
    (0x70, shorts(65535), 'InsufficientImageDataInFile'),
    (0xa1, shorts(0, 65535), 'InsufficientImageDataInFile'),
    (0x8100, shorts(65535), 'InsufficientImageDataInFile'),
    (0x9a, direct_payload()[:50], 'ImproperImageHeader'),
    (0x9a, direct_payload()[:68] + b'\xff\xff', 'UnableToUncompressImage'),
])
def test_pict_opcode_failures_with_debug(run_cli, tmp_path, code, payload, message):
    path = tmp_path / 'opcode.pict'
    path.write_bytes(pict_stream(code, payload)[:-2])
    rejected(run_cli, 'PICT:' + str(path), message, tmp_path)


@pytest.mark.parametrize('rectangle', [shorts(1, 0, 0, 4), shorts(0, 3, 2, 2)])
def test_pict_reversed_frame_coordinates(run_cli, tmp_path, rectangle):
    data = pict_stream(0, b'')
    data[514:522] = rectangle
    path = tmp_path / 'rectangle.pict'
    path.write_bytes(data)
    rejected(run_cli, 'PICT:' + str(path), 'ImproperImageHeader', tmp_path)


@pytest.mark.parametrize('field,value,message', [
    (11, 3, 'DataStorageTypeIsNotSupported'), (12, 1, 'DataEncodingSchemeIsNotSupported'),
    (14, 3, 'MapStorageTypeIsNotSupported'), (20, 3, 'ColorspaceModelIsNotSupported'),
    (7, 2, 'LocationTypeIsNotSupported'), (9, 2, 'NumberOfImagesIsNotSupported'),
])
def test_viff_debug_format_errors(run_cli, tmp_path, field, value, message):
    data = bytearray(viff())
    struct.pack_into('>I', data, 520 + field * 4, value)
    path = tmp_path / 'invalid.viff'
    path.write_bytes(data)
    rejected(run_cli, path, message, tmp_path)


@pytest.mark.parametrize('bands', [1, 3, 4])
def test_viff_raster_larger_than_whole_file(run_cli, tmp_path, bands):
    data = bytearray(viff(storage=9, bands=bands))[:1024]
    struct.pack_into('>II', data, 520, 1, 2048)
    path = tmp_path / 'oversize.viff'
    path.write_bytes(data)
    rejected(run_cli, path, 'ImproperImageHeader', tmp_path)


@pytest.mark.parametrize('offset,pack,value', [(0, 'H', 0), (2, 'B', 2), (3, 'B', 0), (4, 'H', 4), (10, 'H', 5), (104, 'I', 1)])
def test_sgi_debug_header_errors(run_cli, tmp_path, offset, pack, value):
    data = sgi_header()
    struct.pack_into('>' + pack, data, offset, value)
    path = tmp_path / 'invalid.sgi'
    path.write_bytes(data)
    rejected(run_cli, path, 'ImproperImageHeader', tmp_path)


@pytest.mark.parametrize('element,value', [(2, 0), (2, 5), (0x100, 0), (0x100, 33), (0x101, 0), (0x101, 17), (0x3002, 0), (0x3002, 3)])
def test_dicom_bad_parameters_in_sequence_after_frame(run_cli, tmp_path, element, value):
    # The earlier frame creates the scale table. A sequence then clones it,
    # so these errors must release both live and stacked decoder parameters.
    first = dcm()[:-16]
    sequence = dicom_tag(8, 0x1111, 'SQ', b'')[:-4] + struct.pack('<I', 0xffffffff)
    path = tmp_path / 'sequence.dcm'
    path.write_bytes(first + sequence + dicom_tag(0x28, element, 'US', struct.pack('<H', value)) + bytes(32))
    rejected(run_cli, path, 'ImproperImageHeader', tmp_path)


@pytest.mark.parametrize('keyword', ['id=wrong', 'columns=0', 'rows=0', 'depth=65', 'class=Undefined', 'compression=Undefined', 'colorspace=Undefined'])
def test_miff_debug_header_errors_with_profile_list(run_cli, tmp_path, keyword):
    path = tmp_path / 'header.miff'
    path.write_bytes(miff_header('profile=custom ' + keyword) + bytes(12))
    rejected(run_cli, path, 'ImproperImageHeader', tmp_path)
