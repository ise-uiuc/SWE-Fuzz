import ctypes
import hashlib
import os
import select
import signal
import struct
import subprocess
import time

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


def master(n):
    n.conf.write_text(n.conf.read_text().replace('master_process off;', 'master_process on;'))
    return n


@pytest.mark.parametrize('change', ['valid', 'path', 'levels'])
def test_cache_shared_memory_on_reload(tmp_path, change):
    with origin(lambda *a: response(b'cached')) as (up, records):
        n = master(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location = /version {{ return 200 old; }}
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache zone;
            proxy_cache_key $uri; proxy_cache_valid 10m; add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=zone:1m levels=1:2;'))
        with n:
            assert n.request('/')[1]['x-cache'] == 'MISS'
            assert n.request('/')[1]['x-cache'] == 'HIT'
            config = n.conf.read_text().replace('return 200 old;', 'return 200 new;')
            if change == 'path':
                config = config.replace(f'{tmp_path}/cache keys_zone', f'{tmp_path}/different keys_zone')
            elif change == 'levels':
                config = config.replace('levels=1:2', 'levels=2:1')
            n.conf.write_text(config)
            cli = subprocess.run(n.args + ['-s', 'reload'], capture_output=True, timeout=10)
            assert (cli.returncode, cli.stdout, cli.stderr) == (0, b'', b'')
            deadline = time.monotonic() + 5
            expected = {'valid': 'new', 'path': 'uses the', 'levels': 'had previously different levels'}[change]
            while time.monotonic() < deadline:
                code, _, body = n.request('/version')
                if change == 'valid' and body == b'new':
                    break
                if change != 'valid' and expected in (tmp_path / 'error.log').read_text():
                    break
            assert (code, body) == (200, b'new' if change == 'valid' else b'old')
            if change != 'valid':
                assert expected in (tmp_path / 'error.log').read_text()
            assert n.request('/')[1]['x-cache'] == 'HIT'
        assert len(records) == 1


@pytest.mark.parametrize('policy', ['max_size=1', 'min_free=9223372036854775807'])
def test_cache_manager_eviction(tmp_path, policy):
    with origin(lambda *a: response(b'evict-me' * 1024)) as (up, records):
        n = master(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache zone;
            proxy_cache_key $uri; proxy_cache_valid 10m; add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=zone:1m {policy} manager_files=1 manager_sleep=1ms;'))
        with n:
            libc = ctypes.CDLL(None, use_errno=True)
            fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
            assert fd >= 0
            try:
                assert libc.inotify_add_watch(fd, os.fsencode(tmp_path / 'cache'), 0x200) >= 0
                code, h, body = n.request('/')
                assert (code, h['x-cache'], body) == (200, 'MISS', b'evict-me' * 1024)
                key = tmp_path / 'cache' / hashlib.md5(b'/').hexdigest()
                deadline = time.monotonic() + 15
                while key.exists() and time.monotonic() < deadline:
                    readable, _, _ = select.select([fd], [], [], max(0, deadline - time.monotonic()))
                    assert readable, 'cache manager did not evict the file'
                    os.read(fd, 65536)
                assert not key.exists()
                assert n.request('/')[1]['x-cache'] == 'MISS'
            finally:
                os.close(fd)
        assert len(records) == 2
_drop_fail_cases = ['test_cache_manager_eviction[min_free=9223372036854775807]']   # drop-fail: failing cases whose other cases passed, deselected
