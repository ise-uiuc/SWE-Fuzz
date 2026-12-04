import http.client

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('line', [
    b'HXTP/1.1 200 OK', b'HTTX/1.1 200 OK', b'HTXP/1.1 200 OK', b'HTTPX1.1 200 OK',
    b'HTTP/0.1 200 OK', b'HTTP/:.1 200 OK',
    b'HTTP/1000.1 200 OK', b'HTTP/1.: 200 OK',
    b'HTTP/1.1000 200 OK', b'HTTP/1.1 20: OK',
    b'HTTP/1.1 200X OK', b'HTTP/1.1 200 OK\rX',
])
def test_invalid_upstream_status_line_falls_back_to_http09(tmp_path, line):
    wire = line + b'\r\nContent-Length: 4\r\n\r\nDATA'
    with origin(lambda *a: wire) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; }} }}''') as n:
            with n.connect() as s:
                s.sendall(b'GET / HTTP/1.0\r\n\r\n')
                f = s.makefile('rb')
                assert f.read() == wire
                f.close()
        assert len(records) == 1
        assert 'upstream sent no valid HTTP/1.0 header' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('line,code', [
    (b'HTTP/12.34 200', 200), (b'HTTP/1.1 200', 200),
    (b'HTTP/1.1 200.1 Custom', 200), (b'HTTP/1.1  200 Custom', 200),
    (b'HTTP/1.1 599 Odd', 599),
])
@pytest.mark.parametrize('ending', [b'\n', b'\r\n'])
def test_upstream_status_line_numeric_and_iis_extensions(tmp_path, line, code, ending):
    wire = line + ending + b'Content-Length: 4' + ending + ending + b'DATA'
    with origin(lambda *a: wire) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; }} }}''') as n:
            with n.connect() as s:
                s.sendall(b'GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
                f = s.makefile('rb')
                assert f.readline() == b'HTTP/1.1 ' + line.split(b' ', 1)[1].lstrip() + b'\r\n'
                tail = f.read()
                f.close()
                assert b'Content-Length: 4\r\n' in tail
                assert tail.endswith(b'\r\n\r\nDATA')
        assert len(records) == 1


@pytest.mark.parametrize('target,expected', [
    ('..', None), ('../x', None), ('%2e%2e', None), ('%2e%2e/x', None),
    ('?', None), ('/x%00y', None), ('/a/../b', None),
    ('/a/%2e%2e/b', None), ('/a/.x', b'/a/.x|'),
    ('/a/..x', b'/a/..x|'), ('/a/%2e%2ex', b'/a/..x|'),
    ('/a/%41?x=1', b'/a/A|x=1'), ('/a/%2e?x=1', b'/a/.|x=1'),
])
def test_accel_redirect_unsafe_uri_and_escaped_segments(tmp_path, target, expected):
    with origin(lambda *a: response(b'ignored', headers=[('X-Accel-Redirect', target)])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location = /entry {{ proxy_pass http://127.0.0.1:{up}; }}
          location / {{ return 200 "$uri|$args"; }} }}''') as n:
            code, _, body = n.request('/entry')
            if expected is None:
                assert code == 404 and b'<title>404 Not Found</title>' in body
            else:
                assert (code, body) == (200, expected)
        assert len(records) == 1
        if expected is None:
            assert 'unsafe URI' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('target', [b'/a+z', b'/a\x80z', b'/a@z', b'/a%41z'])
@pytest.mark.parametrize('ending', [b'\r\n', b'\n'])
def test_http09_unusual_character_states(tmp_path, target, ending):
    expected = target.replace(b'%41', b'A')
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; return 200 $uri; }') as n:
        with n.connect() as s:
            s.sendall(b'GET ' + target + ending)
            f = s.makefile('rb')
            assert f.read() == expected
            f.close()


@pytest.mark.parametrize('separator', [b' ', b'\t'])
def test_chunk_extensions_whitespace_and_uppercase_hex(tmp_path, separator):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_body_early_read 1; return 200 $request_body; }''') as n:
        chunk = b'A' + separator + b'ignored\r\n0123456789\r\n0' + separator + b'end\r\n\r\n'
        assert n.raw(b'POST / HTTP/1.1\r\nHost: x\r\nConnection: close\r\nTransfer-Encoding: chunked\r\n\r\n' + chunk)[::2] == (200, b'0123456789')
