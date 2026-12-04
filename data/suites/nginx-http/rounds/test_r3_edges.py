import http.client
import socket

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('host,expected', [
    ('UPPER~_!$&\'()*+,;=-.test:65535', 'upper~_!$&\'()*+,;=-.test'),
    ('[VA.A-._~!$&\'()*+,;=]:1234', '[va.a-._~!$&\'()*+,;=]'),
    ('[::1]:0', '[::1]'), ('host:00000', 'host'), ('host:65535', 'host'),
    ('[::1]x', None), ('[A..B]', None), ('[A%B]', None), ('[::1]:65536', None),
    ('[::1]:99999', None), ('[::1]:12x', None), ('[::1', None), ('host:65536', None),
    ('host:99999', None), ('.', None), ('host:12345x', None),
])
def test_host_validation_subdelimiters_ip_literals_and_port_limits(tmp_path, host, expected):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; return 200 $host; }') as n:
        code, _, body = n.raw(f'GET / HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n'.encode())
        if expected is None:
            assert code == 400 and b'<title>400 Bad Request</title>' in body
        else:
            assert (code, body) == (200, expected.encode())


@pytest.mark.parametrize('line,code,expected', [
    (b'GET /+x HTTP/1.1', 200, b'/+x'),
    (b'GET /\x80 HTTP/1.1', 200, b'/\x80'),
    (b'GET /a\x02 HTTP/1.1', 400, None),
    (b'GET / HTTP/11.1', 505, None),
    (b'GET / HTTP/1.1   \n', 200, b'/'),
])
def test_remaining_request_line_states(tmp_path, line, code, expected):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; return 200 $uri; }') as n:
        ending = b'' if line.endswith(b'\n') else b'\r\n'
        actual, _, body = n.raw(line + ending + b'Host: x\r\nConnection: close\r\n\r\n')
        assert actual == code
        if expected is None:
            assert f'<title>{code} '.encode() in body
        else:
            assert body == expected


@pytest.mark.parametrize('field,expected', [(b'_X: underscore\n', b'underscore'), (b'X:\n', b''),
    (b'X: value   \n', b''), (b'_X: left right  \n', b'left right')])
def test_underscored_first_header_character_and_lf_values(tmp_path, field, expected):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; underscores_in_headers on; return 200 $http__x; }') as n:
        assert n.raw(b'GET / HTTP/1.0\n' + field + b'\n')[::2] == (200, expected)


@pytest.mark.parametrize('wire,mode,record', [
    (b'G3T / HTTP/1.1\r\nHost: x\r\n\r\n', 'reply', 'G3T / HTTP/1.1|400\n'),
    (b'GET /incomplete', 'eof', 'GET /incomplete|400\n'),
    (b'\r\n\r\n', 'eof', '|400\n'),
    (b'GET / HTTP/1.', 'timeout', 'GET / HTTP/1.|408\n'),
])
def test_request_line_variable_in_error_logging(tmp_path, wire, mode, record):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_header_timeout 30ms; lingering_close off;
      access_log @ROOT@/access.log errors; return 200 ok;
    }''', http="log_format errors '$request|$status';") as n:
        with n.connect() as s:
            s.sendall(wire)
            if mode == 'reply':
                r = http.client.HTTPResponse(s)
                r.begin()
                assert r.status == 400
                assert b'<title>400 Bad Request</title>' in r.read()
            else:
                if mode == 'eof':
                    s.shutdown(socket.SHUT_WR)
                assert s.recv(1) == b''
    assert (tmp_path / 'access.log').read_text() == record


@pytest.mark.parametrize('named', ['none', 'mismatch', 'cycle'])
def test_named_location_lookup_failures_and_cycles(tmp_path, named):
    extra = '' if named == 'none' else 'location @other { return 200 wrong; }'
    if named == 'cycle':
        extra = 'location @missing { error_page 404 = @missing; return 404; }'
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; recursive_error_pages on; '
                'location / { try_files /not-present @missing; } ' + extra + ' }') as n:
        code, _, body = n.request('/')
        assert code == 500 and b'<title>500 Internal Server Error</title>' in body
    expected = 'while redirect to named location "@missing"' if named == 'cycle' else 'could not find named location "@missing"'
    assert expected in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('method', ['GET', 'HEAD'])
def test_msie_refresh_from_external_error_page(tmp_path, method):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; msie_refresh on;
      error_page 404 =301 https://example.test/error; return 404; }''') as n:
        code, h, body = n.request('/', method=method, headers={'User-Agent': 'MSIE 6.0'})
        expected = b'<html><head><meta http-equiv="Refresh" content="0; URL=https://example.test/error"></head><body></body></html>\r\n'
        assert (code, h.get('location'), h['content-length']) == (200, None, str(len(expected)))
        assert body == (b'' if method == 'HEAD' else expected)


@pytest.mark.parametrize('empty', [False, True])
@pytest.mark.parametrize('modified', ['', 'Wed, 21 Oct 2015 07:28:00 GMT', 'invalid-date'])
def test_proxy_store_default_path_empty_file_and_modification_time(tmp_path, empty, modified):
    payload = b'' if empty else b'stored'
    headers = [('Last-Modified', modified)] if modified else []
    with origin(lambda *a: response(payload, headers=headers)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; root @ROOT@/saved;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_store on;
            proxy_store_access user:rw group:r all:r; }} }}''') as n:
            assert n.request('/nested/object')[::2] == (200, payload)
        file = tmp_path / 'saved' / 'nested' / 'object'
        assert file.read_bytes() == payload
        assert file.stat().st_mode & 0o777 == 0o644
        if modified == 'Wed, 21 Oct 2015 07:28:00 GMT':
            assert file.stat().st_mtime == 1445412480
        assert len(records) == 1
