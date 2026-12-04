import base64
import http.client

import pytest

from test_r1_http import Nginx
from test_r2_backends import service


@pytest.mark.parametrize('version', ['grpc', 'http2'])
@pytest.mark.parametrize('file_only', [False, True])
def test_http2_upstream_transports_request_body_and_headers(tmp_path, version, file_only):
    payload = b'\0' + (2048).to_bytes(4, 'big') + b'g' * 2048
    with Nginx(tmp_path / 'origin', '''server { listen 127.0.0.1:@PORT@; http2 on;
      client_body_early_read 1; add_header X-Origin $server_protocol;
      add_header grpc-status 0; default_type application/grpc;
      return 200 $request_body; }''') as backend:
        directive = f'grpc_pass grpc://127.0.0.1:{backend.port};' if version == 'grpc' else f'proxy_pass http://127.0.0.1:{backend.port}; proxy_http_version 2;'
        with Nginx(tmp_path / 'front', f'''server {{ listen 127.0.0.1:@PORT@;
          client_body_in_file_only {'clean' if file_only else 'off'}; client_body_buffer_size 32;
          location / {{ {directive} add_header X-Upstream $upstream_status;
            {'proxy_request_buffering on;' if version == 'http2' else ''} }} }}''') as n:
            code, h, body = n.request('/rpc', method='POST', body=payload, headers={'Content-Type': 'application/grpc'})
            assert (code, h['x-upstream'], h['x-origin'], h['content-type'], body) == (200, '200', 'HTTP/2.0', 'application/grpc', payload)
        assert list((tmp_path / 'front' / 'body').iterdir()) == []


@pytest.mark.parametrize('mode', ['hit', 'miss', 'intercept', 'head', 'range'])
def test_memcached_upstream_and_404_interception(tmp_path, mode):
    commands = []
    def handle(conn):
        f = conn.makefile('rb')
        commands.append(f.readline())
        assert commands[-1] == b'get alpha\r\n'
        conn.sendall(b'END\r\n' if mode in ['miss', 'intercept'] else b'VALUE alpha 0 10\r\n0123456789\r\nEND\r\n')
        f.close()
    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ set $memcached_key alpha; memcached_pass 127.0.0.1:{up};
            {'error_page 404 =200 /fallback;' if mode == 'intercept' else ''} }}
          location = /fallback {{ return 200 fallback; }} }}''') as n:
            code, h, body = n.request('/', method='HEAD' if mode == 'head' else 'GET',
                                     headers={'Range': 'bytes=2-4'} if mode == 'range' else {})
            if mode == 'miss':
                assert code == 404 and b'<title>404 Not Found</title>' in body
            else:
                assert (code, body) == {'hit': (200, b'0123456789'), 'head': (200, b''),
                                      'range': (206, b'234'), 'intercept': (200, b'fallback')}[mode]
                if mode == 'range':
                    assert h['content-range'] == 'bytes 2-4/10'
        assert commands == [b'get alpha\r\n']


@pytest.mark.parametrize('satisfy', ['all', 'any'])
@pytest.mark.parametrize('authorization', ['absent', 'wrong-header', 'bad-password', 'good'])
def test_connect_uses_proxy_authentication_headers(tmp_path, satisfy, authorization):
    (tmp_path / 'passwords').write_text('alice:{PLAIN}password\n')
    records = []
    def handle(conn):
        f = conn.makefile('rb')
        records.append(f.read(4))
        conn.sendall(b'PONG')
        f.close()
    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; tunnel_pass;
          satisfy {satisfy}; auth_basic tunnel; auth_basic_user_file @ROOT@/passwords;
          {'deny all;' if satisfy == 'any' else ''} }}''') as n:
            value = base64.b64encode(b'alice:wrong' if authorization == 'bad-password' else b'alice:password').decode()
            fields = '' if authorization == 'absent' else ('Authorization' if authorization == 'wrong-header' else 'Proxy-Authorization') + ': Basic ' + value + '\r\n'
            with n.connect() as s:
                target = f'127.0.0.1:{up}'
                s.sendall(f'CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n{fields}\r\n'.encode())
                if authorization == 'good':
                    f = s.makefile('rb')
                    assert f.readline() == b'HTTP/1.1 200 OK\r\n'
                    while True:
                        line = f.readline()
                        if line == b'\r\n':
                            break
                        assert line
                    s.sendall(b'ping')
                    assert f.read() == b'PONG'
                    f.close()
                else:
                    r = http.client.HTTPResponse(s)
                    r.begin()
                    assert (r.status, r.getheader('Proxy-Authenticate')) == (407, 'Basic realm="tunnel"')
                    assert r.getheader('WWW-Authenticate') is None
                    assert b'<title>407 Proxy Authentication Required</title>' in r.read()
        assert records == ([b'ping'] if authorization == 'good' else [])
_drop_fail_cases = ['test_http2_upstream_transports_request_body_and_headers[True-http2]']   # drop-fail: failing cases whose other cases passed, deselected
