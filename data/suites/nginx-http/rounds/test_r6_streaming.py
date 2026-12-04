import http.client
import threading

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r2_backends import service


@pytest.mark.parametrize('failure', ['invalid', 'large', 'timeout', 'eof'])
def test_streaming_upload_failure_after_upstream_headers(tmp_path, failure):
    entered = threading.Event()
    cancelled = threading.Event()
    requests = []

    def handle(conn):
        with conn.makefile('rb') as f:
            requests.append(f.readline())
            headers = {}
            while True:
                line = f.readline()
                if line == b'\r\n':
                    break
                assert line
                key, value = line.split(b':', 1)
                headers[key.lower()] = value.strip()
            assert headers[b'transfer-encoding'] == b'chunked'
            entered.set()
            assert f.read(1) == b''
        cancelled.set()

    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          client_max_body_size 4; client_body_buffer_size 32;
          client_body_timeout {'100ms' if failure == 'timeout' else '5s'};
          lingering_timeout 50ms; access_log @ROOT@/status.log status;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_http_version 1.1;
            proxy_request_buffering off; proxy_read_timeout 5s; }} }}''',
          http="log_format status '$status';") as n:
            with n.connect() as sock:
                sock.sendall(b'POST /upload HTTP/1.1\r\nHost: x\r\nConnection: close\r\nTransfer-Encoding: chunked\r\n\r\n')
                assert entered.wait(5)
                if failure == 'invalid':
                    sock.sendall(b'Z\r\n')
                elif failure == 'large':
                    sock.sendall(b'5\r\nabcde\r\n0\r\n\r\n')
                elif failure == 'eof':
                    sock.shutdown(1)
                if failure in ('eof', 'timeout'):
                    assert sock.recv(1) == b''
                else:
                    r = http.client.HTTPResponse(sock)
                    r.begin()
                    code = {'invalid': 400, 'large': 413}[failure]
                    title = {'invalid': 'Bad Request', 'large': 'Request Entity Too Large'}[failure]
                    assert r.status == code
                    assert f'<title>{code} {title}</title>'.encode() in r.read()
            assert cancelled.wait(5)
        assert requests == [b'POST /upload HTTP/1.1\r\n']
        assert (tmp_path / 'status.log').read_text() == {
            'invalid': '400\n', 'large': '413\n', 'timeout': '408\n', 'eof': '400\n'}[failure]


@pytest.mark.parametrize('cache', [False, True])
@pytest.mark.parametrize('force', [False, True])
def test_upstream_accept_ranges_and_cache_policy(tmp_path, cache, force):
    payload = b'0123456789'
    with origin(lambda *a: response(payload, headers=[('Accept-Ranges', 'bytes')])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_force_ranges {'on' if force else 'off'};
            {'proxy_cache z; proxy_cache_key $uri; proxy_cache_valid 10m;' if cache else ''}
            add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;' if cache else '') as n:
            code, h, body = n.request('/data')
            assert (code, h['accept-ranges'], body) == (200, 'bytes', payload)
            code, h, body = n.request('/data', headers={'Range': 'bytes=2-4'})
            assert (code, body) == ((206, b'234') if force or cache else (200, payload))
            assert h.get('content-range') == ('bytes 2-4/10' if force or cache else None)
            if cache:
                assert h['x-cache'] == 'HIT'
            code, h, body = n.request('/data', headers={'Range': 'bytes=0-1,8-9'})
            if cache:
                assert code == 206
                boundary = h['content-type'].split('boundary=')[1].encode()
                assert body == (b'\r\n--' + boundary + b'\r\nContent-Range: bytes 0-1/10\r\n\r\n01'
                                b'\r\n--' + boundary + b'\r\nContent-Range: bytes 8-9/10\r\n\r\n89'
                                b'\r\n--' + boundary + b'--\r\n')
            else:
                assert (code, body) == (200, payload)
        assert len(records) == (1 if cache else 3)


@pytest.mark.parametrize('chunks', [
    [b'a', b'b' * 8, b'c' * 128, b'd' * 129],
    [b'a' * 128, b'b' * 129, b'c' * 8, b'd'],
])
def test_unlimited_chunked_body_coalesces_small_chunks(tmp_path, chunks):
    wire = b''.join(f'{len(chunk):x}\r\n'.encode() + chunk + b'\r\n' for chunk in chunks) + b'0\r\n\r\n'
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_max_body_size 0; client_body_early_read 1;
      return 200 $request_body; }''') as n:
        assert n.raw(b'POST / HTTP/1.1\r\nHost: x\r\nConnection: close\r\nTransfer-Encoding: chunked\r\n\r\n' + wire)[::2] == (200, b''.join(chunks))


@pytest.mark.parametrize('value', ['no', 'NO', 'nx', 'xo', 'yes', 'yex', 'xEs', 'YEs', 'yxs', 'n'])
def test_accel_buffering_controls_whether_response_is_cached(tmp_path, value):
    cached = value.lower() != 'no'
    with origin(lambda *a: response(b'buffering', headers=[('X-Accel-Buffering', value)])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m;
            proxy_pass_header X-Accel-Buffering; add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            for expected in ['MISS', 'HIT' if cached else 'MISS']:
                code, h, body = n.request('/buffer')
                assert (code, h['x-cache'], h['x-accel-buffering'], body) == (200, expected, value, b'buffering')
        assert len(records) == (1 if cached else 2)
