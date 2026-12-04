import gzip
import http.client
import socket
import threading

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r2_backends import service, read_http
from test_r4_disconnects import wait_log


@pytest.mark.parametrize('streaming', [False, True])
def test_upstream_request_send_timeout_on_full_socket(tmp_path, streaming):
    release = threading.Event()
    entered = threading.Event()
    records = []

    def handle(conn):
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024)
        f = conn.makefile('rb')
        records.append(f.readline())
        headers = []
        while True:
            line = f.readline()
            if line == b'\r\n':
                break
            assert line
            headers.append(line)
        entered.set()
        assert release.wait(5)
        f.close()

    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          client_max_body_size 8m; client_body_buffer_size 4k;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_request_buffering {'off' if streaming else 'on'};
            proxy_socket_sndbuf 1k; proxy_send_timeout 50ms;
            proxy_read_timeout 5s; }} }}''') as n:
            try:
                code, _, body = n.request('/blocked', method='POST', body=b'x' * (4 * 1024 * 1024))
                assert (code, b'<title>504 Gateway Time-out</title>' in body) == (504, True)
                assert entered.wait(5)
            finally:
                release.set()
        assert records == [b'POST /blocked HTTP/1.1\r\n']
        log = (tmp_path / 'error.log').read_text()
        assert 'upstream timed out (110: Connection timed out) while sending request to upstream' in log


@pytest.mark.parametrize('prefix', [b'H', b'HT', b'HTT', b'HTTP/', b'HTTP/1',
    b'HTTP/1.', b'HTTP/1.1 ', b'HTTP/1.1 20', b'HTTP/1.1 200 OK\r'])
def test_partial_upstream_status_line_waits_until_read_timeout(tmp_path, prefix):
    records = []

    def handle(conn):
        f, line, headers, body = read_http(conn)
        records.append(line)
        conn.sendall(prefix)
        assert f.read(1) == b''
        f.close()

    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_read_timeout 50ms; }} }}''') as n:
            code, _, body = n.request('/')
            assert code == 504 and b'<title>504 Gateway Time-out</title>' in body
        assert records == [b'GET / HTTP/1.1\r\n']
        assert 'while reading response header from upstream' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('cache', [False, True])
def test_client_abort_while_resolver_has_no_upstream_connection(tmp_path, cache):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as resolver:
        resolver.bind(('127.0.0.1', 0))
        resolver.settimeout(5)
        http = f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;' if cache else ''
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          resolver 127.0.0.1:{resolver.getsockname()[1]} ipv6=off;
          resolver_timeout 5s; access_log @ROOT@/status.log results;
          location / {{ proxy_pass http://$arg_host;
            {'proxy_cache z; proxy_cache_valid 10m; proxy_cache_key $uri;' if cache else ''} }} }}''',
          http=http + "log_format results '$status';") as n:
            with n.connect() as s:
                s.sendall(b'GET /?host=waiting.test HTTP/1.1\r\nHost: x\r\n\r\n')
                query, addr = resolver.recvfrom(512)
                assert query[12:] == b'\x07waiting\x04test\0\0\x01\0\x01'
                s.shutdown(socket.SHUT_WR)
            wait_log(tmp_path / 'status.log', '499\n')
        assert (tmp_path / 'status.log').read_text() == '499\n'
        assert 'client prematurely closed connection' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('etag,expected', [(None, None), ('', None), ('invalid', None),
    ('W/"tag"', 'W/"tag"'), ('"tag"', 'W/"tag"'), ('W', None), ('W/', None)])
def test_gzip_converts_or_removes_upstream_entity_tags(tmp_path, etag, expected):
    payload = b'compressible payload ' * 512
    headers = [('Content-Type', 'text/plain')]
    if etag is not None:
        headers.append(('ETag', etag))
    with origin(lambda *a: response(payload, headers=headers)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          gzip on; gzip_min_length 1; gzip_types text/plain;
          location / {{ proxy_pass http://127.0.0.1:{up}; }} }}''') as n:
            code, h, body = n.request('/', headers={'Accept-Encoding': 'gzip'})
            assert (code, h['content-encoding'], h.get('etag'), gzip.decompress(body)) == (200, 'gzip', expected, payload)
        assert len(records) == 1


def test_rate_budget_exhausted_with_small_sendfile_chunks(tmp_path):
    payload = bytes(range(256)) * 98304
    (tmp_path / 'large').write_bytes(payload)
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      root @ROOT@; sendfile on; sendfile_max_chunk 4k;
      limit_rate 8m; limit_rate_after 1k; }''') as n:
        code, h, body = n.request('/large')
        assert (code, h['content-length'], body) == (200, '25165824', payload)
