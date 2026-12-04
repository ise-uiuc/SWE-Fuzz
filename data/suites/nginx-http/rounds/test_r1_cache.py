import hashlib
import subprocess
import struct

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


def test_cache_hit_vary_bypass_no_cache_and_min_uses(tmp_path):
    def respond(m, u, h, b):
        headers = [('Content-Type', 'text/plain'), ('ETag', '"cache"'), ('Last-Modified', 'Wed, 21 Oct 2015 07:28:00 GMT')]
        if u == '/vary':
            headers += [('Vary', 'Accept-Language, Accept-Encoding'), ('Cache-Control', 'max-age=600, stale-while-revalidate=10, stale-if-error=20')]
        if u == '/cookie':
            headers += [('Set-Cookie', 'a=b')]
        body = (u + '|' + h.get('accept-language', '') + '|' + (h.get('accept-encoding', '') if u == '/vary' else '')).encode()
        return response(body, headers=headers)
    with origin(respond) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          add_header X-Cache $upstream_cache_status always;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_cache zone; proxy_cache_key $uri; proxy_cache_valid 200 404 10m;
            proxy_cache_bypass $http_x_bypass; proxy_no_cache $http_x_no_cache;
            proxy_cache_lock on; proxy_cache_lock_timeout 1s;
            proxy_cache_revalidate on; }}
          location /min {{ proxy_pass http://127.0.0.1:{up}; proxy_cache zone;
            proxy_cache_key $uri; proxy_cache_min_uses 2; proxy_cache_valid 10m; }}
        }}''', http='proxy_cache_path @ROOT@/cache levels=1:2 keys_zone=zone:1m use_temp_path=off inactive=10m max_size=10m min_free=0 loader_files=20 loader_sleep=1ms loader_threshold=10ms manager_files=20 manager_sleep=1ms manager_threshold=10ms;'.replace('@ROOT@', str(tmp_path))) as n:
            def check(uri, cache, body, headers=None, method='GET'):
                status, h, result = n.request(uri, headers=headers, method=method)
                assert (status, h['x-cache'], result) == (200, cache, body)
            check('/simple', 'MISS', b'/simple||')
            check('/simple', 'HIT', b'/simple||')
            check('/simple', 'HIT', b'', method='HEAD')
            check('/simple', 'BYPASS', b'/simple||', {'X-Bypass': '1'})
            assert n.request('/simple', headers={'If-None-Match': '"cache"'})[::2] == (304, b'')
            check('/new', 'MISS', b'/new||', {'X-No-Cache': '1'})
            check('/new', 'MISS', b'/new||')
            check('/new', 'HIT', b'/new||')
            check('/min', 'MISS', b'/min||')
            check('/min', 'MISS', b'/min||')
            check('/min', 'HIT', b'/min||')
            for language in ['en', 'fr']:
                hs = {'Accept-Language': language, 'Accept-Encoding': 'identity'}
                expected = f'/vary|{language}|identity'.encode()
                check('/vary', 'MISS', expected, hs)
                check('/vary', 'HIT', expected, hs)
            check('/cookie', 'MISS', b'/cookie||')
            check('/cookie', 'MISS', b'/cookie||')
        key = hashlib.md5(b'/simple').hexdigest()
        cache_file = tmp_path / 'cache' / key[-1:] / key[-3:-1] / key
        data = cache_file.read_bytes()
        assert b'\nKEY: /simple\n' in data
        assert data.endswith(b'/simple||')
        assert len([r for r in records if r[1] == '/simple']) == 2


@pytest.mark.parametrize('headers,cacheable', [
    ([('Cache-Control', 'no-cache')], False), ([('Cache-Control', 'no-store')], False),
    ([('Cache-Control', 'private')], False), ([('Cache-Control', 'max-age=0')], False),
    ([('Cache-Control', 'max-age=invalid')], False),
    ([('Cache-Control', 's-maxage=300; max-age=0')], True),
    ([('Cache-Control', 'max-age=300, stale-while-revalidate=bad')], False),
    ([('Cache-Control', 'max-age=300, stale-if-error=bad')], False),
    ([('X-Accel-Expires', '0')], False), ([('X-Accel-Expires', '120')], True),
    ([('X-Accel-Expires', '@2147483647')], True),
    ([('X-Accel-Expires', 'bad')], True),
    ([('Expires', 'Thu, 01 Jan 1970 00:00:01 GMT')], False),
    ([('Expires', 'Thu, 31 Dec 2037 23:55:55 GMT')], True),
    ([('Expires', 'invalid')], False),
    ([('Vary', '*')], False), ([('Vary', 'a' * 130)], False),
    ([('Cache-Control', 'max-age=999999999999999999999999999999')], True),
])
def test_origin_cache_policy(tmp_path, headers, cacheable):
    with origin(lambda *a: response(b'policy', headers=headers)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache zone;
            proxy_cache_key $uri; proxy_cache_valid any 10m; add_header X-Cache $upstream_cache_status; }}
        }}''', http=f'proxy_cache_path {tmp_path}/cache keys_zone=zone:1m;') as n:
            assert n.request('/')[1]['x-cache'] == 'MISS'
            status, h, body = n.request('/')
            assert (status, h['x-cache'], body) == (200, 'HIT' if cacheable else 'MISS', b'policy')
        assert len(records) == (1 if cacheable else 2)


