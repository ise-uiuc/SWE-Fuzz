import pytest

from test_r1_http import Nginx
from test_r1_h2 import H2
from test_r1_upstream import origin


@pytest.mark.parametrize('line', [
    b'GET /\x01 HTTP/1.1', b'GET /a\x01 HTTP/1.1',
    b'GET / HTTP/1x.0',
])
def test_request_line_rejects_controls_and_invalid_major_digit(tmp_path, line):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      lingering_close off; return 200 unexpected; }''') as n:
        code, _, body = n.raw(line + b'\r\nHost: x\r\nConnection: close\r\n\r\n')
        assert code == 400
        assert b'<title>400 Bad Request</title>' in body


@pytest.mark.parametrize('status', [201, 202, 301, 400])
def test_header_filter_preserves_explicit_last_modified_on_other_statuses(tmp_path, status):
    date = 'Wed, 21 Oct 2015 07:28:00 GMT'
    wire = (f'HTTP/1.1 {status} Custom\r\nLast-Modified: {date}\r\n'
            'Content-Length: 4\r\nConnection: close\r\n\r\nbody').encode()
    with origin(lambda *args: wire) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; }} }}''') as n:
            code, fields, body = n.request('/')
            assert (code, fields['last-modified'], body) == (status, date, b'body')
        assert len(records) == 1


@pytest.mark.parametrize('value', ['x=:{:', 'x={', 'x=~', 'x=:~:', 'x=:/:', 'x=:0/:'])
def test_priority_rejects_upper_ascii_boundaries_without_rejecting_request(tmp_path, value):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; http2 on;
      return 200 "$http_priority"; }''') as n:
        client = H2(n)
        try:
            headers, body = client.request(fields=[('priority', value)])
            assert (headers[':status'], body) == ('200', value.encode())
        finally:
            client.close()


@pytest.mark.parametrize('prefix', [b'7ffffffffffffff7', b'7ffffffffffffff8', b'7fffffffffffffff'])
def test_chunk_length_cannot_overflow_framing_overhead(tmp_path, prefix):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_max_body_size 0; client_body_early_read 1;
      lingering_close off; client_body_timeout 30ms;
      return 200 "$request_body"; }''') as n:
        code, _, body = n.raw(b'POST / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n'
                             b'Transfer-Encoding: chunked\r\n\r\n' + prefix)
        assert code == 400
        assert b'<title>400 Bad Request</title>' in body
