import hashlib
import struct

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('valid', ['', 'proxy_cache_valid 10m;'])
def test_revalidation_of_cache_entry_with_zero_validity(tmp_path, valid):
    revalidating = [False]
    with origin(lambda *a: response(b'', 304) if revalidating[0] else
                response(b'original', headers=[('ETag', '"original"')])) as (up, records):
        def server(setting):
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
                proxy_cache_key $uri; {setting} proxy_cache_revalidate on;
                add_header X-Cache $upstream_cache_status; }} }}''',
              http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')

        with server('proxy_cache_valid 10m;') as n:
            code, fields, body = n.request('/object')
            assert (code, fields['x-cache'], body) == (200, 'MISS', b'original')
        file = tmp_path / 'cache' / hashlib.md5(b'/object').hexdigest()
        data = bytearray(file.read_bytes())
        struct.pack_into('@l', data, 8, 0)
        file.write_bytes(data)
        revalidating[0] = True
        with server(valid) as n:
            code, fields, body = n.request('/object')
            assert (code, fields['x-cache'], body) == (200, 'REVALIDATED', b'original')
            code, fields, body = n.request('/object')
            assert (code, fields['x-cache'], body) == (
                200, 'HIT' if valid else 'REVALIDATED', b'original')
        assert len(records) == (2 if valid else 3)
        assert records[1][2]['if-none-match'] == '"original"'
    if not valid:
        assert file.read_bytes() == data
    else:
        assert struct.unpack_from('@l', file.read_bytes(), 8)[0] > 0
