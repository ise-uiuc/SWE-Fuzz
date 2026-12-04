import gzip
import http.client

import pytest

from test_r1_http import Nginx
from test_r1_h2 import H2, frame, literal
from test_r1_upstream import origin, response
from test_r6_diagnostics import quiet


@pytest.mark.parametrize('target,expected', [
    (b'/a/./b+c', b'/a/b+c|'),
    (b'/%01', b'/\x01|'),
    (b'/%20', b'/ |'),
    (b'/a/../file.ext?value=1', b'/file.ext|value=1'),
    (b'/a/%2e/file.ext?value=1#fragment', b'/a/file.ext|value=1'),
])
def test_complex_uri_plus_control_and_extension_states(tmp_path, target, expected):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; return 200 "$uri|$args"; }') as n:
        assert n.raw(b'GET ' + target + b' HTTP/1.0\r\n\r\n')[::2] == (200, expected)


@pytest.mark.parametrize('encoding', ['xgzip gzip', 'xgzip, gzip', 'xgzip', 'xgzip gzip; q=1'])
def test_gzip_search_skips_non_token_occurrences(tmp_path, encoding):
    payload = b'compressible content ' * 128
    compressed = encoding != 'xgzip'
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      gzip on; gzip_types text/plain; gzip_min_length 1;
      return 200 "''' + payload.decode() + '''"; }''') as n:
        code, h, body = n.request('/', headers={'Accept-Encoding': encoding})
        assert (code, h.get('content-encoding')) == (200, 'gzip' if compressed else None)
        assert (gzip.decompress(body) if compressed else body) == payload


@pytest.mark.parametrize('buffering', ['on', 'off'])
def test_upstream_trailers_cross_list_parts_and_hide_configured_fields(tmp_path, buffering):
    fields = [(f'X-Trailer-{i}', str(i)) for i in range(80)]
    fields.insert(35, ('X-Hidden', 'secret'))
    trailers = b''.join(f'{key}: {value}\r\n'.encode() for key, value in fields)
    wire = (b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n'
            b'Trailer: X-Trailer-0\r\n\r\n3\r\nabc\r\n0\r\n' + trailers + b'\r\n')
    with origin(lambda *a: wire) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; http2 on;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_http_version 1.1;
            proxy_pass_trailers on; proxy_buffering {buffering};
            proxy_hide_header X-Hidden; }} }}''') as n:
            c = H2(n)
            try:
                h, body = c.request(fields=[('te', 'trailers')])
                assert (h[':status'], body) == ('200', b'abc')
                assert {f'x-trailer-{i}': h[f'x-trailer-{i}'] for i in range(80)} == {
                    f'x-trailer-{i}': str(i) for i in range(80)}
                assert 'x-hidden' not in h
            finally:
                c.close()
        assert len(records) == 1


def test_http09_empty_host_does_not_run_server_name_regex(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      server_name ~(*LIMIT_MATCH=1)^(?<name>(a*)*)$;
      access_log @ROOT@/status.log outcome; return 200 "[$name]"; }''',
      http="log_format outcome '$status';") as n:
        with n.connect() as sock:
            sock.sendall(b'GET /file\r\n')
            with sock.makefile('rb') as f:
                assert f.read() == b'[]'
    assert (tmp_path / 'status.log').read_text() == '200\n'
    assert 'pcre2_match() failed' not in (tmp_path / 'error.log').read_text()


def test_http2_missing_method_uses_request_variable_before_error_logging(tmp_path):
    with quiet(Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; http2 on;
      error_page 400 =200 /report;
      location = /report { return 200 "[$request]"; } }''')) as n:
        c = H2(n)
        try:
            c.send(frame(1, 5, 1, b'\x86\x84' + literal(':authority', 'x')))
            h, body = {}, b''
            while True:
                kind, flags, sid, payload = c.read()
                if kind == 4 and not flags & 1:
                    c.send(frame(4, 1, 0))
                if sid != 1:
                    continue
                assert kind != 3
                if kind == 1:
                    h.update(c.headers(payload))
                elif kind == 0:
                    body += payload
                if kind in (0, 1) and flags & 1:
                    break
            assert (h[':status'], body) == ('200', b'[]')
        finally:
            c.close()
    assert (tmp_path / 'error.log').read_bytes() == b''


@pytest.mark.parametrize('kind', ['failure', 'success'])
def test_content_length_variable_in_ssi_is_evaluated_after_headers(tmp_path, kind):
    page = b'A<!--# echo var="sent_http_content_length" default="missing" -->B'
    if kind == 'success':
        (tmp_path / 'page.shtml').write_bytes(page)
        content = 'root @ROOT@; ssi on; default_type text/html;'
    else:
        content = 'add_header X-Length "[$sent_http_content_length]" always; return 404;'
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; ' + content + ' }') as n:
        code, h, body = n.request('/page.shtml')
        if kind == 'success':
            assert (code, body) == (200, b'AmissingB')
            assert 'content-length' not in h
        else:
            assert (code, h['x-length']) == (404, '[' + h['content-length'] + ']')
            assert b'<title>404 Not Found</title>' in body
