import concurrent.futures
import hashlib
import socket
import struct
import threading
import time

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('range_value,offset,cacheable', [
    ('bytes=0-2', '5', True), ('bytes=4-6', '5', True), ('bytes=5-6', '5', False),
    ('bytes=  2-3', '5', True), ('bytes=-3', '5', False), ('bytes=0-2', '0', False),
    ('items=0-2', '5', True), ('bad', '5', True), ('bytes=x-2', '5', True),
    ('bytes=999999999999999999999999-', '5', True), ('bytes=2-3', '9223372036854775807', True),
])
def test_cache_max_range_offset(tmp_path, range_value, offset, cacheable):
    with origin(lambda *a: response(b'0123456789')) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache zone;
            proxy_cache_key $uri; proxy_cache_valid 200 10m;
            proxy_cache_max_range_offset {offset}; add_header X-Cache $upstream_cache_status; }}
        }}''', http=f'proxy_cache_path {tmp_path}/cache keys_zone=zone:1m;') as n:
            assert n.request('/', headers={'Range': range_value})[::2] == (200, b'0123456789')
            code, headers, body = n.request('/')
            assert (code, headers['x-cache'], body) == (200, 'HIT' if cacheable else 'MISS', b'0123456789')
        assert len(records) == (1 if cacheable else 2)


def test_dynamic_cache_zones_methods_and_long_key(tmp_path):
    with origin(lambda *a: response(b'payload')) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache $arg_zone;
            proxy_cache_key "$uri|$arg_zone"; proxy_cache_valid 10m;
            add_header X-Cache "[$upstream_cache_status]" always; }}
          location = /long {{ proxy_pass http://127.0.0.1:{up}; proxy_cache one;
            proxy_cache_key $http_x_key; proxy_buffer_size 1k; proxy_buffers 4 1k;
            proxy_busy_buffers_size 2k; proxy_cache_valid 10m;
            add_header X-Cache "[$upstream_cache_status]"; }}
        }}''', http=f'''proxy_cache_path {tmp_path}/one keys_zone=one:1m;
          proxy_cache_path {tmp_path}/two keys_zone=two:1m;''') as n:
            for zone in ['one', 'two']:
                assert n.request('/?zone=' + zone)[1]['x-cache'] == '[MISS]'
                assert n.request('/?zone=' + zone)[1]['x-cache'] == '[HIT]'
            for zone in ['', 'off']:
                assert n.request('/?zone=' + zone)[1]['x-cache'] == '[]'
            code, h, body = n.request('/?zone=missing')
            assert code == 500 and h['x-cache'] == '[]'
            assert b'<title>500 Internal Server Error</title>' in body
            assert n.request('/?zone=one', method='POST', body=b'body')[1]['x-cache'] == '[]'
            assert n.request('/long', headers={'X-Key': 'a' * 900})[::2] == (200, b'payload')
            assert n.request('/long', headers={'X-Key': 'a' * 900})[1]['x-cache'] == '[]'
        log = (tmp_path / 'error.log').read_text()
        assert 'cache "missing" not found' in log
        assert 'proxy_buffer_size 1024 is not enough for cache key' in log


