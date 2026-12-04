import struct

import pytest

from test_r1_roundtrip import ok, pixels
from test_r2_matrices_miff import check_rejected


def header(version):
    return struct.pack('<IIBBBBHH', 0x435057ff, 16, 1, 0x16, version, 0, 0, 0)


def record(version, kind, raw):
    length = bytes([len(raw)]) if len(raw) < 255 else b'\xff' + struct.pack('<H', len(raw))
    return (bytes([0, kind, 0]) if version == 2 else bytes([kind])) + length + raw


@pytest.mark.parametrize('bits', [1, 2, 4, 8, 24])
@pytest.mark.parametrize('rotation', [0, 0x8000, 0x2000, 0xa000, 90])
def test_wpg1_bitmap_type_two(run_cli, tmp_path, bits, rotation):
    palette = record(1, 0x0e, struct.pack('<HH', 0, 2) + bytes(3) + bytes([255, 0, 0])) if bits < 24 else b''
    value = {1: 255, 2: 0x55, 4: 0x11, 8: 1, 24: 0}[bits]
    stride = (3 * bits + 7) // 8
    raster = bytes([stride * 2]) + bytes([value]) * (stride * 2)
    bitmap = struct.pack('<10H', rotation, 0, 0, 0, 0, 3, 2, bits, 470, 470) + raster
    path = tmp_path / 'bitmap2.wpg'
    path.write_bytes(header(1) + palette + record(1, 0x14, bitmap) + bytes(256))
    expected = bytes(3) if bits == 24 else bytes([255]) * 3 if bits == 1 else bytes([255, 0, 0])
    assert pixels(run_cli, path, tmp_path) == expected * 6
    dimensions = '2,3' if rotation == 90 else '3,2'
    assert ok(run_cli, 'identify', '+ping', '-format', '%w,%h', path).stdout == dimensions
    assert ok(run_cli, 'identify', '-ping', '-format', '%w,%h', path).stdout == '3,2'


@pytest.mark.parametrize('precision,object_id', [(0, 1), (0, 65535), (1, 1)])
@pytest.mark.parametrize('scale_x,scale_y,translation', [(1, 1, 1), (-1, 1, -1), (1, -1, 1), (-1, -1, -1)])
def test_wpg2_transformation_flags(run_cli, tmp_path, precision, object_id, scale_x, scale_y, translation):
    start = record(2, 1, struct.pack('<HHB', 470, 470, precision))
    # Lock, object ID, rotation, scale, skew, translation and perspective.
    flags = struct.pack('<HI', 0xbf, 7)
    if precision:
        flags += struct.pack('<I', object_id)
    else:
        flags += struct.pack('<H', object_id) + (struct.pack('<H', 0) if object_id >= 0x8000 else b'')
    flags += struct.pack('<5i', 90 << 16, scale_x * 65536, scale_y * 65536, 0, 0)
    flags += struct.pack('<iHiH', translation, 32768, translation, 32768) + struct.pack('<4H', 1, 0, 1, 0)
    transform = record(2, 0x1b, flags)
    bitmap = record(2, 0x0e, struct.pack('<HHBB', 2, 2, 8, 0) + bytes([255, 0, 0]) * 4)
    path = tmp_path / 'transform.wpg'
    path.write_bytes(header(2) + start + transform + bitmap)
    assert pixels(run_cli, path, tmp_path) == bytes([255, 0, 0]) * 4


@pytest.mark.parametrize('version', [1, 2])
@pytest.mark.parametrize('start,count', [(0, 100), (2, 1), (2, 2)])
def test_wpg_bad_palette_bounds(run_cli, tmp_path, version, start, count):
    path = tmp_path / 'palette.wpg'
    path.write_bytes(header(version) + record(version, 0x0e if version == 1 else 0x0c, struct.pack('<HH', start, count)) + bytes(256))
    message = 'ImageFileDoesNotContainAnyImageData' if version == 1 and start == count else 'InvalidColormapIndex'
    check_rejected(run_cli, path, message, tmp_path)


@pytest.mark.parametrize('version,kind', [(1, 0x0b), (1, 0x14), (2, 0x0e)])
@pytest.mark.parametrize('width,height', [(0, 2), (2, 0), (65535, 2), (2, 65535)])
def test_wpg_invalid_bitmap_geometry(run_cli, tmp_path, version, kind, width, height):
    if version == 2:
        bitmap = struct.pack('<HHBB', width, height, 8, 0)
    elif kind == 0x14:
        bitmap = struct.pack('<10H', 0, 0, 0, 0, 0, width, height, 24, 470, 470)
    else:
        bitmap = struct.pack('<5H', width, height, 24, 470, 470)
    path = tmp_path / 'geometry.wpg'
    path.write_bytes(header(version) + record(version, kind, bitmap) + bytes(32))
    check_rejected(run_cli, path, 'ImproperImageHeader' if width == 0 or height == 0 else 'InsufficientImageDataInFile', tmp_path)


@pytest.mark.parametrize('version', [1, 2])
@pytest.mark.parametrize('raster', [b'', b'\x7f', b'\x80', b'\0'])
def test_wpg_truncated_raster(run_cli, tmp_path, version, raster):
    bitmap = struct.pack('<HHBB', 2, 2, 8, 1) if version == 2 else struct.pack('<5H', 2, 2, 24, 470, 470)
    path = tmp_path / 'raster.wpg'
    path.write_bytes(header(version) + record(version, 0x0e if version == 2 else 0x0b, bitmap + raster))
    check_rejected(run_cli, path, 'UnableToDecompressImage', tmp_path)


@pytest.mark.parametrize('version,kind,skip', [(1, 0x11, 8), (1, 0x1b, 60), (2, 0x12, 0)])
@pytest.mark.parametrize('payload', [b'unknown embedded document', b'id=ImageMagick class=DirectClass columns=2 rows=2 depth=8\n:\x1a' + bytes(12)])
def test_wpg_embedded_document_type_validation(run_cli, tmp_path, version, kind, skip, payload):
    raw = (struct.pack('<H', skip) if version == 2 else bytes(skip)) + payload
    path = tmp_path / 'document.wpg'
    path.write_bytes(header(version) + record(version, kind, raw) + bytes(256))
    message = 'DataStorageTypeIsNotSupported' if payload.startswith(b'id=') else 'ImproperImageHeader'
    check_rejected(run_cli, path, message, tmp_path)


@pytest.mark.parametrize('version', [1, 2])
@pytest.mark.parametrize('depth,compression', [(0, 0), (7, 0), (8, 2)])
def test_wpg_ignored_unsupported_bitmap_records(run_cli, tmp_path, version, depth, compression):
    if version == 1:
        bitmap = struct.pack('<5H', 2, 2, depth, 470, 470) + (b'\x84\0' if depth == 8 else b'\x8c\0')
    else:
        bitmap = struct.pack('<HHBB', 2, 2, depth, compression)
    path = tmp_path / 'unsupported.wpg'
    path.write_bytes(header(version) + record(version, 0x0b if version == 1 else 0x0e, bitmap) + bytes(256))
    if version == 2:
        check_rejected(run_cli, path, 'ImageFileDoesNotContainAnyImageData', tmp_path)
    elif depth == 8:
        assert pixels(run_cli, path, tmp_path) == bytes(12)
    elif depth == 0:
        check_rejected(run_cli, path, 'UnableToDecompressImage', tmp_path)
    else:
        check_rejected(run_cli, path, 'UnableToDecompressImage', tmp_path)
