"""Cache behavior exercised through nginx processes and HTTP connections."""
import concurrent.futures
import hashlib
import http.client
import os
import signal
import struct
import threading
import time

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r2_backends import service, read_http
from test_r2_master import master
from test_r15_diagnostics import quiet


def configured(path, up, extra='', policy='', server_extra='', http_extra=''):
    return Nginx(path, f'''server {{ listen 127.0.0.1:@PORT@;
      {server_extra}
      location = /barrier {{ return 200 ready; }}
      location / {{ proxy_pass http://127.0.0.1:{up};
        proxy_cache z; proxy_cache_key $uri; proxy_cache_valid 10m;
        add_header X-Cache $upstream_cache_status always; {extra} }} }}''',
      http=f'proxy_cache_path {path}/cache keys_zone=z:1m {policy}; {http_extra}')


def eventually(predicate, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(.02)
    raise AssertionError('timed out waiting for cache operation')


def test_revalidate_long_etag_and_cached_conditional_response(tmp_path):
    stale = [False]
    tag = '"' + 'e' * 129 + '"'
    def reply(*args):
        return (response(b'', 304, [('Cache-Control', 'max-age=600')]) if stale[0]
                else response(b'original', headers=[('ETag', tag), ('Vary', 'Accept-Language')]))
    with origin(reply) as (up, records):
        def server():
            return configured(tmp_path, up, 'proxy_cache_revalidate on;')
        with server() as n:
            code, fields, body = n.request('/object', headers={'Accept-Language': 'en'})
            assert (code, fields['x-cache'], body) == (200, 'MISS', b'original')
        file = tmp_path / 'cache' / hashlib.md5(b'/object').hexdigest()
        data = bytearray(file.read_bytes())
        struct.pack_into('@l', data, 8, 1)
        file.write_bytes(data)
        stale[0] = True
        with server() as n:
            for expected in ['REVALIDATED', 'HIT']:
                code, fields, body = n.request('/object', headers={'Accept-Language': 'en'})
                assert (code, fields['x-cache'], fields['etag'], body) == (200, expected, tag, b'original')
            assert n.request('/object', method='HEAD', headers={'Accept-Language': 'en'})[::2] == (200, b'')
            assert n.request('/object', headers={'Accept-Language': 'en', 'If-None-Match': tag})[::2] == (304, b'')
        assert len(records) == 2
        assert file.read_bytes()[58] == 0  # oversize ETag is not stored in fixed metadata
        assert struct.unpack_from('@l', file.read_bytes(), 8)[0] > 1


def test_vary_names_of_normalized_lengths_and_disabled_request_header(tmp_path):
    # These names have the lengths of Accept-Charset and Accept-Language but
    # differ in content, so they must use the ordinary Vary hashing rules.
    names = ['X-123456789012', 'X-1234567890123']
    assert list(map(len, names)) == [14, 15]
    with origin(lambda *a: response(b'variant', headers=[('Vary', ', '.join(names))])) as (up, records):
        with configured(tmp_path, up, server_extra='ignore_invalid_headers off;') as n:
            wire = (b'GET /vary HTTP/1.1\r\nHost: localhost\r\n_: ignored\r\n'
                    b'X-123456789012: one\r\nX-1234567890123: two\r\nConnection: close\r\n\r\n')
            for expected in ['MISS', 'HIT']:
                code, fields, body = n.raw(wire)
                assert (code, fields['x-cache'], body) == (200, expected, b'variant')
        assert len(records) == 1


@pytest.mark.parametrize('silent', [False, True])
def test_interrupted_cache_write_with_removed_temp_file(tmp_path, silent):
    sent = threading.Event()
    release = threading.Event()
    chunk = b'x' * 65536
    def handle(conn):
        reader, line, headers, body = read_http(conn)
        conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 1048576\r\n\r\n' + chunk)
        sent.set()
        assert release.wait(15)
        reader.close()
    with service(handle) as up:
        n = configured(tmp_path, up, '''proxy_buffer_size 1k; proxy_buffers 4 1k;
          proxy_busy_buffers_size 2k; proxy_temp_file_write_size 2k;''')
        if silent:
            quiet(n)
        with n:
            with n.connect() as client:
                client.sendall(b'GET /partial HTTP/1.0\r\n\r\n')
                reply = http.client.HTTPResponse(client)
                reply.begin()
                assert reply.status == 200
                try:
                    assert sent.wait(5)
                    temp = eventually(lambda: list((tmp_path / 'proxy').rglob('*')))
                    files = [p for p in temp if p.is_file()]
                    assert len(files) == 1
                    files[0].unlink()
                finally:
                    release.set()
                with pytest.raises(http.client.IncompleteRead) as error:
                    reply.read()
                assert error.value.partial == chunk
            assert n.request('/barrier')[::2] == (200, b'ready')
        log = (tmp_path / 'error.log').read_text()
        if silent:
            assert log == ''
        else:
            assert 'upstream prematurely closed connection' in log
            assert 'unlink()' in log and 'No such file or directory' in log
    assert not (tmp_path / 'cache' / hashlib.md5(b'/partial').hexdigest()).exists()


def test_cache_lock_waiter_disconnect_is_cleaned_up_after_owner_finishes(tmp_path):
    entered, release = threading.Event(), threading.Event()
    def reply(*args):
        entered.set()
        assert release.wait(10)
        return response(b'owner')
    with origin(reply) as (up, records):
        n = configured(tmp_path, up, 'proxy_cache_lock on; proxy_cache_lock_timeout 10s;',
                       server_extra='access_log @ROOT@/status.log state;'.replace('@ROOT@', str(tmp_path)),
                       http_extra="log_format state '$uri|$status';")
        with n, concurrent.futures.ThreadPoolExecutor(1) as pool:
            owner = pool.submit(n.request, '/locked')
            try:
                assert entered.wait(5)
                with n.connect() as waiter:
                    waiter.sendall(b'GET /locked HTTP/1.1\r\nHost: x\r\n\r\n')
                    assert n.request('/barrier')[::2] == (200, b'ready')
                    # Let the second request enter its cache-lock wait.
                    time.sleep(.1)
                    waiter.shutdown(1)
                release.set()
                eventually(lambda: (tmp_path / 'status.log').read_text().count('/locked|200') == 2)
            finally:
                release.set()
            code, fields, body = owner.result(timeout=5)
            assert (code, fields['x-cache'], body) == (200, 'MISS', b'owner')
            assert n.request('/locked')[1]['x-cache'] == 'HIT'
        assert len(records) == 1


def test_older_cache_lock_owner_does_not_clear_new_owners_lock(tmp_path):
    entered, second, release_first, release_second = [threading.Event() for _ in range(4)]
    calls = []
    def reply(*args):
        calls.append(args[1])
        if len(calls) == 1:
            entered.set()
            assert release_first.wait(10)
            return b''
        second.set()
        assert release_second.wait(10)
        return response(b'new owner')
    with origin(reply) as (up, records):
        with configured(tmp_path, up, 'proxy_cache_lock on; proxy_cache_lock_age 50ms;') as n:
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                first = pool.submit(n.request, '/locked')
                try:
                    assert entered.wait(5)
                    time.sleep(.12)
                    newer = pool.submit(n.request, '/locked')
                    assert second.wait(5)
                    release_first.set()
                    code, fields, body = first.result(timeout=5)
                    assert code == 502 and b'502 Bad Gateway' in body
                finally:
                    release_first.set()
                    release_second.set()
                code, fields, body = newer.result(timeout=5)
                assert (code, fields['x-cache'], body) == (200, 'MISS', b'new owner')
            assert n.request('/locked')[1]['x-cache'] == 'HIT'
        assert len(records) == 2


@pytest.mark.parametrize('forced', [False, True])
def test_manager_preserves_live_locked_entries(tmp_path, forced):
    entered, release = threading.Event(), threading.Event()
    def reply(*args):
        entered.set()
        assert release.wait(25)
        return response(b'held')
    with origin(reply) as (up, records):
        n = master(configured(tmp_path, up, policy=(
            'inactive=1s manager_sleep=10ms min_free=9223372036854775807'
            if forced else 'inactive=1s manager_sleep=10ms')))
        if forced:
            quiet(n)
        with n, concurrent.futures.ThreadPoolExecutor(1) as pool:
            def request_held():
                client = http.client.HTTPConnection('127.0.0.1', n.port, timeout=25)
                try:
                    client.request('GET', '/held')
                    reply = client.getresponse()
                    return reply.status, dict((k.lower(), v) for k, v in reply.getheaders()), reply.read()
                finally:
                    client.close()
            future = pool.submit(request_held)
            try:
                assert entered.wait(5)
                if forced:
                    # The first manager run occurs after one second. Leave the
                    # node locked across it, then finish the origin response.
                    time.sleep(11.2)
                    assert not future.done()
                else:
                    eventually(lambda: 'ignore long locked inactive cache entry' in
                               (tmp_path / 'error.log').read_text(), 15)
            finally:
                release.set()
            code, fields, body = future.result(timeout=5)
            assert (code, fields['x-cache'], body) == (200, 'MISS', b'held')
        assert len(records) == 1
    if forced:
        assert (tmp_path / 'error.log').read_bytes() == b''


def test_manager_expires_inactive_completed_files(tmp_path):
    with origin(lambda *a: response(b'expired')) as (up, records):
        with master(configured(tmp_path, up, policy='inactive=1s manager_files=100 manager_sleep=1ms')) as n:
            assert n.request('/entry')[::2] == (200, b'expired')
            file = tmp_path / 'cache' / hashlib.md5(b'/entry').hexdigest()
            eventually(file.exists)
            eventually(lambda: not file.exists(), 15)
            code, fields, body = n.request('/entry')
            assert (code, fields['x-cache'], body) == (200, 'MISS', b'expired')
        assert len(records) == 2


def test_block_aligned_cache_file_uses_logical_size(tmp_path):
    payload = [b'a' * 1000]
    with origin(lambda *a: response(payload[0])) as (up, records):
        with configured(tmp_path, up) as n:
            assert n.request('/seedxxx')[::2] == (200, payload[0])
            seed = tmp_path / 'cache' / hashlib.md5(b'/seedxxx').hexdigest()
            overhead = seed.stat().st_size - len(payload[0])
            payload[0] = b'b' * (4096 - overhead)
            assert len(str(len(payload[0]))) == 4
            for cache in ['MISS', 'HIT']:
                code, fields, body = n.request('/aligned')
                assert (code, fields['x-cache'], body) == (200, cache, payload[0])
        file = tmp_path / 'cache' / hashlib.md5(b'/aligned').hexdigest()
        assert file.stat().st_size == 4096
        assert file.stat().st_blocks * 512 <= file.stat().st_size
        assert len(records) == 2


def test_preallocated_cache_file_uses_logical_size(tmp_path):
    import ctypes
    release = threading.Event()
    prefix = b'p' * 65536
    def handle(conn):
        reader, line, headers, body = read_http(conn)
        conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 65537\r\n\r\n' + prefix)
        assert release.wait(10)
        conn.sendall(b'!')
        reader.close()
    with service(handle) as up:
        with configured(tmp_path, up, '''proxy_buffer_size 1k; proxy_buffers 4 1k;
          proxy_busy_buffers_size 2k; proxy_temp_file_write_size 2k;''') as n:
            with n.connect() as client:
                client.sendall(b'GET /reserved HTTP/1.0\r\n\r\n')
                reply = http.client.HTTPResponse(client)
                reply.begin()
                try:
                    assert reply.status == 200
                    temp = eventually(lambda: [p for p in (tmp_path / 'proxy').rglob('*')
                                               if p.is_file() and p.stat().st_size > 32768])
                    assert len(temp) == 1
                    libc = ctypes.CDLL(None, use_errno=True)
                    libc.fallocate.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_longlong, ctypes.c_longlong]
                    with temp[0].open('r+b') as file:
                        # FALLOC_FL_KEEP_SIZE reserves disk blocks without
                        # changing the bytes nginx is about to finish writing.
                        assert libc.fallocate(file.fileno(), 1, 0, 1024 * 1024) == 0
                finally:
                    release.set()
                assert reply.read() == prefix + b'!'
            assert n.request('/reserved')[::2] == (200, prefix + b'!')
        file = tmp_path / 'cache' / hashlib.md5(b'/reserved').hexdigest()
        stat = file.stat()
        assert stat.st_blocks * 512 >= stat.st_size + 8 * stat.st_blksize