def test_cache_disk_reopen_and_corrupt_file_recovery(tmp_path):
    with origin(lambda *a: response(b'persisted')) as (up, records):
        def nginx():
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache zone;
                proxy_cache_key $uri; proxy_cache_valid 10m; add_header X-Cache $upstream_cache_status; }} }}''',
                http=f'proxy_cache_path {tmp_path}/cache keys_zone=zone:1m levels=1:2;')
        with nginx() as n:
            assert n.request('/persist')[1]['x-cache'] == 'MISS'
        with nginx() as n:
            status, h, body = n.request('/persist')
            assert (status, h['x-cache'], body) == (200, 'HIT', b'persisted')
        key = hashlib.md5(b'/persist').hexdigest()
        file = tmp_path / 'cache' / key[-1] / key[-3:-1] / key
        file.write_bytes(b'corrupt')
        with nginx() as n:
            status, h, body = n.request('/persist')
            assert (status, h['x-cache'], body) == (200, 'MISS', b'persisted')
            assert n.request('/persist')[1]['x-cache'] == 'HIT'
        assert len(records) == 2


@pytest.mark.parametrize('options,message', [
    ('levels=3', 'invalid "levels"'), ('levels=1:2:1:2', 'invalid "levels"'),
    ('levels=1:', 'invalid "levels"'), ('use_temp_path=bad', 'invalid use_temp_path value'),
    ('keys_zone=foo', 'invalid keys zone size'), ('keys_zone=foo:bad', 'invalid keys zone size'),
    ('keys_zone=foo:1k', 'is too small'), ('inactive=bad', 'invalid inactive value'),
    ('max_size=bad', 'invalid max_size value'), ('min_free=bad', 'invalid min_free value'),
    ('loader_files=bad', 'invalid loader_files value'), ('loader_sleep=bad', 'invalid loader_sleep value'),
    ('loader_threshold=bad', 'invalid loader_threshold value'), ('manager_files=bad', 'invalid manager_files value'),
    ('manager_sleep=bad', 'invalid manager_sleep value'), ('manager_threshold=bad', 'invalid manager_threshold value'),
    ('surprise', 'invalid parameter "surprise"'), ('inactive=10s', 'must have "keys_zone" parameter'),
])
def test_invalid_cache_path(tmp_path, options, message):
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; }', http=f'proxy_cache_path {tmp_path}/cache {options};')
    r = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert r.returncode == 1
    assert message.encode() in r.stderr


@pytest.mark.parametrize('directive,message', [
    ('proxy_cache_valid bad;', 'invalid time value "bad"'),
    ('proxy_cache_valid 99 10s;', 'invalid status "99"'),
    ('proxy_cache_valid 600 10s;', 'invalid status "600"'),
    ('proxy_cache_valid xyz 10s;', 'invalid status "xyz"'),
    ('proxy_cache missing;', '"proxy_cache" zone "missing" is unknown'),
])
def test_invalid_cache_validity(tmp_path, directive, message):
    n = Nginx(tmp_path, f'server {{ listen 127.0.0.1:@PORT@; {directive} }}')
    r = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert r.returncode == 1
    assert message.encode() in r.stderr


@pytest.mark.parametrize('outcome', ['revalidate', 'replace', 'stale_503', 'stale_error'])
def test_expired_cache_revalidation_and_stale(tmp_path, outcome):
    phase = [0]
    def respond(m, u, h, b):
        if not phase[0]:
            return response(b'cached', headers=[('ETag', '"original"'), ('Last-Modified', 'Wed, 21 Oct 2015 07:28:00 GMT'), ('Vary', 'Accept-Language')])
        if outcome == 'revalidate':
            assert h['if-none-match'] == '"original"'
            assert h['if-modified-since'] == 'Wed, 21 Oct 2015 07:28:00 GMT'
            return response(b'', 304, [('Cache-Control', 'max-age=600'), ('Vary', 'Accept-Language')])
        if outcome == 'replace':
            return response(b'replaced')
        if outcome == 'stale_503':
            return response(b'failed', 503)
        return b''
    with origin(respond) as (up, records):
        def nginx():
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache zone;
                proxy_cache_key $uri; proxy_cache_valid 200 304 10m;
                proxy_cache_revalidate on; proxy_cache_use_stale error http_503;
                add_header X-Cache $upstream_cache_status; }} }}''',
                http=f'proxy_cache_path {tmp_path}/cache keys_zone=zone:1m;')
        with nginx() as n:
            assert n.request('/expire')[1]['x-cache'] == 'MISS'
        file = tmp_path / 'cache' / hashlib.md5(b'/expire').hexdigest()
        data = bytearray(file.read_bytes())
        # ngx_http_file_cache_header_t starts with ngx_uint_t version, time_t valid_sec.
        struct.pack_into('@l', data, struct.calcsize('@N'), 1)
        file.write_bytes(data)
        phase[0] = 1
        with nginx() as n:
            status, h, body = n.request('/expire')
            expected_status = {'revalidate': 'REVALIDATED', 'replace': 'EXPIRED', 'stale_503': 'STALE', 'stale_error': 'STALE'}[outcome]
            assert (status, h['x-cache'], body) == (200, expected_status, b'replaced' if outcome == 'replace' else b'cached')
            if outcome in ['revalidate', 'replace']:
                assert n.request('/expire')[1]['x-cache'] == 'HIT'
        assert len(records) == 2


