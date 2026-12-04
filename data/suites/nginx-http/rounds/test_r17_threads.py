import http.client

import pytest

from test_r1_http import Nginx
from test_r1_h2 import H2
from test_r1_upstream import origin, response
from test_r13_memory import limited
from test_r14_allocations import large_maps


@pytest.mark.parametrize('mode', ['static', 'upstream'])
def test_failed_complex_thread_pool_name_closes_response(tmp_path, mode):
    payload = b'threaded' * 65536
    (tmp_path / 'object').write_bytes(payload)
    expansion = '$large' * 8
    with origin(lambda *args: response(payload)) as (up, records):
        content = ('root @ROOT@;' if mode == 'static' else
                   f'proxy_pass http://127.0.0.1:{up}; proxy_cache z; '
                   'proxy_cache_key $uri; proxy_cache_valid 10m; '
                   'proxy_buffer_size 1k; proxy_buffers 4 1k; '
                   'proxy_busy_buffers_size 2k; proxy_temp_file_write_size 2k;')
        with limited(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          postpone_output 0; sendfile off; aio_write on;
          aio "threads={expansion}";
          location / {{ {content} }}
          location = /health {{ return 200 healthy; }}
        }}''', http=large_maps() +
            f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')) as n:
            with pytest.raises(http.client.IncompleteRead) as error:
                n.request('/object')
            assert error.value.partial == payload[:len(error.value.partial)]
            assert n.request('/health')[::2] == (200, b'healthy')
        assert len(records) == int(mode == 'upstream')
    assert 'malloc(268435456) failed (12: Cannot allocate memory)' in (
        tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('sendfile', ['on', 'off'])
def test_http2_cache_with_threaded_reads_and_writes(tmp_path, sendfile):
    payload = bytes(range(256)) * 4096
    with origin(lambda *args: response(payload)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; http2 on;
          aio threads=cache; aio_write on; sendfile {sendfile};
          output_buffers 1 1k; sendfile_max_chunk 4k;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m;
            proxy_buffer_size 1k; proxy_buffers 4 1k; proxy_busy_buffers_size 2k;
            proxy_temp_file_write_size 2k;
            add_header X-Cache $upstream_cache_status; }}
        }}''', main='thread_pool cache threads=1;',
            http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            c = H2(n)
            try:
                for stream, expected in [(1, 'MISS'), (3, 'HIT')]:
                    headers, body = c.request(stream=stream, path='/object')
                    assert (headers[':status'], headers['x-cache'], body) == (
                        '200', expected, payload)
                    assert headers['content-length'] == str(len(payload))
            finally:
                c.close()
        assert [r[1] for r in records] == ['/object']
