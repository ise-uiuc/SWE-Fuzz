import http.client
import socket
import struct
import threading

import pytest

from test_r1_http import Nginx
from test_r1_upstream import response
from test_r2_backends import service, read_http
from test_r4_disconnects import wait_log


@pytest.mark.parametrize('protocol', ['scgi', 'uwsgi'])
def test_cgi_status_103_is_a_final_header_only_response(tmp_path, protocol):
    records = []
    def handle(conn):
        with conn.makefile('rb') as reader:
            if protocol == 'scgi':
                digits = b''
                while True:
                    ch = reader.read(1)
                    assert ch
                    if ch == b':':
                        break
                    digits += ch
                params = reader.read(int(digits))
                assert reader.read(1) == b','
            else:
                _, size, _ = struct.unpack('<BHB', reader.read(4))
                params = reader.read(size)
            records.append(params)
            conn.sendall(b'Status: 103 Early Hints\r\nLink: </style>; rel=preload\r\n'
                         b'Content-Length: 5\r\n\r\nfinal')

    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          early_hints 1; location / {{ {protocol}_pass 127.0.0.1:{up};
            {protocol}_param CONTENT_LENGTH 0; {protocol}_param SCGI 1; }} }}''') as n:
            code, headers, body = n.request('/')
            assert (code, body, headers.get('link')) == (103, b'', '</style>; rel=preload')
        assert len(records) == 1


def test_reset_during_buffered_early_hints_cancels_ignored_abort_upstream(tmp_path):
    cancelled = threading.Event()
    records = []
    value = b'x' * (512 * 1024)
    def handle(conn):
        reader, line, headers, body = read_http(conn)
        records.append(line)
        conn.sendall(b'HTTP/1.1 103 Early Hints\r\nX-Hint: ' + value + b'\r\n\r\n')
        assert reader.read(1) == b''
        reader.close()
        cancelled.set()

    with service(handle) as up:
        n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@ sndbuf=4k;
          early_hints 1; access_log @ROOT@/status.log outcome;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_ignore_client_abort on;
            proxy_read_timeout 5s; proxy_buffer_size 1m;
            proxy_buffers 4 1m; proxy_busy_buffers_size 2m; }} }}''',
          http="log_format outcome '$uri|$status';")
        n.listener.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        with n:
            with n.connect() as client:
                client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024)
                client.sendall(b'GET /hints HTTP/1.1\r\nHost: x\r\n\r\n')
                with client.makefile('rb') as reader:
                    assert reader.readline() == b'HTTP/1.1 103 Early Hints\r\n'
                    client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
            assert cancelled.wait(5)
            wait_log(tmp_path / 'status.log', '/hints|500\n')
        assert records == [b'GET /hints HTTP/1.1\r\n']
    assert (tmp_path / 'status.log').read_text() == '/hints|500\n'
    assert 'while sending early hints to client' in (tmp_path / 'error.log').read_text()


def test_http2_upstream_cookie_name_followed_only_by_spaces(tmp_path):
    with Nginx(tmp_path / 'backend', '''server { listen 127.0.0.1:@PORT@; http2 on;
      add_header Set-Cookie "session   "; return 200 body; }''') as backend:
        with Nginx(tmp_path / 'front', f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{backend.port}; proxy_http_version 2;
            add_header X-Cookie "[$upstream_cookie_session]"; }} }}''') as n:
            code, headers, body = n.request('/')
            assert (code, headers['x-cookie'], headers['set-cookie'], body) == (200, '[]', 'session   ', b'body')


def test_prefix_location_children_followed_by_another_top_level_location(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      location /a { return 200 a; }
      location /a/b { return 200 ab; }
      location /a/c { return 200 ac; }
      location /b { return 200 b; }
      location /b/c { return 200 bc; }
      location /z { return 200 z; }
    }''') as n:
        for path, expected in [('/a', b'a'), ('/a/x', b'a'), ('/a/b', b'ab'),
                               ('/a/c/x', b'ac'), ('/b', b'b'), ('/b/c', b'bc'), ('/z', b'z')]:
            assert n.request(path)[::2] == (200, expected)