def test_header_filter_rejects_unsatisfiable_cached_range(tmp_path):
    with origin(lambda *a: response(b'0123456789')) as (up, records):
        with configured(tmp_path, up, 'proxy_force_ranges on;') as n:
            assert n.request('/range')[::2] == (200, b'0123456789')
            code, fields, body = n.request('/range', headers={'Range': 'bytes=100-200'})
            assert code == 416
            assert fields['content-range'] == 'bytes */10'
            assert b'416 Requested Range Not Satisfiable' in body
        assert len(records) == 1


def test_revalidation_clamps_new_oversize_vary_value(tmp_path):
    stale = [False]
    vary = 'X-' + 'v' * 140
    def reply(*args):
        if stale[0]:
            return response(b'', 304, [('Vary', vary), ('Cache-Control', 'max-age=600')])
        return response(b'original', headers=[('ETag', '"original"')])
    with origin(reply) as (up, records):
        def server():
            return configured(tmp_path, up, 'proxy_cache_revalidate on;')
        with server() as n:
            assert n.request('/object')[::2] == (200, b'original')
        file = tmp_path / 'cache' / hashlib.md5(b'/object').hexdigest()
        data = bytearray(file.read_bytes())
        struct.pack_into('@l', data, 8, 1)
        file.write_bytes(data)
        stale[0] = True
        with server() as n:
            code, fields, body = n.request('/object')
            assert (code, fields['x-cache'], body) == (200, 'REVALIDATED', b'original')
        assert len(records) == 2
    updated = file.read_bytes()
    assert updated[187] == 128
    assert updated[188:316] == vary[:128].encode()


