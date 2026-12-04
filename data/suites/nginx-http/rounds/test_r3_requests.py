import http.client
import socket

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('buffer_size', [8, 12, 20, 28, 36, 48, 64, 128])
def test_absolute_request_line_pointer_relocation(tmp_path, buffer_size):
    target = 'http://UPPER.Host:1234/path.ext?q=' + 'x' * 160
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      client_header_buffer_size {buffer_size}; large_client_header_buffers 4 1k;
      return 200 "$host|$uri|$args|$server_protocol|$request_method"; }}''') as n:
        wire = f'GET {target} HTTP/1.1\r\nHost: ignored.test\r\nConnection: close\r\n\r\n'.encode()
        assert n.raw(wire)[::2] == (200, b'upper.host|/path.ext|q=' + b'x' * 160 + b'|HTTP/1.1|GET')


@pytest.mark.parametrize('http09', [False, True])
def test_request_end_at_small_buffer_boundary(tmp_path, http09):
    protocol = b'' if http09 else b' HTTP/1.1'
    prefix = b'GET http://HOST/a.ext?q='
    line = prefix + b'z' * (127 - len(prefix) - len(protocol)) + protocol + b'\r'
    assert len(line) == 128
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_header_buffer_size 128; large_client_header_buffers 4 1k;
      return 200 "$uri|$args"; }''') as n:
        expected = b'/a.ext|q=' + b'z' * (127 - len(prefix) - len(protocol))
        if http09:
            with n.connect() as s:
                s.sendall(line + b'\n')
                f = s.makefile('rb')
                assert f.read() == expected
                f.close()
        else:
            assert n.raw(line + b'\nHost: x\r\nConnection: close\r\n\r\n')[::2] == (200, expected)


def test_blank_line_buffer_recycling_and_large_header_pipeline(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_header_buffer_size 64; large_client_header_buffers 4 1k;
      return 200 "$uri|$connection_requests|$http_x_long"; }''') as n:
        assert n.raw(b'\r\n' * 256 + b'GET / HTTP/1.0\r\n\r\n')[::2] == (200, b'/|1|')
        with n.connect() as s:
            long = b'v' * 800
            first = b'GET /one HTTP/1.1\r\nHost: x\r\nX-Long: ' + long + b'\r\nX-Other: ' + long + b'\r\n\r\n'
            s.sendall(first + b'GET /two HTTP/1.1\r\nHost: x\r\nX-Long: second\r\nConnection: close\r\n\r\n')
            f = s.makefile('rb')
            wire = f.read()
            f.close()
            assert wire.count(b'HTTP/1.1 200 OK\r\n') == 2
            assert b'\r\n\r\n/one|1|' + long in wire
            assert wire.endswith(b'\r\n\r\n/two|2|second')


@pytest.mark.parametrize('unbuffered', [False, True])
@pytest.mark.parametrize('kind', ['absent', 'length', 'chunked'])
def test_content_length_variable_before_and_after_body_read(tmp_path, unbuffered, kind):
    payload = b'body' if kind != 'absent' else b''
    with origin(lambda m, u, h, b: response(b)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ set $before "[$content_length]";
            proxy_pass http://127.0.0.1:{up}; proxy_http_version 1.1;
            proxy_request_buffering {'off' if unbuffered else 'on'};
            proxy_set_header X-Before $before; proxy_set_header X-Now "[$content_length]";
            add_header X-Before $before; add_header X-After "[$content_length]";
          }} }}''') as n:
            fields = b''
            body = b''
            if kind == 'length':
                fields = b'Content-Length: 4\r\n'
                body = payload
            elif kind == 'chunked':
                fields = b'Transfer-Encoding: chunked\r\n'
                body = b'4\r\nbody\r\n0\r\n\r\n'
            code, h, result = n.raw(b'POST / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n' + fields + b'\r\n' + body)
            assert (code, result, h['x-before']) == (200, payload, '[4]' if kind == 'length' else '[]')
            assert h['x-after'] == ('[]' if kind == 'absent' else '[4]')
        assert len(records) == 1 and records[0][3] == payload
        assert records[0][2]['x-before'] == ('[4]' if kind == 'length' else '[]')
        assert records[0][2]['x-now'] == ('[]' if kind == 'absent' else '[4]')


@pytest.mark.parametrize('mode', ['timeout', 'invalid', 'complete', 'partial_eof'])
def test_discarded_body_events_after_response(tmp_path, mode):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      lingering_close on; lingering_timeout 50ms; lingering_time 1s;
      return 200 discarded; }''') as n:
        with n.connect() as s:
            s.sendall(b'POST / HTTP/1.1\r\nHost: x\r\nConnection: close\r\nTransfer-Encoding: chunked\r\n\r\n')
            r = http.client.HTTPResponse(s)
            r.begin()
            assert (r.status, r.read()) == (200, b'discarded')
            if mode == 'invalid':
                s.sendall(b'Z\r\n')
            elif mode == 'complete':
                s.sendall(b'4\r\nbody\r\n0\r\n\r\n')
            elif mode == 'partial_eof':
                s.sendall(b'4\r\nbo')
                s.shutdown(socket.SHUT_WR)
            assert s.recv(1) == b''
    if mode == 'invalid':
        assert 'client sent invalid chunked body' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('keepalive,minimum', [('120ms', '40ms'), ('40ms', '40ms'), ('40ms', '80ms')])
def test_keepalive_minimum_timeout(tmp_path, keepalive, minimum):
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      keepalive_timeout {keepalive}; keepalive_min_timeout {minimum}; return 200 ready; }}''') as n:
        with n.connect() as s:
            s.sendall(b'GET / HTTP/1.1\r\nHost: x\r\n\r\n')
            r = http.client.HTTPResponse(s)
            r.begin()
            assert (r.status, r.getheader('Connection'), r.read()) == (200, 'keep-alive', b'ready')
            assert s.recv(1) == b''