def test_cache_lock_timeout_does_not_replace_first_response(tmp_path):
    entered = threading.Event()
    release = threading.Event()
    count = [0]
    def respond(*args):
        count[0] += 1
        if count[0] == 1:
            entered.set()
            assert release.wait(5)
            return response(b'first')
        return response(b'second')
    with origin(respond) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache zone;
            proxy_cache_key $uri; proxy_cache_valid 10m; proxy_cache_lock on;
            proxy_cache_lock_age 10s; proxy_cache_lock_timeout 20ms;
            add_header X-Cache $upstream_cache_status; }}
        }}''', http=f'proxy_cache_path {tmp_path}/cache keys_zone=zone:1m;') as n:
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                first = pool.submit(n.request, '/')
                try:
                    assert entered.wait(5)
                    code, h, body = n.request('/')
                    assert (code, h['x-cache'], body) == (200, 'MISS', b'second')
                finally:
                    release.set()
                code, h, body = first.result(timeout=5)
                assert (code, h['x-cache'], body) == (200, 'MISS', b'first')
            code, h, body = n.request('/')
            assert (code, h['x-cache'], body) == (200, 'HIT', b'first')
        assert len(records) == 2


def test_background_cache_update_and_updating_response(tmp_path):
    updating = threading.Event()
    release = threading.Event()
    phase = [0]
    def respond(*args):
        if phase[0]:
            updating.set()
            assert release.wait(5)
            return response(b'new')
        return response(b'old')
    with origin(respond) as (up, records):
        def server():
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache zone;
                proxy_cache_key $uri; proxy_cache_valid 10m;
                proxy_cache_use_stale updating; proxy_cache_background_update on;
                add_header X-Cache $upstream_cache_status; }} }}''',
                http=f'proxy_cache_path {tmp_path}/cache keys_zone=zone:1m;')
        with server() as n:
            assert n.request('/')[1]['x-cache'] == 'MISS'
        cache_file = tmp_path / 'cache' / hashlib.md5(b'/').hexdigest()
        data = bytearray(cache_file.read_bytes())
        struct.pack_into('@l', data, struct.calcsize('@N'), 1)
        cache_file.write_bytes(data)
        phase[0] = 1
        with server() as n:
            try:
                code, h, body = n.request('/')
                assert (code, h['x-cache'], body) == (200, 'STALE', b'old')
                assert updating.wait(5)
                code, h, body = n.request('/')
                assert (code, h['x-cache'], body) == (200, 'UPDATING', b'old')
            finally:
                release.set()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                code, h, body = n.request('/')
                if h['x-cache'] == 'HIT':
                    break
            assert (code, h['x-cache'], body) == (200, 'HIT', b'new')
        assert len(records) == 2


def test_cached_gateway_error_and_head_conversion(tmp_path):
    with socket.socket() as dead:
        dead.bind(('127.0.0.1', 0))
        with origin(lambda *a: response(b'body')) as (up, records):
            with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              add_header X-Cache $upstream_cache_status always;
              location /dead {{ proxy_pass http://127.0.0.1:{dead.getsockname()[1]};
                proxy_cache zone; proxy_cache_valid 502 10m; proxy_cache_key $uri; }}
              location /head {{ proxy_pass http://127.0.0.1:{up}; proxy_cache zone;
                proxy_cache_valid 10m; proxy_cache_key $uri; }}
            }}''', http=f'proxy_cache_path {tmp_path}/cache keys_zone=zone:1m;') as n:
                for expected in ['MISS', 'HIT']:
                    code, h, body = n.request('/dead')
                    assert (code, h['x-cache']) == (502, expected)
                    assert b'<title>502 Bad Gateway</title>' in body
                assert n.request('/head', method='HEAD')[::2] == (200, b'')
                code, h, body = n.request('/head')
                assert (code, h['x-cache'], body) == (200, 'HIT', b'body')
            assert [record[0] for record in records] == ['GET']


@pytest.mark.parametrize('change', ['unlink', 'replace', 'size', 'version', 'last_modified', 'crc', 'header_start', 'body_start'])
def test_cache_changed_during_revalidation(tmp_path, change):
    phase = [0]
    file = tmp_path / 'cache' / hashlib.md5(b'/').hexdigest()
    def respond(*args):
        if phase[0]:
            if change == 'unlink':
                file.unlink()
            elif change == 'replace':
                original = file.read_bytes()
                file.unlink()
                file.write_bytes(original)
            else:
                data = bytearray(file.read_bytes())
                if change == 'size':
                    data += b'extra'
                else:
                    position = {'version': 0, 'last_modified': 32, 'crc': 48, 'header_start': 54, 'body_start': 56}[change]
                    data[position] ^= 1
                file.write_bytes(data)
            return response(b'', 304, [('Cache-Control', 'max-age=600')])
        return response(b'original', headers=[('ETag', '"tag"'), ('Last-Modified', 'Wed, 21 Oct 2015 07:28:00 GMT')])
    with origin(respond) as (up, _):
        def server():
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache zone;
                proxy_cache_key $uri; proxy_cache_valid 10m; proxy_cache_revalidate on;
                add_header X-Cache $upstream_cache_status; }} }}''',
                http=f'proxy_cache_path {tmp_path}/cache keys_zone=zone:1m;')
        with server() as n:
            assert n.request('/')[::2] == (200, b'original')
        data = bytearray(file.read_bytes())
        struct.pack_into('@l', data, struct.calcsize('@N'), 1)
        file.write_bytes(data)
        phase[0] = 1
        with server() as n:
            code, h, body = n.request('/')
            assert (code, h['x-cache'], body) == (200, 'REVALIDATED', b'original')
        if change == 'unlink':
            assert not file.exists()
        else:
            assert struct.unpack_from('@l', file.read_bytes(), struct.calcsize('@N'))[0] == 1