@pytest.mark.parametrize('corruption', ['version', 'crc', 'body_offset', 'key', 'etag', 'vary'])
def test_cache_metadata_rejected_or_read(tmp_path, corruption):
    with origin(lambda *a: response(b'original', headers=[('ETag', '"tag"'), ('Vary', 'Accept-Language')])) as (up, records):
        def nginx():
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache zone;
                proxy_cache_key $uri; proxy_cache_valid 10m; add_header X-Cache $upstream_cache_status; }} }}''',
                http=f'proxy_cache_path {tmp_path}/cache keys_zone=zone:1m;')
        with nginx() as n:
            assert n.request('/metadata')[1]['x-cache'] == 'MISS'
        file = tmp_path / 'cache' / hashlib.md5(b'/metadata').hexdigest()
        data = bytearray(file.read_bytes())
        if corruption == 'version':
            struct.pack_into('@N', data, 0, 999)
        elif corruption == 'crc':
            data[48] ^= 255
        elif corruption == 'body_offset':
            struct.pack_into('@H', data, 56, 65535)
        elif corruption == 'key':
            start = data.index(b'KEY: /metadata')
            data[start+5] = ord('x')
        elif corruption == 'etag':
            data[58] = 255
        elif corruption == 'vary':
            data[187] = 255
        file.write_bytes(data)
        with nginx() as n:
            status, h, body = n.request('/metadata')
            assert (status, body) == (200, b'original')
            assert h['x-cache'] == ('HIT' if corruption == 'etag' else 'MISS')
