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
