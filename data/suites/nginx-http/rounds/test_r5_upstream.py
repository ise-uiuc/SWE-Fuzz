import gzip
import socket
import struct
import threading

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r2_backends import service, read_http
from test_r4_disconnects import wait_log


@pytest.mark.parametrize('ignore_abort', ['on', 'off'])
def test_early_hints_resume_after_socket_backpressure(tmp_path, ignore_abort):
    release = threading.Event()
    entered = threading.Event()
    records = []
    fields = [f'X-Hint-{i}: '.encode() + b'h' * 512 + b'\r\n' for i in range(512)]
    hints = b'HTTP/1.1 103 Early Hints\r\n' + b''.join(fields) + b'\r\n'

    def handle(conn):
        f, line, headers, body = read_http(conn)
        records.append(line)
        conn.sendall(hints)
        entered.set()
        assert release.wait(5)
        conn.sendall(response(b'complete'))
        f.close()

    with service(handle) as up:
        n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@ sndbuf=4k;
          early_hints 1;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_buffer_size 1m; proxy_buffers 4 1m; proxy_busy_buffers_size 2m;
            proxy_ignore_client_abort {ignore_abort}; }}
          location = /barrier {{ return 200 barrier; }} }}''')
        n.listener.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        with n:
            try:
                with n.connect() as s:
                    s.sendall(b'GET /hints HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
                    assert entered.wait(5)
                    assert n.request('/barrier')[::2] == (200, b'barrier')
                    f = s.makefile('rb')
                    assert f.readline() == b'HTTP/1.1 103 Early Hints\r\n'
                    assert [f.readline() for _ in fields] == fields
                    assert f.readline() == b'\r\n'
                    # The complete interim response is the synchronization
                    # point for releasing the origin's final response.
                    release.set()
                    assert f.readline() == b'HTTP/1.1 200 OK\r\n'
                    final_headers = []
                    while True:
                        line = f.readline()
                        if line == b'\r\n':
                            break
                        assert line
                        final_headers.append(line)
                    assert b'Content-Length: 8\r\n' in final_headers
                    assert f.read() == b'complete'
                    f.close()
            finally:
                release.set()
        assert records == [b'GET /hints HTTP/1.1\r\n']


def test_post_action_early_hints_do_not_add_a_second_response(tmp_path):
    completed = threading.Event()

    def reply(*args):
        completed.set()
        return b'HTTP/1.1 103 Early Hints\r\nLink: </style>; rel=preload\r\n\r\n' + response(b'ignored')

    with origin(reply) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; early_hints 1;
          location = /main {{ post_action /finish; return 200 original; }}
          location = /finish {{ internal; proxy_pass http://127.0.0.1:{up}; }} }}''') as n:
            with n.connect() as s:
                s.sendall(b'GET /main HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
                f = s.makefile('rb')
                assert f.readline() == b'HTTP/1.1 200 OK\r\n'
                while True:
                    line = f.readline()
                    if line == b'\r\n':
                        break
                    assert line
                assert f.read() == b'original'
                f.close()
            assert completed.wait(5)
        assert [(r[0], r[1]) for r in records] == [('GET', '/finish')]


@pytest.mark.parametrize('policy,control,compressed', [
    ('no-cache', 'n', False), ('no-cache', 'no-cache ', True),
    ('no-cache', 'no-cacheX,no-cache', True), ('no-cache', 'no-cache=1', False),
    ('no-cache', 'no-cache , public', True),
    ('no-cache', 'public, no-cache\t', False),
    ('private', 'privateX, private ', True),
    ('private', 'private=foo', False),
    ('no-store', 'no-storeX, no-store ', True),
    ('no-store', 'no-store=foo', False),
    ('auth', 'no-cache, no-store, private', False),
])
def test_gzip_cache_control_directive_boundaries(tmp_path, policy, control, compressed):
    payload = b'compressible text ' * 256
    with origin(lambda *a: response(payload, headers=[('Cache-Control', control)])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          gzip on; gzip_types *; gzip_min_length 1; gzip_proxied {policy};
          location / {{ proxy_pass http://127.0.0.1:{up}; }} }}''') as n:
            code, h, body = n.request('/', headers={'Via': '1.1 proxy', 'Accept-Encoding': 'gzip'})
            assert (code, h.get('content-encoding')) == (200, 'gzip' if compressed else None)
            assert (gzip.decompress(body) if compressed else body) == payload
        assert len(records) == 1


@pytest.mark.parametrize('encoding,version', [(None, b'1.1'), ('', b'1.1'), ('gzip', b'1.0')])
def test_gzip_requires_encoding_and_allowed_http_version(tmp_path, encoding, version):
    payload = b'compressible text ' * 256
    (tmp_path / 'data').write_bytes(payload)
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; root @ROOT@;
      gzip on; gzip_types *; gzip_min_length 1; gzip_http_version 1.1; }''') as n:
        field = b'' if encoding is None else b'Accept-Encoding: ' + encoding.encode() + b'\r\n'
        code, h, body = n.raw(b'GET /data HTTP/' + version + b'\r\nHost: x\r\nConnection: close\r\n' + field + b'\r\n')
        assert (code, h.get('content-encoding'), body) == (200, None, payload)


def test_reset_while_large_early_hints_are_buffered(tmp_path):
    cancelled = threading.Event()
    records = []
    hints = b'HTTP/1.1 103 Early Hints\r\nX-Large: ' + b'x' * (512 * 1024) + b'\r\n\r\n'

    def handle(conn):
        f, line, headers, body = read_http(conn)
        records.append(line)
        conn.sendall(hints)
        assert f.read(1) == b''
        f.close()
        cancelled.set()

    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@ sndbuf=4k;
          early_hints 1; access_log @ROOT@/status.log outcome;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_ignore_client_abort on; proxy_buffer_size 1m;
            proxy_buffers 4 1m; proxy_busy_buffers_size 2m; }} }}''',
          http="log_format outcome '$status';") as n:
            with n.connect() as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
                s.sendall(b'GET /hints HTTP/1.1\r\nHost: x\r\n\r\n')
                header = bytearray()
                while not header.endswith(b'\r\n'):
                    header += s.recv(1)
                assert bytes(header) == b'HTTP/1.1 103 Early Hints\r\n'
                s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
            assert cancelled.wait(5)
            wait_log(tmp_path / 'status.log', '500\n')
        assert (tmp_path / 'status.log').read_text() == '500\n'
        assert records == [b'GET /hints HTTP/1.1\r\n']


@pytest.mark.parametrize('content_type', [
    'text/plain;', 'text/plain; ', 'text/plain; parameter=x',
    'text/plain; charset="utf-8"', 'text/plain; charset=',
    'text/plain; charset="', 'text/plain; charset=utf-8"',
])
def test_upstream_content_type_parameter_boundaries(tmp_path, content_type):
    with origin(lambda *a: response(b'typed', headers=[('Content-Type', content_type)])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; }} }}''') as n:
            code, h, body = n.request('/')
            assert (code, h['content-type'], body) == (200, content_type.rstrip(' '), b'typed')
        assert len(records) == 1
