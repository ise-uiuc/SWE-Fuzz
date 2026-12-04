import struct

import pytest

from test_r1_documents import xcf
from test_r1_rasters import viff
from test_r1_roundtrip import ok, pixels
from test_r1_validation import sgi_header
from test_r2_matrices_miff import check_rejected


def tiled_xcf(width=129, height=65, gray=False, version=0, compression=1):
    u = lambda *v: struct.pack('>' + 'I' * len(v), *v)
    off = lambda v: struct.pack('>Q' if version >= 4 else '>I', v)
    prop = lambda kind, raw: u(kind, len(raw)) + raw
    data = bytearray(b'gimp xcf file\0' if version == 0 else f'gimp xcf v{version:03d}\0'.encode())
    data += u(width, height, int(gray))
    if version >= 4:
        data += u(100 if version < 7 else 150)
    data += prop(17, bytes([compression]))
    data += prop(1, u(2) + bytes(6))
    units = u(1, 2) + b''.join(u(len(s)) + s for s in [b'unit\0', b'factor\0', b'digits\0', b'symbol\0', b'abbreviation\0'])
    data += prop(24, units) + prop(19, struct.pack('>ff', -1, 0)) + prop(0, b'')
    table = len(data)
    data += off(0) * 3
    data[table:table + len(off(0))] = off(len(data))
    data += u(width, height, 3 if gray else 1, 6) + b'White\0'
    data += prop(6, u(255)) + prop(8, u(1)) + prop(15, u(0, 0)) + prop(0, b'')
    hierarchy_pointer = len(data)
    data += off(len(data) + 2 * len(off(0))) + off(1)
    hierarchy = len(data)
    channels = 2 if gray else 4
    data += u(width, height, channels) + off(hierarchy + 12 + len(off(0)) + 4) + u(0)
    level = len(data)
    rows, columns = (height + 63) // 64, (width + 63) // 64
    data += u(width, height)
    slots = len(data)
    data += off(0) * (rows * columns + 1)
    for y in range(rows):
        for x in range(columns):
            tile_width, tile_height = min(64, width - x * 64), min(64, height - y * 64)
            count = tile_width * tile_height
            index = y * columns + x
            data[slots + index * len(off(0)):slots + (index + 1) * len(off(0))] = off(len(data))
            if compression:
                data += (b'\x7f' + struct.pack('>H', count) + b'\xff') * channels
            else:
                data += bytes([255]) * (count * channels)
    data += bytes(24576)
    return data, dict(table=table, layer=struct.unpack_from('>Q' if version >= 4 else '>I', data, table)[0], hierarchy=hierarchy, level=level, slots=slots, pointer=hierarchy_pointer)


@pytest.mark.parametrize('width,height', [(64, 64), (65, 65), (129, 65)])
@pytest.mark.parametrize('gray', [False, True])
@pytest.mark.parametrize('version', [0, 6, 11])
@pytest.mark.parametrize('compression', [0, 1])
def test_xcf_multiple_tiles_and_gray_alpha(run_cli, tmp_path, width, height, gray, version, compression):
    data, _ = tiled_xcf(width, height, gray, version, compression)
    path = tmp_path / 'tiles.xcf'
    path.write_bytes(data)
    assert pixels(run_cli, path, tmp_path) == bytes([255]) * (width * height * 3)
    assert ok(run_cli, 'identify', '-format', '%w,%h,%l', path).stdout == f'{width},{height},White'


@pytest.mark.parametrize('field,value,message', [
    ('layer', 0, 'ImproperImageHeader'),
    ('hierarchy', 0xffffffff, 'InsufficientImageDataInFile'),
    ('level', 0xffffffff, 'InsufficientImageDataInFile'),
    ('tile-end', 0xffffffff, 'InsufficientImageDataInFile'),
    ('tile-start', 0xffffffff, 'NotEnoughPixelData'),
])
def test_xcf_bad_layer_and_tile_offsets(run_cli, tmp_path, field, value, message):
    data, locations = tiled_xcf(2, 2)
    offset = locations['layer'] if field == 'layer' else locations['pointer'] if field == 'hierarchy' else locations['hierarchy'] + 12 if field == 'level' else locations['slots'] + (4 if field == 'tile-end' else 0)
    struct.pack_into('>I', data, offset, value)
    path = tmp_path / 'offset.xcf'
    path.write_bytes(data)
    check_rejected(run_cli, path, message, tmp_path)


@pytest.mark.parametrize('packet', [b'', b'\x7f', b'\x80', b'\x80\0', b'\x80\0\0', b'\x80\0\x05', b'\x7f\0\x05\0', b'\x7f\0\x04', b'\xfb\0', b'\xfc\0'])
def test_xcf_invalid_rle_packets(run_cli, tmp_path, packet):
    data, locations = tiled_xcf(2, 2)
    start = struct.unpack_from('>I', data, locations['slots'])[0]
    data = data[:start] + packet
    path = tmp_path / 'packet.xcf'
    path.write_bytes(data)
    check_rejected(run_cli, path, 'NotEnoughPixelData', tmp_path)