def test_revalidation_discards_oversize_etag_length_in_disk_metadata(tmp_path):
    stale = [False]
    with origin(lambda *a: response(b'', 304) if stale[0] else
                response(b'original', headers=[('ETag', '"original"')])) as (up, records):
        def server():
            return configured(tmp_path, up, 'proxy_cache_revalidate on;')
        with server() as n:
            assert n.request('/object')[::2] == (200, b'original')
        file = tmp_path / 'cache' / hashlib.md5(b'/object').hexdigest()
        data = bytearray(file.read_bytes())
        struct.pack_into('@l', data, 8, 1)
        # Exercise the fixed ETag storage boundary on re-reading an entry.
        data[58] = 129
        data[59:187] = b'e' * 128
        file.write_bytes(data)
        stale[0] = True
        with server() as n:
            code, fields, body = n.request('/object')
            assert (code, fields['x-cache'], fields['etag'], body) == (200, 'REVALIDATED', '"original"', b'original')
        assert len(records) == 2
    assert file.read_bytes()[58] == 0


def test_request_creation_failure_releases_cache_lock_with_silent_cleanup(tmp_path):
    from test_r13_memory import limited
    from test_r14_allocations import large_maps
    with origin(lambda *a: response(b'unexpected')) as (up, records):
        expansion = '$large' * 8
        n = quiet(configured(tmp_path, up,
            'proxy_cache_lock on; proxy_set_header X-Large "' + expansion + '";',
            http_extra=large_maps()))
        with limited(n):
            for _ in range(2):
                code, fields, body = n.request('/allocation')
                assert code == 500
                assert b'500 Internal Server Error' in body
        assert records == []
    log = (tmp_path / 'error.log').read_text()
    assert 'malloc(268435' in log and 'failed (12: Cannot allocate memory)' in log
    assert 'stalled cache updating' not in log
    assert list((tmp_path / 'cache').iterdir()) == []


