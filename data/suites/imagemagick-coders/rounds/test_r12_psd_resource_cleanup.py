"""Exercise live resource profiles during PSD error recovery."""
import struct

import pytest

from test_r1_metadata import masked_psd
from test_r2_psd import flat_psd
from test_r7_photoshop_profiles import resource


@pytest.mark.parametrize('profile', [False, True])
@pytest.mark.parametrize('debug', [False, True])
@pytest.mark.parametrize('defect,message', [
    ('initial-layer', 'InvalidNumberOfLayers'),
    ('fallback-layer', 'InvalidNumberOfLayers'),
    ('layer-section-eof', 'UnexpectedEndOfFile'),
    ('layerless-composite', 'InsufficientImageDataInFile'),
])
def test_psd_resource_cleanup_on_layer_and_composite_errors(
        run_cli, tmp_path, profile, debug, defect, message):
    # ParseImageResourceBlocks requires at least sixteen bytes before it
    # retains the resource container. A two-byte payload would be too short.
    block = resource(0x1234, b'ABCD') if profile else b''
    options = ['-debug', 'Coder'] if debug else []
    source = tmp_path / 'resource.psd'
    healthy = flat_psd(mode=3, channels=3, width=2, height=2, resources=block)
    source.write_bytes(healthy)
    if profile:
        result = run_cli('identify', '+ping', *options, '-format', '%[profiles]', str(source))
        assert (result.exit_code, result.stdout) == (0, '8bim')
    if defect == 'layerless-composite':
        data = healthy[:-12]
        selection = ''
    else:
        data = bytearray(masked_psd())
        selection = '[0]' if defect == 'fallback-layer' else ''
        if defect in ('initial-layer', 'fallback-layer'):
            struct.pack_into('>h', data, 42, 0)
            if defect == 'fallback-layer':
                # Selecting scene zero initially skips layer records. With
                # no composite raster, the reader retries the invalid layers.
                outer = struct.unpack_from('>I', data, 34)[0]
                data = data[:38 + outer] + bytes(2)
        else:
            # An empty tagged layer section is followed by a truncated tag;
            # ReadPSDString sets EOF before the post-section seek.
            outer = bytes(8) + b'8BI'
            data = data[:34] + struct.pack('>I', len(outer) + 16) + outer
        data = data[:30] + struct.pack('>I', len(block)) + block + data[34:]
    source.write_bytes(data)
    result = run_cli('identify', '+ping', *options, str(source) + selection)
    assert result.exit_code == 1
    assert message in result.stderr
