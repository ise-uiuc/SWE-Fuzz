import gzip
import http.client
import os
import re
import socket
import subprocess

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('method', ['PUT', 'COPY', 'MOVE', 'LOCK', 'MKCOL', 'PATCH', 'DELETE', 'UNLOCK', 'OPTIONS', 'PROPFIND', 'PROPPATCH', 'ABC', 'FOOO', 'OTHER', 'FOOBAR', 'AAAAAAA', 'AAAAAAAA', 'AAAAAAAAA', 'CUSTOM_METHOD', 'X-Y'])
def test_methods(tmp_path, method):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; return 200 "$request_method"; }') as n:
        assert n.request('/', method=method)[::2] == (200, method.encode())


@pytest.mark.parametrize('line,status', [
    (b'G3T / HTTP/1.1', 400), (b'GET * HTTP/1.1', 400),
    (b'GET  / HTTP/1.1', 200), (b'GET /  HTTP/1.1   ', 200),
    (b'GET / HTTP/1.10', 200), (b'GET / HTTP/1.1234', 400),
    (b'GET / HTTP/10.0', 505), (b'GET / HTTP/0.9', 400),
    (b'GET / HTTP/a.1', 400), (b'GET / HTTP/1.a', 400),
    (b'GET / HTTP/1x.1', 400), (b'GET / HTTP/1.1x', 400),
    (b'GET / HTTP/1.1 x', 400), (b'GET / HXTTP/1.1', 400),
    (b'GET / HTXP/1.1', 400), (b'GET / HTTX/1.1', 400),
    (b'GET / HTTPx1.1', 400), (b'GET / FTP/1.1', 400),
    (b'GET http:/host/ HTTP/1.1', 400), (b'GET http:x HTTP/1.1', 400),
    (b'GET ht@tp://host/ HTTP/1.1', 400),
    (b'GET http://host@bad/ HTTP/1.1', 400),
    (b'GET http://host:x/ HTTP/1.1', 400),
    (b'GET http://[bad%]/ HTTP/1.1', 400),
    (b'CONNECT host HTTP/1.1', 400), (b'CONNECT host:x HTTP/1.1', 400),
    (b'CONNECT host:12/x HTTP/1.1', 400), (b'CONNECT  host:12 HTTP/1.1', 405),
    (b'GET /\x7f HTTP/1.1', 400), (b'GET /a\x01 HTTP/1.1', 400),
    (b'GET /%20\x01 HTTP/1.1', 400), (b'GET / HTTP/1.1\rX', 400),
])
def test_request_line_states(tmp_path, line, status):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; keepalive_timeout 0; lingering_close off; return 200 ok; }') as n:
        actual, _, body = n.raw(line + b'\r\nHost: x\r\n\r\n')
        assert actual == status
        assert (body == b'ok') if status == 200 else f'<title>{status} '.encode() in body


@pytest.mark.parametrize('uri,expected', [
    ('http://example.com', '/|'), ('http://example.com?x=1', '/|x=1'),
    ('http://example.com:81', '/|'), ('http://example.com:81?x=1', '/|x=1'),
    ('http://[::1]/a', '/a|'), ('h1+foo-bar.x://[v1.a_~!$&\'()*+,;=]:80/a', '/a|'),
    ('/a/.', '/a/|'), ('/a/..', '/|'), ('/a/.?x=1', '/a/|x=1'),
    ('/a/..#x', '/|'), ('/a/.#x', '/a/|'), ('/a/..?x=1', '/|x=1'),
    ('/a/.x', '/a/.x|'), ('/a/..x', '/a/..x|'), ('/a/...', '/a/...|'),
    ('/a/.+b', '/a/.+b|'), ('/a/..+b', '/a/..+b|'),
    ('/a/.%41', '/a/.A|'), ('/a/..%41', '/a/..A|'),
    ('/%23/%25/%2B/%3F/%Af', '/#/%/+/?/\xaf|'),
    ('/a//?x=1#ignored', '/a/|x=1'), ('/a//+b', '/a/+b|'),
    ('/a//file.txt', '/a/file.txt|'),
])
def test_more_complex_uris(tmp_path, uri, expected):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; return 200 "$uri|$args"; }') as n:
        assert n.raw(b'GET ' + uri.encode() + b' HTTP/1.0\r\n\r\n')[::2] == (200, expected.encode('latin1'))


@pytest.mark.parametrize('uri', ['/%', '/%1', '/%1z', '/a/../..', '/a/.%z1', '/a/..%0z'])
def test_invalid_percent_and_traversal(tmp_path, uri):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; return 200 ok; }') as n:
        status, _, body = n.request(uri)
        assert status == 400 and b'<title>400 Bad Request</title>' in body


@pytest.mark.parametrize('field,status,expected', [
    (b'X:   a b   \r\n', 200, b'a b||'), (b'X:\r\n', 200, b'||'),
    (b'X\r\n', 200, b'||'), (b'X\n', 200, b'||'),
    (b'X: value\r\r\n', 200, b'value||'), (b'X-Test: ignored\r\n', 200, b'|ignored|'),
    (b'X_Test: ignored\r\n', 200, b'||'), (b'_X: ignored\r\n', 200, b'||'),
    (b'@X: ignored\r\n', 200, b'||'), (b'X@: ignored\r\n', 200, b'||'),
    (b'X: \x00\r\n', 400, None), (b'X: a \x00\r\n', 400, None),
    (b'X Y: bad\r\n', 400, None), (b' X: bad\r\n', 400, None),
    (b': bad\r\n', 400, None), (b'X: bad\rX\n', 400, None),
    (b'\rX\n', 400, None), (b'Host:\r\n', 400, None),
    (b'Host: .bad..host\r\n', 400, None),
    (b'Host: bad\x7fhost\r\n', 400, None),
])
def test_header_states(tmp_path, field, status, expected):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; keepalive_timeout 0; return 200 "$http_x|$http_x_test|$http__x"; }') as n:
        actual, _, body = n.raw(b'GET / HTTP/1.0\r\n' + field + b'\r\n')
        assert actual == status
        assert body == expected if status == 200 else b'<title>400 Bad Request</title>' in body


