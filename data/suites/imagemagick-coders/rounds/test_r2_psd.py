import struct

import pytest

from test_r1_metadata import masked_psd
from test_r1_roundtrip import ok, pixels
from test_r2_matrices_miff import check_rejected


def flat_psd(mode=1, depth=8, channels=1, width=9, height=2, colormap=b'', resources=b'', raster=None, version=1):
    header = b'8BPS' + struct.pack('>H', version) + bytes(6) + struct.pack('>HIIHH', channels, height, width, depth, mode)
    if raster is None:
        raster = bytes(((width + 7) // 8 if depth == 1 else width * depth // 8) * height * channels)
    return header + struct.pack('>I', len(colormap)) + colormap + struct.pack('>I', len(resources)) + resources + bytes(8 if version == 2 else 4) + bytes(2) + raster


@pytest.mark.parametrize('mode,channels,depth', [(0, 1, 1), (1, 1, 8), (1, 2, 8), (1, 1, 16), (1, 1, 32), (8, 1, 8), (8, 1, 32), (7, 1, 8), (7, 2, 8), (7, 3, 8), (2, 1, 8)])
@pytest.mark.parametrize('version', [1, 2])
def test_psd_flat_color_modes(run_cli, tmp_path, mode, channels, depth, version):
    colormap = bytes(768) if mode == 2 else b'undocumented duotone' if mode == 8 else b''
    path = tmp_path / 'mode.psd'
    path.write_bytes(flat_psd(mode, depth, channels, colormap=colormap, version=version))
    assert pixels(run_cli, path, tmp_path) == bytes([255 if depth == 1 else 0]) * 54
    assert ok(run_cli, 'identify', '-ping', '-format', '%w,%h', path).stdout == '9,2'


@pytest.mark.parametrize('change,message', [
    ('min-channel', 'ImproperImageHeader'), ('indexed-map', 'ImproperImageHeader'),
    ('huge-map', 'ImproperImageHeader'), ('rgb-bitmap', 'ImproperImageHeader'),
    ('resources-length', 'InsufficientImageDataInFile'), ('resources-magic', 'ImproperImageHeader'),
    ('short-resources', 'ImproperImageHeader'), ('resource-read', 'ImproperImageHeader'),
    ('psb-height', 'WidthOrHeightExceedsLimit'), ('psb-width', 'WidthOrHeightExceedsLimit'),
    ('truncated-pixels', 'InsufficientImageDataInFile'),
])
def test_psd_more_header_and_resource_errors(run_cli, tmp_path, change, message):
    if change == 'min-channel':
        data = flat_psd(mode=3, channels=2)
    elif change == 'indexed-map':
        data = flat_psd(mode=2)
    elif change == 'huge-map':
        data = bytearray(flat_psd())
        struct.pack_into('>I', data, 26, 3 * 65537)
    elif change == 'rgb-bitmap':
        data = flat_psd(mode=3, channels=3, depth=1)
    elif change.startswith('psb-'):
        data = bytearray(flat_psd(version=2))
        struct.pack_into('>I', data, 14 if change == 'psb-height' else 18, 300001)
    elif change == 'resources-magic':
        data = flat_psd(resources=b'XXXX')
    elif change == 'short-resources':
        data = flat_psd(resources=b'8B')
    elif change == 'truncated-pixels':
        data = flat_psd(raster=b'')
    else:
        data = bytearray(flat_psd())
        struct.pack_into('>I', data, 30, 10000 if change == 'resources-length' else 24)
        if change == 'resource-read':
            data = data[:34] + b'8BIM'
    path = tmp_path / 'invalid.psd'
    path.write_bytes(data)
    check_rejected(run_cli, path, message, tmp_path)


@pytest.mark.parametrize('offset,packing,value,message', [
    (44, 'i', 3, 'ImproperImageHeader'), (48, 'i', 3, 'ImproperImageHeader'),
    (52, 'i', 300001, 'WidthOrHeightExceedsLimit'), (56, 'i', 300001, 'WidthOrHeightExceedsLimit'),
    (60, 'H', 57, 'MaximumChannelsExceeded'), (86, '4s', b'XXXX', 'ImproperImageHeader'),
    (102, 'I', 0xffffffff, 'UnexpectedEndOfFile'), (126, 'I', 0xffffffff, 'UnexpectedEndOfFile'),
    (98, 'I', 0xffffffff, 'InsufficientImageDataInFile'),
])
def test_psd_invalid_layer_records(run_cli, tmp_path, offset, packing, value, message):
    data = bytearray(masked_psd())
    struct.pack_into('>' + packing, data, offset, value)
    path = tmp_path / 'layer.psd'
    path.write_bytes(data)
    check_rejected(run_cli, path, message, tmp_path)


@pytest.mark.parametrize('flags', [0, 2])
@pytest.mark.parametrize('preserve', [False, True])
def test_psd_missing_composite_is_flattened(run_cli, tmp_path, flags, preserve):
    data = masked_psd(flags=flags)
    outer_length = struct.unpack_from('>I', data, 34)[0]
    # Zero bytes for the compatibility composite force flattening from layers.
    path = tmp_path / 'layer-only.psd'
    path.write_bytes(data[:38 + outer_length] + bytes(2))
    options = ['-define', 'psd:preserve-opacity-mask=' + str(preserve).lower()]
    assert pixels(run_cli, str(path) + '[0]', tmp_path, *options) == bytes([255, 0, 0]) * 4
    assert ok(run_cli, 'identify', '+ping', *options, '-format', '%w,%h;', path).stdout == '2,2;2,2;'


@pytest.mark.parametrize('count', [0, -1, 2])
def test_psd_layer_count_and_list_limit(run_cli, tmp_path, count):
    data = bytearray(masked_psd())
    struct.pack_into('>h', data, 42, count)
    path = tmp_path / 'count.psd'
    path.write_bytes(data)
    if count == -1:
        assert pixels(run_cli, str(path) + '[1]', tmp_path) == bytes([255, 0, 0]) * 4
    else:
        options = ['-limit', 'list-length', '1'] if count == 2 else []
        check_rejected(run_cli, path, 'InvalidNumberOfLayers' if count == 0 else 'ListLengthExceedsLimit', tmp_path, *options)