@pytest.mark.parametrize('stop_signal', [signal.SIGQUIT, signal.SIGTERM])
def test_manager_can_stop_during_inactive_cache_sweep(tmp_path, stop_signal):
    import re
    import select
    from test_r3_cache_manager import watch
    with origin(lambda *a: response(b'sweep')) as (up, records):
        with master(configured(tmp_path, up, policy='inactive=1s manager_files=100000 manager_threshold=1m')) as n:
            log = tmp_path / 'error.log'
            match = eventually(lambda: re.search(r'start cache manager process (\d+)', log.read_text()))
            manager = int(match[1])
            os.kill(manager, signal.SIGSTOP)
            fd = None
            try:
                for i in range(1500):
                    code, fields, body = n.request('/sweep/' + str(i))
                    assert (code, fields['x-cache'], body) == (200, 'MISS', b'sweep')
                eventually(lambda: len(list((tmp_path / 'cache').iterdir())) == 1500)
                time.sleep(2)
                fd = watch([tmp_path / 'cache'])
                os.kill(manager, signal.SIGCONT)
                assert select.select([fd], [], [], 15)[0], 'manager did not start deleting inactive entries'
                os.read(fd, 65536)
                os.kill(manager, stop_signal)
                eventually(lambda: f'cache manager process {manager} exited with code 0' in log.read_text())
                assert len(list((tmp_path / 'cache').iterdir())) < 1500
            finally:
                if fd is not None:
                    os.close(fd)
                try:
                    os.kill(manager, signal.SIGCONT)
                except ProcessLookupError:
                    pass
        assert len(records) == 1500


