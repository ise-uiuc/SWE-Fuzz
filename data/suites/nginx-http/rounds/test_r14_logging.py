import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin


@pytest.mark.parametrize('wire,status', [
    (b'bad / HTTP/1.0\r\n\r\n', 400),
    (b'GET / HTTP/10.0\r\n\r\n', 505),
    (b'GET /%xx HTTP/1.0\r\n\r\n', 400),
    (b'GET http://bad..host/ HTTP/1.0\r\n\r\n', 400),
    (b'GET / HTTP/1.1\r\nConnection: close\r\n\r\n', 400),
    (b'GET / HTTP/1.0\r\nHost: bad..host\r\n\r\n', 400),
    (b'GET / HTTP/1.0\r\nHost: a\r\nHost: b\r\n\r\n', 400),
    (b'GET / HTTP/1.0\r\nContent-Length: wrong\r\n\r\n', 400),
    (b'GET / HTTP/1.0\r\nContent-Length: 1\r\nContent-Length: 1\r\n\r\nx', 400),
    (b'GET / HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: gzip\r\n\r\n', 501),
    (b'GET / HTTP/1.0\r\nTransfer-Encoding: chunked\r\n\r\n', 400),
    (b'GET / HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\nContent-Length: 0\r\n\r\n', 400),
    (b'GET / HTTP/1.0\r\nX-Bad\x01: x\r\n\r\n', 400),
    (b'TRACE / HTTP/1.0\r\n\r\n', 405),
    (b'CONNECT localhost:80 HTTP/1.0\r\n\r\n', 405),
    (b'GET /' + b'x' * 2048 + b' HTTP/1.0\r\n\r\n', 414),
    (b'GET / HTTP/1.0\r\nX-Large: ' + b'x' * 2048 + b'\r\n\r\n', 400),
    (b'POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 17\r\n\r\n' + b'x' * 17, 413),
    (b'POST / HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\nZ\r\n', 400),
    (b'POST / HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n11\r\n' + b'x' * 17, 413),
])
def test_malformed_requests_obey_emergency_only_error_logging(tmp_path, wire, status):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      error_log @ROOT@/silent.log emerg; client_body_early_read 1;
      client_max_body_size 16; client_header_buffer_size 128;
      large_client_header_buffers 2 1k; lingering_close off;
      return 200 "$request_body"; }''') as n:
        code, fields, body = n.raw(wire)
        assert code == status
        title = {
            400: ('Request Header Or Cookie Too Large' if b'X-Large:' in wire else 'Bad Request'),
            405: 'Not Allowed', 413: 'Request Entity Too Large',
            414: 'Request-URI Too Large', 501: 'Not Implemented',
            505: 'HTTP Version Not Supported',
        }[status]
        assert f'<title>{status} {title}</title>'.encode() in body
        assert fields['connection'] == 'close'
    assert (tmp_path / 'silent.log').read_bytes() == b''


@pytest.mark.parametrize('fields', [
    b'Content-Length: wrong\r\n',
    b'Content-Length: 0\r\nContent-Length: 0\r\n',
    b'Transfer-Encoding: gzip\r\n',
    b'Transfer-Encoding: chunked\r\nTransfer-Encoding: chunked\r\n',
    b'Content-Length: 0\r\nTransfer-Encoding: chunked\r\n',
    b'Transfer-Encoding: chunked\r\nContent-Length: 0\r\n',
    b'Server: a\r\nServer: b\r\n',
    b'Date: a\r\nDate: b\r\n',
    b'Last-Modified: a\r\nLast-Modified: b\r\n',
    b'Bad Header: value\r\n',
    b'X-Large: ' + b'x' * 2048 + b'\r\n',
])
def test_invalid_upstream_headers_obey_emergency_only_error_logging(tmp_path, fields):
    wire = b'HTTP/1.1 200 OK\r\n' + fields + b'\r\nbody'
    with origin(lambda *args: wire) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          error_log @ROOT@/silent.log emerg;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffer_size 1k;
            proxy_pass_header Server; proxy_pass_header Date;
            proxy_buffers 4 1k; proxy_busy_buffers_size 2k; }} }}''') as n:
            code, headers, body = n.request('/')
            if fields.startswith((b'Server:', b'Date:', b'Last-Modified:')):
                name = fields.split(b':', 1)[0].decode().lower()
                assert (code, headers[name], body) == (200, 'a', b'body')
            else:
                assert code == 502
                assert b'<title>502 Bad Gateway</title>' in body
        assert len(records) == 1
    assert (tmp_path / 'silent.log').read_bytes() == b''


@pytest.mark.parametrize('setting', [
    'rewrite ^ /loop last;',
    'error_page 404 = @absent; return 404;',
    'error_page 404 = /loop; recursive_error_pages on; return 404;',
    'alias @ROOT@/; rewrite ^ /short break;',
])
def test_routing_errors_obey_emergency_only_error_logging(tmp_path, setting):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      error_log @ROOT@/silent.log emerg;
      location = /loop { ''' + setting + ''' } }''') as n:
        code, _, body = n.request('/loop')
        assert code == 500
        assert b'<title>500 Internal Server Error</title>' in body
    assert (tmp_path / 'silent.log').read_bytes() == b''
