import http.client

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('target,expected', [
    (b'/#fragment', b'/|'), (b'/a/#fragment', b'/a/|'),
    (b'/"a', b'/"a|'), (b'/a"b', b'/a"b|'),
    (b'/%41"b', b'/A"b|'), (b'/a/."b', b'/a/."b|'),
    (b'/a/.."b', b'/a/.."b|'),
])
def test_uri_quotes_and_fragments_in_parser_states(tmp_path, target, expected):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; return 200 "$uri|$args"; }') as n:
        assert n.raw(b'GET ' + target + b' HTTP/1.0\r\n\r\n')[::2] == (200, expected)


@pytest.mark.parametrize('line', [
    b'GET { HTTP/1.1', b'GET h{://x/ HTTP/1.1', b'GET http://{/ HTTP/1.1',
    b'GET http://x:{/ HTTP/1.1', b'GET / HTTP/1/.1',
    b'GET / HTTP/1.:', b'GET / HTTP/1.1/',
    b'GET /\x1f HTTP/1.1', b'GET /a\x7f HTTP/1.1',
    b'GET /%41\x7f HTTP/1.1', b'\x7f / HTTP/1.1',
])
def test_request_line_character_boundaries(tmp_path, line):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      lingering_close off; return 200 accepted; }''') as n:
        code, _, body = n.raw(line + b'\r\nHost: x\r\nConnection: close\r\n\r\n')
        assert code == 400
        assert b'<title>400 Bad Request</title>' in body


@pytest.mark.parametrize('method', [
    'XROPPATCH', 'PXOPPATCH', 'PRXPPATCH', 'PROXPATCH',
    'PROPXATCH', 'PROPPXTCH', 'PROPPAXCH', 'PROPPATXH',
])
def test_unknown_methods_near_proppatch(tmp_path, method):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; return 200 $request_method; }') as n:
        assert n.request('/', method=method)[::2] == (200, method.encode())


@pytest.mark.parametrize('field', [b'\x7fX: a', b'X\x7f: a', b'HTTP/1.1: a'])
def test_invalid_header_character_boundaries(tmp_path, field):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; return 200 accepted; }') as n:
        code, _, body = n.raw(b'GET / HTTP/1.0\r\n' + field + b'\r\n\r\n')
        if field.startswith(b'HTTP'):
            assert (code, body) == (200, b'accepted')
        else:
            assert code == 400 and b'<title>400 Bad Request</title>' in body


@pytest.mark.parametrize('cookie,expected', [
    ('i', b'[]'), ('id', b'[]'), ('id ', b'[]'), ('id; id=found', b'[]'),
    ('idX=bad; id=found', b'[found]'), ('id = value', b'[value]'),
    ('id=   value', b'[value]'), ('id =', b'[]'),
    ('id x; other=bad; id=found', b'[found]'),
    ('other=1;   ID  =  found; rest=2', b'[found]'),
    ('id=left,right; id=second', b'[left,right]'),
])
def test_cookie_name_delimiter_and_whitespace(tmp_path, cookie, expected):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; return 200 "[$cookie_id]"; }') as n:
        assert n.request('/', headers={'Cookie': cookie})[::2] == (200, expected)


@pytest.mark.parametrize('target,expected', [
    ('/a/..', None), ('/a/%2e%2e', None), ('/%2e%2e', None),
    ('/%2e%2e/', None), ('/a/%2e%2e/', None),
    ('/a/%2e.', None), ('/a/.%2e', None),
    ('/a/./b', b'/a/./b|'), ('/a/.', b'/a/.|'),
    ('/a/b', b'/a/b|'), ('/a/%41/b', b'/a/A/b|'),
    ('/a/b.c', b'/a/b.c|'), ('/a/.%41', b'/a/.A|'),
    ('/a/%2e%2ex/y', b'/a/..x/y|'),
])
def test_internal_redirect_terminal_dot_segments(tmp_path, target, expected):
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


@pytest.mark.parametrize('header_timeout', [0, 12])
def test_sent_keepalive_variable_uses_configured_header(tmp_path, header_timeout):
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      keepalive_timeout 1s {header_timeout}s;
      add_header X-Keep $sent_http_keep_alive;
      add_header X-Connection $sent_http_connection;
      access_log @ROOT@/access.log values; return 200 done; }}''',
      http="log_format values '$sent_http_keep_alive|$sent_http_connection';") as n:
        with n.connect() as s:
            s.sendall(b'GET / HTTP/1.1\r\nHost: x\r\n\r\n')
            r = http.client.HTTPResponse(s)
            r.begin()
            expected = 'timeout=12' if header_timeout else None
            assert (r.status, r.getheader('Keep-Alive'), r.read()) == (200, expected, b'done')
            assert r.getheader('X-Keep') == expected
            assert r.getheader('X-Connection') == 'keep-alive'
        assert n.raw(b'GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')[::2] == (200, b'done')
    assert (tmp_path / 'access.log').read_text() == (
        ('timeout=12' if header_timeout else '-') + '|keep-alive\n-|close\n')