@pytest.mark.parametrize('op', ['-f', '!-f', '-d', '!-d', '-e', '!-e', '-x', '!-x'])
def test_script_file_operators(tmp_path, op):
    (tmp_path / 'file').write_text('plain')
    (tmp_path / 'exec').write_text('executable')
    (tmp_path / 'exec').chmod(0o700)
    (tmp_path / 'dir').mkdir()
    (tmp_path / 'link').symlink_to(tmp_path / 'file')
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      root @ROOT@; open_file_cache max=16; open_file_cache_errors on;
      location / {{ set $result no; if ({op} $request_filename) {{ set $result yes; }}
        return 200 $result; }} }}''') as n:
        for name in ['file', 'exec', 'dir', 'link', 'missing']:
            positive = {'f': name in ['file', 'exec', 'link'], 'd': name == 'dir',
                        'e': name != 'missing', 'x': name in ['exec', 'dir']}[op[-1]]
            expected = b'yes' if positive != op.startswith('!') else b'no'
            assert n.request('/' + name)[::2] == (200, expected)


def test_script_conditions_captures_and_args_assignment(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      location /if { set $x "unset"; if ($arg_v) { set $x truth; }
        if ($arg_v = abc) { set $x equal; }
        if ($arg_v != abc) { set $x "$x:ne"; }
        if ($arg_v ~* ^(A)(.*)$) { set $x "$x:$1:$2"; }
        if ($arg_v !~ ^a) { set $x "$x:no-a"; }
        return 200 "$x"; }
      location /change { set $args "new=ok"; return 200 "$args|$arg_new|$is_args"; }
      location /re { rewrite ^/re/(.*)$ /final/$1?added=1 redirect; }
      location /last { rewrite ^ /final?new=2? last; }
      location /break { rewrite ^ /final?new=3 break; return 200 "$uri|$args"; }
      location /final { return 200 "$uri|$args"; }
    }''') as n:
        for value, expected in [('', b'unset:ne:no-a'), ('0', b'unset:ne:no-a'), ('abc', b'equal:a:bc'), ('ABC', b'truth:ne:A:BC:no-a'), ('other', b'truth:ne:no-a')]:
            assert n.request('/if?v=' + value)[2] == expected
        assert n.request('/change?old=1')[2] == b'new=ok|ok|?'
        status, h, _ = n.request('/re/a%20b?old=1')
        assert status == 302
        assert h['location'] == f'http://127.0.0.1:{n.port}/final/a%20b?added=1&old=1'
        assert n.request('/last?old=1')[2] == b'/final|new=2'


@pytest.mark.parametrize('encoding,compressed', [
    ('gzip', True), ('gzip, deflate', True), ('br, GZIP', True), ('br', False), ('gz', False),
    ('xgzip, gzip', True), ('xgzip', False), ('gzipx', False), ('gzip ', True),
    ('gzip; q=0', False), ('gzip; q=0.000', False), ('gzip; q=0.001', True),
    ('gzip; Q=1.000', True), ('gzip; q=1.001', False), ('gzip; q=0.1234', False),
    ('gzip; q=2', False), ('gzip; q=x', False), ('gzip; q=0x', False),
    ('gzip; q=0.1x', False), ('gzip; z=1', False), ('gzip; q =1', False),
    ('gzip; q=', False), ('gzip;', True), ('gzip; q=1, br', True),
])
def test_gzip_negotiation(tmp_path, encoding, compressed):
    payload = b'compressible ' * 100
    (tmp_path / 'data.txt').write_bytes(payload)
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; root @ROOT@;
      gzip on; gzip_min_length 1; gzip_types text/plain; gzip_vary on;
    }''') as n:
        status, h, body = n.request('/data.txt', headers={'Accept-Encoding': encoding})
        assert status == 200
        assert h.get('content-encoding') == ('gzip' if compressed else None)
        assert (gzip.decompress(body) if compressed else body) == payload
        assert h['vary'] == 'Accept-Encoding'


@pytest.mark.parametrize('status', [201, 202, 204, 205, 207, 299, 300, 301, 302, 303, 304, 307, 308, 399, 400, 401, 402, 403, 404, 405, 406, 408, 409, 410, 411, 412, 413, 414, 415, 416, 421, 429, 494, 495, 496, 497, 500, 501, 502, 503, 504, 505, 506, 507, 599])
def test_special_status_pages(tmp_path, status):
    with Nginx(tmp_path, f'server {{ listen 127.0.0.1:@PORT@; server_tokens off; return {status}; }}') as n:
        if status == 408:
            with n.connect() as s:
                s.sendall(b'GET / HTTP/1.0\r\n\r\n')
                assert s.recv(1024) == b''
            return
        actual, h, body = n.request('/')
        assert actual == (400 if status in [494, 495, 496, 497] else status)
        assert h['server'] == 'nginx'
        if body:
            assert body.startswith(b'<html>\r\n<head><title>')
            assert body.endswith(b'<hr><center>nginx</center>\r\n</body>\r\n</html>\r\n')
            if status not in [494, 495, 496, 497]:
                assert f'<title>{status} '.encode() in body
        else:
            assert status in [201, 202, 204, 205, 207, 299, 300, 304, 399, 506, 599]
