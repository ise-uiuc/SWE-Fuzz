"""Exercise upstream completion through real nginx processes and sockets."""
import concurrent.futures
import http.client
import socket
import struct
import threading
import time

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r2_backends import service, read_http, fcgi_record
from test_r4_disconnects import wait_log
from test_r17_threads import test_http2_cache_with_threaded_reads_and_writes as threaded_cache


@pytest.mark.parametrize('policy', ['configured', 'response', 'none'])
def test_expired_cache_on_transport_failure(tmp_path, policy):
    failed = threading.Event()

    def reply(*args):
        if failed.is_set():
            return b''
        control = 'max-age=1' + (', stale-if-error=120' if policy == 'response' else '')
        return response(b'cached body', headers=[('Cache-Control', control)])

    with origin(reply) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 1s;
            proxy_cache_use_stale {'error' if policy == 'configured' else 'off'};
            add_header X-Cache $upstream_cache_status always; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            code, headers, body = n.request('/object')
            assert (code, headers['x-cache'], body) == (200, 'MISS', b'cached body')
            failed.set()
            time.sleep(2.1)
            code, headers, body = n.request('/object')
            if policy == 'none':
                assert (code, headers['x-cache']) == (502, 'EXPIRED')
                assert b'502 Bad Gateway' in body
            else:
                assert (code, headers['x-cache'], body) == (200, 'STALE', b'cached body')
        assert len(records) == 2


def test_retry_closes_plain_http_peer(tmp_path):
    with origin(lambda *args: b'') as (first, rejected), origin(
            lambda *args: response(b'recovered')) as (backup, accepted):
        with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
          location / { proxy_pass http://peers; add_header X-Status $upstream_status; }
        }''', http=f'''upstream peers {{ server 127.0.0.1:{first};
          server 127.0.0.1:{backup} backup; }}''') as n:
            code, headers, body = n.request('/retry')
            assert (code, headers['x-status'], body) == (200, '502, 200', b'recovered')
        assert len(rejected) == len(accepted) == 1


@pytest.mark.parametrize('kind', ['uncached', 'private', 'single', 'multiple', 'star'])
def test_vary_cache_decisions(tmp_path, kind):
    vary = {'uncached': ['X-One'], 'private': ['X-One'], 'single': ['x'],
            'multiple': ['Accept-Language', 'Accept-Encoding'], 'star': ['*', 'X-One']}[kind]
    fields = [('Vary', value) for value in vary]
    if kind == 'private':
        fields.insert(0, ('Cache-Control', 'private'))
    with origin(lambda *args: response(b'variant', headers=fields)) as (up, records):
        cache = '' if kind == 'uncached' else 'proxy_cache z; proxy_cache_key $uri; proxy_cache_valid 10m;'
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; {cache}
            add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            for attempt in range(2):
                code, headers, body = n.request('/vary', headers={'Accept-Language': 'en'})
                assert (code, body) == (200, b'variant')
                assert 'vary' in headers
                if kind != 'uncached':
                    expected = 'HIT' if attempt and kind in ('single', 'multiple') else 'MISS'
                    assert headers['x-cache'] == expected
        assert len(records) == (1 if kind in ('single', 'multiple') else 2)


@pytest.mark.parametrize('quiet', [False, True])
def test_store_cleanup_after_temp_file_is_removed(tmp_path, quiet):
    release = threading.Event()
    sent = threading.Event()
    payload = b'stored prefix' * 4096

    def handle(conn):
        reader, line, _, _ = read_http(conn)
        assert line == b'GET /object HTTP/1.1\r\n'
        conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 1000000\r\n\r\n' + payload)
        sent.set()
        assert release.wait(5)
        reader.close()

    with service(handle) as up:
        n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          postpone_output 0;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_store @ROOT@/saved;
            proxy_buffer_size 1k; proxy_buffers 4 1k; proxy_busy_buffers_size 2k;
            proxy_temp_file_write_size 2k; }}
          location = /health {{ return 200 healthy; }} }}''')
        if quiet:
            n.conf.write_text(n.conf.read_text().replace('error.log info;', 'error.log emerg;'))
        with n:
            with n.connect() as client:
                client.sendall(b'GET /object HTTP/1.0\r\n\r\n')
                reply = http.client.HTTPResponse(client)
                try:
                    reply.begin()
                    assert reply.status == 200 and sent.wait(5)
                    deadline = time.monotonic() + 5
                    files = []
                    while time.monotonic() < deadline:
                        files = [p for p in (tmp_path / 'proxy').rglob('*') if p.is_file()]
                        if files and files[0].stat().st_size > 0:
                            break
                        time.sleep(0.01)
                    assert len(files) == 1
                    files[0].unlink()
                    release.set()
                    with pytest.raises(http.client.IncompleteRead) as error:
                        reply.read()
                    assert error.value.partial == payload
                    assert n.request('/health')[::2] == (200, b'healthy')
                finally:
                    release.set()
                    reply.close()
        assert not (tmp_path / 'saved').exists()
    log = (tmp_path / 'error.log').read_text()
    assert ('unlink()' in log and 'No such file or directory' in log) == (not quiet)


