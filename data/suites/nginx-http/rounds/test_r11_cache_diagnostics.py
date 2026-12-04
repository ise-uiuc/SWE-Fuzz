import hashlib
import struct

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('corruption', ['short', 'version', 'crc', 'key', 'body', 'vary', 'header', 'http'])
def test_corrupt_cache_is_refetched_with_diagnostics_suppressed(tmp_path, corruption):
    with origin(lambda *a: response(b'fresh')) as (up, records):
        def server():
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              error_log @ROOT@/silent.log emerg;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
                proxy_cache_key $uri; proxy_cache_valid 10m;
                add_header X-Cache $upstream_cache_status; }} }}''',
                http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')

        with server() as n:
            code, fields, body = n.request('/object')
            assert (code, fields['x-cache'], body) == (200, 'MISS', b'fresh')
        file = tmp_path / 'cache' / hashlib.md5(b'/object').hexdigest()
        data = bytearray(file.read_bytes())
        if corruption == 'short':
            data = bytearray(b'bad')
        elif corruption == 'version':
            struct.pack_into('@N', data, 0, 999)
        elif corruption == 'crc':
            struct.pack_into('@I', data, 48, 0)
        elif corruption == 'header':
            struct.pack_into('@H', data, 54, 1)
        elif corruption == 'body':
            struct.pack_into('@H', data, 56, 65535)
        elif corruption == 'vary':
            data[187] = 255
        elif corruption == 'http':
            start, end = struct.unpack_from('@HH', data, 54)
            invalid = b'HTTP/1.1 200 OK\r\nContent-Length: bad\r\n\r\n'
            assert len(invalid) <= end - start
            data[start:end] = invalid + b'x' * (end - start - len(invalid))
        else:
            offset = data.index(b'KEY: /object') + len(b'KEY: ')
            data[offset] = ord('!')
        file.write_bytes(data)
        with server() as n:
            for cache in ('MISS', 'HIT'):
                code, fields, body = n.request('/object')
                assert (code, fields['x-cache'], body) == (200, cache, b'fresh')
        assert [(r[0], r[1]) for r in records] == [('GET', '/object'), ('GET', '/object')]
    assert file.read_bytes() != data
    assert (tmp_path / 'silent.log').read_bytes() == b''
