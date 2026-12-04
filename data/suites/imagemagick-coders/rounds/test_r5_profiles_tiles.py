import struct

import pytest

from test_r1_metadata import masked_psd
from test_r1_roundtrip import pixels
from test_r2_matrices_miff import miff_header
from test_r2_xcf_rasters import tiled_xcf
from test_r1_edges import pcx_image
from test_r1_rasters import bmp
from test_r5_cli_paths import success
from test_r5_error_states import rejected


def icc_profile(padding=0):
    raw = bytearray(132 + padding)
    struct.pack_into('>I', raw, 0, len(raw))
    raw[12:24] = b'mntrRGB XYZ '
    raw[36:40] = b'acsp'
    return bytes(raw)


@pytest.mark.parametrize('padding', [0, 1, 2, 3])
def test_bmp_icc_padding_without_rendering_intent(run_cli, tmp_path, padding):
    profile = icc_profile(padding)
    source = tmp_path / 'profile.miff'
    source.write_bytes(miff_header('profile=icc rendering-intent=Undefined') + struct.pack('>I', len(profile)) + profile + b'\xff\0\0' * 4)
    target = tmp_path / 'profile.bmp'
    success(run_cli, source, '-intent', 'Undefined', target)
    data = target.read_bytes()
    assert struct.unpack_from('<I', data, 14)[0] == 124
    assert struct.unpack_from('<I', data, 122)[0] == 0
    offset, size = struct.unpack_from('<II', data, 126)
    assert size == (len(profile) + 3) & ~3
    assert data[14 + offset:14 + offset + size] == profile + bytes(-len(profile) % 4)
    assert success(run_cli, 'identify', '-format', '%[profiles]', target).stdout == 'icc'


@pytest.mark.parametrize('replicate', [False, True])
@pytest.mark.parametrize('selected', ['', '[0]', '[1]'])
@pytest.mark.parametrize('ping', [False, True])
def test_psd_layer_profile_replication(run_cli, tmp_path, replicate, selected, ping):
    profile = icc_profile()
    # An ICC image resource is copied to every layer even when replication of
    # the complete 8BIM resource container is disabled.
    resource = b'8BIM' + struct.pack('>H', 0x040f) + bytes(2) + struct.pack('>I', len(profile)) + profile
    data = masked_psd()
    data = data[:30] + struct.pack('>I', len(resource)) + resource + data[34:]
    path = tmp_path / 'layers.psd'
    path.write_bytes(data)
    result = success(run_cli, 'identify', '-ping' if ping else '+ping',
                     '-define', 'psd:replicate-profile=' + str(replicate).lower(),
                     '-format', '%[profiles];', str(path) + selected)
    # Ping assigns the container only to the composite before returning.
    second = ('psd:additional-info;' if ping else
              '8bim,icc,psd:additional-info;' if replicate or selected == '[1]' else
              'icc,psd:additional-info;')
    expected = '8bim,icc;' + second if not selected else '8bim,icc;' if selected == '[0]' else second
    assert result.stdout == expected


@pytest.mark.parametrize('defect', ['layer-header', 'missing-composite', 'layer-eof'])
def test_psd_failure_releases_image_resource_profile(run_cli, tmp_path, defect):
    resource = b'8BIM' + struct.pack('>H', 0x1234) + bytes(2) + struct.pack('>I', 2) + b'ab'
    data = bytearray(masked_psd())
    if defect == 'layer-header':
        struct.pack_into('>i', data, 44, 3)
        message = 'ImproperImageHeader'
    elif defect == 'missing-composite':
        # A zero layer count is rejected before the merged-image read.
        struct.pack_into('>h', data, 42, 0)
        message = 'InvalidNumberOfLayers'
    else:
        data = data[:142]
        message = 'UnableToDecompressImage'
    data = data[:30] + struct.pack('>I', len(resource)) + resource + data[34:]
    path = tmp_path / 'resource-error.psd'
    path.write_bytes(data)
    rejected(run_cli, path, message, tmp_path)


@pytest.mark.parametrize('keyword,value,token', [
    ('pixel-intensity', 'Average', b'pixel-intensity=Average'),
    ('page', '+7-3', b'page=2x2+7-3'),
    ('tile-offset', '+7-3', b'tile-offset=+7-3'),
    ('scene', '7', b'scene=7'),
    ('ticks-per-second', '23', b'ticks-per-second=23'),
])
def test_miff_writer_optional_metadata(run_cli, tmp_path, keyword, value, token):
    source = tmp_path / 'metadata.miff'
    source.write_bytes(miff_header(keyword + '=' + value) + b'\xff\0\0' * 4)
    target = tmp_path / 'rewritten.miff'
    success(run_cli, source, target)
    assert token in target.read_bytes()
    assert pixels(run_cli, target, tmp_path) == b'\xff\0\0' * 4


@pytest.mark.parametrize('alpha', [False, True])
@pytest.mark.parametrize('width', [9, 16])
def test_bmp_wide_channel_masks(run_cli, tmp_path, alpha, width):
    mask = (1 << width) - 1
    masks = (0, 0, 0, mask) if alpha else (mask, 0, 0, 0)
    data = bytearray(bmp(bits=16, compression=3, header_size=108, raster=struct.pack('<H', mask) * 8))
    struct.pack_into('<4I', data, 54, *masks)
    path = tmp_path / 'wide-mask.bmp'
    path.write_bytes(data)
    out = tmp_path / 'decoded.rgba'
    success(run_cli, path, '-depth', '16', '-endian', 'MSB', 'RGBA:' + str(out))
    # ReadBMPImage shifts the masked sample to the high bits; expansion is
    # applied only to channels of eight bits or fewer.
    sample = mask << (16 - width)
    expected = (0, 0, 0, sample) if alpha else (sample, 0, 0, 65535)
    assert out.read_bytes() == struct.pack('>4H', *expected) * 8


@pytest.mark.parametrize('defect', ['extra-offset', 'backwards-offset', 'missing-tile', 'short-level'])
@pytest.mark.parametrize('version', [0, 6])
def test_xcf_tile_table_consistency(run_cli, tmp_path, defect, version):
    data, locations = tiled_xcf(2, 2, version=version)
    pack = '>Q' if version >= 4 else '>I'
    size = struct.calcsize(pack)
    start = struct.unpack_from(pack, data, locations['slots'])[0]
    if defect in ('extra-offset', 'backwards-offset'):
        # The next pointer is also the end of the first tile's compressed data.
        struct.pack_into(pack, data, locations['slots'] + size, start + 16 if defect == 'extra-offset' else start - 1)
        message = 'CorruptImage' if defect == 'extra-offset' else 'InsufficientImageDataInFile'
    elif defect == 'missing-tile':
        struct.pack_into('>II', data, locations['level'], 65, 2)
        data[start:start + 16] = (b'\x7f\0\x80\xff') * 4
        message = 'NotEnoughTiles'
    else:
        data = data[:locations['slots'] + size - 1]
        message = 'UnexpectedEndOfFile'
    path = tmp_path / 'tiles.xcf'
    path.write_bytes(data)
    rejected(run_cli, path, message, tmp_path)


def test_dcx_full_page_table_selected_first_page(run_cli, tmp_path):
    frame = pcx_image(bits=1, width=1, height=1)
    path = tmp_path / 'full-table.dcx'
    path.write_bytes(struct.pack('<1025I', 987654321, *([4100] * 1024)) + frame)
    assert success(run_cli, 'identify', '-format', '%w,%h,%s', str(path) + '[0]').stdout == '1,1,0'
