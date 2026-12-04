import struct

import pytest

from test_r1_rasters import dds
from test_r1_roundtrip import ok, pixels
from test_r1_validation import sgi_header
from test_r2_matrices_miff import check_rejected


def gray_sgi(depth=1, rle=False):
    header = sgi_header()[:512]
    header[2] = int(rle)
    header[3] = 2
    struct.pack_into('>H', header, 10, depth)
    values = [0, 21845, 43690, 65534]
    if not rle:
        return header + struct.pack('>4H', *values) * depth
    packets = [struct.pack('>4H', 0x82, *values[i:i + 2], 0) for i in (0, 2)] * depth
    offset = 512 + 16 * depth
    return header + struct.pack('>' + 'I' * (2 * depth), *[offset + 8 * i for i in range(2 * depth)]) + struct.pack('>' + 'I' * (2 * depth), *([8] * (2 * depth))) + b''.join(packets)


@pytest.mark.parametrize('depth', [1, 2])
@pytest.mark.parametrize('rle', [False, True])
def test_sgi_sixteen_bit_grayscale_and_two_planes(run_cli, tmp_path, depth, rle):
    path = tmp_path / 'gray.sgi'
    path.write_bytes(gray_sgi(depth, rle))
    assert pixels(run_cli, path, tmp_path) == bytes(v for v in [170, 255, 0, 85] for _ in range(3))
    assert ok(run_cli, 'identify', '-format', '%w,%h,%z,%l', path).stdout == '2,2,16,SGI label'


@pytest.mark.parametrize('offset,length,message', [(0xffffffff, 8, 'ImproperImageHeader'), (528, 19, 'ImproperImageHeader'), (528, 8, 'UnexpectedEndOfFile')])
def test_sgi_rle_invalid_offsets_and_lengths(run_cli, tmp_path, offset, length, message):
    data = bytearray(gray_sgi(rle=True))
    struct.pack_into('>I', data, 512, offset)
    struct.pack_into('>I', data, 520, length)
    if message == 'UnexpectedEndOfFile':
        data = data[:532]
    path = tmp_path / 'bad.sgi'
    path.write_bytes(data)
    if length == 19:
        check_rejected(run_cli, path, message, tmp_path)
    else:
        # A negative seek leaves the cursor on the first valid packet. A
        # short-row read breaks the loop and leaves the zero-initialized raster.
        expected = bytes(v for v in [170, 255, 0, 85] for _ in range(3)) if offset == 0xffffffff else bytes(12)
        assert pixels(run_cli, path, tmp_path) == expected


@pytest.mark.parametrize('compression', ['none', 'dxt1', 'dxt5'])
@pytest.mark.parametrize('cluster', [False, True])
@pytest.mark.parametrize('alpha', [0, 85, 170, 255])
@pytest.mark.parametrize('size', [(4, 4), (3, 7)])
def test_dds_exact_uniform_alpha_blocks(run_cli, tmp_path, compression, cluster, alpha, size):
    width, height = size
    source = tmp_path / 'source.rgba'
    source.write_bytes(bytes([255, 0, 0, alpha]) * (width * height))
    target = tmp_path / 'texture.dds'
    ok(run_cli, '-size', f'{width}x{height}', '-depth', '8', 'RGBA:' + str(source), '-define', 'dds:mipmaps=0',
       '-define', 'dds:compression=' + compression, '-define', 'dds:cluster-fit=' + str(cluster).lower(),
       '-define', 'dds:weight-by-alpha=true', target)
    raw = tmp_path / 'decoded.rgba'
    ok(run_cli, target, '-depth', '8', 'RGBA:' + str(raw))
    assert raw.read_bytes() == bytes([255, 0, 0, 255 if compression == 'dxt1' else alpha]) * (width * height)


@pytest.mark.parametrize('size', [(1, 8), (8, 1), (1, 1)])
@pytest.mark.parametrize('compression', ['none', 'dxt1', 'dxt5'])
@pytest.mark.parametrize('fast', [False, True])
def test_dds_one_dimensional_mipmaps(run_cli, tmp_path, size, compression, fast):
    width, height = size
    path = tmp_path / 'thin.dds'
    ok(run_cli, '-size', f'{width}x{height}', 'xc:red', '-alpha', 'on', '-define', 'dds:compression=' + compression,
       '-define', 'dds:fast-mipmaps=' + str(fast).lower(), path)
    sizes = [(width, height)]
    while (width, height) != (1, 1):
        width, height = max(width // 2, 1), max(height // 2, 1)
        sizes.append((width, height))
    assert struct.unpack_from('<I', path.read_bytes(), 28)[0] == len(sizes)
    assert ok(run_cli, 'identify', '-define', 'dds:skip-mipmaps=false', '-format', '%w,%h;', path).stdout == ''.join(f'{w},{h};' for w, h in sizes)
    assert pixels(run_cli, str(path) + '[0]', tmp_path) == bytes([255, 0, 0]) * (size[0] * size[1])


@pytest.mark.parametrize('size', ['3x4', '4x3', '2x4', '4x2'])
def test_dds_fromlist_wrong_mipmap_dimensions(run_cli, tmp_path, size):
    path = tmp_path / 'wrong.dds'
    result = run_cli('-size', '8x8', 'xc:red', '-size', size, 'xc:blue', '-define', 'dds:mipmaps=fromlist', str(path))
    assert result.exit_code == 1
    assert 'ImageColumnOrRowSizeIsNotSupported' in result.stderr


@pytest.mark.parametrize('mode', list(range(8)))
@pytest.mark.parametrize('partition', [15, 31, 47, 63])
def test_dds_bc7_white_endpoints_and_partitions(run_cli, tmp_path, mode, partition):
    # Every endpoint component and p-bit is one, so interpolation gives white
    # for every subset, index and channel rotation in the BC7 specification.
    block = ((1 << 128) - 1) ^ ((1 << mode) - 1)
    partition_bits = [4, 6, 6, 6, 0, 0, 0, 6][mode]
    if partition_bits:
        mask = ((1 << partition_bits) - 1) << (mode + 1)
        block = (block & ~mask) | ((partition & ((1 << partition_bits) - 1)) << (mode + 1))
    path = tmp_path / 'white.dds'
    path.write_bytes(dds(block.to_bytes(16, 'little'), dxgi=99))
    assert pixels(run_cli, path, tmp_path) == bytes([255]) * 48

