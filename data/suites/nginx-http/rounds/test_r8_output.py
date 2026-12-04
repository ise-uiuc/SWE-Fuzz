import http.client

import pytest

from test_r1_http import Nginx
from test_r1_h2 import H2
from test_r1_upstream import origin, response


@pytest.mark.parametrize('aio,sendfile', [('threads', 'on'), ('threads', 'off'), ('on', 'off')])
@pytest.mark.parametrize('ssi', [False, True])
def test_http2_async_static_and_subrequest_output(tmp_path, aio, sendfile, ssi):
    payload = bytes(range(256)) * 1024
    (tmp_path / 'blob').write_bytes(payload)
    (tmp_path / 'page.shtml').write_bytes(b'before<!--# include virtual="/blob" -->after')
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; http2 on;
      root @ROOT@; aio {aio}; sendfile {sendfile}; directio 512;
      output_buffers 1 1k; sendfile_max_chunk 1k;
      location = /page.shtml {{ ssi on; default_type text/html; }} }}''') as n:
        client = H2(n)
        try:
            headers, body = client.request(path='/page.shtml' if ssi else '/blob')
            assert (headers[':status'], body) == ('200', b'before' + payload + b'after' if ssi else payload)
        finally:
            client.close()


@pytest.mark.parametrize('dynamic', [False, True])
def test_http2_async_cache_write_and_read(tmp_path, dynamic):
    payload = b'cached HTTP2 response ' * 16384
    with origin(lambda *args: response(payload)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; http2 on;
          aio {'threads=$arg_pool' if dynamic else 'threads=chosen'};
          aio_write on; sendfile on;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m;
            proxy_buffer_size 1k; proxy_buffers 4 1k; proxy_busy_buffers_size 2k;
            proxy_temp_file_write_size 2k; add_header X-Cache $upstream_cache_status;
          }} }}''', main='thread_pool chosen threads=2;',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m use_temp_path=off;') as n:
            for cache in ['MISS', 'HIT']:
                client = H2(n)
                try:
                    headers, body = client.request(path='/blob?pool=chosen')
                    assert (headers[':status'], headers['x-cache'], body) == ('200', cache, payload)
                finally:
                    client.close()
        assert len(records) == 1


def test_body_prefetch_rejects_oversized_pipelined_header(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      server_name small;
      client_header_buffer_size 256; large_client_header_buffers 2 1k;
      return 200 warm; }
      server { listen 127.0.0.1:@PORT@; server_name large;
      large_client_header_buffers 4 4k;
      client_body_buffer_size 8k; client_body_early_read 1; lingering_close off;
      return 200 $request_body; }''') as n:
        with n.connect() as sock:
            sock.sendall(b'GET /warm HTTP/1.1\r\nHost: small\r\nX-One: ' + b'x' * 700
                         + b'\r\nX-Two: ' + b'x' * 700 + b'\r\n\r\n'
                         b'POST /body HTTP/1.1\r\nHost: large\r\nTransfer-Encoding: chunked\r\nExpect: 100-continue\r\n\r\n')
            with sock.makefile('rb') as reader:
                assert reader.readline() == b'HTTP/1.1 200 OK\r\n'
                headers = {}
                while True:
                    line = reader.readline()
                    if line == b'\r\n':
                        break
                    assert line
                    key, value = line.split(b':', 1)
                    headers[key.lower()] = value.strip()
                assert headers[b'content-length'] == b'4'
                assert reader.read(4) == b'warm'
                assert reader.readline() == b'HTTP/1.1 100 Continue\r\n'
                assert reader.readline() == b'\r\n'
            sock.sendall(b'3\r\nabc\r\n0\r\n\r\nGET /next HTTP/1.1\r\nHost: x\r\nX-Pad: '
                         + b'x' * 2000 + b'\r\n\r\n')
            r = http.client.HTTPResponse(sock)
            r.begin()
            assert r.status == 500
            assert b'<title>500 Internal Server Error</title>' in r.read()
    assert 'too large pipelined header after reading body' in (tmp_path / 'error.log').read_text()


def test_sendfile_request_body_with_tcp_cork(tmp_path):
    payload = bytes(range(256)) * 1024
    with origin(lambda m, u, h, b: response(b)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          sendfile on; tcp_nopush on; client_body_in_file_only clean;
          location / {{ proxy_pass http://127.0.0.1:{up}; }} }}''') as n:
            assert n.request('/upload', method='POST', body=payload)[::2] == (200, payload)
        assert [r[3] for r in records] == [payload]
    assert list((tmp_path / 'body').iterdir()) == []


@pytest.mark.parametrize('http2', [False, True])
@pytest.mark.parametrize('sendfile', ['on', 'off'])
def test_threaded_cached_ssi_subrequests(tmp_path, http2, sendfile):
    payload = b'cached fragment ' * 32768
    (tmp_path / 'page.shtml').write_text('A<!--# include virtual="/fragment" -->B')
    with origin(lambda *args: response(payload)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          http2 {'on' if http2 else 'off'}; root @ROOT@;
          sendfile {sendfile}; aio threads; aio_write on;
          output_buffers 1 1k; sendfile_max_chunk 1k;
          location = /page.shtml {{ ssi on; default_type text/html; }}
          location = /fragment {{ proxy_pass http://127.0.0.1:{up};
            proxy_cache z; proxy_cache_key $uri; proxy_cache_valid 10m;
            proxy_buffer_size 1k; proxy_buffers 4 1k; proxy_busy_buffers_size 2k;
            proxy_temp_file_write_size 2k; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            for _ in range(2):
                if http2:
                    client = H2(n)
                    try:
                        h, body = client.request(path='/page.shtml')
                        assert (h[':status'], body) == ('200', b'A' + payload + b'B')
                    finally:
                        client.close()
                else:
                    assert n.request('/page.shtml')[::2] == (200, b'A' + payload + b'B')
        assert [r[1] for r in records] == ['/fragment']
