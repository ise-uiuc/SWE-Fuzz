import hashlib
import os

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r2_master import master
from test_r3_cache_manager import await_change, watch


def test_cold_cache_loader_orders_keys_with_identical_tree_prefix(tmp_path):
    cache = tmp_path / 'cache'
    key = hashlib.md5(b'/seed').hexdigest()
    with origin(lambda *args: response(b'original')) as (up, records):
        def configured():
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
                proxy_cache_key $uri; proxy_cache_valid 10m;
                add_header X-Cache $upstream_cache_status; }}
            }}''', http=f'''proxy_cache_path {cache} keys_zone=z:1m
              inactive=10m loader_files=100 loader_threshold=10s;''')

        with configured() as n:
            status, fields, body = n.request('/seed')
            assert (status, fields['x-cache'], body) == (200, 'MISS', b'original')
        seed = cache / key
        stored = seed.read_bytes()
        copies = [cache / (key[:16] + suffix) for suffix in
                  ['0000000000000000', 'ffffffffffffffff',
                   '1111111111111111', 'eeeeeeeeeeeeeeee']]
        for file in copies:
            file.write_bytes(stored)

        with master(configured()) as n:
            # Populate the genuine key before the loader inserts keys on
            # both sides of it with the same native 64-bit tree prefix.
            status, fields, body = n.request('/seed')
            assert (status, fields['x-cache'], body) == (200, 'HIT', b'original')
            fd = watch([tmp_path / 'error.log'])
            try:
                await_change(fd, lambda: 'http file cache: ' in (
                    tmp_path / 'error.log').read_text(), 80)
            finally:
                os.close(fd)
            assert [file.read_bytes() for file in copies] == [stored] * 4
            assert sorted(file.name for file in cache.iterdir()) == sorted(
                [key] + [file.name for file in copies])
            for _ in range(2):
                status, fields, body = n.request('/seed')
                assert (status, fields['x-cache'], body) == (200, 'HIT', b'original')
        assert [r[1] for r in records] == ['/seed']
    assert seed.read_bytes() == stored