@pytest.mark.parametrize('declared', [7, 9])
def test_fastcgi_eof_checks_cached_body_length(tmp_path, declared):
    def handle(conn):
        with conn.makefile('rb') as reader:
            while True:
                header = reader.read(8)
                assert len(header) == 8
                _, kind, _, length, padding, _ = struct.unpack('!BBHHBB', header)
                assert len(reader.read(length + padding)) == length + padding
                if kind == 5 and length == 0:
                    break
            # Closing without END_REQUEST leaves the pipe's EOF completion path.
            conn.sendall(fcgi_record(6, f'Content-Length: {declared}\r\n\r\n'.encode() + b'content'))

    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ fastcgi_pass 127.0.0.1:{up}; fastcgi_keep_conn off;
            fastcgi_cache z; fastcgi_cache_key $uri; fastcgi_cache_valid 10m;
            add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'fastcgi_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            if declared == 7:
                assert n.request('/object')[::2] == (200, b'content')
                code, headers, body = n.request('/object')
                assert (code, headers['x-cache'], body) == (200, 'HIT', b'content')
            else:
                with pytest.raises(http.client.IncompleteRead) as error:
                    n.request('/object', headers={'Connection': 'close'})
                assert error.value.partial == b'content'
        assert bool(list((tmp_path / 'cache').iterdir())) == (declared == 7)


@pytest.mark.parametrize('sendfile', ['on', 'off'])
def test_threaded_cache_completion(tmp_path, sendfile):
    threaded_cache(tmp_path, sendfile)


def test_downstream_rate_limit_with_threaded_cache(tmp_path):
    payload = bytes(range(256)) * 512
    with origin(lambda *args: response(payload)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@ sndbuf=4k;
          aio threads; aio_write on; limit_rate 64k; postpone_output 0;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m;
            proxy_buffer_size 1k; proxy_buffers 4 1k; proxy_busy_buffers_size 2k;
            proxy_temp_file_write_size 2k; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            assert n.request('/throttled')[::2] == (200, payload)
        assert len(records) == 1


def test_store_keeps_reading_after_downstream_reset(tmp_path):
    send_more = threading.Event()
    finish = threading.Event()
    prefix = b'first body bytes' * 512
    remainder = b'x' * 32768

    def handle(conn):
        reader, _, _, _ = read_http(conn)
        conn.sendall(response(prefix + remainder)[:-(len(prefix + remainder))] + prefix)
        assert send_more.wait(5)
        conn.sendall(remainder[:-1])
        assert finish.wait(5)
        conn.sendall(remainder[-1:])
        reader.close()

    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          postpone_output 0;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_store @ROOT@/saved;
            proxy_buffer_size 1k; proxy_buffers 4 1k; proxy_busy_buffers_size 2k; }}
          location = /health {{ return 200 healthy; }} }}''') as n:
            try:
                with n.connect() as client:
                    client.sendall(b'GET /object HTTP/1.0\r\n\r\n')
                    reply = http.client.HTTPResponse(client)
                    reply.begin()
                    assert (reply.status, reply.read(1)) == (200, prefix[:1])
                    reply.close()
                    client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
                send_more.set()
                assert n.request('/health')[::2] == (200, b'healthy')
                time.sleep(0.05)
            finally:
                send_more.set()
                finish.set()
            deadline = time.monotonic() + 5
            saved = tmp_path / 'saved'
            while not saved.exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            assert saved.read_bytes() == prefix + remainder
            assert n.request('/health')[::2] == (200, b'healthy')


def test_store_before_response_headers_has_no_temp_file(tmp_path):
    with origin(lambda *args: b'') as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_store @ROOT@/saved; }}
        }}''') as n:
            code, _, body = n.request('/object')
            assert code == 502 and b'502 Bad Gateway' in body
        assert len(records) == 1
    assert not (tmp_path / 'saved').exists()


def test_streamed_put_is_not_retried_after_upstream_closes(tmp_path):
    seen = threading.Event()

    def handle(conn):
        with conn.makefile('rb') as reader:
            assert reader.readline() == b'PUT /object HTTP/1.1\r\n'
            while reader.readline() != b'\r\n':
                pass
            assert reader.read(1) == b'x'
            seen.set()

    with service(handle) as first, origin(lambda *args: response(b'unexpected')) as (backup, records):
        with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
          location / { proxy_pass http://peers; proxy_http_version 1.1;
            proxy_request_buffering off; proxy_next_upstream error; }
        }''', http=f'''upstream peers {{ server 127.0.0.1:{first};
          server 127.0.0.1:{backup} backup; }}''') as n:
            with n.connect() as client:
                client.sendall(b'PUT /object HTTP/1.1\r\nHost: x\r\nConnection: close\r\n'
                               b'Content-Length: 1000000\r\n\r\nx')
                assert seen.wait(5)
                reply = http.client.HTTPResponse(client)
                reply.begin()
                assert reply.status == 502 and b'502 Bad Gateway' in reply.read()
                reply.close()
        assert records == []


def test_refresh_rewrite_allocation_error(tmp_path):
    from test_r13_memory import limited
    from test_r14_allocations import large_maps

    with origin(lambda *args: response(b'unexpected', headers=[
            ('Refresh', '0; url=http://origin/object')])) as (up, records):
        with limited(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_redirect http://origin/ "{'$large' * 8}"; }}
          location = /health {{ return 200 healthy; }} }}''', http=large_maps())) as n:
            with pytest.raises(http.client.RemoteDisconnected,
                               match='Remote end closed connection without response'):
                n.request('/object')
            assert n.request('/health')[::2] == (200, b'healthy')
        assert len(records) == 1
    assert 'malloc(268435456) failed (12: Cannot allocate memory)' in (tmp_path / 'error.log').read_text()


