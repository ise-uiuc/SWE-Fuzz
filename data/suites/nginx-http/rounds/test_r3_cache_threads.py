import http.client

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


def test_cache_dynamic_thread_pool_and_missing_pool(tmp_path):
    payload = b'cached-with-dynamic-pool' * 16384
    with origin(lambda *a: response(payload)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          aio threads=$arg_pool; aio_write on; sendfile on;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m;
            proxy_buffer_size 1k; proxy_buffers 4 1k; proxy_busy_buffers_size 2k;
            proxy_temp_file_write_size 2k; add_header X-Cache $upstream_cache_status always; }} }}''',
          main='thread_pool chosen threads=1;', http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m use_temp_path=off;') as n:
            for expected in ['MISS', 'HIT']:
                code, h, body = n.request('/?pool=chosen')
                assert (code, h['x-cache'], body) == (200, expected, payload)
            code, h, body = n.request('/?pool=missing')
            assert (code, h['x-cache']) == (500, 'MISS')
            assert b'<title>500 Internal Server Error</title>' in body
            assert n.request('/?pool=chosen')[::2] == (200, payload)
        assert len(records) == 1
        assert 'thread pool "missing" not found' in (tmp_path / 'error.log').read_text()


def test_proxy_temp_file_dynamic_thread_pool_failure_after_headers(tmp_path):
    payload = b'large-response' * 65536
    with origin(lambda *a: response(payload)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          aio threads=$arg_pool; aio_write on; postpone_output 0;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m;
            proxy_buffer_size 1k; proxy_buffers 4 1k; proxy_busy_buffers_size 2k;
            proxy_temp_file_write_size 2k; }} }}''',
          main='thread_pool chosen threads=1;', http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            with n.connect() as s:
                s.sendall(b'GET /?pool=missing HTTP/1.0\r\n\r\n')
                r = http.client.HTTPResponse(s)
                r.begin()
                assert (r.status, r.getheader('Content-Length')) == (200, str(len(payload)))
                with pytest.raises(http.client.IncompleteRead):
                    r.read()
        assert len(records) == 1
        assert 'thread pool "missing" not found' in (tmp_path / 'error.log').read_text()
