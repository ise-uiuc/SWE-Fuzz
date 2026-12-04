import struct

import pytest

from test_r1_roundtrip import ok
from test_r2_matrices_miff import miff_header
from test_r5_profiles_tiles import icc_profile


def additional(key, value=b'XY'):
    return b'8BIM' + key + struct.pack('>I', len(value)) + value


@pytest.mark.parametrize('selection', ['all', 'selective', 'none'])
@pytest.mark.parametrize('case', ['short', 'unknown', 'known', 'unknown-first', 'unknown-last', 'bad-length', 'last-key'])
def test_psd_additional_information_filter(run_cli, tmp_path, selection, case):
    known = additional(b'lyid', b'KEEP')
    unknown = additional(b'zzzz', b'DROP')
    payloads = {'short': b'12345678', 'unknown': unknown, 'known': known,
                'unknown-first': unknown + known, 'unknown-last': known + unknown,
                'bad-length': b'8BIMlyid' + struct.pack('>I', 100),
                'last-key': additional(b'vibA', b'KEEP')}
    raw = payloads[case]
    if selection == 'all':
        expected = raw
    elif selection == 'none' or case in ('short', 'unknown', 'bad-length'):
        expected = b''
    else:
        expected = additional(b'vibA', b'KEEP') if case == 'last-key' else known
    source = tmp_path / 'layers.miff'
    source.write_bytes(miff_header() + b'\xff' * 12 +
                       miff_header('profile=psd:additional-info') +
                       struct.pack('>I', len(raw)) + raw + b'\xff\0\0' * 4)
    target = tmp_path / 'filtered.psd'
    ok(run_cli, source, '-define', 'psd:additional-info=' + selection, '-compress', 'None', target)
    data = target.read_bytes()
    # One layer: its extra-data length includes two empty structures (8),
    # its four-byte Pascal name, and exactly the retained profile bytes.
    blend = data.index(b'8BIMnorm')
    extra_length = struct.unpack_from('>I', data, blend + 12)[0]
    assert extra_length == 12 + len(expected)
    assert data[blend + 28:blend + 28 + len(expected)] == expected


def resource(kind, value):
    return b'8BIM' + struct.pack('>H', kind) + bytes(2) + struct.pack('>I', len(value)) + value + bytes(len(value) % 2)


@pytest.mark.parametrize('case', ['short', 'bad-signature', 'icc-only', 'icc-first', 'icc-last',
                                  'resolution-only', 'resolution-first', 'resolution-last', 'odd-before-icc'])
def test_psd_resource_replacement_boundaries(run_cli, tmp_path, case):
    icc = icc_profile()
    icc_block = resource(0x40f, icc)
    resolution = resource(0x3ed, bytes(16))
    other = resource(0x1234, b'OTHER-RESOURCE-KEPT')
    odd = resource(0x1235, b'odd')
    blocks = {'short': b'12345678', 'bad-signature': b'X' * 32,
              'icc-only': icc_block, 'icc-first': icc_block + other,
              'icc-last': other + icc_block, 'resolution-only': resolution,
              'resolution-first': resolution + other,
              'resolution-last': other + resolution, 'odd-before-icc': odd + icc_block}
    # Sync8BimProfile updates the retained resolution block's units to PPI.
    updated_resolution = resource(0x3ed, struct.pack('>IHHIHH', 0, 1, 0, 0, 1, 0))
    expected = {'short': blocks['short'], 'bad-signature': blocks['bad-signature'],
                'icc-only': icc_block, 'icc-first': other, 'icc-last': other,
                'resolution-only': updated_resolution, 'resolution-first': other,
                'resolution-last': other + updated_resolution, 'odd-before-icc': odd}[case]
    raw = blocks[case]
    source = tmp_path / 'profile.miff'
    source.write_bytes(miff_header('profile=8bim profile=icc') +
                       struct.pack('>I', len(raw)) + raw + struct.pack('>I', len(icc)) + icc +
                       b'\xff\0\0' * 4)
    target = tmp_path / 'resources.psd'
    ok(run_cli, source, '-density', '0x0', '-define', 'psd:write-layers=false', target)
    data = target.read_bytes()
    assert struct.unpack_from('>I', data, 26)[0] == 0  # no colormap
    size = struct.unpack_from('>I', data, 30)[0]
    assert data[34:34 + size] == expected + icc_block
