import pytest

from test_r1_http import Nginx
from test_r1_h2 import H2
from test_r1_upstream import origin, response


@pytest.mark.parametrize('target', ['/next', 'https://example.test/next'])
def test_sent_location_variable_reads_core_redirect_header(tmp_path, target):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      add_header X-Location "[$sent_http_location]";
      return 302 "''' + target + '''"; }''') as n:
        code, headers, body = n.request('/')
        assert (code, headers['x-location'], headers['location']) == (
            302, '[' + target + ']', f'http://127.0.0.1:{n.port}/next' if target == '/next' else target)
        assert b'<title>302 Found</title>' in body


@pytest.mark.parametrize('value,expected', [
    ('session', b'[]'), ('session wrong', b'[]'),
    ('session   =   chosen; Path=/', b'[chosen]'), ('session =', b'[]'),
])
def test_upstream_cookie_variable_skips_invalid_and_spaced_assignments(tmp_path, value, expected):
    with origin(lambda *a: response(b'body', headers=[('Set-Cookie', value)])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up};
            add_header X-Cookie "[$upstream_cookie_session]"; }} }}''') as n:
            code, headers, body = n.request('/')
            assert (code, headers['x-cookie'].encode(), headers['set-cookie'], body) == (200, expected, value, b'body')
        assert len(records) == 1


@pytest.mark.parametrize('directive,expected', [('return 503 custom;', b'custom'),
                                                ('return 503 "$arg_body";', b'')])
def test_error_status_with_explicit_literal_or_empty_complex_body(tmp_path, directive, expected):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; ' + directive + ' }') as n:
        code, headers, body = n.request('/')
        assert (code, headers['content-length'], body) == (503, str(len(expected)), expected)


@pytest.mark.parametrize('value', ['{', 'az{=1', 'a0Z=1', 'x=*', 'u=1; p=1, i'])
def test_priority_key_upper_bound_and_star_token(tmp_path, value):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; http2 on;
      return 200 "$http_priority"; }''') as n:
        client = H2(n)
        try:
            headers, body = client.request(fields=[('priority', value)])
            assert (headers[':status'], body) == ('200', value.encode())
        finally:
            client.close()


@pytest.mark.parametrize('protocol', ['scgi', 'uwsgi'])
def test_numeric_variable_upstream_requires_an_explicit_port(tmp_path, protocol):
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      location / {{ {protocol}_pass $arg_target; }} }}''') as n:
        code, _, body = n.request('/?target=127.0.0.1')
        assert code == 500
        assert b'<title>500 Internal Server Error</title>' in body
    assert 'no port in upstream "127.0.0.1"' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('h2', [False, True])
def test_expect_continue_is_ignored_for_http10_and_http2(tmp_path, h2):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; http2 on;
      client_body_early_read 1; return 200 "$request_body"; }''') as n:
        if h2:
            client = H2(n)
            try:
                headers, body = client.request(body=b'data', fields=[('expect', '100-continue')])
                assert (headers[':status'], body) == ('200', b'data')
            finally:
                client.close()
        else:
            assert n.raw(b'POST / HTTP/1.0\r\nContent-Length: 4\r\nExpect: 100-continue\r\n\r\ndata')[::2] == (200, b'data')