@pytest.mark.parametrize('silent', [False, True])
def test_revalidation_tolerates_concurrent_cache_file_truncation(tmp_path, silent):
    active, idle, stop = threading.Event(), threading.Event(), threading.Event()
    idle.set()
    stale = [False]
    def reply(*args):
        if stale[0]:
            idle.clear()
            active.set()
            return response(b'', 304)
        return response(b'', headers=[('ETag', '"empty"')])
    with origin(reply) as (up, records):
        def server():
            n = configured(tmp_path, up, 'proxy_cache_revalidate on;')
            return quiet(n) if silent else n
        with server() as n:
            assert n.request('/empty')[::2] == (200, b'')
        file = tmp_path / 'cache' / hashlib.md5(b'/empty').hexdigest()
        data = bytearray(file.read_bytes())
        struct.pack_into('@l', data, 8, 1)
        original = bytes(data)
        file.write_bytes(original)
        fd = os.open(file, os.O_RDWR)
        def truncate_and_restore():
            while not stop.is_set():
                active.wait()
                if stop.is_set():
                    break
                while active.is_set() and not stop.is_set():
                    os.ftruncate(fd, 0)
                    os.pwrite(fd, original, 0)
                idle.set()
        racer = threading.Thread(target=truncate_and_restore)
        racer.start()
        stale[0] = True
        try:
            with server() as n:
                for _ in range(300):
                    code, fields, body = n.request('/empty')
                    assert (code, fields['x-cache'], body) == (200, 'REVALIDATED', b'')
                    assert n.request('/barrier')[::2] == (200, b'ready')
                    active.clear()
                    assert idle.wait(5)
                    os.pwrite(fd, original, 0)
        finally:
            stop.set()
            active.set()
            racer.join(timeout=5)
            os.close(fd)
        assert not racer.is_alive()
        assert len(records) == 301
    assert file.read_bytes().endswith(b'\r\n\r\n')
    if silent:
        assert (tmp_path / 'error.log').read_bytes() == b''


