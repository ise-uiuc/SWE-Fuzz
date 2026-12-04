import socket

import pytest

from test_r1_http import Nginx
from test_r2_backends import service


@pytest.mark.parametrize('mode', ['dynamic', 'fixed', 'upstream'])
def test_connect_tunnel_preread_and_socket_options(tmp_path, mode):
    records = []
    def handle(conn):
        f = conn.makefile('rb')
        records.append(f.read(4))
        conn.sendall(b'PONG')
        f.close()
    with service(handle) as up:
        directive = {'dynamic': 'tunnel_pass;', 'fixed': f'tunnel_pass 127.0.0.1:{up};',
                     'upstream': 'tunnel_pass peers;'}[mode]
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          {directive} tunnel_bind 127.0.0.1; tunnel_socket_keepalive on;
          tunnel_socket_rcvbuf 4k; tunnel_socket_sndbuf 4k;
          tunnel_buffer_size 1k; tunnel_read_timeout 1s;
          add_header X-Target "$host:$request_port|$uri|$request_method";
        }}''', http=f'upstream peers {{ server 127.0.0.1:{up}; }}') as n:
            with n.connect() as s:
                target = f'127.0.0.1:{up}'
                s.sendall(f'CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\nping'.encode())
                f = s.makefile('rb')
                assert f.readline() == b'HTTP/1.1 200 OK\r\n'
                headers = []
                while True:
                    line = f.readline()
                    if line == b'\r\n':
                        break
                    assert line
                    headers.append(line)
                assert f'X-Target: {target}|/|CONNECT\r\n'.encode() in headers
                assert f.read() == b'PONG'
                f.close()
        assert records == [b'ping']


@pytest.mark.parametrize('line,fields,code', [
    ('CONNECT 127.0.0.1:1234 HTTP/1.0', '', 405),
    ('CONNECT 127.0.0.1:1234 HTTP/1.2', '', 405),
    ('CONNECT 127.0.0.1:1234 HTTP/1.1', 'Content-Length: 1\r\n', 400),
    ('CONNECT 127.0.0.1:1234 HTTP/1.1', 'Transfer-Encoding: chunked\r\n', 400),
    ('CONNECT 127.0.0.1 HTTP/1.1', '', 400),
    ('CONNECT 127.0.0.1:0 HTTP/1.1', '', 500),
    ('CONNECT [::1]:99999 HTTP/1.1', '', 400),
    ('GET / HTTP/1.1', '', 405),
])
def test_connect_validation_in_enabled_server(tmp_path, line, fields, code):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; tunnel_pass; lingering_close off; }') as n:
        status, _, body = n.raw((line + '\r\nHost: x\r\nConnection: close\r\n' + fields + '\r\n').encode())
        assert status == code
        assert f'<title>{code} '.encode() in body


def test_dynamic_upstream_group_and_bind_variable(tmp_path):
    from test_r1_upstream import origin, response
    with origin(lambda *a: response(b'bound')) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://$arg_dest; proxy_bind $arg_local;
            proxy_socket_keepalive on; proxy_socket_rcvbuf 4k; proxy_socket_sndbuf 4k; }} }}''',
          http=f'upstream peers {{ server 127.0.0.1:{up}; }}') as n:
            assert n.request('/?dest=peers&local=127.0.0.1')[::2] == (200, b'bound')
            assert n.request('/?dest=peers&local=invalid')[::2] == (200, b'bound')
        assert len(records) == 2
        assert 'invalid local address "invalid"' in (tmp_path / 'error.log').read_text()
