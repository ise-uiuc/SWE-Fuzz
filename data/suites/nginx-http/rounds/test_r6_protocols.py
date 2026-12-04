import http.client

import pytest

from test_r1_http import Nginx
from test_r1_h2 import H2
from test_r1_upstream import origin, response


@pytest.mark.parametrize('h2', [False, True])
def test_proxy_connection_header_is_forbidden_in_http2(tmp_path, h2):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; http2 on;
      return 200 "$http_proxy_connection"; }''') as n:
        if h2:
            c = H2(n)
            try:
                h, body = c.request(fields=[('proxy-connection', 'keep-alive')])
                assert h[':status'] == '400'
                assert b'<title>400 Bad Request</title>' in body
            finally:
                c.close()
        else:
            assert n.request('/', headers={'Proxy-Connection': 'keep-alive'})[::2] == (200, b'keep-alive')
    if h2:
        assert 'client sent "Proxy-Connection" header' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('priority', ['u=2', 'i', 'i=?0', 'u=9', 'x=1', 'u=?1, i=1', 'u=', 'i=?2'])
@pytest.mark.parametrize('subrequest', [False, True])
def test_http2_upstream_priority_hints(tmp_path, priority, subrequest):
    (tmp_path / 'page.shtml').write_text('before<!--# include virtual="/piece" -->after')
    with origin(lambda *a: response(b'piece', headers=[('Priority', priority)])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; http2 on; root @ROOT@;
          location = /page.shtml {{ ssi on; default_type text/html; }}
          location = /piece {{ proxy_pass http://127.0.0.1:{up}; }} }}''') as n:
            c = H2(n)
            try:
                h, body = c.request(path='/page.shtml' if subrequest else '/piece',
                                    fields=[('priority', 'u=7, i=?1')], compressed=True)
                assert (h[':status'], body) == ('200', b'beforepieceafter' if subrequest else b'piece')
                assert h.get('priority') == (None if subrequest else priority)
            finally:
                c.close()
        assert [r[1] for r in records] == ['/piece']


@pytest.mark.parametrize('reuse', [False, True])
@pytest.mark.parametrize('padding', [600, 1800])
def test_pipelined_header_reuses_or_exceeds_large_buffer(tmp_path, reuse, padding):
    with origin(lambda m, u, h, b: response(b)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          client_header_buffer_size 256; large_client_header_buffers 4 1k;
          client_body_buffer_size 8k; lingering_timeout 50ms;
          location = /warm {{ return 200 warm; }}
          location = /body {{ proxy_pass http://127.0.0.1:{up}; }}
          location = /next {{ return 200 next; }} }}''') as n:
            with n.connect() as sock:
                body_headers = b'POST /body HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\nExpect: 100-continue\r\n\r\n'
                if reuse:
                    sock.sendall(b'GET /warm HTTP/1.1\r\nHost: x\r\nX-Pad: ' + b'w' * 700
                                 + b'\r\nX-Pad2: ' + b'w' * 700 + b'\r\n\r\n' + body_headers)
                else:
                    sock.sendall(body_headers)
                with sock.makefile('rb') as f:
                    if reuse:
                        assert f.readline() == b'HTTP/1.1 200 OK\r\n'
                        headers = []
                        while True:
                            line = f.readline()
                            if line == b'\r\n':
                                break
                            assert line
                            headers.append(line)
                        assert b'Content-Length: 4\r\n' in headers
                        assert f.read(4) == b'warm'
                    assert f.readline() == b'HTTP/1.1 100 Continue\r\n'
                    assert f.readline() == b'\r\n'
                sock.sendall(b'3\r\nabc\r\n0\r\n\r\nGET /next HTTP/1.1\r\nHost: x\r\nConnection: close\r\nX-Pad: '
                             + b'x' * padding + b'\r\n\r\n')
                with sock.makefile('rb') as f:
                    for code, expected in [(200, b'abc'), (200 if padding <= 1024 else 400, b'next')]:
                        reason = b'OK' if code == 200 else b'Bad Request'
                        assert f.readline() == b'HTTP/1.1 ' + str(code).encode() + b' ' + reason + b'\r\n'
                        headers = {}
                        while True:
                            line = f.readline()
                            if line == b'\r\n':
                                break
                            assert line
                            key, value = line.split(b':', 1)
                            headers[key.lower()] = value.strip()
                        body = f.read(int(headers[b'content-length']))
                        if code == 200:
                            assert body == expected
                        else:
                            assert b'<title>400 Request Header Or Cookie Too Large</title>' in body
        assert len(records) == 1
        if padding > 1024:
            assert 'client sent too long header line: "X-Pad:' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('buffering', ['on', 'off'])
def test_head_accel_redirect_preserves_head_method(tmp_path, buffering):
    with origin(lambda *a: response(b'ignored', headers=[('X-Accel-Redirect', '/target')])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location = /entry {{ proxy_pass http://127.0.0.1:{up}; proxy_buffering {buffering}; }}
          location = /target {{ return 200 target; }} }}''') as n:
            code, h, body = n.request('/entry', method='HEAD')
            assert (code, h['content-length'], body) == (200, '6', b'')
        assert [(r[0], r[1]) for r in records] == [('HEAD', '/entry')]


def test_unbuffered_head_finishes_without_upstream_body(tmp_path):
    with origin(lambda *a: response(b'ignored')) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffering off; }} }}''') as n:
            code, h, body = n.request('/', method='HEAD')
            assert (code, h['content-length'], body) == (200, '7', b'')
        assert [(r[0], r[1]) for r in records] == [('HEAD', '/')]
