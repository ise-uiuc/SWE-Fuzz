import hashlib
import os

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r2_master import master
from test_r3_cache_manager import await_change, watch


def test_cold_cache_loader_removes_files_when_metadata_zone_is_full(tmp_path):
    cache = tmp_path / 'cache'
    with origin(lambda *args: response(b'original')) as (up, records):
        def configured():
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache tiny;
                proxy_cache_key $uri; proxy_cache_valid 10m;
                add_header X-Cache $upstream_cache_status; }}
            }}''', http=f'''proxy_cache_path {cache} keys_zone=tiny:16k
              inactive=10m loader_files=10000 loader_threshold=10s;''')

        with configured() as n:
            status, fields, body = n.request('/seed')
            assert (status, fields['x-cache'], body) == (200, 'MISS', b'original')
        stored = (cache / hashlib.md5(b'/seed').hexdigest()).read_bytes()
        copies = [cache / hashlib.md5(f'/entry/{i}'.encode()).hexdigest()
                  for i in range(512)]
        for file in copies:
            file.write_bytes(stored)
        with master(configured()) as n:
            fd = watch([tmp_path / 'error.log'])
            try:
                await_change(fd, lambda: 'http file cache: ' in (
                    tmp_path / 'error.log').read_text(), 80)
            finally:
                os.close(fd)
            assert 'could not allocate node in cache keys zone "tiny"' in (
                tmp_path / 'error.log').read_text()
            assert any(not file.exists() for file in copies)
            status, fields, body = n.request('/fresh')
            assert (status, fields['x-cache'], body) == (200, 'MISS', b'original')
        assert [r[1] for r in records] == ['/seed', '/fresh']
