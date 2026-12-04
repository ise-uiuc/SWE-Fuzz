import struct

import pytest

from test_r1_metadata import masked_psd
from test_r1_roundtrip import ok, pixels
from test_r2_psd import flat_psd
from test_r2_pict import shorts, longs
from test_r2_xcf_rasters import tiled_xcf
from test_r2_matrices_miff import miff_header


def layers(empty, resource=b'', info=b'', indices=(0, 1, 2)):
    records = b''
    channels = b''
    for i, (width, height) in enumerate(empty):
        colors = (255, 0, 0) if i % 2 == 0 else (0, 0, 255)
        packets = [bytes(2) + bytes([colors[j] if j < 3 else 127]) *
                   (width * height) for j in range(len(indices))]
        records += longs(0, 0, height, width) + shorts(len(indices))
        records += b''.join(struct.pack('>h', j) + longs(len(p))
                            for j, p in zip(indices, packets))
        extra = bytes(8) + b'\x03RGB' + info
        records += b'8BIMnorm\xff\0\0\0' + longs(len(extra)) + extra
        channels += b''.join(packets)
    block = shorts(len(empty)) + records + channels
    block += bytes(len(block) % 2)
    outer = longs(len(block)) + block + bytes(4)
    raw = flat_psd(mode=3, channels=3, width=2, height=2, resources=resource)
    at = 34 + len(resource)
    return raw[:at] + longs(len(outer)) + outer + raw[at + 4:]


@pytest.mark.parametrize('sizes', [
    [(0, 2), (2, 2)], [(2, 2), (2, 0)],
    [(0, 2), (2, 0), (2, 2)], [(0, 2), (2, 0)],
])
@pytest.mark.parametrize('ping', [False, True])
def test_psd_empty_layers_are_removed_from_image_list(run_cli, tmp_path, sizes, ping):
    path = tmp_path / 'empty-layers.psd'
    path.write_bytes(layers(sizes))
    count = 1 + sum(bool(w and h) for w, h in sizes)
    assert ok(run_cli, 'identify', '-ping' if ping else '+ping', '-format', '%w,%h;', path).stdout == '2,2;' * count
    expected = bytes(12)
    for i, (w, h) in enumerate(sizes):
        if w and h:
            expected += bytes((255, 0, 0) if i % 2 == 0 else (0, 0, 255)) * 4
    assert pixels(run_cli, path, tmp_path) == expected


@pytest.mark.parametrize('merged', [0, 1])
@pytest.mark.parametrize('selected', ['', '[0]', '[1]'])
def test_psd_version_resource_controls_composite_availability(run_cli, tmp_path, merged, selected):
    value = bytes(4) + bytes([merged]) + b'version'
    resource = b'8BIM' + shorts(0x421) + bytes(2) + longs(len(value)) + value
    source = masked_psd()
    source = source[:30] + longs(len(resource)) + resource + source[34:]
    # A declared missing composite must be reconstructed from the red layer.
    path = tmp_path / 'version.psd'
    path.write_bytes(source)
    assert pixels(run_cli, str(path) + selected, tmp_path) == b'\xff\0\0' * (8 if not selected else 4)


@pytest.mark.parametrize('mode,channels', [(1, 1), (1, 2), (3, 3), (3, 4), (4, 4), (4, 5)])
def test_psd_empty_tagged_layer_info_infers_alpha(run_cli, tmp_path, mode, channels):
    raw = flat_psd(mode=mode, channels=channels, width=2, height=2)
    outer = bytes(8) + b'XXXX'
    path = tmp_path / 'tagged.psd'
    path.write_bytes(raw[:34] + longs(len(outer)) + outer + raw[38:])
    assert pixels(run_cli, path, tmp_path) == bytes(12)
    alpha = channels > {1: 1, 3: 3, 4: 4}[mode]
    assert ok(run_cli, 'identify', '+ping', '-format', '%[opaque]', path).stdout == (
        'False' if alpha else 'True')


@pytest.mark.parametrize('value', [
    longs(0), longs(2) + b'\0A\0B', longs(2) + b'\x01A\0B',
    longs(6) + b'\0A', longs(1024) + bytes(2048),
])
def test_psd_unicode_layer_name_boundaries(run_cli, tmp_path, value):
    info = b'8BIMluni' + longs(len(value)) + value
    path = tmp_path / 'unicode.psd'
    path.write_bytes(layers([(2, 2)], info=info))
    expected = '' if value == longs(0) else 'AB' if value == longs(2) + b'\0A\0B' else 'RGB'
    assert ok(run_cli, 'identify', '+ping', '-format', '%l', str(path) + '[1]').stdout == expected
    assert pixels(run_cli, str(path) + '[1]', tmp_path) == b'\xff\0\0' * 4


@pytest.mark.parametrize('depth', [8, 16, 32])
def test_miff_writer_indexed_alpha_rle_packets(run_cli, tmp_path, depth):
    source = tmp_path / 'alpha.miff'
    source.write_bytes(miff_header(**{'class': 'PseudoClass'}, colors=2, matte=True) +
                       bytes(3) + b'\xff\0\0' + b'\x01\x80' * 4)
    target = tmp_path / 'rle.miff'
    ok(run_cli, source, '-depth', str(depth), '-compress', 'RLE', target)
    raw = target.read_bytes()
    assert b'class=PseudoClass' in raw
    payload = raw.split(b'\x1a', 1)[1]
    unit = depth // 8
    palette = bytes(3 * unit) + b'\xff' * unit + bytes(2 * unit)
    # MIFF's writer ends each run at the scanline boundary.
    packet = (1).to_bytes(unit, 'big') + b'\x80' * unit + b'\x01'
    assert payload == palette + packet * 2


@pytest.mark.parametrize('extra_channels', [1, 4])
@pytest.mark.parametrize('literal', [False, True])
def test_xcf_extra_rle_channels_are_consumed(run_cli, tmp_path, extra_channels, literal):
    raw, locations = tiled_xcf(2, 2)
    struct.pack_into('>I', raw, locations['hierarchy'] + 8, 4 + extra_channels)
    start = struct.unpack_from('>I', raw, locations['slots'])[0]
    plane = b'\xfc' + b'\xff' * 4 if literal else b'\x03\xff'
    raw = raw[:start] + plane * (4 + extra_channels)
    path = tmp_path / 'channels.xcf'
    path.write_bytes(raw)
    assert pixels(run_cli, path, tmp_path) == b'\xff' * 12