@pytest.mark.parametrize('property_kind', [1, 18, 21, 23])
def test_xcf_short_properties(run_cli, tmp_path, property_kind):
    path = tmp_path / 'property.xcf'
    raw = struct.pack('>I', 1000) if property_kind == 1 else b'a'
    path.write_bytes(b'gimp xcf file\0' + struct.pack('>3I', 2, 2, 0) + struct.pack('>II', property_kind, 1000) + raw)
    check_rejected(run_cli, path, 'UnexpectedEndOfFile', tmp_path)


@pytest.mark.parametrize('width', [1, 8, 9, 17])
@pytest.mark.parametrize('value', [0, 255])
def test_viff_bit_order(run_cli, tmp_path, width, value):
    data = bytearray(viff(storage=0))[:1024]
    struct.pack_into('>II', data, 520, width, 1)
    # VIFF stores little-bit-first packed pixels, with a set bit meaning black.
    path = tmp_path / 'bits.viff'
    path.write_bytes(data + bytes([value]) * ((width + 7) // 8) + bytes(width))
    assert pixels(run_cli, path, tmp_path) == bytes([0 if value else 255]) * (width * 3)


@pytest.mark.parametrize('length,message', [(4, 'ImproperImageHeader'), (520, 'UnexpectedEndOfFile'), (1023, 'UnexpectedEndOfFile'), (1024, 'ImproperImageHeader')])
def test_viff_truncated_header_and_data(run_cli, tmp_path, length, message):
    path = tmp_path / 'short.viff'
    path.write_bytes(viff()[:length])
    check_rejected(run_cli, path, message, tmp_path)


@pytest.mark.parametrize('field,value,message', [(1, 0, 'MemoryAllocationFailed'), (0, 100000, 'InsufficientImageDataInFile'), (16, 100000, 'InsufficientImageDataInFile')])
def test_viff_size_validation(run_cli, tmp_path, field, value, message):
    data = bytearray(viff(map_storage=1, scheme=1))
    struct.pack_into('>I', data, 520 + 4 * field, value)
    path = tmp_path / 'size.viff'
    path.write_bytes(data)
    check_rejected(run_cli, path, message, tmp_path)


@pytest.mark.parametrize('storage', [2, 4, 5, 9])
@pytest.mark.parametrize('values', [[0, 64, 128, 255], [255, 128, 64, 0]])
def test_viff_nonconstant_numeric_range(run_cli, tmp_path, storage, values):
    path = tmp_path / 'range.viff'
    path.write_bytes(viff(storage=storage, values=values))
    assert pixels(run_cli, path, tmp_path) == b''.join(bytes([255 if v else 0]) * 3 for v in values)


@pytest.mark.parametrize('sample_size', [1, 2])
@pytest.mark.parametrize('order', ['row', 'plane'])
@pytest.mark.parametrize('packet', [b'\0', b'\x03\xff\0', b'\x83\xff\xff\xff\0'])
def test_sgi_invalid_rle_run(run_cli, tmp_path, sample_size, order, packet):
    data = sgi_header()[:512]
    data[2:4] = bytes([1, sample_size])
    if sample_size == 2:
        packet = b''.join(struct.pack('>H', value if index == 0 or value == 0 else 65535) for index, value in enumerate(packet))
    offset = 560
    indices = list(range(6)) if order == 'plane' else [0, 3, 1, 4, 2, 5]
    data += struct.pack('>6I', *[offset + i * len(packet) for i in indices]) + struct.pack('>6I', *([len(packet)] * 6)) + packet * 6
    path = tmp_path / 'run.sgi'
    path.write_bytes(data)
    if packet == bytes(sample_size):
        assert pixels(run_cli, path, tmp_path) == bytes(12)
    else:
        check_rejected(run_cli, path, 'ImproperImageHeader', tmp_path)


@pytest.mark.parametrize('length', [20, 50, 104, 200, 511])
def test_sgi_truncated_header(run_cli, tmp_path, length):
    path = tmp_path / 'header.sgi'
    path.write_bytes(sgi_header()[:length])
    check_rejected(run_cli, path, 'ImproperImageHeader', tmp_path)


@pytest.mark.parametrize('bits', [1, 8, 15, 16, 24, 32])
@pytest.mark.parametrize('rle', [False, True])
def test_tga_short_pixels(run_cli, tmp_path, bits, rle):
    path = tmp_path / 'pixel.tga'
    kind = 3 if bits <= 8 else 2
    header = struct.pack('<BBBHHBHHHHBB', 0, 0, kind + (8 if rle else 0), 0, 0, 0, 0, 0, 2, 2, bits, 32)
    path.write_bytes(header + (b'\x83' if rle else b''))
    check_rejected(run_cli, path, 'UnableToReadImageData', tmp_path)
