import hashlib
import struct

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('change', ['deleted', 'inode', 'size', 'version',
                                  'modified', 'crc', 'header', 'body'])
def test_revalidation_checks_cache_identity_before_updating_header(tmp_path, change):
    file = tmp_path / 'cache' / hashlib.md5(b'/object').hexdigest()
    phase = [False]
    changed = []

    def reply(*args):
        if not phase[0]:
            return response(b'original', headers=[('ETag', '"tag"')])
        data = bytearray(file.read_bytes())
        if change == 'deleted':
            file.unlink()
        elif change == 'inode':
            # Preserve the old inode so that the replacement must differ.
            file.rename(file.with_suffix('.old'))
            file.write_bytes(data)
        elif change == 'size':
            file.write_bytes(data + b'!')
        else:
            # Native fields in ngx_http_file_cache_header_t: size_t version,
            # five time_t fields, uint32 crc, then three uint16 fields.
            offsets = {'version': (0, '@N'), 'modified': (32, '@l'),
                       'crc': (48, '@I'), 'header': (54, '@H'), 'body': (56, '@H')}
            offset, fmt = offsets[change]
            old = struct.unpack_from(fmt, data, offset)[0]
            struct.pack_into(fmt, data, offset, old + 1)
            file.write_bytes(data)
        changed.append(file.read_bytes() if file.exists() else None)
        return response(b'', 304, [('Cache-Control', 'max-age=600')])

    with origin(reply) as (up, records):
        def server():
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
                proxy_cache_key $uri; proxy_cache_valid 10m;
                proxy_cache_revalidate on; add_header X-Cache $upstream_cache_status;
              }} }}''', http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')

        with server() as n:
            assert n.request('/object')[::2] == (200, b'original')
        data = bytearray(file.read_bytes())
        struct.pack_into('@l', data, struct.calcsize('@N'), 1)
        file.write_bytes(data)
        phase[0] = True
        with server() as n:
            code, h, body = n.request('/object')
            assert (code, h['x-cache'], body) == (200, 'REVALIDATED', b'original')
        assert len(records) == 2
        assert (file.read_bytes() if file.exists() else None) == changed[0]


@pytest.mark.parametrize('headers', [
    [('ETag', 'x' * 129)],
    [('Vary', 'X-Language'), ('ETag', 'x' * 129)],
])
def test_revalidate_long_etag_and_vary_header(tmp_path, headers):
    phase = [False]
    with origin(lambda *args: response(b'', 304, [('Cache-Control', 'max-age=600')])
                if phase[0] else response(b'original', headers=headers)) as (up, records):
        def server():
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
                proxy_cache_key $uri; proxy_cache_valid 10m;
                proxy_cache_revalidate on; add_header X-Cache $upstream_cache_status;
              }} }}''', http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')
        with server() as n:
            assert n.request('/object', headers={'X-Language': 'en'})[::2] == (200, b'original')
        file = tmp_path / 'cache' / hashlib.md5(b'/object').hexdigest()
        data = bytearray(file.read_bytes())
        struct.pack_into('@l', data, struct.calcsize('@N'), 1)
        file.write_bytes(data)
        phase[0] = True
        with server() as n:
            for cache in ['REVALIDATED', 'HIT']:
                code, h, body = n.request('/object', headers={'X-Language': 'en'})
                assert (code, h['x-cache'], h['etag'], body) == (200, cache, 'x' * 129, b'original')
        assert len(records) == 2
