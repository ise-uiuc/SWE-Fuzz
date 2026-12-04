import concurrent.futures
import hashlib
import http.client
import struct
import threading

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r2_backends import service, read_http
from test_r15_diagnostics import quiet


@pytest.mark.parametrize('revalidate', [False, True])
def test_cache_open_errors_can_be_suppressed(tmp_path, revalidate):
    file = tmp_path / 'cache' / hashlib.md5(b'/object').hexdigest()
    stale = [False]
    def reply(*args):
        if stale[0]:
            file.unlink()
            file.symlink_to(file.name)
            return response(b'', 304)
        return response(b'original', headers=[('ETag', '"tag"')])

    with origin(reply) as (up, records):
        def server():
            return quiet(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
                proxy_cache_key $uri; proxy_cache_valid 10m; proxy_cache_revalidate on;
                add_header X-Cache $upstream_cache_status; }} }}''',
              http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;'))
        with server() as n:
            assert n.request('/object')[::2] == (200, b'original')
        if revalidate:
            data = bytearray(file.read_bytes())
            struct.pack_into('@l', data, 8, 1)
            file.write_bytes(data)
            stale[0] = True
        else:
            file.unlink()
            file.symlink_to(file.name)
        with server() as n:
            code, fields, body = n.request('/object')
            if revalidate:
                assert (code, fields['x-cache'], body) == (200, 'REVALIDATED', b'original')
            else:
                assert code == 500
                assert b'<title>500 Internal Server Error</title>' in body
        assert len(records) == (2 if revalidate else 1)
    assert file.is_symlink()
    assert file.readlink().name == file.name
    assert (tmp_path / 'error.log').read_bytes() == b''


def test_cache_lock_timeout_can_be_silent_and_second_request_is_fetched(tmp_path):
    entered = threading.Event()
    release = threading.Event()
    calls = []
    def reply(*args):
        calls.append(args[1])
        if len(calls) == 1:
            entered.set()
            assert release.wait(5)
        return response(b'payload')

    with origin(reply) as (up, records):
        with quiet(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m; proxy_cache_lock on;
            proxy_cache_lock_timeout 40ms; proxy_cache_lock_age 5s;
            add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')) as n:
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                first = pool.submit(n.request, '/object')
                try:
                    assert entered.wait(5)
                    code, fields, body = n.request('/object')
                    assert (code, fields['x-cache'], body) == (200, 'MISS', b'payload')
                finally:
                    release.set()
                code, fields, body = first.result(timeout=5)
                assert (code, fields['x-cache'], body) == (200, 'MISS', b'payload')
            code, fields, body = n.request('/object')
            assert (code, fields['x-cache'], body) == (200, 'HIT', b'payload')
        assert len(records) == 2
    assert calls == ['/object', '/object']
    assert (tmp_path / 'error.log').read_bytes() == b''


@pytest.mark.parametrize('mode', ['read', 'write'])
def test_missing_cache_thread_pool_obeys_emergency_log_threshold(tmp_path, mode):
    payload = b'cached-with-dynamic-pool' * 16384
    with origin(lambda *a: response(payload)) as (up, records):
        with quiet(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          aio threads=$arg_pool; aio_write on; sendfile on; postpone_output 0;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m;
            proxy_buffer_size 1k; proxy_buffers 4 1k; proxy_busy_buffers_size 2k;
            proxy_temp_file_write_size 2k;
            add_header X-Cache $upstream_cache_status always; }} }}''',
          main='thread_pool chosen threads=1;',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')) as n:
            if mode == 'read':
                code, fields, body = n.request('/?pool=chosen')
                assert (code, fields['x-cache'], body) == (200, 'MISS', payload)
                code, fields, body = n.request('/?pool=missing')
                assert (code, fields['x-cache']) == (500, 'MISS')
                assert b'<title>500 Internal Server Error</title>' in body
            else:
                with n.connect() as client:
                    client.sendall(b'GET /?pool=missing HTTP/1.0\r\n\r\n')
                    reply = http.client.HTTPResponse(client)
                    reply.begin()
                    assert (reply.status, reply.getheader('Content-Length')) == (200, str(len(payload)))
                    with pytest.raises(http.client.IncompleteRead) as error:
                        reply.read()
                    assert error.value.partial == payload[:len(error.value.partial)]
        assert len(records) == 1
    assert (tmp_path / 'error.log').read_bytes() == b''


@pytest.mark.parametrize('protocol,target,status', [
    ('proxy', 'http://missing.test:80', 502),
    ('scgi', '127.0.0.1', 500), ('scgi', 'missing.test', 500),
])
def test_dynamic_upstream_target_errors_can_be_suppressed(tmp_path, protocol, target, status):
    with quiet(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      location / {{ {protocol}_pass $arg_target; }} }}''')) as n:
        code, _, body = n.request('/?target=' + target)
        assert code == status
        assert (b'<title>500 Internal Server Error</title>' if status == 500 else
                b'<title>502 Bad Gateway</title>') in body
    assert (tmp_path / 'error.log').read_bytes() == b''


def test_script_copy_failure_can_be_suppressed(tmp_path):
    with quiet(Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      location ~ ^/(x)$ { return 200 "$1$mapped"; }
    }''', http='map $arg_value $mapped { ~^(.*)$ ""; }')) as n:
        code, _, body = n.request('/x?value=' + 'a' * 100)
        assert code == 500
        assert b'<title>500 Internal Server Error</title>' in body
    assert (tmp_path / 'error.log').read_bytes() == b''


def test_cumulative_early_hints_diagnostic_can_be_suppressed(tmp_path):
    hint = b'HTTP/1.1 103 Early Hints\r\nX-Hint: ' + b'x' * 600 + b'\r\n\r\n'
    with origin(lambda *a: hint * 3 + response(b'final')) as (up, records):
        with quiet(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; early_hints 1;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffer_size 1k;
            proxy_buffers 4 1k; proxy_busy_buffers_size 2k; }} }}''')) as n:
            with n.connect() as client:
                client.sendall(b'GET / HTTP/1.0\r\n\r\n')
                reply = http.client.HTTPResponse(client)
                reply.begin()
                assert (reply.status, reply.read()) == (200, b'final')
        assert len(records) == 1
    assert (tmp_path / 'error.log').read_bytes() == b''


def test_duplicate_connection_fields_and_space_delimited_max_age(tmp_path):
    wire = (b'HTTP/1.1 200 OK\r\nConnection: keep-alive\r\nConnection: close\r\n'
            b'Cache-Control: max-age=600 extension\r\nContent-Length: 7\r\n\r\npayload')
    with origin(lambda *a: wire) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m;
            add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            for cache in ['MISS', 'HIT']:
                code, fields, body = n.request('/object')
                assert (code, fields['x-cache'], fields['cache-control'], body) == (
                    200, cache, 'max-age=600 extension', b'payload')
        assert len(records) == 1
