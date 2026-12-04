import hashlib
import struct

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('convert', ['off', 'on'])
def test_cache_head_method_conversion(tmp_path, convert):
    def reply(method, uri, headers, body):
        return response(b'GET-body' if method == 'GET' else b'')

    with origin(reply) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key "$request_method:$uri"; proxy_cache_valid 10m;
            proxy_cache_convert_head {convert}; proxy_cache_lock on;
            add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            for cache in ['MISS', 'HIT']:
                code, h, body = n.request('/object', method='HEAD')
                assert (code, h['x-cache'], h['content-length'], body) == (
                    200, cache, '8' if convert == 'on' else '0', b'')
            code, h, body = n.request('/object')
            assert (code, h['x-cache'], body) == (200, 'MISS', b'GET-body')
        assert [r[0] for r in records] == ['GET' if convert == 'on' else 'HEAD', 'GET']


def test_post_cache_key_includes_request_body(tmp_path):
    with origin(lambda m, u, h, b: response(b)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_methods POST; proxy_cache_key "$uri:$request_body";
            proxy_cache_valid 10m; add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            for payload, cache in [(b'alpha', 'MISS'), (b'alpha', 'HIT'),
                                   (b'beta', 'MISS'), (b'beta', 'HIT')]:
                code, h, body = n.request('/post', method='POST', body=payload)
                assert (code, h['x-cache'], body) == (200, cache, payload)
        assert [r[3] for r in records] == [b'alpha', b'beta']


def test_cached_empty_subrequest_uses_a_sync_buffer(tmp_path):
    (tmp_path / 'page.shtml').write_text('left<!--# include virtual="/empty" -->right')
    with origin(lambda *a: response(b'')) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; root @ROOT@;
          location = /page.shtml {{ ssi on; default_type text/html; }}
          location = /empty {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            assert n.request('/empty')[::2] == (200, b'')
            assert n.request('/page.shtml')[::2] == (200, b'leftright')
        assert [r[1] for r in records] == ['/empty']


@pytest.mark.parametrize('change', ['loop', 'directory'])
def test_revalidation_cannot_open_replaced_cache_path(tmp_path, change):
    phase = [0]
    file = tmp_path / 'cache' / hashlib.md5(b'/object').hexdigest()

    def reply(*args):
        if not phase[0]:
            return response(b'original', headers=[('ETag', '"tag"')])
        file.unlink()
        if change == 'loop':
            file.symlink_to(file.name)
        else:
            file.mkdir()
        return response(b'', 304, [('Cache-Control', 'max-age=600')])

    with origin(reply) as (up, records):
        def server():
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
                proxy_cache_key $uri; proxy_cache_valid 10m; proxy_cache_revalidate on;
                add_header X-Cache $upstream_cache_status; }} }}''',
              http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')

        with server() as n:
            assert n.request('/object')[::2] == (200, b'original')
        data = bytearray(file.read_bytes())
        struct.pack_into('@l', data, struct.calcsize('@N'), 1)
        file.write_bytes(data)
        phase[0] = 1
        with server() as n:
            code, h, body = n.request('/object')
            assert (code, h['x-cache'], body) == (200, 'REVALIDATED', b'original')
        assert len(records) == 2
        assert ('Too many levels of symbolic links' if change == 'loop' else 'Is a directory') in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('outcome', ['stale_status', 'stale_error', 'revalidate'])
def test_expired_cache_with_invalid_http_headers_cannot_be_served(tmp_path, outcome):
    phase = [0]

    def reply(*args):
        if not phase[0]:
            return response(b'original', headers=[('ETag', '"tag"')])
        if outcome == 'stale_status':
            return response(b'failure', 503)
        if outcome == 'revalidate':
            return response(b'', 304)
        return b''

    with origin(reply) as (up, records):
        def server():
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
                proxy_cache_key $uri; proxy_cache_valid 10m;
                proxy_cache_use_stale error http_503; proxy_cache_revalidate on;
                add_header X-Cache $upstream_cache_status always; }} }}''',
              http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')

        with server() as n:
            assert n.request('/object')[::2] == (200, b'original')
        file = tmp_path / 'cache' / hashlib.md5(b'/object').hexdigest()
        data = bytearray(file.read_bytes())
        struct.pack_into('@l', data, struct.calcsize('@N'), 1)
        start = data.index(b'Content-Length: 8')
        data[start + len(b'Content-Length: ')] = ord('X')
        file.write_bytes(data)
        phase[0] = 1
        with server() as n:
            code, h, body = n.request('/object')
            assert (code, h['x-cache']) == (500, 'REVALIDATED' if outcome == 'revalidate' else 'STALE')
            assert b'<title>500 Internal Server Error</title>' in body
        assert len(records) == 2
        assert 'contains invalid header' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('headers,ignore,cached', [
    ([('X-Accel-Expires', '@invalid')], False, True),
    ([('X-Accel-Expires', '@')], False, True),
    ([('X-Accel-Expires', '')], False, True),
    ([('X-Accel-Expires', '0')], True, True),
    ([('X-Accel-Expires', '120'), ('X-Accel-Expires', '0')], False, True),
])
def test_accel_expiration_invalid_absolute_and_duplicate_values(tmp_path, headers, ignore, cached):
    with origin(lambda *a: response(b'expiration', headers=headers)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m;
            {'proxy_ignore_headers X-Accel-Expires;' if ignore else ''}
            add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            for cache in ['MISS', 'HIT' if cached else 'MISS']:
                code, h, body = n.request('/object')
                assert (code, h['x-cache'], body) == (200, cache, b'expiration')
        assert len(records) == (1 if cached else 2)
        if len(headers) > 1:
            assert 'upstream sent duplicate header line: "X-Accel-Expires: 0"' in (tmp_path / 'error.log').read_text()
