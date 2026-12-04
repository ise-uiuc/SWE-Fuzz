"""Exercise the two recognized embedded-document magic signatures."""
import struct

import pytest

from test_r2_wpg import header, record


@pytest.mark.parametrize('version,kind,skip', [(1, 0x11, 8), (1, 0x1b, 60), (2, 0x12, 0)])
@pytest.mark.parametrize('payload', [b'8BIM#1000="data"\n', bytes(6) + b'%!PS-AdobeFont-1.0\n'])
def test_wpg_recognized_embedded_document(run_cli, tmp_path, version, kind, skip, payload):
    raw = (struct.pack('<H', skip) if version == 2 else bytes(skip)) + payload
    path = tmp_path / 'embedded.wpg'
    path.write_bytes(header(version) + record(version, kind, raw) + bytes(256))
    result = run_cli('identify', '+ping', '-format', '%w,%h', str(path),
                     env={'MAGICK_TMPDIR': str(tmp_path)})
    assert result.exit_code == 1
    assert 'ImproperImageHeader' in result.stderr
