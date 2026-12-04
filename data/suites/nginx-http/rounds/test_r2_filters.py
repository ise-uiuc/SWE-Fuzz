import concurrent.futures
import http.client
import socket
import struct
import threading
import time

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r2_backends import service, read_http


@pytest.mark.parametrize('sendfile', ['on', 'off'])
def test_disconnect_while_static_output_is_blocked(tmp_path, sendfile):
    payload = b'0123456789abcdef' * 131072
    (tmp_path / 'large').write_bytes(payload)
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@ sndbuf=4k;
      root @ROOT@; sendfile {sendfile}; sendfile_max_chunk 8k; output_buffers 2 4k;
      access_log @ROOT@/access.log outcome;
      location = /probe {{ access_log off; return 200 ready; }}
    }}''', http="log_format outcome '$uri|$status';") as n:
        with n.connect() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            s.sendall(b'GET /large HTTP/1.1\r\nHost: x\r\n\r\n')
            head = b''
            while not head.endswith(b'\r\n\r\n'):
                head += s.recv(1)
            assert head.startswith(b'HTTP/1.1 200 OK\r\n')
            assert b'Content-Length: 2097152\r\n' in head
            s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            assert n.request('/probe')[::2] == (200, b'ready')
            if (tmp_path / 'access.log').read_text():
                break
        assert (tmp_path / 'access.log').read_text() == '/large|200\n'
    assert 'client prematurely closed connection' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('buffering', ['on', 'off'])
@pytest.mark.parametrize('failure', ['eof', 'timeout', 'reset'])
def test_partial_upstream_response_errors(tmp_path, buffering, failure):
    headers_seen = threading.Event()
    def handle(conn):
        f, _, _, _ = read_http(conn)
        conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 8\r\nConnection: close\r\n\r\nabc')
        if failure == 'timeout':
            assert f.read(1) == b''
        elif failure == 'reset':
            assert headers_seen.wait(5)
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
        f.close()
        if failure == 'reset':
            conn.close()
    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          postpone_output 0; lingering_close off;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_read_timeout 30ms;
            proxy_buffering {buffering}; }} }}'''.replace('proxy_read_timeout 30ms;',
              'proxy_read_timeout 5s;' if failure == 'reset' else 'proxy_read_timeout 30ms;')) as n:
            with n.connect() as s:
                s.sendall(b'GET / HTTP/1.0\r\n\r\n')
                f = s.makefile('rb')
                assert f.readline() == b'HTTP/1.1 200 OK\r\n'
                headers = []
                while True:
                    line = f.readline()
                    if line == b'\r\n':
                        break
                    assert line
                    headers.append(line)
                assert b'Content-Length: 8\r\n' in headers
                headers_seen.set()
                assert f.read() == (b'' if failure in ['timeout', 'reset'] and buffering == 'on' else b'abc')
                f.close()
        log = (tmp_path / 'error.log').read_text()
        message = {'eof': 'upstream prematurely closed connection', 'timeout': 'upstream timed out',
                   'reset': '(104: Connection reset by peer)'}[failure]
        assert message in log


@pytest.mark.parametrize('aio', ['threads', 'threads=custom', 'on'])
def test_proxy_temp_file_aio_and_cache_read(tmp_path, aio):
    payload = b'cached-in-threads-' * 32768
    with origin(lambda *a: response(payload)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          aio {aio}; aio_write on; sendfile on;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache zone;
            proxy_cache_key $uri; proxy_cache_valid 10m;
            proxy_buffer_size 1k; proxy_buffers 4 1k; proxy_busy_buffers_size 2k;
            proxy_temp_file_write_size 2k; add_header X-Cache $upstream_cache_status; }} }}''',
          main='thread_pool custom threads=2;',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=zone:1m use_temp_path=off;') as n:
            for cache in ['MISS', 'HIT']:
                code, h, body = n.request('/')
                assert (code, h['x-cache'], body) == (200, cache, payload)
        assert len(records) == 1


def test_post_action_keeps_original_response(tmp_path):
    with origin(lambda *a: response(b'side-effect')) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location = /main {{ post_action /finish; return 200 original; }}
          location = /finish {{ internal; proxy_pass http://127.0.0.1:{up}; }} }}''') as n:
            assert n.request('/main')[::2] == (200, b'original')
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and not records:
                assert n.request('/finish')[0] == 404
            assert [(r[0], r[1], r[3]) for r in records] == [('GET', '/finish', b'')]


@pytest.mark.parametrize('end', ['upstream', 'client', 'timeout'])
def test_upgrade_preread_and_connection_shutdown(tmp_path, end):
    got = threading.Event()
    def handle(conn):
        f, _, _, _ = read_http(conn)
        conn.sendall(b'HTTP/1.1 101 Switching Protocols\r\nConnection: upgrade\r\nUpgrade: echo\r\n\r\nWELCOME')
        assert f.read(4) == b'ping'
        conn.sendall(b'PONG')
        got.set()
        if end in ['client', 'timeout']:
            assert f.read(1) == b''
        f.close()
    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_http_version 1.1;
            proxy_read_timeout 50ms; proxy_set_header Upgrade $http_upgrade;
            proxy_set_header Connection upgrade; }} }}''') as n:
            with n.connect() as s:
                s.sendall(b'GET / HTTP/1.1\r\nHost: x\r\nConnection: upgrade\r\nUpgrade: echo\r\n\r\nping')
                f = s.makefile('rb')
                assert f.readline() == b'HTTP/1.1 101 Switching Protocols\r\n'
                while True:
                    line = f.readline()
                    if line == b'\r\n':
                        break
                    assert line
                assert f.read(11) == b'WELCOMEPONG'
                assert got.wait(5)
                if end == 'client':
                    s.shutdown(socket.SHUT_WR)
                assert f.read() == b''
                f.close()
        if end == 'timeout':
            assert 'upstream timed out' in (tmp_path / 'error.log').read_text()
