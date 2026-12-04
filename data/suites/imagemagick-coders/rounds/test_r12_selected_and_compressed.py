"""Exercise public scene selection and compression setup on native images."""
import struct

import pytest

from test_r1_roundtrip import ok, pixels
from test_r2_psd import flat_psd
from test_r2_xcf_rasters import tiled_xcf
from test_r6_policy_limits import policy_env


@pytest.mark.parametrize('version', [0, 6, 11])
@pytest.mark.parametrize('gray', [False, True])
@pytest.mark.parametrize('selected', ['[0]', '[1]', '[0-1]'])
def test_xcf_selected_layers_in_reversed_scene_order(run_cli, tmp_path, version, gray, selected):
    raw, loc = tiled_xcf(2, 2, gray=gray, version=version)
    packing = '>Q' if version >= 4 else '>I'
    step = struct.calcsize(packing)
    # The helper reserves three offsets: two layers and a zero terminator.
    struct.pack_into(packing, raw, loc['table'] + step, loc['layer'])
    source = tmp_path / 'two-layers.xcf'
    source.write_bytes(raw)
    target = tmp_path / 'samples.rgb'
    result = run_cli(str(source) + selected, '-alpha', 'off', '-depth', '8', 'RGB:' + str(target))
    assert result.exit_code == 0, result.stderr
    assert target.read_bytes() == b'\xff' * (24 if selected == '[0-1]' else 12)
    result = run_cli('identify', '+ping', '-format', '%w,%h,%s,%l;', str(source) + selected)
    assert result.exit_code == 0, result.stderr
    # InitXCFImage leaves the cloned layers at scene zero.
    expected = {'[0]': '2,2,0,White;', '[1]': '2,2,0,White;',
                '[0-1]': '2,2,0,White;2,2,1,White;'}[selected]
    assert result.stdout == expected


@pytest.mark.parametrize('version', [0, 6, 11])
def test_xcf_unselected_layer_does_not_read_bad_hierarchy(run_cli, tmp_path, version):
    raw, loc = tiled_xcf(2, 2, version=version)
    packing = '>Q' if version >= 4 else '>I'
    step = struct.calcsize(packing)
    copy = bytearray(raw[loc['layer']:loc['hierarchy']])
    struct.pack_into(packing, copy, loc['pointer'] - loc['layer'], len(raw) + 10000)
    copy_at = len(raw)
    raw += copy
    struct.pack_into(packing, raw, loc['table'], copy_at)
    struct.pack_into(packing, raw, loc['table'] + step, loc['layer'])
    source = tmp_path / 'unselected.xcf'
    source.write_bytes(raw)
    assert pixels(run_cli, str(source) + '[0]', tmp_path) == b'\xff' * 12
    result = run_cli('identify', '+ping', str(source))
    assert result.exit_code == 1
    assert 'InsufficientImageDataInFile' in result.stderr
    assert 'NotEnoughPixelData' in result.stderr


@pytest.mark.parametrize('fmt', ['BMP', 'BMP3'])
def test_bmp_rle_buffer_failure_after_uncompressed_buffer(run_cli, tmp_path, fmt):
    blocked = tmp_path / 'regular-file'
    blocked.write_bytes(b'x')
    target = tmp_path / 'rle.bmp'
    result = run_cli('-size', '4096x2048', 'xc:red', '-type', 'Palette', '-depth', '8',
                     '-compress', 'RLE', '-define', 'registry:temporary-path=' + str(blocked),
                     fmt + ':' + str(target), env=policy_env(tmp_path))
    assert result.exit_code == 1
    assert 'MemoryAllocationFailed' in result.stderr
    assert target.read_bytes() == b''


@pytest.mark.parametrize('version', [1, 2])
@pytest.mark.parametrize('packet', [b'\x80\x03\xff\xff\xff\xff', b'\x80\xfd\xff'])
def test_photoshop_packbits_noop_before_pixel_packet(run_cli, tmp_path, version, packet):
    raw = flat_psd(mode=1, channels=1, width=4, height=1, version=version)
    source = tmp_path / 'noop.psd'
    size = struct.pack('>H' if version == 1 else '>I', len(packet))
    source.write_bytes(raw[:-6] + b'\0\1' + size + packet)
    assert pixels(run_cli, source, tmp_path) == b'\xff' * 12
