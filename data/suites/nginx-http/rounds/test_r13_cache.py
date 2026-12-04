import hashlib
import struct

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('outcome', ['revalidate', 'stale_status', 'stale_error'])
def test_malformed_cached_response_during_revalidation_or_stale_fallback(tmp_path, outcome):
    phase = [False]

    def reply(*args):
        if not phase[0]:
            return response(b'original', headers=[('ETag', '"tag"'), ('X-Padding', 'x' * 100)])
        if outcome == 'revalidate':
            return response(b'', 304)
        return response(b'unavailable', 503) if outcome == 'stale_status' else b''

    with origin(reply) as (up, records):
        def server():
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
                proxy_cache_key $uri; proxy_cache_valid 10m;
                proxy_cache_revalidate on; proxy_cache_use_stale error http_503; }} }}''',
              http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')

        with server() as n:
            assert n.request('/object')[::2] == (200, b'original')
        file = tmp_path / 'cache' / hashlib.md5(b'/object').hexdigest()
        data = bytearray(file.read_bytes())
        struct.pack_into('@l', data, struct.calcsize('@N'), 1)
        start, end = struct.unpack_from('@HH', data, 54)
        malformed = b'HTTP/1.1 200 OK\r\nContent-Length: wrong\r\n\r\n'
        assert len(malformed) < end - start
        data[start:end] = malformed + b'x' * (end - start - len(malformed))
        file.write_bytes(data)
        phase[0] = True
        with server() as n:
            code, _, body = n.request('/object')
            assert code == 500
            assert b'<title>500 Internal Server Error</title>' in body
        assert len(records) == 2
        assert records[1][2]['if-none-match'] == '"tag"'
    assert 'contains invalid header' in (tmp_path / 'error.log').read_text()
