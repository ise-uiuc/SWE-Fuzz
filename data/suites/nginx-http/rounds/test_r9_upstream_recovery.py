import hashlib
import socket
import struct

import pytest

from test_r1_http import Nginx
from test_r1_h2 import H2
from test_r1_upstream import origin, response
from test_r2_backends import service


def test_reset_of_reused_upstream_connection_retries_single_peer(tmp_path):
    records = []

    def request(reader):
        line = reader.readline()
        assert line
        headers = []
        while True:
            field = reader.readline()
            if field == b'\r\n':
                break
            assert field
            headers.append(field)
        records.append(line)
        return line

    def handle(conn):
        with conn.makefile('rb') as reader:
            if not records:
                assert request(reader) == b'GET /warm HTTP/1.1\r\n'
                conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 4\r\nConnection: keep-alive\r\n\r\nwarm')
                assert request(reader) == b'GET /retry HTTP/1.1\r\n'
                conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
            else:
                assert request(reader) == b'GET /retry HTTP/1.1\r\n'
                conn.sendall(response(b'recovered'))

    with service(handle) as up:
        with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
          location / { proxy_pass http://peers; proxy_http_version 1.1;
            proxy_set_header Connection ""; add_header X-Status $upstream_status; } }''',
          http=f'upstream peers {{ server 127.0.0.1:{up}; keepalive 1; }}') as n:
            assert n.request('/warm')[::2] == (200, b'warm')
            code, h, body = n.request('/retry')
            assert (code, h['x-status'], body) == (200, '502, 200', b'recovered')
    assert records == [b'GET /warm HTTP/1.1\r\n', b'GET /retry HTTP/1.1\r\n', b'GET /retry HTTP/1.1\r\n']


@pytest.mark.parametrize('outcome', ['revalidate', 'stale_status', 'stale_error'])
def test_cached_internal_redirect_finishes_stale_and_revalidated_requests(tmp_path, outcome):
    phase = [False]

    def reply(*args):
        if not phase[0]:
            return response(b'original', headers=[('ETag', '"tag"'), ('X-Reserved', 'x' * 100)])
        if outcome == 'revalidate':
            return response(b'', 304)
        if outcome == 'stale_status':
            return response(b'failure', 503)
        return b''

    with origin(reply) as (up, records):
        def server():
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location = /entry {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
                proxy_cache_key $uri; proxy_cache_valid 10m;
                proxy_cache_revalidate on; proxy_cache_use_stale error http_503; }}
              location = /target {{ return 200 redirected; }} }}''',
              http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')
        with server() as n:
            assert n.request('/entry')[::2] == (200, b'original')
        file = tmp_path / 'cache' / hashlib.md5(b'/entry').hexdigest()
        data = bytearray(file.read_bytes())
        struct.pack_into('@l', data, struct.calcsize('@N'), 1)
        start, end = struct.unpack_from('@HH', data, 54)
        header = b'HTTP/1.1 200 OK\r\nX-Accel-Redirect: /target\r\n\r\n'
        assert len(header) < end - start
        data[start:end] = header + b'x' * (end - start - len(header))
        file.write_bytes(data)
        phase[0] = True
        with server() as n:
            assert n.request('/entry')[::2] == (200, b'redirected')
        assert len(records) == 2
        assert records[1][2]['if-none-match'] == '"tag"'


@pytest.mark.parametrize('path,status,expected', [(b'/ ', 400, None),
    (b'/a ', 400, None), (b'/a;:b', 200, b'/a;:b')])
def test_h2_uri_parser_default_character_paths(tmp_path, path, status, expected):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; http2 on;
      return 200 $uri; }''') as n:
        c = H2(n)
        try:
            headers, body = c.request(path=path)
            assert headers[':status'] == str(status)
            if status == 200:
                assert body == expected
            else:
                assert b'<title>400 Bad Request</title>' in body
        finally:
            c.close()
