import concurrent.futures
import hashlib
import http.client
import os
import threading

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r2_master import master
from test_r3_cache_manager import watch, await_change


def test_inactive_cache_manager_preserves_entry_with_active_request(tmp_path):
    entered = threading.Event()
    release = threading.Event()

    def reply(*args):
        entered.set()
        assert release.wait(30)
        return response(b'held response')

    with origin(reply) as (up, records):
        n = master(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m; proxy_read_timeout 30s;
            add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m inactive=1s;'))
        with n, concurrent.futures.ThreadPoolExecutor(1) as pool:
            fd = watch([tmp_path / 'error.log'])
            try:
                def request_held():
                    c = http.client.HTTPConnection('127.0.0.1', n.port, timeout=30)
                    try:
                        c.request('GET', '/held')
                        r = c.getresponse()
                        return r.status, dict((k.lower(), v) for k, v in r.getheaders()), r.read()
                    finally:
                        c.close()

                first = pool.submit(request_held)
                assert entered.wait(5)
                key = hashlib.md5(b'/held').hexdigest()
                message = f'ignore long locked inactive cache entry {key}, count:1'
                await_change(fd, lambda: message in (tmp_path / 'error.log').read_text(), 20)
            finally:
                release.set()
                os.close(fd)
            code, h, body = first.result(timeout=5)
            assert (code, h['x-cache'], body) == (200, 'MISS', b'held response')
            code, h, body = n.request('/held')
            assert (code, h['x-cache'], body) == (200, 'HIT', b'held response')
        assert len(records) == 1


@pytest.mark.parametrize('replacement', ['deleted', 'directory'])
def test_cache_manager_handles_failed_unlink(tmp_path, replacement):
    with origin(lambda *args: response(b'cached')) as (up, records):
        n = master(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m;
            add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m inactive=5s;'))
        with n:
            assert n.request('/entry')[::2] == (200, b'cached')
            file = tmp_path / 'cache' / hashlib.md5(b'/entry').hexdigest()
            cache_fd = watch([tmp_path / 'cache'])
            try:
                await_change(cache_fd, file.is_file, 10)
            finally:
                os.close(cache_fd)
            file.unlink()
            if replacement == 'directory':
                file.mkdir()
            fd = watch([tmp_path / 'error.log'])
            try:
                message = f'unlink() "{file}" failed ' + (
                    '(21: Is a directory)' if replacement == 'directory'
                    else '(2: No such file or directory)')
                await_change(fd, lambda: message in (tmp_path / 'error.log').read_text(), 20)
                assert message in (tmp_path / 'error.log').read_text()
            finally:
                os.close(fd)
            if replacement == 'directory':
                assert file.is_dir()
                file.rmdir()
            code, h, body = n.request('/entry')
            assert (code, h['x-cache'], body) == (200, 'MISS', b'cached')
        assert len(records) == 2


def test_forced_cache_eviction_respects_manager_work_threshold(tmp_path):
    with origin(lambda *args: response(b'entry')) as (up, records):
        n = master(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m;
            add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'''proxy_cache_path {tmp_path}/cache keys_zone=z:1m
            max_size=1 inactive=10m manager_files=100 manager_threshold=0 manager_sleep=1ms;'''))
        with n:
            files = [tmp_path / 'cache' / hashlib.md5(uri.encode()).hexdigest()
                     for uri in ['/one', '/two', '/three']]
            fd = watch([tmp_path / 'cache'])
            try:
                for uri, file in zip(['/one', '/two', '/three'], files):
                    code, h, body = n.request(uri)
                    assert (code, h['x-cache'], body) == (200, 'MISS', b'entry')
                    await_change(fd, file.is_file, 10)
                    assert file.is_file()
                await_change(fd, lambda: all(not p.exists() for p in files), 20)
                assert all(not p.exists() for p in files)
                code, h, body = n.request('/one')
                assert (code, h['x-cache'], body) == (200, 'MISS', b'entry')
            finally:
                os.close(fd)
        assert [r[1] for r in records] == ['/one', '/two', '/three', '/one']
