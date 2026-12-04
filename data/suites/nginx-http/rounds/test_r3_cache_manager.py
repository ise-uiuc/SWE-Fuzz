import ctypes
import hashlib
import os
import select
import time

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r2_master import master


def watch(paths):
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    assert fd >= 0
    try:
        for path in paths:
            assert libc.inotify_add_watch(fd, os.fsencode(path), 0x200 | 0x2 | 0x100 | 0x80) >= 0
    except BaseException:
        os.close(fd)
        raise
    return fd


def await_change(fd, predicate, timeout):
    deadline = time.monotonic() + timeout
    while not predicate():
        remaining = deadline - time.monotonic()
        assert remaining > 0, 'nginx cache process did not finish'
        ready, _, _ = select.select([fd], [], [], min(remaining, 1))
        if ready:
            os.read(fd, 65536)


@pytest.mark.parametrize('policy', ['manager_files=1', 'manager_files=100 manager_threshold=0'])
def test_inactive_cache_entries_are_expired(tmp_path, policy):
    with origin(lambda *a: response(b'inactive')) as (up, records):
        n = master(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_valid 10m; proxy_cache_key $uri; add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m inactive=1s manager_sleep=1ms {policy};'))
        with n:
            fd = watch([tmp_path / 'cache'])
            try:
                code, h, body = n.request('/entry')
                assert (code, h['x-cache'], body) == (200, 'MISS', b'inactive')
                key = tmp_path / 'cache' / hashlib.md5(b'/entry').hexdigest()
                await_change(fd, key.exists, 5)
                await_change(fd, lambda: not key.exists(), 15)
                code, h, body = n.request('/entry')
                assert (code, h['x-cache'], body) == (200, 'MISS', b'inactive')
            finally:
                os.close(fd)
        assert len(records) == 2


def test_cold_cache_loader_valid_invalid_temporary_and_special_files(tmp_path):
    cache = tmp_path / 'cache'
    with origin(lambda m, u, h, b: response(u.encode())) as (up, records):
        def configured():
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location = /probe {{ return 200 ready; }}
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
                proxy_cache_valid 10m; proxy_cache_key $uri; add_header X-Cache $upstream_cache_status; }} }}''',
              http=f'proxy_cache_path {cache} keys_zone=z:1m loader_files=2 loader_threshold=0 loader_sleep=1ms;')
        with configured() as n:
            assert n.request('/seed')[::2] == (200, b'/seed')
        seed = cache / hashlib.md5(b'/seed').hexdigest()
        unused = cache / hashlib.md5(b'/unused').hexdigest()
        unused.write_bytes(seed.read_bytes())
        too_small = cache / ('0' * 32)
        too_small.write_bytes(b'tiny')
        bad_hex = cache / ('g' * 32)
        bad_hex.write_bytes(seed.read_bytes())
        link = cache / 'link'
        link.symlink_to(seed)
        fifo = cache / 'fifo'
        os.mkfifo(fifo)
        temporary = cache / (hashlib.md5(b'/temp-file').hexdigest() + '.0000000001')
        temporary.write_bytes(b'temporary')
        (cache / 'temp').mkdir()
        ignored = cache / 'temp' / 'unfinished'
        ignored.write_bytes(b'ignored')
        (cache / 'nested').mkdir()
        nested = cache / 'nested' / ('h' * 32)
        nested.write_bytes(seed.read_bytes())
        with master(configured()) as n:
            # Seed this node before loading to exercise the existing-node path too.
            code, h, body = n.request('/seed')
            assert (code, h['x-cache'], body) == (200, 'HIT', b'/seed')
            fd = watch([cache, cache / 'nested', tmp_path / 'error.log'])
            try:
                await_change(fd, lambda: 'http file cache: ' in (tmp_path / 'error.log').read_text(), 80)
            finally:
                os.close(fd)
            assert not any(p.exists() or p.is_symlink() for p in [too_small, bad_hex, link, fifo, nested])
            assert temporary.read_bytes() == b'temporary'
            assert ignored.read_bytes() == b'ignored'
            assert seed.is_file() and unused.is_file()
            assert 'cache file "' + str(too_small) + '" is too small' in (tmp_path / 'error.log').read_text()
            assert n.request('/seed')[1]['x-cache'] == 'HIT'
            code, h, body = n.request('/unused')
            assert (code, h['x-cache'], body) == (200, 'MISS', b'/unused')
            assert n.request('/unused')[1]['x-cache'] == 'HIT'
        assert [r[1] for r in records] == ['/seed', '/unused']
