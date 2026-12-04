import contextlib
import http.client
import threading

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r2_backends import read_http, service
from test_r4_disconnects import wait_log


def test_cache_cannot_evict_nodes_held_by_active_requests(tmp_path):
    release = threading.Event()

    def handle(conn):
        f, line, headers, body = read_http(conn)
        assert release.wait(8)
        conn.sendall(response(line.split()[1]))
        f.close()

    with service(handle) as up:
        n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m; proxy_read_timeout 10s; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:16k;')
        n.conf.write_text(n.conf.read_text().replace('worker_connections 128;', 'worker_connections 2048;'))
        with n, contextlib.ExitStack() as clients:
            sockets = []
            try:
                for i in range(128):
                    sock = clients.enter_context(n.connect())
                    sock.sendall(f'GET /busy/{i} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n'.encode())
                    sockets.append(sock)
                wait_log(tmp_path / 'error.log', 'could not allocate node in cache keys zone "z"')
            finally:
                release.set()
            codes = []
            for i, sock in enumerate(sockets):
                reply = http.client.HTTPResponse(sock)
                reply.begin()
                body = reply.read()
                codes.append(reply.status)
                if reply.status == 200:
                    assert body == f'/busy/{i}'.encode()
                else:
                    assert reply.status == 500
                    assert b'<title>500 Internal Server Error</title>' in body
            assert set(codes) == {200, 500}


@pytest.mark.parametrize('line', [
    b'G', b'HTTP/1/1 200 OK', b'HTTP/1./ 200 OK',
    b'HTTP/1.1/ 200 OK', b'HTTP/1.1 /00 OK',
])
def test_lower_character_boundaries_in_upstream_status_line(tmp_path, line):
    wire = line + b'\r\nContent-Length: 4\r\n\r\nDATA'
    with origin(lambda *a: wire) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; }} }}''') as n:
            with n.connect() as sock:
                sock.sendall(b'GET / HTTP/1.0\r\n\r\n')
                with sock.makefile('rb') as f:
                    assert f.read() == wire
        assert len(records) == 1
        assert 'upstream sent no valid HTTP/1.0 header' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('headers,message', [
    ([('Transfer-Encoding', 'garbage')], 'upstream sent unknown "Transfer-Encoding": "garbage"'),
    ([('Content-Length', '4'), ('Transfer-Encoding', 'chunked')],
     'upstream sent "Content-Length" and "Transfer-Encoding" headers at the same time'),
])
def test_upstream_transfer_encoding_length_and_order_boundaries(tmp_path, headers, message):
    wire = b'HTTP/1.1 200 OK\r\n' + b''.join(f'{k}: {v}\r\n'.encode() for k, v in headers) + b'\r\nDATA'
    with origin(lambda *a: wire) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; }} }}''') as n:
            code, h, body = n.request('/')
            assert code == 502
            assert b'<title>502 Bad Gateway</title>' in body
        assert len(records) == 1
        assert message in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('rewrite', [False, True])
@pytest.mark.parametrize('refresh', ['1', '1; url=https://other.test/path'])
def test_unmatched_and_disabled_upstream_redirect_rewriting(tmp_path, rewrite, refresh):
    with origin(lambda *a: response(b'redirect', 302, [('Location', 'https://other.test/path'), ('Refresh', refresh)])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_redirect {'https://origin.test/ /local/' if rewrite else 'off'}; }} }}''') as n:
            code, h, body = n.request('/')
            assert (code, h['location'], h['refresh'], body) == (302, 'https://other.test/path', refresh, b'redirect')
        assert len(records) == 1


@pytest.mark.parametrize('rate', ['0', '1024', 'invalid'])
def test_limit_rate_variable_setter_and_body_bytes_access_log(tmp_path, rate):
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      access_log @ROOT@/access.log result;
      location / {{ set $limit_rate {rate}; return 200 "[$limit_rate]"; }} }}''',
      http="map $body_bytes_sent $bytes { default $body_bytes_sent; } log_format result '$status|$bytes|$limit_rate';") as n:
        expected = b'[0]' if rate == 'invalid' else f'[{rate}]'.encode()
        assert n.request('/')[::2] == (200, expected)
    assert (tmp_path / 'access.log').read_text() == f'200|{len(expected)}|{0 if rate == "invalid" else rate}\n'
    if rate == 'invalid':
        assert 'invalid $limit_rate "invalid"' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('absolute', [False, True])
def test_variable_password_filename_expands_with_config_prefix(tmp_path, absolute):
    (tmp_path / 'users').write_text('user:{PLAIN}secret\n')
    (tmp_path / 'protected').write_bytes(b'protected')
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; root @ROOT@;
      location / { auth_basic "realm"; auth_basic_user_file $arg_file; } }''') as n:
        filename = str(tmp_path / 'users') if absolute else 'users'
        assert n.request('/protected?file=' + filename,
                         headers={'Authorization': 'Basic dXNlcjpzZWNyZXQ='})[::2] == (200, b'protected')
        code, h, body = n.request('/protected?file=' + filename,
                                  headers={'Authorization': 'Basic dXNlcjp3cm9uZw=='})
        assert (code, h['www-authenticate']) == (401, 'Basic realm="realm"')
        assert b'<title>401 Authorization Required</title>' in body
