"""Reject incomplete PSD layer strings and policy-limited layer tables."""
import struct

import pytest

from test_r1_metadata import masked_psd
from test_r2_psd import flat_psd
from test_r6_policy_limits import policy_env


@pytest.mark.parametrize('field', ['signature', 'blend'])
@pytest.mark.parametrize('retained', [0, 1, 2, 3])
@pytest.mark.parametrize('resource', [False, True])
@pytest.mark.parametrize('debug', [False, True])
def test_psd_incomplete_layer_string(run_cli, tmp_path, field, retained, resource, debug):
    raw = masked_psd()
    at = raw.index(b'8BIM') + (4 if field == 'blend' else 0)
    raw = raw[:at + retained]
    if resource:
        # A valid resource leaves a live profile for the layer-error cleanup.
        block = b'8BIM' + struct.pack('>H', 0x1234) + bytes(2)
        block += struct.pack('>I', 2) + b'ab'
        raw = raw[:30] + struct.pack('>I', len(block)) + block + raw[34:]
    path = tmp_path / 'short-layer.psd'
    path.write_bytes(raw)
    result = run_cli('identify', '+ping', *(['-debug', 'Coder'] if debug else []), str(path))
    assert result.exit_code == 1
    assert 'ImproperImageHeader' in result.stderr


@pytest.mark.parametrize('count', [32767, -32767])
def test_psd_layer_table_exceeds_memory_request_policy(run_cli, tmp_path, count):
    raw = bytearray(masked_psd())
    struct.pack_into('>h', raw, 42, count)
    path = tmp_path / 'many-layers.psd'
    path.write_bytes(raw)
    result = run_cli('identify', '+ping', '-debug', 'Coder',
                     '-limit', 'list-length', 'unlimited', str(path),
                     env=policy_env(tmp_path))
    assert result.exit_code == 1
    assert 'MemoryAllocationFailed' in result.stderr
    assert 'allocation of LayerInfo failed' in result.stderr


@pytest.mark.parametrize('version', [1, 2])
@pytest.mark.parametrize('resource', [False, True])
@pytest.mark.parametrize('stage', ['signature', 'key', 'transparency-signature', 'transparency-key'])
@pytest.mark.parametrize('retained', [0, 1, 2, 3])
def test_psd_truncated_tagged_layer_header(run_cli, tmp_path, version, resource, stage, retained):
    size = lambda n: n.to_bytes(8 if version == 2 else 4, 'big')
    outer = size(0) + bytes(4)
    if stage.startswith('transparency'):
        outer += b'8BIMMt16' + size(0)
    if stage.endswith('key'):
        outer += b'8BIM'
    outer += (b'Lr16' if stage.endswith('key') else b'8BIM')[:retained]
    block = (b'8BIM' + struct.pack('>H', 0x1234) + bytes(2) +
             struct.pack('>I', 2) + b'ab') if resource else b''
    raw = flat_psd(mode=3, channels=3, width=2, height=2, version=version, resources=block)
    path = tmp_path / 'short-tag.psd'
    # Reading a short tag sets EOF; seeking past the section does not clear
    # it. The EOF guard rejects both ping and full reads before the raster.
    path.write_bytes(raw[:34 + len(block)] + size(len(outer) + 16) + outer)
    for ping in ['-ping', '+ping']:
        result = run_cli('identify', ping, '-debug', 'Coder', str(path))
        assert result.exit_code == 1
        assert 'UnexpectedEndOfFile' in result.stderr
