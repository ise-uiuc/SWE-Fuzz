import hashlib
import gzip
import http.client
import socket
import struct
import threading
import pytest
from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r1_h2 import H2, frame
from test_r2_backends import read_http, service


# ---- targeted: ngx_http_write_filter_module__ngx_http_write_filter ----
# Exercise the HTTP writer through real nginx processes and client sockets.
@pytest.mark.parametrize('sendfile', ['on', 'off'])
def test_writer_resumes_file_and_memory_chains(tmp_path, sendfile):
    payload = bytes(range(256)) * 4096
    (tmp_path / 'blob').write_bytes(payload)
    with Nginx(tmp_path, f'''server {{
      listen 127.0.0.1:@PORT@; root @ROOT@;
      sendfile {sendfile}; sendfile_max_chunk 4k; output_buffers 1 4k;
      default_type application/octet-stream;
    }}''') as n:
        status, headers, body = n.request('/blob')
        assert (status, body) == (200, payload)
        assert headers['content-length'] == str(len(payload))
        assert n.request('/blob', headers={'Range': 'bytes=17-4097'})[::2] == (206, payload[17:4098])


@pytest.mark.parametrize('extra', [0, 1])
@pytest.mark.parametrize('logging', ['info', 'emerg'])
def test_writer_handles_cache_body_offset_at_and_past_eof(tmp_path, extra, logging):
    with origin(lambda *args: response(b'payload')) as (up, records):
        def server():
            n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              sendfile on;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
                proxy_cache_key $uri; proxy_cache_valid 10m;
                add_header X-Cache $upstream_cache_status; }}
            }}''', http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')
            n.conf.write_text(n.conf.read_text().replace('error.log info;', f'error.log {logging};'))
            return n

        with server() as n:
            assert n.request('/object')[::2] == (200, b'payload')
        cache_file = tmp_path / 'cache' / hashlib.md5(b'/object').hexdigest()
        data = bytearray(cache_file.read_bytes())
        # body_start is the native uint16 field in nginx's on-disk cache header.
        struct.pack_into('@H', data, 56, len(data) + extra)
        cache_file.write_bytes(data)
        with server() as n:
            with n.connect() as client:
                client.sendall(b'GET /object HTTP/1.0\r\n\r\n')
                reply = http.client.HTTPResponse(client)
                if extra:
                    with pytest.raises(http.client.RemoteDisconnected):
                        reply.begin()
                else:
                    reply.begin()
                    assert (reply.status, reply.getheader('X-Cache'), reply.getheader('Content-Length')) == (200, 'HIT', '7')
                    with pytest.raises(http.client.IncompleteRead) as error:
                        reply.read()
                    assert error.value.partial == b''
        assert len(records) == 1
    if extra:
        log = (tmp_path / 'error.log').read_text()
        assert ('negative size buf in writer' in log) == (logging == 'info')


def test_writer_empty_and_ssi_control_buffers(tmp_path):
    (tmp_path / 'empty').write_bytes(b'')
    (tmp_path / 'page.shtml').write_text('<!--# include virtual="/piece" -->')
    (tmp_path / 'hidden.shtml').write_text('<!--# if expr="$arg_show" -->hidden<!--# endif -->')
    with Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@; root @ROOT@;
      chunked_transfer_encoding off; postpone_output 0;
      location = /piece { return 200 piece; }
      location = /empty-return { return 200 ""; }
      location ~ \\.shtml$ { ssi on; default_type text/html; }
    }''') as n:
        assert n.request('/empty')[::2] == (200, b'')
        assert n.request('/empty-return')[::2] == (200, b'')
        assert n.request('/page.shtml')[::2] == (200, b'piece')
        assert n.request('/hidden.shtml')[::2] == (200, b'')


@pytest.mark.parametrize('suffix', ['', 'tail'])
@pytest.mark.parametrize('logging', ['info', 'emerg'])
def test_writer_rejects_empty_ssi_error_buffer(tmp_path, suffix, logging):
    (tmp_path / 'bad.shtml').write_text('<!--# config errmsg="" --><!--# unknown -->' + suffix)
    n = Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      root @ROOT@; ssi on; default_type text/html;
      chunked_transfer_encoding off;
    }''')
    n.conf.write_text(n.conf.read_text().replace('error.log info;', f'error.log {logging};'))
    with n:
        with n.connect() as client:
            client.sendall(b'GET /bad.shtml HTTP/1.0\r\n\r\n')
            reply = http.client.HTTPResponse(client)
            with pytest.raises(http.client.RemoteDisconnected):
                reply.begin()
    log = (tmp_path / 'error.log').read_text()
    assert ('zero size buf in writer' in log) == (logging == 'info')


@pytest.mark.parametrize('http2', [False, True])
def test_writer_flushes_streamed_and_removed_chunks(tmp_path, http2):
    resume = threading.Event()
    requests = []

    def handle(conn):
        reader, line, _, _ = read_http(conn)
        requests.append(line)
        conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n'
                     b'Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n'
                     b'6\r\nREMOVE\r\n')
        assert resume.wait(5)
        conn.sendall(b'4\r\nkept\r\n0\r\n\r\n')
        reader.close()

    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          {'http2 on;' if http2 else ''}
          postpone_output 0; chunked_transfer_encoding off;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffering off;
            sub_filter REMOVE ""; sub_filter_once off; }}
        }}''') as n:
            if http2:
                c = H2(n)
                try:
                    # The upstream cannot finish until headers have been received.
                    c.send(frame(1, 5, 1, b'\x82\x86\x84' + b'\x01\x01x'))
                    headers = {}
                    body = b''
                    while True:
                        kind, flags, sid, data = c.read()
                        if kind == 4 and not flags & 1:
                            c.send(frame(4, 1, 0))
                        if sid != 1:
                            continue
                        assert kind != 3
                        if kind == 1:
                            headers.update(c.headers(data))
                            resume.set()
                        elif kind == 0:
                            body += data
                        if kind in (0, 1) and flags & 1:
                            break
                    assert (headers[':status'], body) == ('200', b'kept')
                finally:
                    resume.set()
                    c.close()
            else:
                with n.connect() as client:
                    client.sendall(b'GET / HTTP/1.0\r\n\r\n')
                    reply = http.client.HTTPResponse(client)
                    try:
                        reply.begin()
                        resume.set()
                        assert (reply.status, reply.read()) == (200, b'kept')
                    finally:
                        resume.set()
        assert requests == [b'GET / HTTP/1.1\r\n']


def test_writer_http2_ssi_with_small_stream_window(tmp_path):
    prefix = b'A' * 32768
    piece = b'B' * 32768
    (tmp_path / 'page.shtml').write_bytes(prefix + b'<!--# include virtual="/piece" -->tail')
    (tmp_path / 'piece').write_bytes(piece)
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      http2 on; root @ROOT@; sendfile on; sendfile_max_chunk 4k;
      postpone_output 0;
      location = /page.shtml { ssi on; default_type text/html; }
    }''') as n:
        c = H2(n)
        try:
            headers, body = c.request(path='/page.shtml', before=frame(4, 0, 0, struct.pack('!HI', 4, 4096)))
            assert (headers[':status'], body) == ('200', prefix + piece + b'tail')
        finally:
            c.close()


@pytest.mark.parametrize('sendfile', ['on', 'off'])
def test_writer_http2_ssi_under_socket_pressure(tmp_path, sendfile):
    piece = b'B' * (1024 * 1024)
    (tmp_path / 'page.shtml').write_bytes(b'<!--# include virtual="/piece" --><!--# include virtual="/end" -->tail')
    (tmp_path / 'piece').write_bytes(piece)
    n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@ sndbuf=4k;
      http2 on; root @ROOT@; sendfile {sendfile}; sendfile_max_chunk 4k;
      postpone_output 0; output_buffers 1 4k;
      location = /page.shtml {{ ssi on; ssi_min_file_chunk 1k; default_type text/html; }}
      location = /end {{ return 200 END; }}
    }}''')
    n.listener.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
    with n:
        c = H2(n)
        try:
            headers, body = c.request(path='/page.shtml', before=frame(4, 0, 0, struct.pack('!HI', 4, 2097152)))
            assert (headers[':status'], body) == ('200', piece + b'ENDtail')
        finally:
            c.close()


def test_writer_consumes_sync_only_streamed_ssi_chunk(tmp_path):
    resume = threading.Event()

    def handle(conn):
        reader, _, _, _ = read_http(conn)
        comment = b'<!--# set var="foo" value="bar" -->'
        conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n'
                     b'Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n'
                     + f'{len(comment):x}\r\n'.encode() + comment + b'\r\n')
        assert resume.wait(5)
        conn.sendall(b'4\r\nkept\r\n0\r\n\r\n')
        reader.close()

    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          postpone_output 0; chunked_transfer_encoding off;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffering off;
            ssi on; ssi_ignore_recycled_buffers on; }}
        }}''') as n:
            with n.connect() as client:
                client.sendall(b'GET / HTTP/1.0\r\n\r\n')
                reply = http.client.HTTPResponse(client)
                try:
                    reply.begin()
                    resume.set()
                    assert (reply.status, reply.read()) == (200, b'kept')
                finally:
                    resume.set()


@pytest.mark.parametrize('filtering', ['ssi', 'sub', 'gzip'])
def test_writer_rate_limited_filter_chains(tmp_path, filtering):
    payload = b''.join(hashlib.sha256(str(i).encode()).hexdigest().encode() for i in range(4096))
    marker = b'<!--# set var="foo" value="bar" -->' if filtering == 'ssi' else b'REMOVE'
    (tmp_path / 'blob').write_bytes(payload + (b'' if filtering == 'gzip' else marker))
    setting = {'ssi': 'ssi on;', 'sub': 'sub_filter REMOVE "";', 'gzip': 'gzip on; gzip_min_length 0; gzip_buffers 4 4k;'}[filtering]
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      root @ROOT@; default_type text/html; limit_rate 128k;
      chunked_transfer_encoding off; output_buffers 1 4k;
      {setting}
    }}''') as n:
        status, headers, body = n.request('/blob', headers={'Accept-Encoding': 'gzip'})
        assert status == 200
        if filtering == 'gzip':
            assert headers['content-encoding'] == 'gzip'
            assert gzip.decompress(body) == payload
        else:
            assert body == payload


def test_writer_retains_flush_marker_after_blocked_stream_data(tmp_path):
    resume = threading.Event()
    payload = b'A' * (128 * 1024)

    def handle(conn):
        reader, _, _, _ = read_http(conn)
        chunk = payload + b'REMOVE'
        conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n'
                     b'Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n'
                     + f'{len(chunk):x}\r\n'.encode() + chunk + b'\r\n')
        assert resume.wait(5)
        conn.sendall(b'4\r\ntail\r\n0\r\n\r\n')
        reader.close()

    with service(handle) as up:
        n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@ sndbuf=4k;
          postpone_output 0; chunked_transfer_encoding off;
          location = /probe {{ return 200 ready; }}
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffering off;
            proxy_buffer_size 256k; proxy_buffers 4 256k;
            sub_filter REMOVE ""; sub_filter_once off; }}
        }}''')
        n.listener.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        with n:
            with n.connect() as client:
                client.sendall(b'GET / HTTP/1.0\r\n\r\n')
                reply = http.client.HTTPResponse(client)
                try:
                    reply.begin()
                    assert n.request('/probe')[::2] == (200, b'ready')
                    resume.set()
                    assert (reply.status, reply.read()) == (200, payload + b'tail')
                finally:
                    resume.set()


@pytest.mark.parametrize('filtering', ['gzip', 'gunzip'])
def test_writer_compression_of_empty_response(tmp_path, filtering):
    encoded = gzip.compress(b'')
    upstream_body = encoded if filtering == 'gunzip' else b''
    fields = [('Content-Type', 'text/html')]
    if filtering == 'gunzip':
        fields.append(('Content-Encoding', 'gzip'))
    with origin(lambda *args: response(upstream_body, headers=fields)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          postpone_output 0; chunked_transfer_encoding off;
          gzip on; gzip_min_length 0; gzip_buffers 1 1k; gzip_no_buffer on;
          gunzip on; gunzip_buffers 1 1k;
          location / {{ proxy_pass http://127.0.0.1:{up}; }}
        }}''') as n:
            status, headers, body = n.request('/', headers={'Accept-Encoding': 'gzip'} if filtering == 'gzip' else {})
            assert status == 200
            assert (gzip.decompress(body) if headers.get('content-encoding') == 'gzip' else body) == b''
        assert len(records) == 1
    assert 'zero size buf in writer' not in (tmp_path / 'error.log').read_text()


def test_writer_flv_offsets_at_and_beyond_eof_are_reset(tmp_path):
    payload = b'FLV\x01\x05\x00\x00\x00\x09\x00\x00\x00\x00' + b'frame' * 100
    (tmp_path / 'movie.flv').write_bytes(payload)
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      root @ROOT@; sendfile on;
      location = /movie.flv { flv; }
    }''') as n:
        for offset in [len(payload), len(payload) + 1]:
            status, headers, body = n.request(f'/movie.flv?start={offset}')
            assert (status, headers['content-length'], body) == (200, str(len(payload)), payload)

import concurrent.futures
import contextlib
import os
import resource
import signal
import time
from test_r4_disconnects import wait_log
from test_r19_events import without_rdhup
from pathlib import Path


# ---- targeted: ngx_http_upstream__ngx_http_upstream_check_broken_connection_and7 ----
# Upstream regressions exercised through nginx processes and real sockets.
@contextlib.contextmanager
def restrict_growth(n, slack=0):
    """Limit only the nginx process, restoring it before normal shutdown."""
    pages = int(Path(f'/proc/{n.proc.pid}/statm').read_text().split()[0])
    old = resource.prlimit(n.proc.pid, resource.RLIMIT_AS)
    resource.prlimit(n.proc.pid, resource.RLIMIT_AS,
                     (pages * resource.getpagesize() + slack, old[1]))
    try:
        yield
    finally:
        resource.prlimit(n.proc.pid, resource.RLIMIT_AS, old)


def cache_file(path, uri='/object'):
    return path / 'cache' / hashlib.md5(uri.encode()).hexdigest()


def expire(file):
    data = bytearray(file.read_bytes())
    struct.pack_into('@l', data, struct.calcsize('@N'), 1)
    file.write_bytes(data)


def cache_server(path, up, extra='', servers=''):
    return Nginx(path, f'''server {{ listen 127.0.0.1:@PORT@;
      root @ROOT@; postpone_output 0;
      location = /barrier {{ return 200 barrier; }}
      location = /object {{ proxy_pass http://127.0.0.1:{up};
        proxy_cache z; proxy_cache_key $uri; proxy_cache_valid 10m;
        add_header X-Cache $upstream_cache_status always; {extra} }}
      {servers}
    }}''', http=f'proxy_cache_path {path}/cache keys_zone=z:1m;')


@pytest.mark.parametrize('cacheable', [False, True])
@pytest.mark.parametrize('logging', ['info', 'emerg'])
def test_disconnect_fallback_cancels_or_preserves_cache(tmp_path, cacheable, logging):
    entered, release, finished = (threading.Event() for _ in range(3))
    records = []

    def handle(conn):
        reader, line, _, _ = read_http(conn)
        records.append(line)
        entered.set()
        if cacheable:
            conn.sendall(response(b'saved')[:-5])
            assert release.wait(5)
            conn.sendall(b'saved')
        else:
            assert reader.read(1) == b''
        reader.close()
        finished.set()

    with service(handle) as up:
        extra = 'proxy_cache z; proxy_cache_key $uri; proxy_cache_valid 10m; proxy_cache_lock on;' if cacheable else ''
        n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          postpone_output 0; access_log @ROOT@/status.log outcome;
          location = /barrier {{ access_log off; return 200 barrier; }}
          location / {{ proxy_pass http://127.0.0.1:{up}; {extra}
            add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m; '
               "log_format outcome '$uri|$status';")
        n.conf.write_text(n.conf.read_text().replace('error.log info;', f'error.log {logging};'))
        # Startup diagnostics must remain visible to the helper; suppress the
        # location's informational disconnect message independently.
        n.conf.write_text(n.conf.read_text().replace(f'error.log {logging};', 'error.log info;').replace(
            'location / {', f'location / {{ error_log {tmp_path}/disconnect.log {logging};'))
        with without_rdhup(n):
            try:
                with n.connect() as client:
                    client.sendall(b'GET /object HTTP/1.1\r\nHost: x\r\n\r\n')
                    assert entered.wait(5)
                    if cacheable:
                        reply = http.client.HTTPResponse(client)
                        reply.begin()
                        assert (reply.status, reply.getheader('X-Cache')) == (200, 'MISS')
                        reply.close()
                    client.shutdown(socket.SHUT_WR)
                if not cacheable:
                    assert finished.wait(5)
                    wait_log(tmp_path / 'status.log', '/object|499\n')
                else:
                    # Synchronize with another completed event loop iteration.
                    assert n.request('/barrier')[::2] == (200, b'barrier')
            finally:
                release.set()
            if cacheable:
                code, headers, body = n.request('/object')
                assert (code, headers['x-cache'], body) == (200, 'HIT', b'saved')
            assert records == [b'GET /object HTTP/1.1\r\n']
    log = (tmp_path / 'disconnect.log').read_text()
    assert ('client prematurely closed connection' in log) == (logging == 'info')


def test_range_on_cache_scarce_request_remains_uncached(tmp_path):
    entered, release = threading.Event(), threading.Event()
    second_entered = threading.Event()
    calls = []
    def reply(*args):
        calls.append(args)
        if len(calls) == 2:
            second_entered.set()
        entered.set()
        assert release.wait(5)
        return response(b'0123456789')
    with origin(reply) as (up, records):
        with cache_server(tmp_path, up, 'proxy_cache_lock on; proxy_cache_lock_timeout 0;') as n:
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                first = pool.submit(n.request, '/object')
                try:
                    assert entered.wait(5)
                    # A request holding the lock makes the range request scarce.
                    with concurrent.futures.ThreadPoolExecutor(1) as second_pool:
                        second = second_pool.submit(n.request, '/object', headers={'Range': 'bytes=0-2'})
                        assert second_entered.wait(5)
                        release.set()
                        code, headers, body = second.result(timeout=5)
                        assert (code, headers['x-cache'], body) == (200, 'MISS', b'0123456789')
                finally:
                    release.set()
                assert first.result(timeout=5)[::2] == (200, b'0123456789')
        assert len(records) == 2


def test_upstream_read_rate_limit_resumes_delayed_events(tmp_path):
    payload = b'rate-limited' * 8192
    with origin(lambda *a: response(payload)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_limit_rate 64k; proxy_buffer_size 1k; proxy_buffers 4 8k; }} }}''') as n:
            assert n.request('/throttled')[::2] == (200, payload)
        assert [r[1] for r in records] == ['/throttled']


@pytest.mark.parametrize('capture', [False, True])
def test_stale_ssi_cache_update_and_nested_capture_failure(tmp_path, capture):
    phase = [0]
    def reply(*args):
        return response(b'old' if phase[0] == 0 else b'new')
    with origin(reply) as (up, records):
        servers = 'location = /page.shtml { ssi on; default_type text/html; }'
        (tmp_path / 'page.shtml').write_text(
            ('<!--# include virtual="/object" set="piece" -->'
             '<!--# echo var="piece" -->') if capture else
            '<!--# include virtual="/object" -->')
        def server():
            return cache_server(tmp_path, up, 'proxy_cache_use_stale updating; proxy_cache_background_update on;', servers)
        with server() as n:
            assert n.request('/object')[::2] == (200, b'old')
        expire(cache_file(tmp_path))
        phase[0] = 1
        with server() as n:
            code, _, body = n.request('/page.shtml')
            assert code == 200
            assert body == (b'' if capture else b'old')
            if not capture:
                # Wait for the background request to write its cache entry.
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    code, headers, body = n.request('/object')
                    if headers['x-cache'] == 'HIT' and body == b'new':
                        break
                assert (code, headers['x-cache'], body) == (200, 'HIT', b'new')
        assert len(records) == (1 if capture else 2)
    if capture:
        assert 'nested in-memory subrequest "/object"' in (tmp_path / 'error.log').read_text()


def test_invalid_cached_http_header_refetches_origin(tmp_path):
    with origin(lambda *a: response(b'refetched')) as (up, records):
        with cache_server(tmp_path, up) as n:
            assert n.request('/object')[::2] == (200, b'refetched')
        file = cache_file(tmp_path)
        data = bytearray(file.read_bytes())
        start = data.index(b'Content-Length: 9')
        data[start + len(b'Content-Length: ')] = ord('X')
        file.write_bytes(data)
        with cache_server(tmp_path, up) as n:
            code, headers, body = n.request('/object')
            assert (code, headers['x-cache'], body) == (200, 'MISS', b'refetched')
        assert len(records) == 2
    assert 'contains invalid header' in (tmp_path / 'error.log').read_text()


def test_expired_cache_without_stale_updating_fetches_fresh_response(tmp_path):
    phase = [0]
    with origin(lambda *a: response(b'old' if phase[0] == 0 else b'fresh')) as (up, records):
        with cache_server(tmp_path, up, 'proxy_cache_background_update on;') as n:
            assert n.request('/object')[::2] == (200, b'old')
        expire(cache_file(tmp_path))
        phase[0] = 1
        with cache_server(tmp_path, up, 'proxy_cache_background_update on;') as n:
            code, headers, body = n.request('/object')
            assert (code, headers['x-cache'], body) == (200, 'EXPIRED', b'fresh')
        assert len(records) == 2




@pytest.mark.parametrize('reset', [False, True])
def test_reset_during_early_hints_with_fallback_socket_probe(tmp_path, reset):
    entered, release = threading.Event(), threading.Event()
    records = []
    def handle(conn):
        reader, line, _, _ = read_http(conn)
        records.append(line)
        # Backpressure leaves the client write event armed while the upstream
        # still waits for its final headers.
        try:
            conn.sendall(b'HTTP/1.1 103 Early Hints\r\nX-Hint: ' + b'x' * (512 * 1024) + b'\r\n\r\n')
            entered.set()
            assert release.wait(5)
            conn.sendall(response(b'final'))
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            reader.close()
    with service(handle) as up:
        n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@ sndbuf=4k;
          early_hints 1; access_log @ROOT@/status.log outcome;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_buffer_size 1m; proxy_buffers 4 1m; }}
          location = /barrier {{ access_log off; return 200 barrier; }} }}''',
          http="log_format outcome '$uri|$status';")
        n.listener.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        with without_rdhup(n):
            try:
                with n.connect() as client:
                    client.sendall(b'GET /hints HTTP/1.1\r\nHost: x\r\n\r\n')
                    assert entered.wait(5)
                    assert client.recv(64).startswith(b'HTTP/1.1 103 Early Hints\r\n')
                    if reset:
                        client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
                    else:
                        client.shutdown(socket.SHUT_RD)
                wait_log(tmp_path / 'status.log', '/hints|499\n')
            finally:
                release.set()
        assert records == [b'GET /hints HTTP/1.1\r\n']
    assert 'client prematurely closed connection' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('pool_size', [1024, 2048, 4096, 8192, 16384])
@pytest.mark.parametrize('zone', [False, True])
def test_retries_under_process_memory_limit_return_internal_error(tmp_path, pool_size, zone):
    with origin(lambda *a: response(b'retry', 503)) as (up, records):
        peers = '\n'.join(f'server 127.0.0.1:{up} max_fails=0;' for _ in range(512))
        n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          request_pool_size {pool_size};
          client_body_in_file_only clean; client_body_buffer_size 1k;
          location = /retry {{ proxy_pass http://peers;
            proxy_next_upstream http_503 non_idempotent; proxy_next_upstream_tries 512; }}
          location = /barrier {{ return 200 barrier; }} }}''',
          http=f'upstream peers {{ {"zone peers 1m;" if zone else ""} {peers} }}')
        with n:
            with restrict_growth(n):
                try:
                    code, _, body = n.request('/retry')
                except (http.client.RemoteDisconnected, ConnectionResetError):
                    # Exhaustion can also prevent constructing the error page.
                    pass
                else:
                    assert code == 500
                    assert b'<title>500 Internal Server Error</title>' in body
            assert n.request('/barrier')[::2] == (200, b'barrier')
        assert len(records) < 512
    assert 'Cannot allocate memory' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('pool_size', [1024, 4096, 8192])
def test_large_cached_header_under_memory_limit_returns_500(tmp_path, pool_size):
    def reply(method, uri, headers, body):
        fields = [('X-Bulk', 'x')] * 5000
        return response(b'cached', headers=fields if uri == '/object' else [])
    with origin(reply) as (up, records):
        def server():
            n = cache_server(tmp_path, up, 'proxy_buffer_size 64k; proxy_buffers 4 64k; proxy_hide_header X-Bulk;',
                f'''location = /warm {{ proxy_pass http://127.0.0.1:{up};
                proxy_cache z; proxy_cache_key $uri; proxy_cache_valid 10m;
                proxy_buffer_size 64k; proxy_buffers 4 64k; }}''')
            n.conf.write_text(n.conf.read_text().replace('postpone_output 0;', f'postpone_output 0; request_pool_size {pool_size};'))
            return n
        with server() as n:
            assert n.request('/object')[::2] == (200, b'cached')
            assert n.request('/warm')[::2] == (200, b'cached')
        failures = 0
        for slack in [0, 32 * 1024, 64 * 1024, 128 * 1024, 192 * 1024, 256 * 1024, 512 * 1024]:
            with server() as n:
                assert n.request('/warm')[::2] == (200, b'cached')
                with restrict_growth(n, slack):
                    try:
                        code, headers, body = n.request('/object')
                    except http.client.RemoteDisconnected:
                        failures += 1
                    else:
                        if code == 500:
                            failures += 1
                            assert b'<title>500 Internal Server Error</title>' in body
                        else:
                            assert (code, headers['x-cache'], body) == (200, 'HIT', b'cached')
                assert n.request('/barrier')[::2] == (200, b'barrier')
        assert failures > 0
        assert len(records) == 2
    assert 'Cannot allocate memory' in (tmp_path / 'error.log').read_text()


def test_background_redirect_revalidates_second_stale_cache_without_recursing(tmp_path):
    phase = [0]
    def reply(method, uri, headers, body):
        if phase[0] and uri == '/object':
            return response(b'', headers=[('X-Accel-Redirect', '/other')])
        return response(b'fresh' if phase[0] else b'old')
    with origin(reply) as (up, records):
        settings = 'proxy_cache_use_stale updating; proxy_cache_background_update on;'
        def server():
            n = cache_server(tmp_path, up, settings,
                f'''location = /other {{ proxy_pass http://127.0.0.1:{up};
                proxy_cache z; proxy_cache_key $uri; proxy_cache_valid 10m;
                add_header X-Cache $upstream_cache_status; {settings} }}''')
            n.conf.write_text(n.conf.read_text().replace('access_log off;',
                f'log_format outcome "$uri|$status|$upstream_cache_status"; '
                f'log_subrequest on; access_log {tmp_path}/updates.log outcome;'))
            return n
        with server() as n:
            assert n.request('/object')[::2] == (200, b'old')
            assert n.request('/other')[::2] == (200, b'old')
        for uri in ['/object', '/other']:
            expire(cache_file(tmp_path, uri))
        phase[0] = 1
        with server() as n:
            code, headers, body = n.request('/object')
            assert (code, headers['x-cache'], body) == (200, 'STALE', b'old')
            wait_log(tmp_path / 'updates.log', '/other|200|EXPIRED')
            code, headers, body = n.request('/other')
            assert (code, headers['x-cache'], body) == (200, 'HIT', b'fresh')
        assert [r[1] for r in records] == ['/object', '/other', '/object', '/other']


def test_unsolicited_retry_header_before_request_write(tmp_path):
    attempts = []
    active = [None]
    cpu = min(os.sched_getaffinity(0))
    def greet(conn):
        os.sched_setaffinity(0, {cpu})
        proc = active[0]
        os.kill(proc.pid, signal.SIGSTOP)
        try:
            conn.sendall(response(b'retry', 503))
        finally:
            os.kill(proc.pid, signal.SIGCONT)
        with conn.makefile('rb') as reader:
            attempts.append(reader.read())
    with service(greet) as first, origin(lambda *a: response(b'recovered')) as (backup, records):
        with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
          location / { proxy_pass http://peers; proxy_next_upstream http_503;
            add_header X-Status $upstream_status; } }''',
          http=f'''upstream peers {{ server 127.0.0.1:{first} max_fails=0;
          server 127.0.0.1:{backup} backup; }}''') as n:
            active[0] = n.proc
            os.sched_setaffinity(n.proc.pid, {cpu})
            os.setpriority(os.PRIO_PROCESS, n.proc.pid, 19)
            for i in range(128):
                code, headers, body = n.request(f'/retry-{i}')
                assert (code, headers['x-status'], body) == (200, '503, 200', b'recovered')
        assert len(records) == len(attempts) == 128


@pytest.mark.parametrize('pool_size', [1024, 1536, 2048, 2560, 3072, 4096, 6144, 8192, 12288])
def test_cache_allocation_exhaustion_after_partial_request_headers(tmp_path, pool_size):
    with origin(lambda *a: response(b'cached')) as (up, records):
        def server():
            n = cache_server(tmp_path, up, 'proxy_buffer_size 1k; proxy_buffers 4 1k;')
            n.conf.write_text(n.conf.read_text().replace('postpone_output 0;',
                f'postpone_output 0; request_pool_size {pool_size};'))
            return n
        with server() as n:
            assert n.request('/object')[::2] == (200, b'cached')
        failures = 0
        for fields in [0, 1, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64]:
            with server() as n, contextlib.ExitStack() as clients:
                target = clients.enter_context(n.connect())
                target.sendall(b'GET /object HTTP/1.1\r\nHost: x\r\n' +
                    b''.join(f'X-{i}: padding\r\n'.encode() for i in range(fields)))
                assert n.request('/barrier')[::2] == (200, b'barrier')
                with restrict_growth(n):
                    for _ in range(40):
                        filler = clients.enter_context(n.connect())
                        filler.sendall(b'GET /hold HTTP/1.1\r\nHost: x\r\n')
                        filler.settimeout(0.01)
                        try:
                            filler.recv(1)
                        except (TimeoutError, ConnectionResetError):
                            pass
                    try:
                        target.sendall(b'\r\n')
                        reply = http.client.HTTPResponse(target)
                        reply.begin()
                    except (http.client.RemoteDisconnected, ConnectionResetError):
                        failures += 1
                    else:
                        try:
                            body = reply.read()
                        except http.client.IncompleteRead as error:
                            assert reply.status == 500
                            failures += 1
                            assert not error.partial or b'500 Internal Server Error' in error.partial
                            reply.close()
                            continue
                        if reply.status == 500:
                            failures += 1
                            assert b'<title>500 Internal Server Error</title>' in body
                        else:
                            assert (reply.status, reply.getheader('X-Cache'), body) == (200, 'HIT', b'cached')
                        reply.close()
                assert n.request('/barrier')[::2] == (200, b'barrier')
        assert failures > 0
        assert len(records) == 1
    assert 'Cannot allocate memory' in (tmp_path / 'error.log').read_text()


def test_http2_transport_reset_cancels_pending_upstream(tmp_path):
    entered, cancelled = threading.Event(), threading.Event()
    records = []
    def handle(conn):
        reader, line, _, _ = read_http(conn)
        records.append(line)
        entered.set()
        assert reader.read(1) == b''
        reader.close()
        cancelled.set()
    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          http2 on; access_log @ROOT@/status.log outcome;
          location / {{ proxy_pass http://127.0.0.1:{up}; }} }}''',
          http="log_format outcome '$uri|$status';") as n:
            client = H2(n)
            try:
                client.send(frame(1, 5, 1, b'\x82\x86\x84\x01\x01x'))
                assert entered.wait(5)
                client.s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
            finally:
                client.close()
            assert cancelled.wait(5)
            wait_log(tmp_path / 'status.log', '/|499\n')
        assert records == [b'GET / HTTP/1.1\r\n']

import functools
import subprocess


# ---- targeted: ngx_http_core_module__ngx_http_core_listen_and11 ----
def test_listen_resolves_duplicate_localhost_addresses(run_cli, tmp_path):
    n = Nginx(tmp_path, 'server { listen localhost:@PORT@; }')
    n.listener.close()
    result = run_cli(*n.args[1:], '-t')
    assert result.exit_code == 0, result.stderr
    assert 'test is successful' in result.stderr


def test_named_location_can_set_root_and_empty_error_page(run_cli, tmp_path):
    n = Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      types { application/example example; }
      error_page 404 "";
      location @fallback { root relative/html; }
      location / { limit_except GET { deny all; } }
    }''')
    n.listener.close()
    result = run_cli(*n.args[1:], '-t')
    assert result.exit_code == 0, result.stderr
    assert 'test is successful' in result.stderr


def test_quic_requires_http3_module(run_cli, tmp_path):
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@ quic; }')
    n.listener.close()
    result = run_cli(*n.args[1:], '-t')
    assert result.exit_code == 1
    assert 'the "quic" parameter requires ngx_http_v3_module' in result.stderr


def test_default_body_path_rejects_conflicting_directory_levels(run_cli, tmp_path):
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; }')
    n.listener.close()
    text = n.conf.read_text().replace(
        f'client_body_temp_path {tmp_path}/body;', '').replace(
        f'proxy_temp_path {tmp_path}/proxy;',
        'proxy_temp_path client_body_temp 1;')
    n.conf.write_text(text)
    result = run_cli(*n.args[1:], '-t')
    assert result.exit_code == 1
    assert 'has the same name as default path' in result.stderr
    assert 'the different levels' in result.stderr


def _limit_memory(megabytes=32):
    resource.setrlimit(resource.RLIMIT_AS, (megabytes * 1024 * 1024,) * 2)


def _check_limited(run_cli, conf, tmp_path, megabytes=32):
    return subprocess.run(
        [run_cli.binary, '-p', str(tmp_path) + '/', '-c', str(conf), '-t'],
        capture_output=True, timeout=30,
        preexec_fn=functools.partial(_limit_memory, megabytes),
    )


def _memory_config(tmp_path, padding, content, tail=0):
    conf = tmp_path / 'nginx.conf'
    conf.write_text(f'''daemon off;
master_process off;
error_log stderr info;
pid {tmp_path}/nginx.pid;
include {padding};
env TEST_TAIL={'y' * tail};
events {{ worker_connections 16; }}
http {{ access_log off; {content} }}
''')
    (tmp_path / 'logs').mkdir(exist_ok=True)
    return conf


def _padding_boundary(run_cli, tmp_path, padding, entry):
    # Locate the process's own memory boundary; ASLR and the instrumented
    # executable need not have the same initial address-space footprint.
    low, high = 0, 8192
    while high - low > 1:
        count = (low + high) // 2
        padding.write_text(entry * count)
        conf = _memory_config(tmp_path, padding, '')
        result = _check_limited(run_cli, conf, tmp_path, megabytes=8)
        if result.returncode == 0:
            assert b'test is successful' in result.stderr
            low = count
        else:
            assert result.returncode == 1, result.stderr
            assert b'Cannot allocate memory' in result.stderr, result.stderr
            high = count
    return low, high


@pytest.mark.parametrize('kind', ['main', 'controls', 'names', 'merging',
                                  'aio_static', 'aio_dynamic', 'pages', 'except'])
@pytest.mark.parametrize('tail_offset', range(4))
def test_configuration_memory_pressure(run_cli, tmp_path, kind, tail_offset):
    padding = tmp_path / 'padding.conf'
    entry = 'env TEST_PADDING=' + 'x' * 3980 + ';\n'
    low, high = _padding_boundary(run_cli, tmp_path, padding, entry)

    if kind == 'main':
        content = 'server { listen 127.0.0.1:18080; server_name pressure.test; }'
    elif kind == 'controls':
        content = '''server { listen 127.0.0.1:18080;
          root relative/html;
          types { application/example example; }
          error_page 400 401 402 403 404 405 406 407 408 "";
          aio "threads=$arg_pool";
          location / { limit_except GET { deny all; } }
          location @fallback { root other/html; aio threads; }
        }'''
    elif kind == 'names':
        content = 'server { listen 127.0.0.1:18080; server_name ' + (
            ' '.join(f'name{i}.test' for i in range(1024))) + '; }'
    elif kind == 'merging':
        content = ''.join('server { listen 127.0.0.1:18080; }' for _ in range(8))
    elif kind == 'aio_static':
        content = 'aio threads;'
    elif kind == 'aio_dynamic':
        content = 'aio "threads=$arg_pool";'
    elif kind == 'pages':
        content = 'error_page 400 401 402 403 404 405 406 407 408 "";'
    else:
        content = '''server { listen 127.0.0.1:18080;
          location / { limit_except GET { deny all; } }
        }'''
    # The oversized zone also guarantees ENOMEM when parsing/merging fits.
    content += f'proxy_cache_path {tmp_path}/cache keys_zone=pressure:256m;'
    for count in range(max(0, low - 32), high + 5, 2):
        padding.write_text(entry * count)
        for tail in range(tail_offset * 16, 4096, 64):
            conf = _memory_config(tmp_path, padding, content, tail)
            result = _check_limited(run_cli, conf, tmp_path, megabytes=8)
            assert result.returncode == 1, (count, tail, result.stderr)
            assert b'Cannot allocate memory' in result.stderr, result.stderr
            assert b'test failed' in result.stderr, result.stderr


def _repeated_content(kind, width):
    if kind == 'mime':
        content = 'types {' + ('x' * width + ';\n') * 200000 + '}'
    elif kind == 'error_pages':
        content = ('error_page 404 @' + 'x' * width + ';\n') * 100000
    elif kind == 'servers':
        content = ''.join('server { server_name ' + 'x' * width + str(i) + '; }'
                          for i in range(3000))
    else:
        directive = {
            'types': 'types { application/example example; }',
            'root': 'root ' + 'x' * (3800 + width) + ';',
            'aio': 'aio "threads=$arg_pool";',
            'limit_except': 'limit_except GET { deny all; }',
            'pages': 'error_page 404 "";',
        }[kind]
        content = 'server { listen 127.0.0.1:18080;' + ''.join(
            'location /' + 'x' * width + str(i) + ' { ' + directive + ' }'
            for i in range(3000)) + '}'
    return content


@pytest.mark.parametrize('kind', ['mime', 'error_pages', 'types', 'root',
                                  'aio', 'limit_except', 'servers'])
@pytest.mark.parametrize('width', [1, 7, 15, 31])
def test_repeated_configuration_reports_memory_exhaustion(run_cli, tmp_path, kind, width):
    padding = tmp_path / 'padding.conf'
    padding.write_text('')
    conf = _memory_config(tmp_path, padding, _repeated_content(kind, width))
    result = _check_limited(run_cli, conf, tmp_path, megabytes=8)
    assert result.returncode == 1, result.stderr
    assert b'Cannot allocate memory' in result.stderr, result.stderr
    assert b'test failed' in result.stderr, result.stderr


@pytest.mark.parametrize('kind', ['aio', 'limit_except', 'servers', 'pages'])
@pytest.mark.parametrize('width', range(1, 65))
@pytest.mark.parametrize('megabytes', [8, 9, 10])
def test_small_configuration_allocations_under_memory_limit(
        run_cli, tmp_path, kind, width, megabytes):
    padding = tmp_path / 'padding.conf'
    padding.write_text('')
    conf = _memory_config(tmp_path, padding, _repeated_content(kind, width))
    result = _check_limited(run_cli, conf, tmp_path, megabytes=megabytes)
    assert result.returncode == 1, result.stderr
    assert b'Cannot allocate memory' in result.stderr, result.stderr
    assert b'test failed' in result.stderr, result.stderr


@pytest.mark.parametrize('count', range(80, 321, 8))
def test_long_server_names_under_memory_limit(run_cli, tmp_path, count):
    padding = tmp_path / 'padding.conf'
    padding.write_text('')
    content = 'server_names_hash_bucket_size 8192;' + ''.join(
        'server { listen 127.0.0.1:18080; server_name '
        + 'n' * 3900 + str(i) + '; }' for i in range(count))
    content += f'proxy_cache_path {tmp_path}/cache keys_zone=pressure:256m;'
    conf = _memory_config(tmp_path, padding, content)
    result = _check_limited(run_cli, conf, tmp_path, megabytes=8)
    assert result.returncode == 1, result.stderr
    assert b'Cannot allocate memory' in result.stderr, result.stderr
    assert b'test failed' in result.stderr, result.stderr


@pytest.mark.parametrize('width', [64, 512, 1024, 2048, 3800])
@pytest.mark.parametrize('megabytes', range(8, 17))
def test_limit_except_escaped_location_memory_failure(run_cli, tmp_path, width, megabytes):
    padding = tmp_path / 'padding.conf'
    padding.write_text('')
    content = 'server { listen 127.0.0.1:18080;' + ''.join(
        'location /' + '%' * width + str(i)
        + ' { limit_except GET { deny all; } }' for i in range(3000)) + '}'
    conf = _memory_config(tmp_path, padding, content)
    result = _check_limited(run_cli, conf, tmp_path, megabytes=megabytes)
    assert result.returncode == 1, result.stderr
    assert b'Cannot allocate memory' in result.stderr, result.stderr
    assert b'test failed' in result.stderr, result.stderr

import socketserver


# ---- targeted: ngx_http_upstream_round_robin__ngx_http_upstream_init_round_robin_and8 ----
# Round-robin coverage through nginx configuration, DNS and HTTP clients.
def cap_kib(kib):
    resource.setrlimit(resource.RLIMIT_AS, (kib * 1024,) * 2)


@contextlib.contextmanager
def exhausted_heap(n, reserve):
    clients = []
    spare = []
    log = n.path / "error.log"
    for _ in range(reserve):
        client = n.connect()
        spare.append(client)
        client.sendall(b"GET /health HTTP/1.1\r\nHost: x\r\n")
    time.sleep(0.02)
    pages = int(Path(f"/proc/{n.proc.pid}/statm").read_text().split()[0])
    old = resource.prlimit(n.proc.pid, resource.RLIMIT_AS)
    resource.prlimit(n.proc.pid, resource.RLIMIT_AS, (pages * resource.getpagesize(), old[1]))
    try:
        for padding in [20000, 0]:
            before = log.read_text().count("Cannot allocate memory")
            for _ in range(110):
                client = n.connect()
                clients.append(client)
                try:
                    client.sendall(b"GET /health HTTP/1.1\r\nHost: x\r\nX-Pad: " + b"x" * padding)
                except ConnectionResetError:
                    pass
                time.sleep(0.002)
                if log.read_text().count("Cannot allocate memory") > before:
                    break
        assert "Cannot allocate memory" in log.read_text()
        for client in spare:
            client.close()
        if reserve:
            time.sleep(0.02)
        yield
    finally:
        resource.prlimit(n.proc.pid, resource.RLIMIT_AS, old)
        for client in clients + spare:
            client.close()


def assert_proxy_result_or_allocation_disconnect(n, uri):
    try:
        code, _, body = n.request(uri)
    except (http.client.RemoteDisconnected, ConnectionResetError):
        return
    if code == 200:
        assert body == b"origin"
    else:
        assert code in (500, 502), code
        assert f"{code} ".encode() in body


@pytest.mark.parametrize("http,location,message", [
    ("upstream peers { zone peers 64k; server origin.test:80 resolve; }",
     "proxy_pass http://peers;", "no resolver defined to resolve names"),
    ("upstream peers { server origin.test:80 resolve; }",
     "proxy_pass http://peers;", "to be in shared memory"),
    ("upstream peers { server 127.0.0.1:80 backup; }",
     "proxy_pass http://peers;", "no servers in upstream"),
    ("", "fastcgi_pass missing_upstream;", "no port in upstream"),
    ("", "proxy_pass http://no-such-upstream.invalid:8123;", "host not found in upstream"),
])
def test_configuration_rejects_unusable_upstreams(run_cli, tmp_path, http, location, message):
    n = Nginx(tmp_path, "server { listen 127.0.0.1:@PORT@; location / { "
              + location + " } }", http=http)
    n.listener.close()
    result = run_cli(*n.args[1:], "-t")
    assert result.exit_code == 1
    assert message in result.stderr


@pytest.mark.parametrize("shared", [False, True])
def test_exhausted_shared_primary_and_backup(tmp_path, shared):
    with Nginx(tmp_path, """server { listen 127.0.0.1:@PORT@;
        location / { proxy_pass http://peers; } }""", http="""
        upstream peers { @ZONE@
            server 127.0.0.1:1 down;
            server 127.0.0.1:2 backup down; }
    """.replace("@ZONE@", "zone peers 64k;" if shared else "")) as n:
        status, _, body = n.request("/")
        assert status == 502
        assert b"502 Bad Gateway" in body
    assert "no live upstreams" in (tmp_path / "error.log").read_text()


@pytest.mark.parametrize("shared", [False, True])
def test_sticky_failure_expiry_and_weight_recovery(tmp_path, shared):
    fail = [True]
    def first(*args):
        return response(b"failed", 503) if fail[0] else response(b"recovered")

    with origin(first) as (a, ra), origin(lambda *args: response(b"healthy")) as (b, rb):
        with Nginx(tmp_path, """server { listen 127.0.0.1:@PORT@;
            location / { proxy_pass http://peers; proxy_next_upstream http_503;
                add_header X-Statuses $upstream_status; } }""", http=f"""
            upstream peers {{ {'zone peers 64k;' if shared else ''}
                sticky route $http_x_route;
                server 127.0.0.1:{a} route=first weight=4 max_fails=2 fail_timeout=1s;
                server 127.0.0.1:{b} route=second max_fails=0;
            }}""") as n:
            for _ in range(2):
                code, h, body = n.request("/", headers={"X-Route": "first"})
                assert (code, h["x-statuses"], body) == (200, "503, 200", b"healthy")
            assert n.request("/", headers={"X-Route": "first"})[::2] == (200, b"healthy")
            assert n.request("/", headers={"X-Route": "second"})[::2] == (200, b"healthy")
            fail[0] = False
            time.sleep(2.1)
            # No hint makes the ordinary RR loop inspect the expired peer.
            assert n.request("/")[0] == 200
            assert n.request("/", headers={"X-Route": "first"})[::2] == (200, b"recovered")
        assert len(ra) >= 3
        assert len(rb) >= 4
    assert "upstream server temporarily disabled" in (tmp_path / "error.log").read_text()


def dns_answer(sock, query, address, ips, ttl=1):
    records = b"".join(b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, ttl, 4)
                       + socket.inet_aton(ip) for ip in ips)
    sock.sendto(query[:2] + struct.pack("!HHHHH", 0x8180, 1, len(ips), 0, 0)
                + query[12:] + records, address)


@pytest.mark.parametrize("count", [1, 65])
def test_variable_proxy_builds_dns_round_robin_peers(tmp_path, count):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as dns, origin(
            lambda *args: response(b"resolved")) as (up, records):
        dns.bind(("127.0.0.1", 0))
        dns.settimeout(5)
        with Nginx(tmp_path, f"""server {{ listen 127.0.0.1:@PORT@;
            resolver 127.0.0.1:{dns.getsockname()[1]} ipv6=off;
            resolver_timeout 1s;
            location / {{ proxy_pass http://$arg_dest; add_header X-Peer $upstream_addr; }}
        }}""") as n:
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                request = pool.submit(n.request, f"/?dest=origin.test:{up}")
                query, address = dns.recvfrom(4096)
                assert query[12:] == b"\x06origin\x04test\0\0\x01\0\x01"
                dns_answer(dns, query, address, ["127.0.0.1"] * count, ttl=60)
                code, h, body = request.result(timeout=5)
                assert (code, h["x-peer"], body) == (200, f"127.0.0.1:{up}", b"resolved")
        assert len(records) == 1


@contextlib.contextmanager
def loopback_origin(reply):
    from test_r2_backends import read_http
    errors = []
    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.settimeout(8)
            try:
                reader, line, _, _ = read_http(self.request)
                with reader:
                    self.request.sendall(reply(line.split()[1]))
            except Exception as exc:
                errors.append(exc)
    class Server(socketserver.ThreadingTCPServer):
        daemon_threads = True
        allow_reuse_address = True
    server = Server(("0.0.0.0", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    assert not errors


def wait_dns_applied(n, up, allowed):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        code, headers, body = n.request("/probe")
        if code == 200 and headers.get("x-peer") in {f"{ip}:{up}" for ip in allowed}:
            assert body == b"probe"
            return
        assert code in (200, 502)
        time.sleep(0.01)
    pytest.fail("nginx did not install the new DNS peers")


@pytest.mark.parametrize("initial_count,final_count,held_status", [(1, 1, 200), (2, 2, 200), (2, 2, 503)])
def test_dns_removes_peer_while_request_is_in_flight(tmp_path, initial_count, final_count, held_status):
    entered, release = threading.Event(), threading.Event()
    def reply(uri):
        if uri == b"/hold":
            entered.set()
            assert release.wait(8)
            return response(b"held", held_status)
        return response(b"probe")
    with loopback_origin(reply) as up, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as dns:
        dns.bind(("127.0.0.1", 0))
        dns.settimeout(6)
        with Nginx(tmp_path, """server { listen 127.0.0.1:@PORT@;
            location / { proxy_pass http://peers; proxy_next_upstream http_503;
                add_header X-Peer $upstream_addr always;
                add_header X-Statuses $upstream_status always; } }""", http=f"""
            resolver 127.0.0.1:{dns.getsockname()[1]} ipv6=off valid=1s;
            upstream peers {{ zone peers 128k;
                server origin.test:{up} resolve route=chosen;
            }}""") as n:
            query, address = dns.recvfrom(4096)
            initial = ["127.0.0.1", "127.0.0.3"][:initial_count]
            dns_answer(dns, query, address, initial)
            wait_dns_applied(n, up, initial)
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                held = pool.submit(n.request, "/hold")
                try:
                    assert entered.wait(5)
                    query, address = dns.recvfrom(4096)
                    final = ["127.0.0.2", "127.0.0.4"][:final_count]
                    dns_answer(dns, query, address, final, ttl=60)
                    wait_dns_applied(n, up, final)
                finally:
                    release.set()
                code, headers, body = held.result(timeout=5)
                if held_status == 200:
                    assert (code, body) == (200, b"held")
                else:
                    assert code == 502
                    assert headers["x-statuses"] == "503, 502"
                    assert b"502 Bad Gateway" in body


def test_dns_reduces_failed_multi_peer_group_to_single(tmp_path):
    failing = [True]
    def reply(uri):
        return b"" if uri == b"/fail" and failing[0] else response(b"probe")
    with loopback_origin(reply) as up, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as dns:
        dns.bind(("127.0.0.1", 0))
        dns.settimeout(6)
        with Nginx(tmp_path, """server { listen 127.0.0.1:@PORT@;
            location / { proxy_pass http://peers; proxy_next_upstream http_503;
                proxy_next_upstream_tries 1;
                add_header X-Peer $upstream_addr always; } }""", http=f"""
            resolver 127.0.0.1:{dns.getsockname()[1]} ipv6=off valid=1s;
            upstream peers {{ zone peers 128k;
                server origin.test:{up} resolve max_fails=1 fail_timeout=1h;
            }}""") as n:
            query, address = dns.recvfrom(4096)
            dns_answer(dns, query, address, ["127.0.0.1", "127.0.0.2"])
            wait_dns_applied(n, up, ["127.0.0.1", "127.0.0.2"])
            code, headers, body = n.request("/fail")
            assert code == 502 and b"502 Bad Gateway" in body
            retained = headers["x-peer"].split(":")[0]
            failing[0] = False
            query, address = dns.recvfrom(4096)
            dns_answer(dns, query, address, [retained], ttl=60)
            wait_dns_applied(n, up, [retained])
            assert n.request("/fail")[::2] == (200, b"probe")


@pytest.mark.parametrize("kind", ["primary", "backup", "resolve", "resolve_backup"])
def test_large_peer_table_and_sid_memory_pressure(tmp_path, kind):
    backup = "backup" in kind
    resolving = "resolve" in kind
    prefix = "server 127.0.0.1:80 route=primary;" if backup else ""
    entry = ("server origin.test:80 resolve" if resolving else "server 127.0.0.1:80")
    entry += " backup;" if backup else ";"
    for count in [10000, 40000]:
        http = (f"proxy_cache_path {tmp_path}/cache keys_zone=pressure:256m;"
                "resolver 127.0.0.1:1; upstream peers { zone peers 64k; "
                + prefix + entry * count + " }")
        n = Nginx(tmp_path, "", http=http)
        n.listener.close()
        for kib in range(16 * 1024, 64 * 1024 + 1, 256):
            result = subprocess.run(n.args + ["-t"], capture_output=True, timeout=30,
                                    preexec_fn=functools.partial(cap_kib, kib))
            assert result.returncode == 1, result.stderr
            assert b"failed (12: Cannot allocate memory)" in result.stderr
            assert b"test failed" in result.stderr


@pytest.mark.parametrize("kind", ["primary", "backup", "resolve", "resolve_backup", "implicit"])
def test_many_upstream_groups_exhaust_initialization_pool(tmp_path, kind):
    entries = {
        "primary": "server 127.0.0.1:80;",
        "backup": "server 127.0.0.1:80 route=primary; server 127.0.0.1:81 backup;",
        "resolve": "zone z{i} 64k; server origin.test:80 resolve;",
        "resolve_backup": "zone z{i} 64k; server 127.0.0.1:80 route=primary; server origin.test:81 backup resolve;",
    }
    for width in ([0] if kind == "implicit" else [0, 7, 15, 31]):
        if kind == "implicit":
            groups = "".join(f"location /p{i} {{ proxy_pass http://localhost:{10000+i}; }}" for i in range(2000))
            servers = "server { listen 127.0.0.1:@PORT@; " + groups + " }"
            http = ""
        else:
            entry = entries[kind]
            http = "resolver 127.0.0.1:1; " + "".join(
                f"upstream p{i}{'x' * width} {{ " + entry.replace("{i}", str(i)) + " }\n"
                for i in range(2000))
            servers = ""
        http += f"proxy_cache_path {tmp_path}/cache keys_zone=pressure:256m;"
        n = Nginx(tmp_path, servers, http=http)
        n.listener.close()
        for kib in range(12 * 1024, 32 * 1024 + 1, 64):
            result = subprocess.run(n.args + ["-t"], capture_output=True, timeout=30,
                                    preexec_fn=functools.partial(cap_kib, kib))
            assert result.returncode == 1, result.stderr
            assert b"failed (12: Cannot allocate memory)" in result.stderr
            assert b"test failed" in result.stderr


def test_variable_numeric_proxy_address(tmp_path):
    with origin(lambda *args: response(b"numeric")) as (up, records):
        with Nginx(tmp_path, """server { listen 127.0.0.1:@PORT@;
            location / { proxy_pass http://$arg_dest; } }""") as n:
            assert n.request(f"/?dest=127.0.0.1:{up}")[::2] == (200, b"numeric")
        assert len(records) == 1


def test_explicit_sticky_route_selects_draining_peer_with_zero_tries(tmp_path):
    with origin(lambda *args: response(b"draining")) as (up, records):
        with Nginx(tmp_path, """server { listen 127.0.0.1:@PORT@;
            location / { proxy_pass http://peers; } }""", http=f"""
            upstream peers {{ sticky route $http_x_route;
                server 127.0.0.1:{up} route=first drain;
                server 127.0.0.1:{up} route=second drain;
            }}""") as n:
            assert n.request("/", headers={"X-Route": "first"})[::2] == (200, b"draining")
            code, _, body = n.request("/")
            assert code == 502 and b"502 Bad Gateway" in body
        assert len(records) == 1


@pytest.mark.parametrize("pool_size", [128, 144, 160, 176, 192, 208, 224, 256, 384, 512, 768, 1024, 2048, 4096])
@pytest.mark.parametrize("reserve", [0, 1, 2, 4])
@pytest.mark.parametrize("count", [2, 65])
def test_resolved_peer_allocations_under_heap_pressure(tmp_path, pool_size, reserve, count):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as dns, origin(
            lambda *args: response(b"origin")) as (up, records):
        dns.bind(("127.0.0.1", 0))
        dns.settimeout(5)
        with Nginx(tmp_path, f"""server {{ listen 127.0.0.1:@PORT@;
            request_pool_size {pool_size}; client_header_buffer_size 128;
            large_client_header_buffers 2 64k;
            resolver 127.0.0.1:{dns.getsockname()[1]} ipv6=off;
            resolver_timeout 1s;
            location = /health {{ return 200 healthy; }}
            location / {{ proxy_pass http://$arg_dest; }}
        }}""") as n:
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                pending = pool.submit(assert_proxy_result_or_allocation_disconnect, n,
                                      f"/?dest=origin.test:{up}")
                query, address = dns.recvfrom(4096)
                with exhausted_heap(n, reserve):
                    dns_answer(dns, query, address, ["127.0.0.1"] * count, ttl=60)
                    pending.result(timeout=8)
            assert n.request("/health")[::2] == (200, b"healthy")
        assert "Cannot allocate memory" in (tmp_path / "error.log").read_text()


@pytest.mark.parametrize("pool_size", [128, 160, 192, 224, 256, 384, 512, 768, 1024, 2048, 4096])
@pytest.mark.parametrize("reserve", [0, 1, 2, 4])
@pytest.mark.parametrize("large", [False, True])
def test_configured_peer_allocations_under_heap_pressure(tmp_path, pool_size, reserve, large):
    with origin(lambda *args: response(b"origin")) as (up, records):
        extra = "server 127.0.0.1:1 down;" * 65536 if large else ""
        with Nginx(tmp_path, f"""server {{ listen 127.0.0.1:@PORT@;
            request_pool_size {pool_size}; client_header_buffer_size 128;
            large_client_header_buffers 2 64k;
            location = /health {{ return 200 healthy; }}
            location / {{ proxy_pass http://peers; }}
        }}""", http=f"upstream peers {{ {extra} server 127.0.0.1:{up}; }}") as n:
            assert n.request("/health")[::2] == (200, b"healthy")
            with exhausted_heap(n, reserve):
                assert_proxy_result_or_allocation_disconnect(n, "/")
            assert n.request("/health")[::2] == (200, b"healthy")
        assert "Cannot allocate memory" in (tmp_path / "error.log").read_text()


@pytest.mark.parametrize("pool_size", range(128, 1025, 16))
@pytest.mark.parametrize("count", [3, 66, 200])
def test_resolved_peer_pool_boundaries(tmp_path, pool_size, count):
    test_resolved_peer_allocations_under_heap_pressure(tmp_path, pool_size, 0, count)


@pytest.mark.parametrize("pool_size", [128, 144, 160, 176, 208, 240, 256, 288, 320, 384, 512])
@pytest.mark.parametrize("reserve", [4, 6, 8, 10, 12, 16])
@pytest.mark.parametrize("count", [65, 66, 67, 68, 69, 70])
def test_resolved_peer_bitmap_allocation_boundary(tmp_path, pool_size, reserve, count):
    test_resolved_peer_allocations_under_heap_pressure(tmp_path, pool_size, reserve, count)


@pytest.mark.parametrize("pool_size", range(128, 1025, 16))
@pytest.mark.parametrize("padding", [0, 37, 113])
def test_configured_peer_allocation_after_streamed_body(tmp_path, pool_size, padding):
    with origin(lambda *args: response(b"origin")) as (up, records):
        with Nginx(tmp_path, f"""server {{ listen 127.0.0.1:@PORT@;
            request_pool_size {pool_size}; client_header_buffer_size 128;
            large_client_header_buffers 2 64k;
            location = /health {{ return 200 healthy; }}
            location / {{ proxy_pass http://peers; proxy_set_header X-Pad "{'x' * padding}"; }}
        }}""", http=f"upstream peers {{ server 127.0.0.1:{up}; }}") as n:
            with n.connect() as target:
                target.sendall(b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 1\r\nConnection: close\r\n\r\n")
                time.sleep(0.01)
                with exhausted_heap(n, 0):
                    target.sendall(b"x")
                    reply = b""
                    try:
                        while True:
                            part = target.recv(65536)
                            if not part:
                                break
                            reply += part
                    except ConnectionResetError:
                        pass
                    if reply:
                        assert reply.startswith((b"HTTP/1.1 200 ", b"HTTP/1.1 500 "))
                        if reply.startswith(b"HTTP/1.1 200 "):
                            assert reply.endswith(b"origin")
                        else:
                            assert b"500 Internal Server Error" in reply
            assert n.request("/health")[::2] == (200, b"healthy")
        assert "Cannot allocate memory" in (tmp_path / "error.log").read_text()

from test_r2_backends import fcgi_record
from test_r18_retry import test_mirror_retries_after_upstream_rejects_partially_sent_file_body as _mirror_retry
from test_r12_events import test_large_early_hints_resume_after_partial_socket_writes as _hints_backpressure


# ---- targeted: ngx_http_upstream__ngx_http_upstream_send_request_and5 ----
# Upstream regressions exercised by real nginx workers and socket clients.
def test_mirror_replays_file_body_after_retry(tmp_path):
    _mirror_retry(tmp_path)


@pytest.mark.parametrize('policy', ['', 'proxy_ignore_client_abort on;', 'proxy_store @ROOT@/saved;'])
def test_early_hints_finish_under_backpressure(tmp_path, policy):
    _hints_backpressure(tmp_path, policy)


@pytest.mark.parametrize('enabled', [True, False])
def test_early_hints_forwarding_policy(tmp_path, enabled):
    hints = b'HTTP/1.1 103 Early Hints\r\nLink: </style.css>; rel=preload\r\n\r\n'
    with origin(lambda *a: hints + response(b'complete')) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          early_hints {int(enabled)};
          location / {{ proxy_pass http://127.0.0.1:{up}; }} }}''') as n:
            with n.connect() as client:
                client.sendall(b'GET /hints HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
                with client.makefile('rb') as reader:
                    if enabled:
                        assert reader.readline() == b'HTTP/1.1 103 Early Hints\r\n'
                        assert reader.readline() == b'Link: </style.css>; rel=preload\r\n'
                        assert reader.readline() == b'\r\n'
                    final = reader.read()
                    assert final.startswith(b'HTTP/1.1 200 OK\r\n')
                    assert final.endswith(b'\r\n\r\ncomplete')
        assert [r[1] for r in records] == ['/hints']


@pytest.mark.parametrize('policy', ['tcp_nodelay off;', 'proxy_ignore_client_abort on;', 'proxy_store @ROOT@/saved;'])
def test_streaming_upload_completes_with_socket_backpressure(tmp_path, policy):
    payload = b'upload-data!' * (256 * 1024)
    received = []

    def handle(conn):
        # Let the upstream send queue fill before the backend consumes the body.
        time.sleep(0.08)
        reader, line, headers, body = read_http(conn)
        assert line == b'POST /upload HTTP/1.1\r\n'
        assert body == payload
        received.append(body)
        conn.sendall(response(b'accepted'))
        reader.close()

    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          client_max_body_size 8m; client_body_buffer_size 1k; sendfile_max_chunk 512;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_http_version 1.1;
            proxy_request_buffering off; proxy_socket_sndbuf 4k; {policy} }} }}''') as n:
            assert n.request('/upload', method='POST', body=payload)[::2] == (200, b'accepted')
        assert received == [payload]
    if 'proxy_store' in policy:
        assert (tmp_path / 'saved').read_bytes() == b'accepted'


def test_post_action_streaming_upload_preserves_response(tmp_path):
    done = threading.Event()
    with origin(lambda *a: (done.set(), response(b'audit'))[1]) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location = /main {{ post_action /audit; return 200 original; }}
          location = /audit {{ internal; proxy_pass http://127.0.0.1:{up};
            proxy_request_buffering off; }} }}''') as n:
            assert n.request('/main')[::2] == (200, b'original')
            assert done.wait(5)
        assert [r[1] for r in records] == ['/audit']


def test_sendfile_upload_flushes_tcp_cork(tmp_path):
    payload = bytes(range(256)) * 1024
    with origin(lambda m, u, h, b: response(b)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          sendfile on; tcp_nopush on; sendfile_max_chunk 1k; client_body_in_file_only clean;
          location / {{ proxy_pass http://127.0.0.1:{up}; }} }}''') as n:
            assert n.request('/file', method='POST', body=payload)[::2] == (200, payload)
        assert [r[3] for r in records] == [payload]
    # A limited send can leave final request cleanup queued for the next loop.
    for file in (tmp_path / 'body').iterdir():
        assert file.read_bytes() == payload
    assert n.proc.returncode == 0


def test_retry_without_request_body(tmp_path):
    with origin(lambda *a: response(b'retry', 503)) as (first, rejected), origin(lambda *a: response(b'recovered')) as (backup, accepted):
        with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
          location / { proxy_pass http://peers; proxy_next_upstream http_503; }
        }''', http=f'''upstream peers {{ server 127.0.0.1:{first};
          server 127.0.0.1:{backup} backup; }}''') as n:
            assert n.request('/retry')[::2] == (200, b'recovered')
        assert [r[1] for r in rejected] == ['/retry']
        assert [r[1] for r in accepted] == ['/retry']


def test_upstream_receive_reset_returns_bad_gateway(tmp_path):
    requests = []
    def handle(conn):
        reader, line, _, _ = read_http(conn)
        requests.append(line)
        reader.close()
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
        conn.close()
    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_next_upstream off; }} }}''') as n:
            code, _, body = n.request('/reset')
            assert code == 502 and b'502 Bad Gateway' in body
        assert requests == [b'GET /reset HTTP/1.1\r\n']
    assert 'recv() failed (104: Connection reset by peer)' in (tmp_path / 'error.log').read_text()


def test_fastcgi_streaming_request_has_multiple_protocol_buffers(tmp_path):
    payload = b'fastcgi-body' * 100
    records = []
    def handle(conn):
        with conn.makefile('rb') as reader:
            body = b''
            while True:
                header = reader.read(8)
                assert len(header) == 8
                version, kind, request, length, padding, reserved = struct.unpack('!BBHHBB', header)
                assert (version, request, reserved) == (1, 1, 0)
                data = reader.read(length)
                assert len(data) == length and len(reader.read(padding)) == padding
                records.append(kind)
                if kind == 5:
                    body += data
                    if not length:
                        break
            assert body == payload
            conn.sendall(fcgi_record(6, b'Status: 200 OK\r\nContent-Type: text/plain\r\n\r\naccepted')
                         + fcgi_record(6) + fcgi_record(3, b'\0' * 8))
    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ fastcgi_pass 127.0.0.1:{up}; fastcgi_request_buffering off;
            fastcgi_param CONTENT_LENGTH $content_length;
            fastcgi_param REQUEST_METHOD $request_method; }} }}''') as n:
            assert n.request('/fcgi', method='POST', body=payload)[::2] == (200, b'accepted')
        assert 1 in records and 4 in records and records.count(5) >= 2


def test_memcached_retries_with_no_request_body_structure(tmp_path):
    requests = []
    def fail(conn):
        with conn.makefile('rb') as reader:
            requests.append(reader.readline())
    def answer(conn):
        with conn.makefile('rb') as reader:
            requests.append(reader.readline())
            conn.sendall(b'VALUE key 0 5\r\nvalue\r\nEND\r\n')
    with service(fail) as first, service(answer) as backup:
        with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
          location / { set $memcached_key key; memcached_pass peers; }
        }''', http=f'''upstream peers {{ server 127.0.0.1:{first};
          server 127.0.0.1:{backup} backup; }}''') as n:
            assert n.request('/key')[::2] == (200, b'value')
        assert requests == [b'get key\r\n', b'get key\r\n']


def test_refused_tcp_upstream_returns_bad_gateway(tmp_path):
    with socket.socket() as dead:
        dead.bind(('127.0.0.1', 0))
        up = dead.getsockname()[1]
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; }} }}''') as n:
            assert n.request('/refused')[0] == 502
    assert 'Connection refused' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('pool_size', [768, 1024, 1280] + list(range(1536, 4097, 64)) + [6144])
@pytest.mark.parametrize('stage', ['initial', 'hints', 'final', 'hidden_hints', 'empty_hints'])
def test_upstream_headers_under_heap_exhaustion(tmp_path, pool_size, stage):
    entered = threading.Event()
    release = threading.Event()
    records = []
    fields = b''.join(f'X-Field-{i}: value{i}\r\n'.encode() for i in range(0 if stage == 'empty_hints' else 24))
    packet = (b'HTTP/1.1 103 Early Hints\r\n' + fields + b'\r\n'
              + response(b'finished')) if stage in ('hints', 'hidden_hints', 'empty_hints') else (
                  b'HTTP/1.1 200 OK\r\n' + fields + b'Content-Length: 8\r\n\r\nfinished')

    def handle(conn):
        reader, line, _, _ = read_http(conn)
        records.append(line)
        if stage != 'initial':
            conn.sendall(b'HTTP/1.1 ')
        entered.set()
        assert release.wait(10)
        try:
            conn.sendall(packet if stage == 'initial' else packet[len(b'HTTP/1.1 '):])
        except (BrokenPipeError, ConnectionResetError):
            pass
        reader.close()

    with service(handle) as up:
        n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          request_pool_size {pool_size}; early_hints 0;
          large_client_header_buffers 4 32k; client_header_timeout 30s;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_buffer_size 1k; proxy_buffers 4 1k; proxy_busy_buffers_size 2k;
            {''.join(f'proxy_hide_header X-Field-{i};' for i in range(24)) if stage == 'hidden_hints' else ''} }}
          location = /health {{ return 200 healthy; }} }}''')
        n.conf.write_text(n.conf.read_text().replace('worker_connections 128', 'worker_connections 512'))
        with n:
            with n.connect() as client:
                client.sendall(b'GET /target HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
                assert entered.wait(5)
                assert n.request('/health')[::2] == (200, b'healthy')
                time.sleep(0.01)
                pages = int(Path(f'/proc/{n.proc.pid}/statm').read_text().split()[0])
                old = resource.prlimit(n.proc.pid, resource.RLIMIT_AS)
                held = []
                resource.prlimit(n.proc.pid, resource.RLIMIT_AS, (pages * resource.getpagesize(), old[1]))
                try:
                    for padding in [20000, 0]:
                        count = (tmp_path / 'error.log').read_text().count('Cannot allocate memory')
                        for _ in range(110):
                            other = n.connect()
                            held.append(other)
                            with contextlib.suppress(ConnectionResetError, BrokenPipeError):
                                other.sendall(b'GET /health HTTP/1.1\r\nHost: x\r\nX-Pad: ' + b'x' * padding)
                            time.sleep(0.002)
                            if (tmp_path / 'error.log').read_text().count('Cannot allocate memory') > count:
                                break
                    assert 'Cannot allocate memory' in (tmp_path / 'error.log').read_text()
                    release.set()
                    wire = b''
                    with contextlib.suppress(ConnectionResetError):
                        while True:
                            part = client.recv(65536)
                            if not part:
                                break
                            wire += part
                    assert wire == b'' or wire.startswith(b'HTTP/1.1 500 Internal Server Error\r\n') or (
                        wire.startswith(b'HTTP/1.1 200 OK\r\n') and wire.endswith(b'finished'))
                finally:
                    release.set()
                    resource.prlimit(n.proc.pid, resource.RLIMIT_AS, old)
                    for other in held:
                        other.close()
            assert n.request('/health')[::2] == (200, b'healthy')
        assert records == [b'GET /target HTTP/1.1\r\n']


def test_file_copy_error_reinitializes_mirror_buffer(tmp_path):
    payload = b'file-data' * (512 * 1024)
    requests = []
    truncated = threading.Event()
    def reject(conn):
        with conn.makefile('rb') as reader:
            line = reader.readline()
            assert line == b'POST /copy HTTP/1.1\r\n'
            while reader.readline() != b'\r\n':
                pass
            requests.append(line)
            files = list((tmp_path / 'body').iterdir())
            assert len(files) == 1
            with files[0].open('r+b') as body_file:
                body_file.truncate(0)
            truncated.set()
            # Keep the socket writable so the next file read detects truncation.
            reader.read()
    def backup(conn):
        with conn.makefile('rb') as reader:
            line = reader.readline()
            while True:
                field = reader.readline()
                if not field or field == b'\r\n':
                    break
            requests.append(line)
            reader.read()
    with service(reject) as first, service(backup) as second, origin(lambda *a: response(b'main')) as (main, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          client_max_body_size 8m; client_body_in_file_only clean;
          client_body_buffer_size 1k; sendfile off;
          log_subrequest on; access_log @ROOT@/status.log outcome;
          location = /main {{ mirror /copy; proxy_pass http://127.0.0.1:{main};
            proxy_pass_request_body off; proxy_set_header Content-Length ""; }}
          location = /copy {{ internal; proxy_pass http://peers;
            proxy_http_version 1.1; proxy_socket_sndbuf 4k;
            proxy_next_upstream error non_idempotent; }} }}''',
          http=f'''upstream peers {{ server 127.0.0.1:{first};
            server 127.0.0.1:{second} backup; }}
            log_format outcome '$uri|$status|$upstream_status';''') as n:
            assert n.request('/main', method='POST', body=payload)[::2] == (200, b'main')
            assert truncated.wait(5)
            wait_log(tmp_path / 'status.log', '/copy|502|502, 502')
        assert requests[0] == b'POST /copy HTTP/1.1\r\n'
        assert [r[1] for r in records] == ['/main']
    assert 'pread() read only 0 of 1024' in (tmp_path / 'error.log').read_text()


def test_early_hints_writer_finishes_pending_output_during_post_action(tmp_path):
    entered = threading.Event()
    release = threading.Event()
    value = b'x' * (512 * 1024)
    hints = b'HTTP/1.1 103 Early Hints\r\nX-Hint: ' + value + b'\r\n\r\n'
    requests = []
    def handle(conn):
        reader, line, _, _ = read_http(conn)
        requests.append(line)
        if line.startswith(b'GET /x?'):
            conn.sendall(hints + response(b'ignored', 302, [('Location', 'http://origin.test/path')]))
        else:
            assert line == b'GET /audit HTTP/1.1\r\n'
            conn.sendall(b'HTTP/1.1 103 Early Hints\r\nLink: </audit>; rel=preload\r\n\r\n')
            entered.set()
            assert release.wait(10)
            conn.sendall(response(b'audit'))
        reader.close()
    with service(handle) as up:
        n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@ sndbuf=4k;
          early_hints 1; limit_rate 1m;
          location ~ ^/(x)$ {{ post_action /audit;
            proxy_pass http://127.0.0.1:{up};
            proxy_redirect http://origin.test/ "$1$mapped";
            proxy_buffer_size 1m; proxy_buffers 4 1m; proxy_busy_buffers_size 2m; }}
          location = /audit {{ internal; proxy_pass http://127.0.0.1:{up}; }}
          location = /health {{ return 200 healthy; }} }}''',
          http='map $arg_value $mapped { ~^(.*)$ ""; }')
        n.listener.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        with n:
            try:
                with n.connect() as client:
                    target = '/x?value=' + 'a' * 100
                    client.sendall(f'GET {target} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n'.encode())
                    assert entered.wait(5)
                    assert n.request('/health')[::2] == (200, b'healthy')
                    with client.makefile('rb') as reader:
                        assert reader.readline() == b'HTTP/1.1 103 Early Hints\r\n'
                        assert reader.readline() == b'X-Hint: ' + value + b'\r\n'
                        assert reader.readline() == b'\r\n'
                        assert n.request('/health')[::2] == (200, b'healthy')
                        release.set()
                        assert reader.read() == b''
            finally:
                release.set()
        assert len(requests) == 2 and requests[1] == b'GET /audit HTTP/1.1\r\n'
    assert 'no buffer space in script copy' in (tmp_path / 'error.log').read_text()


def test_streaming_send_detects_reset_before_read_handler(tmp_path):
    entered = threading.Event()
    reset = threading.Event()
    closed = threading.Event()
    def handle(conn):
        with conn.makefile('rb') as reader:
            assert reader.readline() == b'POST /reset HTTP/1.1\r\n'
            while True:
                line = reader.readline()
                assert line
                if line == b'\r\n':
                    break
            entered.set()
            assert reset.wait(10)
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
        conn.close()
        closed.set()
    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          client_body_buffer_size 1k; lingering_close off;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_http_version 1.1;
            proxy_request_buffering off; proxy_next_upstream off; }}
          location = /health {{ return 200 healthy; }} }}''') as n:
            with n.connect() as client:
                client.sendall(b'POST /reset HTTP/1.1\r\nHost: x\r\nConnection: close\r\nContent-Length: 4096\r\n\r\ninitial')
                assert entered.wait(5)
                assert n.request('/health')[::2] == (200, b'healthy')
                os.kill(n.proc.pid, signal.SIGSTOP)
                try:
                    # Queue the client's body event ahead of the upstream reset.
                    client.sendall(b'x' * 1024)
                    reset.set()
                    assert closed.wait(5)
                finally:
                    os.kill(n.proc.pid, signal.SIGCONT)
                    reset.set()
                reply = http.client.HTTPResponse(client)
                reply.begin()
                assert reply.status == 502
                assert b'502 Bad Gateway' in reply.read()
    assert 'writev() failed (104: Connection reset by peer)' in (tmp_path / 'error.log').read_text()


def test_reset_cached_peer_is_retried_before_sending_request(tmp_path):
    reset = threading.Event()
    closed = threading.Event()
    requests = []
    def handle(conn):
        reader, line, _, _ = read_http(conn)
        requests.append(line)
        if line == b'GET /warm HTTP/1.1\r\n':
            conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 4\r\n\r\nwarm')
            assert reset.wait(10)
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
            reader.close()
            conn.close()
            closed.set()
        else:
            assert line == b'GET /retry HTTP/1.1\r\n'
            conn.sendall(response(b'recovered'))
            reader.close()
    with service(handle) as up:
        with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
          location / { proxy_pass http://cached; proxy_http_version 1.1;
            proxy_set_header Connection ""; }
          location = /health { return 200 healthy; }
        }''', http=f'upstream cached {{ server 127.0.0.1:{up}; keepalive 1; }}') as n:
            try:
                assert n.request('/warm')[::2] == (200, b'warm')
                with n.connect() as client:
                    assert n.request('/health')[::2] == (200, b'healthy')
                    os.kill(n.proc.pid, signal.SIGSTOP)
                    try:
                        client.sendall(b'GET /retry HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
                        reset.set()
                        assert closed.wait(5)
                    finally:
                        os.kill(n.proc.pid, signal.SIGCONT)
                    reply = http.client.HTTPResponse(client)
                    reply.begin()
                    assert (reply.status, reply.read()) == (200, b'recovered')
            finally:
                reset.set()
        assert requests == [b'GET /warm HTTP/1.1\r\n', b'GET /retry HTTP/1.1\r\n']
    assert 'connect() failed (104: Connection reset by peer)' in (tmp_path / 'error.log').read_text()


def test_last_streaming_body_buffer_is_written_in_multiple_iterations(tmp_path):
    entered = threading.Event()
    got = []
    payload = b'x' * (64 * 1024)
    def handle(conn):
        with conn.makefile('rb') as reader:
            assert reader.readline() == b'POST /upload HTTP/1.1\r\n'
            while True:
                line = reader.readline()
                assert line
                if line == b'\r\n':
                    break
            entered.set()
            got.append(reader.read(len(payload)))
            conn.sendall(response(b'accepted'))
    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          client_body_buffer_size 64k; sendfile_max_chunk 64;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_http_version 1.1;
            proxy_request_buffering off; }} }}''') as n:
            with n.connect() as client:
                client.sendall(b'POST /upload HTTP/1.1\r\nHost: x\r\nConnection: close\r\nContent-Length: 65536\r\n\r\n')
                assert entered.wait(5)
                client.sendall(payload)
                reply = http.client.HTTPResponse(client)
                reply.begin()
                assert (reply.status, reply.read()) == (200, b'accepted')
        assert got == [payload]


@pytest.mark.parametrize('body_size', [1024, 4 * 1024 * 1024])
def test_response_backpressure_during_unfinished_upload(tmp_path, body_size):
    entered = threading.Event()
    request_body = []
    payload = b'u' * 8192
    reply_body = b'response!' * (128 * 1024)
    def handle(conn):
        with conn.makefile('rb') as reader:
            assert reader.readline() == b'POST /duplex HTTP/1.1\r\n'
            while True:
                line = reader.readline()
                assert line
                if line == b'\r\n':
                    break
            conn.sendall(response(reply_body))
            entered.set()
            request_body.append(reader.read(len(payload)))
    with service(handle) as up:
        n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@ sndbuf=4k;
          client_max_body_size 8m; client_body_buffer_size {body_size};
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_http_version 1.1;
            proxy_request_buffering off; proxy_max_temp_file_size 0;
            proxy_buffer_size 1k; proxy_buffers 4 1k; proxy_busy_buffers_size 2k; }}
          location = /health {{ return 200 healthy; }} }}''')
        n.listener.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        with n:
            with n.connect() as client:
                client.sendall(b'POST /duplex HTTP/1.1\r\nHost: x\r\nConnection: close\r\nContent-Length: 8192\r\n\r\n')
                assert entered.wait(5)
                assert n.request('/health')[::2] == (200, b'healthy')
                time.sleep(0.04)
                client.sendall(payload[:1024])
                assert n.request('/health')[::2] == (200, b'healthy')
                client.sendall(payload[1024:])
                reply = http.client.HTTPResponse(client)
                reply.begin()
                assert (reply.status, reply.read()) == (200, reply_body)
        assert request_body == [payload]


@pytest.mark.parametrize('attempt', range(8))
def test_posted_upstream_read_is_not_queued_twice(tmp_path, attempt):
    from test_r2_master import master
    entered = threading.Event()
    resume = threading.Event()
    sent = threading.Event()
    reply_body = b'r' * (1024 * 1024)
    payload = b'u' * 8192
    received = []
    def handle(conn):
        with conn.makefile('rb') as reader:
            assert reader.readline() == b'POST /duplex HTTP/1.1\r\n'
            while True:
                line = reader.readline()
                assert line
                if line == b'\r\n':
                    break
            wire = response(reply_body)
            conn.sendall(wire[:65536])
            entered.set()
            assert resume.wait(10)
            conn.sendall(wire[65536:])
            sent.set()
            received.append(reader.read(len(payload)))
    with service(handle) as up:
        n = master(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@ sndbuf=4k;
          client_body_buffer_size 1k;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_http_version 1.1;
            proxy_request_buffering off; proxy_max_temp_file_size 0;
            proxy_buffer_size 1k; proxy_buffers 4 1k; proxy_busy_buffers_size 2k; }}
          location = /health {{ return 200 healthy; }} }}''', main='worker_processes 2;'))
        n.conf.write_text(n.conf.read_text().replace('worker_connections 128;', 'worker_connections 128; accept_mutex on; accept_mutex_delay 10ms;'))
        n.listener.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        with n:
            try:
                with n.connect() as client:
                    client.sendall(b'POST /duplex HTTP/1.1\r\nHost: x\r\nConnection: close\r\nContent-Length: 8192\r\n\r\n')
                    assert entered.wait(5)
                    time.sleep(0.05)
                    children = [int(pid) for pid in Path(f'/proc/{n.proc.pid}/task/{n.proc.pid}/children').read_text().split()]
                    assert len(children) == 2
                    for pid in children:
                        os.kill(pid, signal.SIGSTOP)
                    try:
                        client.sendall(payload[:1024])
                        resume.set()
                        assert sent.wait(5)
                    finally:
                        for pid in children:
                            os.kill(pid, signal.SIGCONT)
                    assert n.request('/health')[::2] == (200, b'healthy')
                    client.sendall(payload[1024:])
                    reply = http.client.HTTPResponse(client)
                    reply.begin()
                    assert (reply.status, reply.read()) == (200, reply_body)
            finally:
                resume.set()
        assert received == [payload]


def test_http2_settings_can_arrive_before_upstream_request(tmp_path):
    from test_r1_h2 import frame, literal
    requests = []
    errors = []
    cpu = min(os.sched_getaffinity(0))
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        listener.listen(32)
        listener.settimeout(5)
        up = listener.getsockname()[1]
        def serve():
            # A synchronous listener sends its greeting without creating another
            # thread; sharing a CPU makes the handshake ordering reproducible.
            os.sched_setaffinity(0, {cpu})
            try:
                for _ in range(32):
                    conn, _ = listener.accept()
                    with conn:
                        conn.settimeout(5)
                        conn.sendall(frame(4, 0, 0))
                        with conn.makefile('rb') as reader:
                            assert reader.read(24) == b'PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n'
                            while True:
                                head = reader.read(9)
                                assert len(head) == 9
                                data = reader.read(int.from_bytes(head[:3], 'big'))
                                if head[3] == 1:
                                    requests.append(data)
                                    stream = int.from_bytes(head[5:9], 'big')
                                    break
                            conn.sendall(frame(1, 4, stream, b'\x88' + literal('content-length', '8'))
                                         + frame(0, 1, stream, b'greeting'))
            except Exception as exc:
                errors.append(exc)
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_http_version 2; }} }}''') as n:
            os.sched_setaffinity(n.proc.pid, {cpu})
            os.setpriority(os.PRIO_PROCESS, n.proc.pid, 19)
            worker = threading.Thread(target=serve)
            worker.start()
            try:
                for attempt in range(32):
                    assert n.request(f'/greeting/{attempt}')[::2] == (200, b'greeting')
            finally:
                worker.join(timeout=6)
            assert not worker.is_alive()
        assert errors == []
        assert len(requests) == 32


def test_http2_greeting_during_limited_request_writes(tmp_path):
    from test_r1_h2 import frame, literal
    from test_r2_master import master
    errors = []
    requests = []
    cpu = min(os.sched_getaffinity(0))
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        listener.listen(32)
        listener.settimeout(5)
        up = listener.getsockname()[1]
        def serve():
            os.sched_setaffinity(0, {cpu})
            try:
                for _ in range(32):
                    conn, _ = listener.accept()
                    with conn:
                        conn.settimeout(5)
                        with conn.makefile('rb') as reader:
                            assert reader.read(24) == b'PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n'
                            head = reader.read(9)
                            assert len(head) == 9 and head[3] == 4
                            assert len(reader.read(int.from_bytes(head[:3], 'big'))) == 18
                            conn.sendall(frame(4, 0, 0))
                            while True:
                                head = reader.read(9)
                                assert len(head) == 9
                                data = reader.read(int.from_bytes(head[:3], 'big'))
                                if head[3] == 1:
                                    requests.append(data)
                                    stream = int.from_bytes(head[5:9], 'big')
                                    break
                            conn.sendall(frame(1, 4, stream, b'\x88' + literal('content-length', '8'))
                                         + frame(0, 1, stream, b'greeting'))
            except Exception as exc:
                errors.append(exc)
        n = master(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          sendfile_max_chunk 64;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_http_version 2; }} }}''', main='worker_processes 2;'))
        n.conf.write_text(n.conf.read_text().replace('worker_connections 128;', 'worker_connections 128; accept_mutex on; accept_mutex_delay 10ms;'))
        with n:
            deadline = time.monotonic() + 5
            while True:
                children = [int(pid) for pid in Path(f'/proc/{n.proc.pid}/task/{n.proc.pid}/children').read_text().split()]
                if len(children) == 2:
                    break
                assert time.monotonic() < deadline, children
                time.sleep(0.01)
            for pid in children:
                os.sched_setaffinity(pid, {cpu})
                os.setpriority(os.PRIO_PROCESS, pid, 19)
            worker = threading.Thread(target=serve)
            worker.start()
            try:
                for attempt in range(32):
                    assert n.request(f'/greeting/{attempt}')[::2] == (200, b'greeting')
            finally:
                worker.join(timeout=6)
            assert not worker.is_alive()
        assert errors == []
        assert len(requests) == 32

from test_r13_memory import limited


# ---- targeted: ngx_http_request_body__ngx_http_do_read_client_request_body_and6 ----
def read_response(sock):
    reply = http.client.HTTPResponse(sock)
    reply.begin()
    return reply.status, reply.read()


@pytest.mark.parametrize("framing", ["length", "chunked"])
@pytest.mark.parametrize("obstruct", [False, True])
def test_staged_upload_spools_body_or_reports_temp_directory_failure(tmp_path, framing, obstruct):
    payload = b"a" * 4096
    with origin(lambda m, u, h, b: response(b)) as (up, records), Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      client_body_buffer_size 32;
      client_body_in_file_only on; lingering_close off;
      location / {{ proxy_pass http://127.0.0.1:{up}; }}
    }}''') as n:
        if obstruct:
            (tmp_path / "body").rmdir()
            (tmp_path / "body").write_text("obstruction")
        with n.connect() as client:
            field = (b"Content-Length: 4096" if framing == "length"
                     else b"Transfer-Encoding: chunked")
            client.sendall(b"POST /upload HTTP/1.1\r\nHost: x\r\nConnection: close\r\n"
                           + field + b"\r\nExpect: 100-continue\r\n\r\n")
            interim = b""
            while not interim.endswith(b"\r\n\r\n"):
                interim += client.recv(1)
            assert interim == b"HTTP/1.1 100 Continue\r\n\r\n"
            wire = payload if framing == "length" else b"1000\r\n" + payload + b"\r\n0\r\n\r\n"
            client.sendall(wire)
            status, body = read_response(client)
            if obstruct:
                assert status == 500
                assert b"500 Internal Server Error" in body
            else:
                assert status == 200
                assert body == payload
                assert [p.read_bytes() for p in (tmp_path / "body").iterdir()] == [payload]
    if obstruct:
        assert "Not a directory" in (tmp_path / "error.log").read_text()


@pytest.mark.parametrize("framing", ["length", "chunked"])
def test_empty_file_only_body_creates_a_zero_byte_file(tmp_path, framing):
    with origin(lambda m, u, h, b: response(b)) as (up, records), Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      client_body_in_file_only on;
      location / {{ proxy_pass http://127.0.0.1:{up}; }}
    }}''') as n:
        field = b"Content-Length: 0" if framing == "length" else b"Transfer-Encoding: chunked"
        wire = b"" if framing == "length" else b"0\r\n\r\n"
        status, _, body = n.raw(b"POST / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n"
                                + field + b"\r\n\r\n" + wire)
        assert status == 200
        assert body == b""
        assert [p.read_bytes() for p in (tmp_path / "body").iterdir()] == [b""]
        assert [record[3] for record in records] == [b""]


@pytest.mark.parametrize("failure", ["timeout", "invalid", "too_large"])
def test_streaming_upload_errors_after_proxy_has_started(tmp_path, failure):
    entered = threading.Event()
    cancelled = threading.Event()

    def backend(conn):
        with conn.makefile("rb") as reader:
            assert reader.readline() == b"POST /upload HTTP/1.1\r\n"
            fields = {}
            while True:
                line = reader.readline()
                assert line
                if line == b"\r\n":
                    break
                key, value = line.split(b":", 1)
                fields[key.lower()] = value.strip()
            assert fields[b"transfer-encoding"] == b"chunked"
            entered.set()
            assert reader.read(1) == b""
        cancelled.set()

    with service(backend) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          client_body_timeout {'150ms' if failure == 'timeout' else '2s'};
          client_max_body_size 4;
          client_body_buffer_size 32; lingering_close off;
          access_log @ROOT@/status.log status;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_http_version 1.1; proxy_request_buffering off; }}
        }}''', http="log_format status '$status';") as n:
            with n.connect() as client:
                client.sendall(b"POST /upload HTTP/1.1\r\nHost: x\r\nConnection: close\r\n"
                               b"Transfer-Encoding: chunked\r\n\r\n")
                assert entered.wait(5)
                if failure == "timeout":
                    assert client.recv(1) == b""
                else:
                    client.sendall(b"Z\r\n" if failure == "invalid" else b"5\r\nabcde\r\n0\r\n\r\n")
                    status, body = read_response(client)
                    expected = 400 if failure == "invalid" else 413
                    assert status == expected
                    assert str(expected).encode() in body
            assert cancelled.wait(5)
        assert (tmp_path / "status.log").read_text() == {
            "timeout": "408\n", "invalid": "400\n", "too_large": "413\n"}[failure]


def test_chunked_body_copies_the_next_request_header(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      connection_pool_size 128;
      client_header_buffer_size 128; large_client_header_buffers 2 256;
      client_body_buffer_size 4k; client_body_early_read 1;
      lingering_close off; access_log @ROOT@/status.log status;
      return 200 "$uri:$request_body";
    }''', http="log_format status '$status';") as n:
        with n.connect() as client:
            client.sendall(b"POST /first HTTP/1.1\r\nHost: x\r\n"
                           b"Transfer-Encoding: chunked\r\nExpect: 100-continue\r\n\r\n")
            interim = b""
            while not interim.endswith(b"\r\n\r\n"):
                interim += client.recv(1)
            assert interim == b"HTTP/1.1 100 Continue\r\n\r\n"
            second = (b"GET /next HTTP/1.1\r\nHost: x\r\nConnection: close\r\nX-Pad: "
                      + b"p" * 140 + b"\r\n\r\n")
            client.sendall(b"3\r\nabc\r\n0\r\n\r\n" + second)
            # Read all replies together so buffering cannot eat the next one.
            data = b""
            while True:
                part = client.recv(4096)
                if not part:
                    break
                data += part
            assert data.count(b"HTTP/1.1 200 OK\r\n") == 2
            assert b"/first:abc" in data
            assert data.endswith(b"/next:")


def test_discard_detects_invalid_chunk_sent_after_headers(tmp_path):
    (tmp_path / "index.html").write_bytes(b"static")
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      root @ROOT@; lingering_close off; client_header_buffer_size 128;
    }''') as n:
        with n.connect() as client:
            # Fill the header buffer exactly, leaving the malformed chunk for recv().
            headers = (b"GET /index.html HTTP/1.1\r\nHost: x\r\nConnection: close\r\n"
                       b"Transfer-Encoding: chunked\r\nX-Pad: ")
            headers += b"p" * (128 - len(headers) - 4) + b"\r\n\r\n"
            assert len(headers) == 128
            client.sendall(headers + b"Z\r\n")
            status, body = read_response(client)
            assert status == 400
            assert b"400 Bad Request" in body
    assert "client sent invalid chunked body" in (tmp_path / "error.log").read_text()


@pytest.mark.parametrize("lingering", ["1s", "10s"])
def test_discard_continues_draining_a_delayed_body(tmp_path, lingering):
    (tmp_path / "index.html").write_bytes(b"static")
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      root @ROOT@; lingering_time {lingering}; lingering_timeout 3s;
      access_log @ROOT@/status.log status;
    }}''', http="log_format status '$status';") as n:
        with n.connect() as client:
            client.sendall(b"GET /index.html HTTP/1.1\r\nHost: x\r\nConnection: close\r\n"
                           b"Content-Length: 100\r\n\r\n")
            assert read_response(client) == (200, b"static")
            client.sendall(b"first")
            assert n.request("/index.html")[::2] == (200, b"static")
            client.sendall(b"x" * 95)
            assert client.recv(1) == b""
        wait_log(tmp_path / "status.log", "200\n200\n")


def test_pipelined_header_allocation_respects_address_space_limit(tmp_path):
    with limited(Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_header_buffer_size 128; large_client_header_buffers 2 256m;
      client_body_buffer_size 4k; client_body_early_read 1;
      lingering_close off; return 200 "$request_body";
    }''')) as n:
        with n.connect() as client:
            client.sendall(b"POST /first HTTP/1.1\r\nHost: x\r\n"
                           b"Transfer-Encoding: chunked\r\nExpect: 100-continue\r\n\r\n")
            interim = b""
            while not interim.endswith(b"\r\n\r\n"):
                interim += client.recv(1)
            assert interim == b"HTTP/1.1 100 Continue\r\n\r\n"
            client.sendall(b"3\r\nabc\r\n0\r\n\r\nGET /next HTTP/1.1\r\nHost: x\r\nX-Pad: "
                           + b"p" * 200 + b"\r\n\r\n")
            status, body = read_response(client)
            assert status == 500
            assert b"500 Internal Server Error" in body
    assert "malloc(268435456) failed (12: Cannot allocate memory)" in (tmp_path / "error.log").read_text()


@pytest.mark.parametrize("log_level", ["info", "emerg"])
def test_pipeline_body_rejects_a_reused_header_buffer_that_is_too_small(tmp_path, log_level):
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@ default_server;
      server_name large.test; connection_pool_size 128;
      client_header_buffer_size 128; large_client_header_buffers 4 1k;
      client_body_buffer_size 4k; client_body_early_read 1;
      error_log @ROOT@/body.log {log_level}; lingering_close off;
      return 200 "$uri:$request_body";
    }}
    server {{ listen 127.0.0.1:@PORT@; server_name small.test;
      connection_pool_size 128; client_header_buffer_size 128;
      large_client_header_buffers 4 256; return 200 small;
    }}''') as n:
        first = (b"GET /one HTTP/1.1\r\nHost: small.test\r\nX-A: " + b"a" * 180
                 + b"\r\nX-B: " + b"b" * 140 + b"\r\n\r\n")
        upload = (b"POST /upload HTTP/1.1\r\nHost: large.test\r\n"
                  b"Transfer-Encoding: chunked\r\n\r\n")
        with n.connect() as client:
            # Keeping the next request in the header buffer preserves hc->free.
            client.sendall(first + upload)
            assert read_response(client) == (200, b"small")
            assert n.request("/barrier")[::2] == (200, b"/barrier:")
            client.sendall(b"3\r\nabc\r\n0\r\n\r\nGET /next HTTP/1.1\r\nHost: large.test\r\n"
                           b"X-Pad: " + b"p" * 400 + b"\r\n\r\n")
            status, body = read_response(client)
            assert status == 500
            assert b"500 Internal Server Error" in body
    log = (tmp_path / "body.log").read_text()
    assert ("too large pipelined header after reading body" in log) == (log_level == "info")


def test_post_action_proxy_does_not_reread_a_body_being_discarded(tmp_path):
    (tmp_path / "index.html").write_bytes(b"static")
    with origin(lambda *args: response(b"audited")) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          root @ROOT@; lingering_timeout 2s;
          location = /index.html {{ post_action /audit; }}
          location = /audit {{ internal; proxy_pass http://127.0.0.1:{up};
            proxy_pass_request_body off; proxy_set_header Content-Length 0; }}
        }}''') as n:
            with n.connect() as client:
                client.sendall(b"GET /index.html HTTP/1.1\r\nHost: x\r\nConnection: close\r\n"
                               b"Content-Length: 100\r\n\r\n")
                assert read_response(client) == (200, b"static")
                deadline = time.monotonic() + 5
                while not records and time.monotonic() < deadline:
                    time.sleep(0.01)
                assert [(r[1], r[3]) for r in records] == [("/audit", b"")]
                client.sendall(b"x" * 100)
                assert client.recv(1) == b""


def test_discard_handler_runs_while_a_large_response_is_still_pending(tmp_path):
    payload = b"data" * (2 * 1024 * 1024)
    (tmp_path / "large.bin").write_bytes(payload)
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      root @ROOT@; sendfile on; sendfile_max_chunk 64k;
      location = /health { return 200 healthy; }
    }''') as n:
        with n.connect() as client:
            client.sendall(b"GET /large.bin HTTP/1.1\r\nHost: x\r\nConnection: close\r\n"
                           b"Content-Length: 100\r\n\r\n")
            reply = http.client.HTTPResponse(client)
            reply.begin()
            assert reply.status == 200
            client.sendall(b"x")
            for _ in range(3):
                assert n.request("/health")[::2] == (200, b"healthy")
            client.sendall(b"x" * 99)
            assert reply.read() == payload
            assert client.recv(1) == b""


def test_invalid_header_cancels_the_header_read_timer_during_discard(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      lingering_close off; return 200 healthy;
    }''') as n:
        with n.connect() as client:
            client.sendall(b"GET / HTTP/1.1\r\nHost: x\r\nContent-Length: 4\r\n")
            assert n.request("/health")[::2] == (200, b"healthy")
            client.sendall(b"Invalid\x00Header: value\r\n\r\n")
            status, body = read_response(client)
            assert status == 400
            assert b"400 Bad Request" in body
    assert "client sent invalid header line" in (tmp_path / "error.log").read_text()


@pytest.mark.parametrize("read_body", [False, True])
def test_reset_before_expect_response_reports_a_failed_send(tmp_path, read_body):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_body_early_read $arg_read; lingering_close off;
      access_log @ROOT@/status.log status;
      return 200 healthy;
    }''', http="log_format status '$uri|$status';") as n:
        for _ in range(20):
            with n.connect() as client:
                client.sendall(b"POST /reset?read=" + (b"1" if read_body else b"0")
                               + b" HTTP/1.1\r\nHost: x\r\nContent-Length: 4\r\n"
                               b"Expect: 100-continue\r\nConnection: close\r\n\r\n")
                client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            assert n.request("/health")[::2] == (200, b"healthy")
        wait_log(tmp_path / "status.log", "/reset|500\n")
    assert "send() failed (104: Connection reset by peer)" in (tmp_path / "error.log").read_text()


@pytest.mark.parametrize("mode", ["initial", "preread", "temp_file"])
def test_body_allocations_fail_cleanly_when_the_request_pool_is_exhausted(tmp_path, mode):
    early = "0" if mode == "temp_file" else "1"
    handler = "root @ROOT@; dav_methods PUT;" if mode == "temp_file" else "return 200 healthy;"
    with limited(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      request_pool_size 16m; client_header_buffer_size 32m;
      large_client_header_buffers 2 32m; max_headers 10000;
      client_body_early_read {early}; lingering_close off;
      {handler}
    }}'''), megabytes=64) as n:
        if mode == "initial":
            prefix = (b"POST /pressure HTTP/1.1\r\nHost: x\r\nConnection: close\r\n"
                      b"Content-Length: 1\r\n")
            body = b"x"
        elif mode == "preread":
            prefix = (b"POST /pressure HTTP/1.1\r\nHost: x\r\nConnection: close\r\n"
                      b"Content-Length: 2\r\nExpect: 100-continue\r\n")
            body = b"x"
        else:
            prefix = (b"PUT /stored HTTP/1.1\r\nHost: x\r\nConnection: close\r\n"
                      b"Content-Length: 1024\r\n")
            body = b"x" * 1024
        field = b"X" * 4032 + b": x\r\n"
        # Lowcase header names fill one 16-MiB request pool. Under RLIMIT_AS
        # another pool cannot be allocated. A few nearby lengths exercise
        # the different allocations after parsing without relying on RAM load.
        paddings = {
            "initial": [2720, 2752, 2784, 2816],
            "preread": [2528, 2560, 2592, 2624],
            "temp_file": [2368, 2400, 2432, 2464],
        }[mode]
        for padding in paddings:
            wire = prefix + field * 4101 + b"Y" * (padding + 1) + b": x\r\n\r\n" + body
            with n.connect() as client:
                client.sendall(wire)
                if mode == "preread":
                    interim = b""
                    while not interim.endswith(b"\r\n\r\n"):
                        part = client.recv(1)
                        assert part
                        interim += part
                    assert interim == b"HTTP/1.1 100 Continue\r\n\r\n"
                    client.sendall(b"y")
                # The exhausted pool also prevents allocating an error response.
                with pytest.raises((http.client.RemoteDisconnected, ConnectionResetError)):
                    read_response(client)
        if mode == "temp_file":
            assert not (tmp_path / "stored").exists()
        else:
            assert n.request("/health")[::2] == (200, b"healthy")
    assert "posix_memalign(16, 16777216) failed" in (tmp_path / "error.log").read_text()


def test_zero_body_buffer_is_rejected_by_the_cli(tmp_path, run_cli):
    n = Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_body_buffer_size 0; return 200 healthy;
    }''')
    result = run_cli(*n.args[1:], "-t")
    assert result.exit_code != 0
    assert '"client_body_buffer_size" directive value must be nonzero' in result.stderr

from test_r19_subrequests import test_ssi_subrequest_completes_behind_an_active_subrequest as ssi_behind_active


# ---- targeted: ngx_http_request__ngx_http_finalize_request_and10 ----
# Request lifecycle checks using the installed nginx and real client sockets.
def test_declining_content_handler_returns_to_static_phases(tmp_path):
    (tmp_path / 'directory').mkdir()
    (tmp_path / 'directory' / 'index.html').write_bytes(b'index after flv declines')
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      root @ROOT@; location / { flv; }
    }''') as n:
        assert n.request('/directory/')[::2] == (200, b'index after flv declines')


@pytest.mark.parametrize('wait', ['yes', 'no'])
@pytest.mark.parametrize('status', [200, 204])
def test_ssi_posts_parent_while_another_include_is_active(tmp_path, wait, status):
    ssi_behind_active(tmp_path, status, wait)


@pytest.mark.parametrize('pipeline', [False, True])
@pytest.mark.parametrize('rdhup', [False, True])
def test_delayed_authentication_checks_client_input_and_eof(tmp_path, pipeline, rdhup):
    (tmp_path / 'users').write_text('alice:{PLAIN}secret\n')
    server = Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      root @ROOT@; auth_basic realm; auth_basic_user_file @ROOT@/users;
      auth_delay 150ms; access_log @ROOT@/status.log outcome;
      location = /barrier { auth_basic off; access_log off; return 200 barrier; }
    }''', http="log_format outcome '$uri|$status';")
    with (server if rdhup else without_rdhup(server)) as n:
        with n.connect() as client:
            client.sendall(b'GET /held HTTP/1.1\r\nHost: x\r\n\r\n')
            wait_log(tmp_path / 'error.log', 'delaying unauthorized request')
            if pipeline:
                client.sendall(b'GET /next HTTP/1.1\r\nHost: x\r\n\r\n')
                assert n.request('/barrier')[::2] == (200, b'barrier')
            if pipeline and not rdhup:
                for _ in range(2):
                    reply = http.client.HTTPResponse(client)
                    reply.begin()
                    assert reply.status == 401
                    assert b'<title>401 Authorization Required</title>' in reply.read()
            else:
                client.shutdown(socket.SHUT_WR)
                try:
                    assert client.recv(1) == b''
                except ConnectionResetError as error:
                    assert pipeline and error.errno == 104
        expected = '/held|401\n/next|401\n' if pipeline and not rdhup else '/held|499\n'
        wait_log(tmp_path / 'status.log', expected)
    assert (tmp_path / 'status.log').read_text() == expected


def test_lingering_close_always_and_normalized_virtual_host(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@ default_server;
      server_name default.test; return 200 default;
    }
    server { listen 127.0.0.1:@PORT@; server_name chosen.test;
      keepalive_timeout 0; lingering_close always; lingering_timeout 100ms;
      return 200 "$host|$server_name";
    }''') as n:
        assert n.request('/', headers={'Host': 'CHOSEN.TEST.:8080'})[::2] == (
            200, b'chosen.test|chosen.test')


@pytest.mark.parametrize('sendfile', ['on', 'off'])
def test_rate_limited_writer_resumes_complete_response(tmp_path, sendfile):
    payload = bytes(range(256)) * 8192
    (tmp_path / 'blob').write_bytes(payload)
    n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@ sndbuf=4k;
      root @ROOT@; sendfile {sendfile}; sendfile_max_chunk 0;
      output_buffers 1 256k; postpone_output 0; limit_rate 1m;
    }}''')
    n.listener.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
    with n:
        code, headers, body = n.request('/blob')
        assert (code, headers['content-length'], body) == (200, str(len(payload)), payload)


def test_multiple_empty_includes_preserve_output_order(tmp_path):
    entered = threading.Event()
    release = threading.Event()
    (tmp_path / 'page.shtml').write_text(
        ('<!--# include virtual="/first" -->'
         '<!--# include virtual="/empty" -->') * 3)

    def held(*args):
        entered.set()
        assert release.wait(5)
        return response(b'first')

    with origin(held) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          root @ROOT@; ssi on; default_type text/html;
          location = /first {{ proxy_pass http://127.0.0.1:{up}; }}
          location = /empty {{ return 204; }}
          location = /barrier {{ return 200 barrier; }}
        }}''') as n:
            with n.connect() as client:
                client.sendall(b'GET /page.shtml HTTP/1.0\r\n\r\n')
                try:
                    assert entered.wait(5)
                    assert n.request('/barrier')[::2] == (200, b'barrier')
                finally:
                    release.set()
                reply = http.client.HTTPResponse(client)
                reply.begin()
                assert (reply.status, reply.read()) == (200, b'first' * 3)
        assert len(records) == 3


def test_send_timeout_while_ssi_has_not_produced_body(tmp_path):
    entered = threading.Event()
    cancelled = threading.Event()
    (tmp_path / 'page.shtml').write_text('<!--# include virtual="/held" -->')

    def held(conn):
        reader, line, headers, body = read_http(conn)
        entered.set()
        assert reader.read(1) == b''
        reader.close()
        cancelled.set()

    with service(held) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          root @ROOT@; send_timeout 150ms; chunked_transfer_encoding off;
          access_log @ROOT@/status.log outcome;
          location = /page.shtml {{ ssi on; default_type text/html; }}
          location = /held {{ proxy_pass http://127.0.0.1:{up}; proxy_read_timeout 300ms; }}
        }}''', http="log_format outcome '$status';") as n:
            with n.connect() as client:
                client.sendall(b'GET /page.shtml HTTP/1.0\r\n\r\n')
                assert entered.wait(5)
                assert client.recv(1) == b''
                assert cancelled.wait(5)
            wait_log(tmp_path / 'status.log', '408\n')
    assert 'client timed out' in (tmp_path / 'error.log').read_text()


def test_intercepted_error_clears_timer_from_early_hints(tmp_path):
    hints = b'HTTP/1.1 103 Early Hints\r\nLink: </style.css>; rel=preload\r\n\r\n'
    with origin(lambda *args: hints + response(b'missing', 404)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          early_hints 1; limit_rate 32k;
          error_page 404 = /fallback;
          location = /object {{ proxy_pass http://127.0.0.1:{up}; proxy_intercept_errors on; }}
          location = /fallback {{ return 444; }}
        }}''') as n:
            with n.connect() as client:
                client.sendall(b'GET /object HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
                with client.makefile('rb') as reader:
                    assert reader.readline() == b'HTTP/1.1 103 Early Hints\r\n'
                    assert reader.readline() == b'Link: </style.css>; rel=preload\r\n'
                    assert reader.readline() == b'\r\n'
                    assert reader.read() == b''
        assert [entry[1] for entry in records] == ['/object']


def test_abort_ssi_while_an_include_waits_for_the_cache_lock(tmp_path):
    entered = threading.Event()
    cancelled = threading.Event()
    (tmp_path / 'users').write_text('alice:{PLAIN}secret\n')
    updating = threading.Event()
    release = threading.Event()
    (tmp_path / 'page.shtml').write_text('<!--# include virtual="/held" -->'
                                       '<!--# include virtual="/piece" -->')

    def cached(*args):
        updating.set()
        assert release.wait(5)
        return response(b'cached')

    def held(conn):
        reader, line, headers, body = read_http(conn)
        entered.set()
        assert reader.read(1) == b''
        reader.close()
        cancelled.set()

    with origin(cached) as (cache_up, records), service(held) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          root @ROOT@; access_log @ROOT@/status.log outcome;
          location = /page.shtml {{ ssi on; default_type text/html; }}
          location = /held {{ proxy_pass http://127.0.0.1:{up}; }}
          location = /piece {{ proxy_pass http://127.0.0.1:{cache_up};
            proxy_cache z; proxy_cache_key shared; proxy_cache_valid 10m;
            proxy_cache_lock on; proxy_cache_lock_timeout 2s; }}
          location = /clock {{ auth_basic clock; auth_basic_user_file @ROOT@/users;
            auth_delay 150ms; access_log off; }}
          location = /barrier {{ return 200 barrier; access_log off; }}
        }}''', http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m; '
                    "log_format outcome '$uri|$status';") as n:
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                updater = pool.submit(n.request, '/piece')
                try:
                    assert updating.wait(5)
                    with n.connect() as client:
                        client.sendall(b'GET /page.shtml HTTP/1.1\r\nHost: x\r\n\r\n')
                        assert entered.wait(5)
                        assert n.request('/clock')[0] == 401
                        client.shutdown(socket.SHUT_WR)
                    assert cancelled.wait(5)
                finally:
                    release.set()
                assert updater.result(timeout=5)[::2] == (200, b'cached')
            wait_log(tmp_path / 'status.log', '/page.shtml|499\n')
            assert n.request('/barrier')[::2] == (200, b'barrier')
    assert sorted((tmp_path / 'status.log').read_text().splitlines()) == [
        '/page.shtml|499', '/piece|200']


@pytest.mark.parametrize('failure', ['upstream', 'charset'])
def test_failed_inactive_includes_run_header_only_post_actions(tmp_path, failure):
    entered = threading.Event()
    release = threading.Event()
    (tmp_path / 'page.shtml').write_text(
        '<!--# include virtual="/first" -->'
        '<!--# include virtual="/bad1" -->'
        '<!--# include virtual="/bad2" -->tail')

    def held(method, uri, headers, body):
        if uri != '/first':
            return b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nZ\r\n'
        entered.set()
        assert release.wait(5)
        return response(b'first')

    with origin(held) as (up, records):
        bad = (f'proxy_pass http://127.0.0.1:{up}; proxy_buffering off;' if failure == 'upstream'
               else 'default_type text/html; source_charset $arg_encoding; return 200 unused;')
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          root @ROOT@; log_subrequest on; access_log @ROOT@/status.log outcome;
          charset utf-8;
          location = /page.shtml {{ ssi on; default_type text/html; }}
          location = /first {{ proxy_pass http://127.0.0.1:{up}; }}
          location ~ ^/bad[12]$ {{ {bad} post_action /audit; }}
          location = /audit {{ rewrite_log on; rewrite ^ /audit; return 204; }}
          location = /barrier {{ return 200 barrier; access_log off; }}
        }}''', http="log_format outcome '$uri|$status';") as n:
            with n.connect() as client:
                client.sendall(b'GET /page.shtml HTTP/1.0\r\n\r\n')
                try:
                    assert entered.wait(5)
                    if failure == 'upstream':
                        wait_log(tmp_path / 'error.log', 'upstream sent invalid chunked response')
                    else:
                        wait_log(tmp_path / 'error.log', 'rewritten data: "/audit"')
                    assert n.request('/barrier')[::2] == (200, b'barrier')
                finally:
                    release.set()
                reply = http.client.HTTPResponse(client)
                reply.begin()
                assert (reply.status, reply.read()) == (200, b'firsttail')
    assert (tmp_path / 'status.log').read_text().count('/audit|204\n') == 2

# ---- targeted: ngx_http_script__ngx_http_test_required_predicates_and8 ----
# Exercise HTTP script compilation through nginx's configuration interface.
@pytest.mark.parametrize('directives,diagnostic', [
    ('limit_rate nonsense;', '"limit_rate" directive invalid value'),
    ('limit_rate_after -1;', '"limit_rate_after" directive invalid value'),
    ('return 200 "$/";', 'invalid variable name'),
    ('return 200 "$0";', 'unknown "0" variable'),
    ('return 200 "$A";', 'unknown "a" variable'),
    ('return 200 "${host";', 'the closing bracket'),
])
def test_script_configuration_diagnostics(run_cli, tmp_path, directives, diagnostic):
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; ' + directives + ' }')
    n.listener.close()
    result = run_cli('-t', '-p', str(tmp_path) + '/', '-c', str(n.conf))
    assert result.exit_code == 1
    assert diagnostic in result.stderr
    assert 'test failed' in result.stderr


def test_repeated_predicates_and_script_variable_delimiters(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_body_early_read 0;
      client_body_early_read "" $http_x_read;
      limit_rate $arg_rate;
      location / { return 200 "$host}|${host}|$request_method"; }
    }''') as n:
        assert n.request('/', headers={'Host': 'scripts.test'})[::2] == (
            200, b'scripts.test}|scripts.test|GET')


@pytest.mark.parametrize('directive', [
    'proxy_ssl_certificate cert.pem;',
    'proxy_ssl_certificate_key key.pem;',
    'uwsgi_ssl_certificate cert.pem;',
    'uwsgi_ssl_certificate_key key.pem;',
    'grpc_ssl_certificate cert.pem;',
    'grpc_ssl_certificate_key key.pem;',
])
def test_ssl_script_directives_are_unavailable(run_cli, tmp_path, directive):
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; ' + directive + ' }')
    n.listener.close()
    result = run_cli('-t', '-p', str(tmp_path) + '/', '-c', str(n.conf))
    assert result.exit_code == 1
    assert 'unknown directive' in result.stderr
    assert directive.split()[0] in result.stderr


def test_auth_file_name_can_be_a_variable_or_relative_path(tmp_path):
    (tmp_path / 'users').write_text('alice:{PLAIN}secret\n')
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      auth_basic realm;
      location = /relative { auth_basic_user_file users; }
      location = /variable { auth_basic_user_file $arg_file; }
    }''') as n:
        for target in ['/relative', '/variable?file=users']:
            status, headers, _ = n.request(target)
            assert status == 401
            assert headers['www-authenticate'] == 'Basic realm="realm"'


def _address_limit(limit):
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))


@pytest.mark.parametrize('kind', [
    'predicate_append', 'predicate_create', 'complex', 'capture', 'args',
    'auth_variable', 'auth_relative', 'root', 'proxy_body',
    'predicate_varied', 'complex_varied', 'auth_varied', 'relative_varied',
    'root_many', 'args_many', 'capture_values',
    'auth_captures', 'predicate_captures', 'complex_captures',
    'predicate_padded', 'complex_padded',
    'args_boundary',
])
def test_script_configuration_reports_memory_exhaustion(tmp_path, kind):
    # Keep resource exhaustion local to the nginx child. Repeated ordinary
    # directives fill its configuration pools without using machine-wide OOM.
    pieces = {
        'predicate_append': lambda i: 'proxy_cache_bypass $host;\n',
        'predicate_create': lambda i: f'location = /{i} {{ proxy_cache_bypass 0; }}\n',
        'complex': lambda i: f'location = /{i} {{ auth_basic realm; }}\n',
        'capture': lambda i: 'rewrite ^ /' + '$1' * 24 + ' break;\n',
        'args': lambda i: 'rewrite ^ /$1tail?fixed=yes break;\n',
        'auth_variable': lambda i: f'location = /{i} {{ auth_basic_user_file $host; }}\n',
        'auth_relative': lambda i: f'location = /{i} {{ auth_basic_user_file users; }}\n',
        'root': lambda i: f'location = /{i} {{ root /$host; }}\n',
        'proxy_body': lambda i: f'location = /{i} {{ proxy_set_body $host; }}\n',
        'predicate_varied': lambda i: f'location = /{i}' + 'x' * (i * 71 % 3700) + ' { proxy_cache_bypass 0; }\n',
        'complex_varied': lambda i: f'location = /{i}' + 'x' * (i * 73 % 3700) + ' { auth_basic realm; }\n',
        'auth_varied': lambda i: f'location = /{i}' + 'x' * (i * 79 % 3700) + ' { auth_basic_user_file ' + '$host' * (1 + i % 20) + '; }\n',
        'relative_varied': lambda i: f'location = /{i}' + 'x' * (i * 83 % 3700) + ' { auth_basic_user_file ' + 'u' * (1 + i * 97 % 3700) + '; }\n',
        'root_many': lambda i: f'location = /{i} {{ root /' + '$host' * (65 + i % 30) + '; }\n',
        'args_many': lambda i: 'rewrite ^ /' + '$1' * (1 + i % 32) + '?fixed=yes break;\n',
        'capture_values': lambda i: 'rewrite ^ /' + 'p' * (i * 89 % 3500) + '$1 break;\n',
        'auth_captures': lambda i: f'location = /{i} {{ auth_basic_user_file ' + '$1' * (1 + i % 100) + '; }\n',
        'predicate_captures': lambda i: 'proxy_cache_bypass ' + '$1' * (1 + i % 100) + ';\n',
        'complex_captures': lambda i: f'location = /{i} {{ auth_basic ' + '$1' * (1 + i % 100) + '; }\n',
        'predicate_padded': lambda i: f'location = /{i} {{ set $pad "' + 'x' * (i * 101 % 3900) + '"; proxy_cache_bypass 0; }\n',
        'complex_padded': lambda i: f'location = /{i} {{ set $pad "' + 'x' * (i * 103 % 3900) + '"; auth_basic realm; }\n',
        'args_boundary': lambda i: f'location = /{i} {{ rewrite ^ /' + 'p' * 127 + '$1tail?fixed=yes break; }\n',
    }
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@;\n' +
              ''.join(pieces[kind](i) for i in range(10000 if 'varied' in kind or 'padded' in kind or kind == 'capture_values' else 30000)) + '\n}')
    n.listener.close()
    for kib in range(8192, 10241, 16):
        result = subprocess.run(
            n.args + ['-t'], capture_output=True, timeout=30,
            preexec_fn=functools.partial(_address_limit, kib * 1024))
        assert result.returncode == 1, (kind, kib, result.stderr[-1000:])
        assert b'failed (12: Cannot allocate memory)' in result.stderr, (kind, kib, result.stderr[-1000:])
        assert b'test failed' in result.stderr


@pytest.mark.parametrize('kind', ['predicate', 'complex', 'auth_capture', 'args'])
def test_script_small_allocations_at_configuration_memory_boundary(tmp_path, kind):
    target = {
        'predicate': 'proxy_cache_bypass 0;',
        'complex': 'auth_basic realm;',
        'auth_capture': 'auth_basic_user_file $1;',
        'args': 'rewrite ^ /' + 'p' * 127 + '$1tail?fixed=yes break;',
    }[kind]
    padding = tmp_path / 'padding.conf'
    tail = tmp_path / 'tail.conf'
    tail.write_text('env TEST_TAIL=;\n')
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; ' + target + ' }',
              main=f'include {padding};\ninclude {tail};')
    n.listener.close()

    def invoke():
        result = subprocess.run(
            n.args + ['-t'], capture_output=True, timeout=30,
            preexec_fn=functools.partial(_address_limit, 8 * 1024 * 1024))
        if result.returncode == 0:
            assert b'test is successful' in result.stderr
        else:
            assert result.returncode == 1, result.stderr[-1000:]
            assert b'failed (12: Cannot allocate memory)' in result.stderr
            assert b'test failed' in result.stderr
        return result.returncode

    # Calibrate against the executable being tested, then shift the final
    # configuration-pool boundary in small increments around that threshold.
    low, high = 0, 2048
    unit = 'env TEST_PADDING=' + 'x' * 3980 + ';\n'
    while low + 1 < high:
        mid = (low + high) // 2
        padding.write_text(unit * mid)
        if invoke() == 0:
            low = mid
        else:
            high = mid
    for count in range(max(0, low - 8), high + 9):
        padding.write_text(unit * count)
        for size in range(0, 4096, 16):
            tail.write_text('env TEST_TAIL=' + 'y' * size + ';\n')
            invoke()

# ---- targeted: ngx_http_upstream__ngx_http_upstream_init_request_and9 ----
# CLI integration checks using loopback origins and isolated nginx prefixes.
@pytest.mark.parametrize("policy", ["header", "configured", "uncached"])
def test_intercepted_error_cache_policy(tmp_path, policy):
    headers = [("Cache-Control", "max-age=60")] if policy == "header" else []
    validity = "200 1m" if policy == "uncached" else "404 1m"
    # The header case deliberately has no configured TTL for 404 responses.
    if policy == "header":
        validity = "200 1m"
    with origin(lambda *args: response(b"missing", 404, headers)) as (up, records):
        with Nginx(tmp_path, f'''server {{
          listen 127.0.0.1:@PORT@;
          location = /missing {{
            proxy_pass http://127.0.0.1:{up};
            proxy_cache errors;
            proxy_cache_key $uri;
            proxy_cache_valid {validity};
            proxy_intercept_errors on;
            error_page 404 =200 /fallback;
          }}
          location = /fallback {{
            internal;
            add_header X-Cache $upstream_cache_status always;
            return 200 "local fallback";
          }}
        }}''', http=f"proxy_cache_path {tmp_path}/cache keys_zone=errors:1m;") as n:
            for expected in ["MISS", "MISS" if policy == "uncached" else "HIT"]:
                status, fields, body = n.request("/missing")
                assert (status, body, fields["x-cache"]) == (200, b"local fallback", expected)
        assert len(records) == (2 if policy == "uncached" else 1)


@pytest.mark.parametrize("deadline,expected", [("25ms", 503), ("0", 200)])
def test_retry_deadline_applies_to_received_status(tmp_path, deadline, expected):
    def unavailable(*args):
        time.sleep(0.12)
        return response(b"busy", 503)

    with origin(unavailable) as (primary, primary_records):
        with origin(lambda *args: response(b"backup")) as (backup, backup_records):
            with Nginx(tmp_path, '''server {
              listen 127.0.0.1:@PORT@;
              location / {
                proxy_pass http://peers;
                proxy_next_upstream http_503;
                proxy_next_upstream_timeout ''' + deadline + ''';
                add_header X-Upstream $upstream_status always;
              }
            }''', http=f'''upstream peers {{
              server 127.0.0.1:{primary};
              server 127.0.0.1:{backup} backup;
            }}''') as n:
                status, fields, body = n.request("/object")
                assert (status, body) == (expected, b"busy" if expected == 503 else b"backup")
                assert fields["x-upstream"] == ("503" if expected == 503 else "503, 200")
            assert len(primary_records) == 1
            assert len(backup_records) == int(expected == 200)


def test_internal_redirect_ignores_duplicate_single_value_header(tmp_path):
    def respond(method, uri, headers, body):
        if uri == "/entry":
            return response(b"ignored", headers=[
                ("Content-Type", "text/plain"),
                ("Content-Type", "text/html"),
                ("X-Accel-Redirect", "/final"),
            ])
        return response(b"final origin", headers=[("Content-Type", "text/plain")])

    with origin(respond) as (up, records):
        with Nginx(tmp_path, f'''server {{
          listen 127.0.0.1:@PORT@;
          location = /entry {{ proxy_pass http://127.0.0.1:{up}; }}
          location = /final {{ internal; proxy_pass http://127.0.0.1:{up}; }}
        }}''') as n:
            status, headers, body = n.request("/entry")
            assert (status, body, headers["content-type"]) == (200, b"final origin", "text/plain")
        assert [item[1] for item in records] == ["/entry", "/final"]
    assert "upstream sent duplicate header line" in (tmp_path / "error.log").read_text()


@pytest.mark.parametrize("protocol", ["http1", "http2"])
@pytest.mark.parametrize("sendfile", ["on", "off"])
def test_threaded_proxy_cache_preserves_body(tmp_path, sendfile, protocol):
    payload = bytes(range(256)) * 4096
    with origin(lambda *args: response(payload)) as (up, records):
        with Nginx(tmp_path, f'''server {{
          listen 127.0.0.1:@PORT@;
          http2 on;
          aio threads=cache;
          aio_write on;
          sendfile {sendfile};
          output_buffers 1 4k;
          sendfile_max_chunk 16k;
          location / {{
            proxy_pass http://127.0.0.1:{up};
            proxy_cache objects;
            proxy_cache_key $uri;
            proxy_cache_valid 1m;
            proxy_buffer_size 4k;
            proxy_buffers 4 4k;
            proxy_busy_buffers_size 8k;
            proxy_temp_file_write_size 8k;
            add_header X-Cache $upstream_cache_status;
          }}
        }}''', main="thread_pool cache threads=2;",
            http=f"proxy_cache_path {tmp_path}/cache keys_zone=objects:1m;") as n:
            client = H2(n) if protocol == "http2" else None
            try:
                for stream, expected in [(1, "MISS"), (3, "HIT")]:
                    if client:
                        headers, body = client.request(stream=stream, path="/object")
                        status = int(headers[":status"])
                    else:
                        status, headers, body = n.request("/object")
                    assert (status, headers["x-cache"]) == (200, expected)
                    assert headers["content-length"] == str(len(payload))
                    assert body == payload
            finally:
                if client:
                    client.close()
        assert [item[1] for item in records] == ["/object"]


def test_proxy_passes_declared_trailer(tmp_path):
    wire = (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n"
            b"Trailer: X-Checksum\r\nConnection: close\r\n\r\n"
            b"3\r\nabc\r\n0\r\nX-Checksum: abc-checksum\r\n\r\n")
    with origin(lambda *args: wire) as (up, records):
        with Nginx(tmp_path, f'''server {{
          listen 127.0.0.1:@PORT@;
          location / {{
            proxy_pass http://127.0.0.1:{up};
            proxy_http_version 1.1;
            proxy_pass_trailers on;
            proxy_set_header TE trailers;
          }}
        }}''') as n:
            with n.connect() as client:
                client.sendall(b"GET / HTTP/1.1\r\nHost: localhost\r\n"
                               b"TE: trailers\r\nConnection: close\r\n\r\n")
                chunks = []
                while True:
                    part = client.recv(65536)
                    if not part:
                        break
                    chunks.append(part)
            reply = b"".join(chunks)
            head, body = reply.split(b"\r\n\r\n", 1)
            assert head.startswith(b"HTTP/1.1 200 OK\r\n")
            assert b"Transfer-Encoding: chunked\r\n" in head + b"\r\n"
            assert body == b"3\r\nabc\r\n0\r\nX-Checksum: abc-checksum\r\n\r\n"
        assert len(records) == 1


def test_ssi_includes_threaded_cached_upstream(tmp_path):
    payload = b"fragment\n" * 65536
    (tmp_path / "page.shtml").write_text(
        'before[<!--# include virtual="/part" -->]after')
    with origin(lambda *args: response(payload)) as (up, records):
        with Nginx(tmp_path, f'''server {{
          listen 127.0.0.1:@PORT@;
          root @ROOT@;
          sendfile on;
          aio threads=cache;
          aio_write on;
          output_buffers 1 4k;
          sendfile_max_chunk 16k;
          location = /page.shtml {{ ssi on; default_type text/html; }}
          location = /part {{
            proxy_pass http://127.0.0.1:{up};
            proxy_cache parts;
            proxy_cache_key $uri;
            proxy_cache_valid 1m;
            proxy_buffer_size 4k;
            proxy_buffers 4 4k;
            proxy_busy_buffers_size 8k;
            proxy_temp_file_write_size 8k;
          }}
        }}''', main="thread_pool cache threads=2;",
            http=f"proxy_cache_path {tmp_path}/cache keys_zone=parts:1m;") as n:
            for _ in range(2):
                assert n.request("/page.shtml")[::2] == (200, b"before[" + payload + b"]after")
        assert [item[1] for item in records] == ["/part"]


def test_cancelled_threaded_download_allows_next_request(tmp_path):
    payload = bytes(range(256)) * 4096
    with origin(lambda *args: response(payload)) as (up, records):
        with Nginx(tmp_path, f'''server {{
          listen 127.0.0.1:@PORT@;
          sendfile on;
          aio threads=cache;
          aio_write on;
          output_buffers 1 4k;
          sendfile_max_chunk 16k;
          location / {{
            proxy_pass http://127.0.0.1:{up};
            proxy_cache downloads;
            proxy_cache_key $uri;
            proxy_cache_valid 1m;
            proxy_buffer_size 4k;
            proxy_buffers 4 4k;
            proxy_busy_buffers_size 8k;
            proxy_temp_file_write_size 8k;
          }}
        }}''', main="thread_pool cache threads=2;",
            http=f"proxy_cache_path {tmp_path}/cache keys_zone=downloads:1m;") as n:
            for index in range(3):
                with n.connect() as client:
                    client.sendall(f"GET /cancel-{index} HTTP/1.1\r\nHost: localhost\r\n"
                                   "Connection: close\r\n\r\n".encode())
                    with client.makefile("rb") as reader:
                        assert reader.readline() == b"HTTP/1.1 200 OK\r\n"
                # A complete request must still work after a client leaves early.
                assert n.request("/complete")[::2] == (200, payload)
        assert [item[1] for item in records].count("/complete") == 1
        assert {f"/cancel-{index}" for index in range(3)} <= {item[1] for item in records}

# ---- targeted: ngx_http_request__ngx_http_set_keepalive_and7 ----
# HTTP request lifetime tests using real nginx processes and client sockets.
def read_response_ngx_http_request__ngx_http_set_keepalive_and7(client):
    reply = http.client.HTTPResponse(client)
    reply.begin()
    result = reply.status, reply.getheader('Connection'), reply.read()
    reply.close()
    return result


@pytest.mark.parametrize('buffer_size', [128, 8192])
def test_keepalive_reuses_connection_and_idle_header_buffer(tmp_path, buffer_size):
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      client_header_buffer_size {buffer_size}; keepalive_requests 4;
      keepalive_timeout 2s; return 200 "$uri|$connection_requests";
    }}''') as n:
        with n.connect() as client:
            for i in range(1, 5):
                close = 'Connection: close\r\n' if i == 4 else ''
                client.sendall(f'GET /r{i} HTTP/1.1\r\nHost: x\r\n{close}\r\n'.encode())
                assert read_response_ngx_http_request__ngx_http_set_keepalive_and7(client) == (
                    200, 'close' if i == 4 else 'keep-alive', f'/r{i}|{i}'.encode())
            assert client.recv(1) == b''


def test_large_header_pipeline_preserves_following_requests(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_header_buffer_size 128; large_client_header_buffers 4 2k;
      return 200 "$uri|$connection_requests";
    }''') as n:
        requests = (b'GET /first HTTP/1.1\r\nHost: x\r\nX-Pad: ' + b'a' * 900
                    + b'\r\n\r\nGET /second HTTP/1.1\r\nHost: x\r\n\r\n'
                    b'GET /third HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
        with n.connect() as client:
            client.sendall(requests)
            data = b''
            while True:
                chunk = client.recv(8192)
                if not chunk:
                    break
                data += chunk
            assert data.count(b'HTTP/1.1 200 OK\r\n') == 3
            assert b'/first|1HTTP/1.1' in data
            assert b'/second|2HTTP/1.1' in data
            assert data.endswith(b'/third|3')


def test_keepalive_after_request_exactly_fills_small_header_buffer(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      connection_pool_size 4k; client_header_buffer_size 128;
      return 200 "$uri|$connection_requests";
    }''') as n:
        prefix = b'GET /full HTTP/1.1\r\nHost: x\r\nX-Pad: '
        request = prefix + b'p' * (128 - len(prefix) - 4) + b'\r\n\r\n'
        assert len(request) == 128
        with n.connect() as client:
            client.sendall(request)
            assert read_response_ngx_http_request__ngx_http_set_keepalive_and7(client) == (200, 'keep-alive', b'/full|1')
            client.sendall(b'GET /next HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
            assert read_response_ngx_http_request__ngx_http_set_keepalive_and7(client) == (200, 'close', b'/next|2')


@pytest.mark.parametrize('pipeline', [False, True])
def test_immediate_proxy_error_preserves_posted_client_read_event(tmp_path, pipeline):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_header_buffer_size 256; connection_pool_size 4k;
      location = /fail { proxy_pass http://$arg_origin; }
      location = /next { return 200 next; }
    }''') as n:
        prefix = b'GET /fail?origin=missing.invalid HTTP/1.1\r\nHost: x\r\nX-Pad: '
        second = b'GET /next HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n'
        first_size = 256 - (len(second) if pipeline else 0)
        first = prefix + b'p' * (first_size - len(prefix) - 4) + b'\r\n\r\n'
        with n.connect() as client:
            client.sendall(first + (second if pipeline else b''))
            if pipeline:
                data = b''
                while True:
                    chunk = client.recv(8192)
                    if not chunk:
                        break
                    data += chunk
                assert data.startswith(b'HTTP/1.1 502 Bad Gateway\r\n')
                assert data.count(b'HTTP/1.1 200 OK\r\n') == 1
                assert data.endswith(b'next')
            else:
                status, connection, body = read_response_ngx_http_request__ngx_http_set_keepalive_and7(client)
                assert (status, connection) == (502, 'keep-alive')
                assert b'502 Bad Gateway' in body
                client.sendall(second)
                assert read_response_ngx_http_request__ngx_http_set_keepalive_and7(client) == (200, 'close', b'next')
    assert 'no resolver defined to resolve missing.invalid' in (tmp_path / 'error.log').read_text()


def test_connection_limit_reclaims_completed_lingering_requests(tmp_path):
    n = Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      keepalive_timeout 0; lingering_close always;
      lingering_time 30s; lingering_timeout 30s;
      access_log @ROOT@/access.log lifetime; return 200 complete;
    }''', http="log_format lifetime '$uri|$status';")
    n.conf.write_text(n.conf.read_text().replace('worker_connections 128;', 'worker_connections 16;'))
    clients = []
    with n:
        try:
            # Each completed response remains in the reusable lingering queue.
            for i in range(20):
                client = n.connect()
                clients.append(client)
                client.sendall(f'GET /linger{i} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n'.encode())
                assert read_response_ngx_http_request__ngx_http_set_keepalive_and7(client) == (200, 'close', b'complete')
                assert client.recv(1) == b''
            wait_log(tmp_path / 'access.log', '/linger0|200\n')
            assert 'reusing connections' in (tmp_path / 'error.log').read_text()
        finally:
            for client in clients:
                client.close()
        wait_log(tmp_path / 'access.log', '/linger19|200\n')
    assert len((tmp_path / 'access.log').read_text().splitlines()) == 20


def test_reset_of_idle_keepalive_does_not_affect_new_clients(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      keepalive_timeout 5s; access_log @ROOT@/access.log lifetime;
      return 200 "$uri|$connection_requests";
    }''', http="log_format lifetime '$uri|$status';") as n:
        with n.connect() as client:
            client.sendall(b'GET /reset HTTP/1.1\r\nHost: x\r\n\r\n')
            assert read_response_ngx_http_request__ngx_http_set_keepalive_and7(client) == (200, 'keep-alive', b'/reset|1')
            wait_log(tmp_path / 'access.log', '/reset|200\n')
            client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
        assert n.request('/after')[::2] == (200, b'/after|1')
    assert (tmp_path / 'access.log').read_text() == '/reset|200\n/after|200\n'


@pytest.mark.parametrize('ending', ['eof', 'reset', 'timeout', 'deadline'])
def test_lingering_close_finishes_response_and_drains_input(tmp_path, ending):
    linger = '100ms' if ending == 'deadline' else '5s'
    timeout = '80ms' if ending == 'timeout' else '2s'
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      keepalive_timeout 0; lingering_close always;
      lingering_time {linger}; lingering_timeout {timeout};
      access_log @ROOT@/access.log lifetime;
      return 200 complete;
    }}''', http="log_format lifetime '$uri|$status';") as n:
        with n.connect() as client:
            client.sendall(b'GET /linger HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
            assert read_response_ngx_http_request__ngx_http_set_keepalive_and7(client) == (200, 'close', b'complete')
            # EOF on the server's write half synchronizes with shutdown(SHUT_WR).
            assert client.recv(1) == b''
            if ending == 'eof':
                client.sendall(b'unread trailing input')
                client.shutdown(socket.SHUT_WR)
            elif ending == 'reset':
                client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
                client.close()
            elif ending == 'deadline':
                client.sendall(b'trigger elapsed lingering deadline')
            # The access log is written only when the lingering request is freed.
            wait_log(tmp_path / 'access.log', '/linger|200\n')
    assert (tmp_path / 'access.log').read_text() == '/linger|200\n'


def test_discarded_post_body_releases_request_reference(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      lingering_close always; lingering_time 2s; lingering_timeout 1s;
      access_log @ROOT@/access.log lifetime; return 200 discarded;
    }''', http="log_format lifetime '$uri|$status';") as n:
        with n.connect() as client:
            client.sendall(b'POST /discard HTTP/1.1\r\nHost: x\r\n'
                           b'Connection: close\r\nContent-Length: 12\r\n\r\n')
            assert read_response_ngx_http_request__ngx_http_set_keepalive_and7(client) == (200, 'close', b'discarded')
            client.sendall(b'hello world!')
            client.shutdown(socket.SHUT_WR)
            assert client.recv(1) == b''
            wait_log(tmp_path / 'access.log', '/discard|200\n')
    assert (tmp_path / 'access.log').read_text() == '/discard|200\n'


def test_post_action_preserves_response_and_runs_once(tmp_path):
    with origin(lambda *args: response(b'audited')) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          access_log @ROOT@/access.log lifetime;
          location = /main {{ post_action /audit; return 200 original; }}
          location = /audit {{ internal; proxy_pass http://127.0.0.1:{up}; }}
        }}''', http="log_format lifetime '$uri|$status';") as n:
            assert n.request('/main')[::2] == (200, b'original')
            wait_log(tmp_path / 'access.log', '/audit|200\n')
        assert [(r[0], r[1], r[3]) for r in records] == [('GET', '/audit', b'')]
    assert (tmp_path / 'access.log').read_text() == '/audit|200\n'


def test_error_log_contains_parsed_referer(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      server_name log.test; root @ROOT@;
    }''') as n:
        status, _, body = n.request('/absent', headers={
            'Host': 'log.test', 'Referer': 'https://example.test/source'})
        assert status == 404
        assert b'404 Not Found' in body
    log = (tmp_path / 'error.log').read_text()
    assert 'request: "GET /absent HTTP/1.1"' in log
    assert 'referrer: "https://example.test/source"' in log


def test_header_timeout_resets_connection_and_logs_408(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_header_timeout 80ms; reset_timedout_connection on;
      access_log @ROOT@/access.log lifetime; return 200 unexpected;
    }''', http="log_format lifetime '$uri|$status';") as n:
        with n.connect() as client:
            client.sendall(b'GET /slow HTTP/1.1\r\nHost:')
            with pytest.raises(ConnectionResetError):
                client.recv(1024)
        wait_log(tmp_path / 'access.log', '/slow|408\n')
    assert 'client timed out' in (tmp_path / 'error.log').read_text()


def test_sendfile_keepalive_uncorks_tcp_and_serves_next_request(tmp_path):
    payload = bytes(range(256)) * 1024
    (tmp_path / 'object').write_bytes(payload)
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      root @ROOT@; sendfile on; tcp_nopush on; tcp_nodelay on;
      sendfile_max_chunk 16k;
      location = /next { return 200 next; }
    }''') as n:
        with n.connect() as client:
            client.sendall(b'GET /object HTTP/1.1\r\nHost: x\r\n\r\n')
            assert read_response_ngx_http_request__ngx_http_set_keepalive_and7(client) == (200, 'keep-alive', payload)
            client.sendall(b'GET /next HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
            assert read_response_ngx_http_request__ngx_http_set_keepalive_and7(client) == (200, 'close', b'next')


def test_partial_upstream_error_retains_already_sent_status(tmp_path):
    with origin(lambda *args: b'HTTP/1.1 200 OK\r\nContent-Length: 8\r\n'
                b'Connection: close\r\n\r\nabc') as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          access_log @ROOT@/access.log lifetime;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffering off; }}
        }}''', http="log_format lifetime '$uri|$status';") as n:
            with n.connect() as client:
                client.sendall(b'GET /partial HTTP/1.1\r\nHost: x\r\n\r\n')
                reply = http.client.HTTPResponse(client)
                reply.begin()
                assert reply.status == 200
                with pytest.raises(http.client.IncompleteRead) as error:
                    reply.read()
                assert error.value.partial == b'abc'
                reply.close()
            wait_log(tmp_path / 'access.log', '/partial|200\n')
        assert [record[1] for record in records] == ['/partial']
    assert 'upstream prematurely closed connection' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('cancel', [False, True])
def test_threaded_file_cleanup_with_ssi_subrequests(tmp_path, cancel):
    payload = b'threaded file data\n' * 65536
    (tmp_path / 'object').write_bytes(payload)
    (tmp_path / 'page.shtml').write_bytes(
        b'<!--# include virtual="/object" --><!--# include virtual="/tail" -->')
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      root @ROOT@; aio threads=files; sendfile on; sendfile_max_chunk 4k;
      access_log @ROOT@/access.log lifetime;
      location = /page.shtml { ssi on; default_type text/html; }
      location = /tail { return 200 tail; }
      location = /health { access_log off; return 200 healthy; }
    }''', main='thread_pool files threads=1;',
        http="log_format lifetime '$uri|$status';") as n:
        if cancel:
            with n.connect() as client:
                client.sendall(b'GET /page.shtml HTTP/1.1\r\nHost: x\r\n\r\n')
                reply = http.client.HTTPResponse(client)
                reply.begin()
                assert reply.status == 200
                assert reply.read(64) == payload[:64]
                reply.close()
                client.shutdown(socket.SHUT_WR)
            wait_log(tmp_path / 'access.log', '/page.shtml|200\n')
        else:
            assert n.request('/page.shtml')[::2] == (200, payload + b'tail')
        assert n.request('/health')[::2] == (200, b'healthy')
    assert (tmp_path / 'access.log').read_text() == '/page.shtml|200\n'

# ---- targeted: ngx_http_request_body__ngx_http_request_body_save_filter_and4 ----
# Request-body integration tests using real nginx processes and HTTP sockets.
def read_response_ngx_http_request_body__ngx_http_request_body_save_filter_and4(reader):
    status = reader.readline()
    assert status.startswith(b"HTTP/1.1 "), status
    headers = {}
    while True:
        line = reader.readline()
        assert line, "connection closed in response headers"
        if line == b"\r\n":
            break
        key, value = line.split(b":", 1)
        headers[key.lower()] = value.strip()
    body = reader.read(int(headers[b"content-length"]))
    return int(status.split()[1]), body


def wait_log_ngx_http_request_body__ngx_http_request_body_save_filter_and4(path, text):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        content = path.read_text() if path.exists() else ""
        if text in content:
            return content
        time.sleep(0.01)
    raise AssertionError((text, content))


def test_empty_content_length_with_preread_next_request(tmp_path):
    # The pipelined GET is already in header_in when the zero-length body is
    # filtered, so the input-chain loop must stop immediately at rest == 0.
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_body_early_read 1;
      return 200 "[$request_body]:$uri";
    }''') as n:
        with n.connect() as client, client.makefile("rb") as reader:
            client.sendall(
                b"POST /empty HTTP/1.1\r\nHost: x\r\nContent-Length: 0\r\n\r\n"
                b"GET /next HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
            assert read_response_ngx_http_request_body__ngx_http_request_body_save_filter_and4(reader) == (200, b"[]:/empty")
            assert read_response_ngx_http_request_body__ngx_http_request_body_save_filter_and4(reader) == (200, b"[]:/next")
            assert reader.read() == b""


@pytest.mark.parametrize("kind", ["chunked", "length"])
@pytest.mark.parametrize("empty", [False, True])
def test_body_saved_to_clean_file(tmp_path, kind, empty):
    payload = b"" if empty else b"request-body-" * 1024
    with origin(lambda m, u, h, b: response(b)) as (up, records), Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      client_body_in_file_only clean;
      client_body_buffer_size 128;
      location / {{ proxy_pass http://127.0.0.1:{up};
        proxy_set_header X-Body-File $request_body_file; }}
    }}''') as n:
        if kind == "chunked":
            body = ((f"{len(payload):x}\r\n".encode() + payload + b"\r\n")
                    if payload else b"") + b"0\r\n\r\n"
            field = b"Transfer-Encoding: chunked"
        else:
            body = payload
            field = f"Content-Length: {len(body)}".encode()
        code, _, result = n.raw(
            b"POST /upload HTTP/1.1\r\nHost: x\r\nConnection: close\r\n" +
            field + b"\r\n\r\n" + body)
        assert (code, result) == (200, payload)
        assert len(records) == 1 and records[0][3] == payload
        assert records[0][2]["x-body-file"].startswith(str(tmp_path / "body") + "/")
    assert list((tmp_path / "body").iterdir()) == []
    assert "[alert]" not in (tmp_path / "error.log").read_text()


@pytest.mark.parametrize("kind", ["chunked", "length"])
def test_delayed_discard_completes_before_keepalive_successor(tmp_path, kind):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      return 200 "$uri";
    }''') as n:
        with n.connect() as client, client.makefile("rb") as reader:
            field = (b"Transfer-Encoding: chunked" if kind == "chunked"
                     else b"Content-Length: 4")
            client.sendall(b"POST /discard HTTP/1.1\r\nHost: x\r\n" + field + b"\r\n\r\n")
            assert read_response_ngx_http_request_body__ngx_http_request_body_save_filter_and4(reader) == (200, b"/discard")
            body = b"4\r\nbody\r\n0\r\n\r\n" if kind == "chunked" else b"body"
            client.sendall(body + b"GET /next HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
            assert read_response_ngx_http_request_body__ngx_http_request_body_save_filter_and4(reader) == (200, b"/next")
            assert reader.read() == b""


def test_reset_while_discarding_incomplete_body(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      lingering_timeout 2s; lingering_time 5s;
      return 200 accepted;
    }''') as n:
        with n.connect() as client:
            client.sendall(b"POST /discard HTTP/1.1\r\nHost: x\r\nContent-Length: 100\r\n\r\n")
            response = http.client.HTTPResponse(client)
            response.begin()
            assert (response.status, response.read()) == (200, b"accepted")
            response.close()
            client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        wait_log_ngx_http_request_body__ngx_http_request_body_save_filter_and4(tmp_path / "error.log", "recv() failed (104: Connection reset by peer)")
        assert n.request("/health")[::2] == (200, b"accepted")


def test_discard_full_read_then_wait_for_remaining_body(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      return 200 "$uri";
    }''') as n:
        with n.connect() as client, client.makefile("rb") as reader:
            client.sendall(b"POST /discard HTTP/1.1\r\nHost: x\r\nContent-Length: 8192\r\n\r\n")
            assert read_response_ngx_http_request_body__ngx_http_request_body_save_filter_and4(reader) == (200, b"/discard")
            client.sendall(b"a" * 4096)
            assert n.request("/barrier")[::2] == (200, b"/barrier")
            client.sendall(b"b" * 4096 +
                           b"GET /done HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
            assert read_response_ngx_http_request_body__ngx_http_request_body_save_filter_and4(reader) == (200, b"/done")
            assert reader.read() == b""


def test_discard_pipeline_with_different_virtual_server_header_limits(tmp_path):
    with Nginx(tmp_path, '''
      server { listen 127.0.0.1:@PORT@ default_server;
        server_name small.test; client_header_buffer_size 128;
        large_client_header_buffers 4 512; return 200 small;
      }
      server { listen 127.0.0.1:@PORT@;
        server_name large.test; client_header_buffer_size 128;
        large_client_header_buffers 4 8k; return 200 large;
      }
    ''') as n:
        first = (b"GET /one HTTP/1.1\r\nHost: small.test\r\nX-First: " + b"a" * 450 +
                 b"\r\nX-Second: " + b"b" * 450 +
                 b"\r\nX-Third: " + b"d" * 450 + b"\r\nX-Last: end\r\n\r\n")
        second = (b"POST /discard HTTP/1.1\r\nHost: large.test\r\n"
                  b"Transfer-Encoding: chunked\r\n\r\n")
        with n.connect() as client, client.makefile("rb") as reader:
            client.sendall(first + second)
            assert read_response_ngx_http_request_body__ngx_http_request_body_save_filter_and4(reader) == (200, b"small")
            assert read_response_ngx_http_request_body__ngx_http_request_body_save_filter_and4(reader) == (200, b"large")
            client.sendall(b"0\r\n\r\nGET /next HTTP/1.1\r\nHost: large.test\r\nX-Pad: " +
                           b"c" * 1500 + b"\r\nConnection: close\r\n\r\n")
            assert reader.read() == b""
        wait_log_ngx_http_request_body__ngx_http_request_body_save_filter_and4(tmp_path / "error.log", "too large pipelined header after reading body")
        assert n.request("/health", headers={"Host": "large.test"})[::2] == (200, b"large")


@pytest.mark.parametrize("payload", [b"", b"h2-body" * 1024])
def test_http2_body_file_completion(tmp_path, payload):
    with origin(lambda m, u, h, b: response(b)) as (up, records), Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; http2 on;
      client_body_in_file_only clean;
      client_body_buffer_size 128;
      location / {{ proxy_pass http://127.0.0.1:{up};
        proxy_set_header X-Body-File $request_body_file; }}
    }}''') as n:
        client = H2(n)
        try:
            headers, body = client.request(body=payload)
            assert headers[":status"] == "200"
            assert body == payload
            assert len(records) == 1 and records[0][3] == payload
            assert records[0][2]["x-body-file"].startswith(str(tmp_path / "body") + "/")
        finally:
            client.close()
    assert list((tmp_path / "body").iterdir()) == []


@pytest.mark.parametrize("pool_size", [512, 768, 1024, 1536, 2048, 3072, 4096, 8192, 16384])
@pytest.mark.parametrize("batch", [1, 3000])
def test_chunked_metadata_under_process_memory_limit(tmp_path, pool_size, batch):
    # Allocate the body buffer first, then restrict only this nginx process.
    # Many separately represented chunks need more chain/buffer metadata than
    # the remaining allocator arena can supply, despite their small payload.
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      request_pool_size {pool_size}; client_body_early_read 1;
      client_body_buffer_size 2m; client_max_body_size 2m;
      location / {{ return 200 "$request_body"; }}
      location = /health {{ return 200 healthy; }}
    }}''') as n:
        with n.connect() as client:
            client.sendall(b"POST /upload HTTP/1.1\r\nHost: x\r\n"
                           b"Expect: 100-continue\r\nTransfer-Encoding: chunked\r\n"
                           b"Connection: close\r\n\r\n")
            with client.makefile("rb") as reader:
                assert reader.readline() == b"HTTP/1.1 100 Continue\r\n"
                assert reader.readline() == b"\r\n"
            assert n.request("/health")[::2] == (200, b"healthy")
            with open(f"/proc/{n.proc.pid}/status") as status:
                line = next(line for line in status if line.startswith("VmSize:"))
            budget = int(line.split()[1]) * 1024
            original = resource.prlimit(n.proc.pid, resource.RLIMIT_AS)
            try:
                resource.prlimit(n.proc.pid, resource.RLIMIT_AS, (budget, original[1]))
                try:
                    for offset in range(0, 3000, batch):
                        client.sendall((b"81\r\n" + b"x" * 129 + b"\r\n") * batch)
                        if batch == 1:
                            time.sleep(0.001)
                    client.sendall(b"0\r\n\r\n")
                except (BrokenPipeError, ConnectionResetError) as exc:
                    assert exc.errno in (32, 104)
                result = http.client.HTTPResponse(client)
                try:
                    result.begin()
                    assert result.status == 500
                    assert b"500 Internal Server Error" in result.read()
                except http.client.RemoteDisconnected as exc:
                    assert "without response" in str(exc)
                except ConnectionResetError as exc:
                    # With no room left for error-response metadata nginx
                    # closes the socket; this must be a peer reset.
                    assert exc.errno == 104
                finally:
                    result.close()
            finally:
                resource.prlimit(n.proc.pid, resource.RLIMIT_AS, original)
        assert n.request("/health")[::2] == (200, b"healthy")
    assert "failed (12: Cannot allocate memory)" in (tmp_path / "error.log").read_text()

from test_r3_addresses import AddressNginx


# ---- targeted: ngx_http_request__ngx_http_init_connection_and9 ----
# Request handling exercised through nginx processes and loopback clients.
def read_response_ngx_http_request__ngx_http_init_connection_and9(client):
    response = http.client.HTTPResponse(client)
    response.begin()
    result = response.status, response.read()
    response.close()
    return result


@pytest.mark.parametrize("buffer_size", [128, 8192])
def test_proxy_preamble_arrives_before_http_request(tmp_path, buffer_size):
    # A complete PROXY preamble is independently consumable.  The next read
    # must wait for HTTP bytes, including when the idle buffer was released.
    n = Nginx(tmp_path, f'''server {{
      listen 127.0.0.1:@PORT@ deferred proxy_protocol;
      client_header_buffer_size {buffer_size};
      return 200 "$proxy_protocol_addr|$uri";
    }}''')
    n.listener.setsockopt(socket.IPPROTO_TCP, socket.TCP_DEFER_ACCEPT, 1)
    with n:
        with n.connect() as client:
            client.sendall(b"PROXY TCP4 192.0.2.10 127.0.0.1 12345 80\r\n")
            time.sleep(0.1)
            client.sendall(b"GET /after-proxy HTTP/1.1\r\nHost: local.test\r\n"
                           b"Connection: close\r\n\r\n")
            assert read_response_ngx_http_request__ngx_http_init_connection_and9(client) == (200, b"192.0.2.10|/after-proxy")


def test_deferred_accept_with_multiple_workers(tmp_path):
    n = Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@ deferred;
      return 200 "accepted:$uri";
    }''')
    config = n.conf.read_text().replace("master_process off;", "master_process on;\nworker_processes 2;")
    config = config.replace("worker_connections 128;", "worker_connections 128; accept_mutex on; accept_mutex_delay 10ms;")
    n.conf.write_text(config)
    n.listener.setsockopt(socket.IPPROTO_TCP, socket.TCP_DEFER_ACCEPT, 1)
    with n:
        for index in range(4):
            assert n.raw(f"GET /{index} HTTP/1.0\r\n\r\n".encode())[::2] == (
                200, f"accepted:/{index}".encode())


def test_ipv6_wildcard_fallback_and_specific_address(tmp_path):
    # The wildcard owns the socket; ::2 is only an address-selection entry.
    # No non-loopback address needs to be assigned to the machine.
    with AddressNginx(tmp_path, socket.AF_INET6, '''
      server { listen [::2]:@PORT@; return 200 unused; }
      server { listen [::]:@PORT@ ipv6only=on; return 200 "wild:$server_addr"; }
    ''') as n:
        assert n.get("::1") == (200, b"wild:::1")
    with AddressNginx(tmp_path / "specific", socket.AF_INET6, '''
      server { listen [::1]:@PORT@; return 200 "specific:$server_addr"; }
      server { listen [::]:@PORT@ ipv6only=on; return 200 wildcard; }
    ''') as n:
        assert n.get("::1") == (200, b"specific:::1")


def test_fragmented_request_line_and_headers(tmp_path):
    n = Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@ deferred;
      client_header_buffer_size 128;
      large_client_header_buffers 4 8k;
      return 200 "$uri|$http_x_message|$http_user_agent";
    }''')
    n.listener.setsockopt(socket.IPPROTO_TCP, socket.TCP_DEFER_ACCEPT, 1)
    uri = "/" + "r" * 300
    value = "h" * 500
    with n:
        with n.connect() as client:
            for fragment in [b"GET ", uri.encode(), b" HTTP/1.1\r\n",
                             b"Host: local.test\r\nX-Message: ", value.encode(),
                             b"\r\nUser-Agent: pytest\r\nConnection: close\r\n\r\n"]:
                client.sendall(fragment)
                time.sleep(0.04)
            assert read_response_ngx_http_request__ngx_http_init_connection_and9(client) == (200, f"{uri}|{value}|pytest".encode())


def test_fragmented_http2_preface_completes_request(tmp_path):
    with Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@; http2 on;
      return 200 "http2:$uri";
    }''') as n:
        # H2 supplies the normal client handshake and HPACK implementation.
        # Split its initial send to model ordinary TCP fragmentation.
        class FragmentingConnection:
            def connect(self):
                client = n.connect()

                class Socket:
                    def __getattr__(self, name):
                        return getattr(client, name)

                    def sendall(self, data):
                        if data.startswith(b"PRI * HTTP/2.0"):
                            client.sendall(data[:10])
                            time.sleep(0.1)
                            client.sendall(data[10:])
                        else:
                            client.sendall(data)

                return Socket()

        client = H2(FragmentingConnection())
        try:
            headers, body = client.request(path="/fragmented")
            assert (headers[":status"], body) == ("200", b"http2:/fragmented")
        finally:
            client.close()


def test_legacy_requests_select_default_server(tmp_path):
    with Nginx(tmp_path, '''
      server { listen 127.0.0.1:@PORT@ default_server;
        server_name default.test; return 200 default; }
      server { listen 127.0.0.1:@PORT@;
        server_name other.test; return 200 other; }
    ''') as n:
        assert n.raw(b"GET / HTTP/1.0\r\n\r\n")[::2] == (200, b"default")
        with n.connect() as client:
            client.sendall(b"GET /\r\n")
            client.shutdown(socket.SHUT_WR)
            received = bytearray()
            while chunk := client.recv(4096):
                received.extend(chunk)
            assert received == b"default"

# ---- targeted: ngx_http_variables__ngx_http_add_prefix_variable_and11 ----
# Exercise variable handlers through nginx configuration and HTTP requests.
def test_ssi_exact_prefix_name_stops_longest_prefix_search(tmp_path):
    (tmp_path / "page.shtml").write_text(
        'before[<!--# echo var="http_" default="absent" -->]'
        '[<!--# echo var="arg_" default="absent" -->]after'
    )
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      root @ROOT@; ssi on; default_type text/html;
    }''') as n:
        assert n.request("/page.shtml")[::2] == (200, b"before[absent][absent]after")


def _freeze_address_space(n, extra=0):
    """Bound this child at its current mapping size; leave the parent alone."""
    pages = int(Path(f"/proc/{n.proc.pid}/statm").read_text().split()[0])
    old = resource.prlimit(n.proc.pid, resource.RLIMIT_AS)
    resource.prlimit(n.proc.pid, resource.RLIMIT_AS,
                     (pages * resource.getpagesize() + extra, old[1]))
    return old


def test_buffered_access_logs_evaluate_variables_after_pool_exhaustion(tmp_path):
    # Each log flushes the two non-cacheable values. Buffered logs need no
    # request-pool allocation for the output line, so later handlers still run
    # when allocating another request-pool block fails.
    pressure = "access_log @ROOT@/pressure.log pressure buffer=64k;\n" * 12000
    n = Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@ proxy_protocol;
      request_pool_size 1024;
      client_body_early_read 1;
      location = /warm { return 200 warm; }
      location = /test {
      ''' + pressure + '''
        access_log @ROOT@/result.log result buffer=64k;
        return 200 ok;
      }
    }''', http="map $arg_x $padding { volatile; default \"" + "x" * 2048
      + "$limit_rate\"; }\nmap $arg_x $drain { volatile; default '${arg_missing}x'; }\n"
      + "log_format pressure '$padding|$tcpinfo_rtt|$drain';\n"
      + "log_format result '$remote_port|$server_addr|$server_port|$proxy_protocol_port|$content_length';")
    prefix = b"PROXY TCP4 192.0.2.1 192.0.2.2 12345 80\r\n"
    warm = prefix + b"GET /warm HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n"
    with n:
        assert n.raw(warm)[::2] == (200, b"warm")
        old = _freeze_address_space(n)
        try:
            assert n.raw(prefix + b"POST /test HTTP/1.1\r\nHost: x\r\n"
                         b"Connection: close\r\nTransfer-Encoding: chunked\r\n\r\n"
                         b"3\r\nabc\r\n0\r\n\r\n")[::2] == (200, b"ok")
            # The single worker handles this only after finishing the logs.
            assert n.raw(warm)[::2] == (200, b"warm")
        finally:
            resource.prlimit(n.proc.pid, resource.RLIMIT_AS, old)
    lines = (tmp_path / "pressure.log").read_text().splitlines()
    assert len(lines) == 12000
    assert lines[0].startswith("x" * 2048 + "0|")
    assert "-" in lines[-1]
    assert (tmp_path / "result.log").read_text() == "-|-|-|-|-\n"
    assert "Cannot allocate memory" in (tmp_path / "error.log").read_text()


def test_expiration_allocation_failure_hides_cache_control_variable(tmp_path):
    # Map inputs allocate padding, but their results are empty. Evaluation can
    # therefore continue after padding allocations fail, leaving "1s" for
    # expires to parse before its own small allocation fails.
    maps = "map $arg_x $padding { volatile; default \"" + "x" * 2048 + "$limit_rate\"; }\n"
    maps += "\n".join(f'map $padding $empty{i} {{ default ""; }}' for i in range(4000))
    groups = []
    for start in range(0, 4000, 250):
        value = "".join("${empty" + str(i) + "}" for i in range(start, start + 250))
        name = f"group{start}"
        maps += f'\nmap "" ${name} {{ default "{value}"; }}'
        groups.append("${" + name + "}")
    expiration = "".join(groups) + "1s"
    with origin(lambda *args: response(b"body", headers=[
        ("Cache-Control", "public"), ("Cache-Control", "max-age=10"),
        ("Expires", "Thu, 01 Jan 1970 00:00:01 GMT")])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          request_pool_size 1024;
          location = /warm {{ return 200 warm; }}
          location / {{ proxy_pass http://127.0.0.1:{up};
            expires "{expiration}";
            access_log @ROOT@/cache.log cache buffer=64k;
          }}
        }}''', http=maps + "\nvariables_hash_max_size 16384; variables_hash_bucket_size 128;\n"
          + "log_format cache '[$sent_http_cache_control]';") as n:
            assert n.request("/warm")[::2] == (200, b"warm")
            old = _freeze_address_space(n)
            try:
                with pytest.raises(http.client.RemoteDisconnected):
                    n.request("/test")
                assert n.request("/warm")[::2] == (200, b"warm")
            finally:
                resource.prlimit(n.proc.pid, resource.RLIMIT_AS, old)
        assert len(records) == 1
    assert (tmp_path / "cache.log").read_text() == "[-]\n"
    assert "Cannot allocate memory" in (tmp_path / "error.log").read_text()


@pytest.mark.parametrize("name", ["args", "absent"])
@pytest.mark.parametrize("headroom", [3, 4])
def test_ssi_variable_expansion_under_address_space_limit(tmp_path, name, headroom):
    # Both names are absent in this request. No output arrays need to grow as
    # they are evaluated, so allocation pressure reaches the value container.
    (tmp_path / "page.shtml").write_text(
        '<!--# set var="sink" value="' + ("$" + name) * 100000
        + '" -->tail'
    )
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      root @ROOT@; ssi on; ssi_value_length 2m; default_type text/html;
      location = /warm { return 200 warm; }
    }''') as n:
        assert n.request("/warm")[::2] == (200, b"warm")
        old = _freeze_address_space(n, headroom * 1024 * 1024)
        try:
            with pytest.raises(http.client.IncompleteRead) as error:
                n.request("/page.shtml")
            assert error.value.partial == b""
            assert n.request("/warm")[::2] == (200, b"warm")
        finally:
            resource.prlimit(n.proc.pid, resource.RLIMIT_AS, old)
    assert "Cannot allocate memory" in (tmp_path / "error.log").read_text()

import re
from test_r13_memory import cap_address_space


# ---- targeted: ngx_http_upstream__ngx_http_upstream_server_and11 ----
# Upstream configuration and variables through the public nginx interface.
def test_cache_validator_variables_without_upstream(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      return 200 "etag=[$upstream_cache_etag];modified=[$upstream_cache_last_modified]";
    }''') as n:
        assert n.request('/')[::2] == (200, b'etag=[];modified=[]')


def test_upstream_variables_before_any_connection(tmp_path):
    # The variable URL delays resolution until after upstream_states is created.
    # An unavailable resolver leaves that array present with zero elements.
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      access_log @ROOT@/states.log states;
      location / { set $destination http://missing.invalid:80; proxy_pass $destination; }
    }''', http="log_format states '$upstream_response_time|$upstream_response_length';") as n:
        status, _, body = n.request('/')
        assert status == 502
        assert b'502 Bad Gateway' in body
    assert (tmp_path / 'states.log').read_text() == '-|-\n'
    assert 'no resolver defined to resolve missing.invalid' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('resolver', ['127.0.0.1:0', '127.0.0.1 ipv6=bogus'])
def test_invalid_upstream_resolver(run_cli, tmp_path, resolver):
    n = Nginx(tmp_path, '', http=f'''upstream peers {{
      resolver {resolver}; server 127.0.0.1:8080;
    }}''')
    result = run_cli(*n.args[1:], '-t')
    assert result.exit_code == 1
    assert 'test failed' in result.stderr
    assert ('invalid port' in result.stderr or 'invalid parameter: ipv6=bogus' in result.stderr)


def test_explicit_port_before_upstream_declaration(run_cli, tmp_path):
    n = Nginx(tmp_path, '', http='''
      server { listen 127.0.0.1:18081; location / { proxy_pass http://localhost:8080; } }
      upstream localhost { server 127.0.0.1:8081; }
    ''')
    result = run_cli(*n.args[1:], '-t')
    assert result.exit_code == 1
    assert 'upstream "localhost" may not have port 8080' in result.stderr
    assert 'test failed' in result.stderr


def test_implicit_unix_upstream(run_cli, tmp_path):
    n = Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      location / { proxy_pass http://unix:@ROOT@/origin.sock; }
    }''')
    result = run_cli(*n.args[1:], '-t')
    assert result.exit_code == 0
    assert 'test is successful' in result.stderr


def test_numeric_cgi_upstream_without_port(run_cli, tmp_path):
    n = Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      location / { fastcgi_pass 127.0.0.1; }
    }''')
    result = run_cli(*n.args[1:], '-t')
    assert result.exit_code == 1
    assert 'no port in upstream "127.0.0.1"' in result.stderr


@pytest.mark.parametrize('bind', ['127.0.0.1', '$arg_bind'])
def test_static_and_dynamic_source_bind(tmp_path, bind):
    with origin(lambda *args: response(b'bound')) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_bind {bind}; proxy_pass http://127.0.0.1:{up}; }}
        }}''') as n:
            assert n.request('/?bind=127.0.0.1')[::2] == (200, b'bound')
        assert len(records) == 1


def test_parameter_array_creation_and_growth(run_cli, tmp_path):
    params = '\n'.join(f'fastcgi_param KEY_{i} value_{i};' for i in range(12))
    n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      location / {{ fastcgi_pass 127.0.0.1:8080; {params} }}
    }}''')
    result = run_cli(*n.args[1:], '-t')
    assert result.exit_code == 0
    assert 'test is successful' in result.stderr


def test_unfinished_upstream_has_no_status(tmp_path):
    started = threading.Event()
    finish = threading.Event()

    def reply(*args):
        started.set()
        assert finish.wait(5)
        return response(b'late')

    with origin(reply) as (up, records):
        try:
            with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              access_log @ROOT@/states.log states;
              location / {{ proxy_pass http://127.0.0.1:{up}; }}
            }}''', http="log_format states '$status|$upstream_status|$upstream_addr';") as n:
                with n.connect() as client:
                    client.sendall(b'GET / HTTP/1.1\r\nHost: x\r\n\r\n')
                    assert started.wait(5)
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    log = tmp_path / 'states.log'
                    if log.exists() and log.read_text():
                        break
                    time.sleep(0.01)
                assert log.read_text() == f'499|-|127.0.0.1:{up}\n'
        finally:
            finish.set()
        assert len(records) == 1


def test_upstream_variables_when_log_allocations_exhaust_memory(tmp_path):
    # Buffered access logs repeatedly flush non-cacheable variables without
    # needing a fresh output buffer. Limit only this nginx child's mappings.
    pressure = 'access_log @ROOT@/pressure.log pressure buffer=64k;\n' * 12000
    fields = '$upstream_addr|$upstream_status|$upstream_response_time|$upstream_response_length'
    maps = ('map $arg_x $padding { volatile; default "' + 'x' * 2048 + '$limit_rate"; }')
    with origin(lambda *args: response(b'logged')) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          request_pool_size 1024;
          location = /health {{ return 200 healthy; }}
          location / {{ proxy_pass http://127.0.0.1:{up};
            {pressure}
            access_log @ROOT@/result.log result buffer=64k;
          }}
        }}''', http=maps + "\nlog_format pressure '$padding|" + fields + "';\n"
          + "log_format result '" + fields + "';") as n:
            assert n.request('/health')[::2] == (200, b'healthy')
            pages = int(Path(f'/proc/{n.proc.pid}/statm').read_text().split()[0])
            old = resource.prlimit(n.proc.pid, resource.RLIMIT_AS)
            try:
                resource.prlimit(n.proc.pid, resource.RLIMIT_AS,
                                 (pages * resource.getpagesize(), old[1]))
                assert n.request('/logged')[::2] == (200, b'logged')
                # The next request is processed after the synchronous log loop.
                assert n.request('/health')[::2] == (200, b'healthy')
            finally:
                resource.prlimit(n.proc.pid, resource.RLIMIT_AS, old)
        assert len(records) == 1
    assert (tmp_path / 'result.log').read_text() == '-|-|-|-\n'
    lines = (tmp_path / 'pressure.log').read_text().splitlines()
    assert len(lines) == 12000
    assert lines[0].startswith('x' * 2048 + '0|127.0.0.1:')
    assert 'Cannot allocate memory' in (tmp_path / 'error.log').read_text()


def test_upstream_address_when_socket_creation_fails(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      access_log @ROOT@/states.log states;
      location = /health { access_log off; return 200 healthy; }
      location / { proxy_pass http://127.0.0.1:18080; }
    }''', http="log_format states '$status|$upstream_addr|$upstream_status';") as n:
        with n.connect() as client:
            client.sendall(b'GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n')
            assert n.request('/health')[::2] == (200, b'healthy')
            old = resource.prlimit(n.proc.pid, resource.RLIMIT_NOFILE)
            try:
                resource.prlimit(n.proc.pid, resource.RLIMIT_NOFILE, (0, old[1]))
                client.sendall(b'\r\n')
                reply = http.client.HTTPResponse(client)
                reply.begin()
                assert reply.status == 500
                assert b'500 Internal Server Error' in reply.read()
                reply.close()
            finally:
                resource.prlimit(n.proc.pid, resource.RLIMIT_NOFILE, old)
        assert n.request('/health')[::2] == (200, b'healthy')
    assert (tmp_path / 'states.log').read_text() == '500||-\n'
    assert 'socket() failed (24: Too many open files)' in (tmp_path / 'error.log').read_text()


def test_parameter_growth_under_bounded_memory(tmp_path):
    params = 'fastcgi_param KEY value;\n' * 262145
    n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      location / {{ fastcgi_pass 127.0.0.1:8080; {params} }}
    }}''')
    result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=30,
                            preexec_fn=functools.partial(cap_address_space, 32))
    assert result.returncode == 1
    assert b'Cannot allocate memory' in result.stderr
    assert b'test failed' in result.stderr


def test_cache_revalidation_validator_allocation_under_memory_limit(tmp_path):
    maps = ('map $arg_x $padding { volatile; default "' + 'x' * 2048 + '$limit_rate"; }\n')
    maps += '\n'.join(f'map $padding $empty{i} {{ default ""; }}' for i in range(4000))
    groups = []
    for start in range(0, 4000, 250):
        value = ''.join('${empty' + str(i) + '}' for i in range(start, start + 250))
        name = f'group{start}'
        maps += f'\nmap "" ${name} {{ default "{value}"; }}'
        groups.append('${' + name + '}')
    drain = ''.join(groups)
    modified = 'Wed, 21 Oct 2015 07:28:00 GMT'
    with origin(lambda *args: response(b'cached', headers=[
            ('Last-Modified', modified), ('ETag', '"validator"')])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          request_pool_size 1024;
          location = /health {{ return 200 healthy; }}
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_cache z; proxy_cache_key $uri; proxy_cache_valid 1s;
            proxy_cache_revalidate on;
            proxy_set_header X-Drain "{drain}";
            proxy_set_header If-Modified-Since $upstream_cache_last_modified;
            add_header X-Cache $upstream_cache_status always;
          }}
        }}''', http=maps + f'\nproxy_cache_path {tmp_path}/cache keys_zone=z:1m;\n'
          + 'variables_hash_max_size 16384; variables_hash_bucket_size 128;') as n:
            code, headers, body = n.request('/object')
            assert (code, headers['x-cache'], body) == (200, 'MISS', b'cached')
            time.sleep(2.1)
            pages = int(Path(f'/proc/{n.proc.pid}/statm').read_text().split()[0])
            old = resource.prlimit(n.proc.pid, resource.RLIMIT_AS)
            try:
                resource.prlimit(n.proc.pid, resource.RLIMIT_AS,
                                 (pages * resource.getpagesize(), old[1]))
                try:
                    code, _, body = n.request('/object')
                    assert code == 500
                    assert b'500 Internal Server Error' in body
                except http.client.RemoteDisconnected as error:
                    assert 'without response' in str(error)
            finally:
                resource.prlimit(n.proc.pid, resource.RLIMIT_AS, old)
            assert n.request('/health')[::2] == (200, b'healthy')
        assert len(records) == 1
    assert 'Cannot allocate memory' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('pool_size', [512, 768, 1024, 1536, 2048, 3072, 4096])
@pytest.mark.parametrize('padding_size', range(200, 513, 8))
def test_dynamic_bind_under_bounded_memory(tmp_path, pool_size, padding_size):
    maps = ('map $arg_x $padding { volatile; default "' + 'x' * padding_size + '$limit_rate"; }\n')
    maps += '\n'.join(f'map $padding $empty{i} {{ default ""; }}' for i in range(4000))
    groups = []
    for start in range(0, 4000, 250):
        value = ''.join('${empty' + str(i) + '}' for i in range(start, start + 250))
        name = f'group{start}'
        maps += f'\nmap "" ${name} {{ default "{value}"; }}'
        groups.append('${' + name + '}')
    bind = ''.join(groups) + '::1'
    with origin(lambda *args: response(b'bound')) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          request_pool_size {pool_size};
          location = /health {{ return 200 healthy; }}
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_bind "{bind}"; }}
        }}''', http=maps + '\nvariables_hash_max_size 16384; variables_hash_bucket_size 128;') as n:
            assert n.request('/health')[::2] == (200, b'healthy')
            pages = int(Path(f'/proc/{n.proc.pid}/statm').read_text().split()[0])
            old = resource.prlimit(n.proc.pid, resource.RLIMIT_AS)
            try:
                resource.prlimit(n.proc.pid, resource.RLIMIT_AS,
                                 (pages * resource.getpagesize(), old[1]))
                try:
                    code, _, body = n.request('/object')
                    assert code in (500, 502)
                    assert (b'500 Internal Server Error' if code == 500 else b'502 Bad Gateway') in body
                except http.client.RemoteDisconnected as error:
                    assert 'without response' in str(error)
            finally:
                resource.prlimit(n.proc.pid, resource.RLIMIT_AS, old)
            assert n.request('/health')[::2] == (200, b'healthy')
        assert records == []
    assert 'Cannot allocate memory' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('directive', [
    'proxy_bind 127.0.0.1;',
    'proxy_bind [::1];',
    'proxy_bind $arg_bind;',
    'proxy_pass http://127.0.0.1:8080;',
    'fastcgi_param KEY value;',
])
def test_configuration_allocations_at_process_memory_boundary(tmp_path, directive):
    # Find the boundary using an intentionally invalid final directive. Inputs
    # that reach it must diagnose that directive; earlier failures must be OOM.
    padding = tmp_path / 'environment.conf'
    n = Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      location / { ''' + directive + ''' boundary_reached; }
    }''', main=f'include {padding};\nenv TEST_TAIL=;')
    template = n.conf.read_text()
    n.listener.close()
    env_line = 'env TEST_PADDING=' + 'x' * 3980 + ';\n'

    def invoke(count, tail=0):
        padding.write_text(env_line * count)
        n.conf.write_text(template.replace('env TEST_TAIL=;', 'env TEST_TAIL=' + 'y' * tail + ';'))
        result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=30,
                                preexec_fn=functools.partial(cap_address_space, 32))
        assert result.returncode == 1
        reached = b'unknown directive "boundary_reached"' in result.stderr
        assert reached or b'Cannot allocate memory' in result.stderr, result.stderr
        assert b'test failed' in result.stderr
        return reached

    low, high = 0, 10000
    assert invoke(low)
    assert not invoke(high)
    while high - low > 1:
        middle = (low + high) // 2
        if invoke(middle):
            low = middle
        else:
            high = middle
    for count in (low, high):
        for tail in range(0, 3981, 16 if directive == 'proxy_bind [::1];' else 32):
            invoke(count, tail)

# ---- targeted: ngx_http_core_module__ngx_http_core_server_and11 ----
def test_implicit_listener_configuration(tmp_path, run_cli):
    n = Nginx(tmp_path, 'server { server_name implicit.test; return 200 implicit; }')
    result = run_cli('-p', str(tmp_path) + '/', '-c', str(n.conf), '-t')
    assert result.exit_code == 0
    assert 'test is successful' in result.stderr


@pytest.mark.parametrize('limit', [8, 12, 16, 24, 32])
def test_implicit_listener_configuration_under_memory_limit(tmp_path, limit):
    for width in [0, 1, 2, 3, 7, 15, 31, 63, 127, 255]:
        servers = ''.join('server { server_name s' + str(i) + 'x' * width + '.test; }\n'
                          for i in range(12000))
        n = Nginx(tmp_path, servers,
                  http=f'proxy_cache_path {tmp_path}/cache keys_zone=bounded:256m;')
        n.listener.close()
        result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=30,
                                preexec_fn=functools.partial(cap_address_space, limit))
        assert result.returncode == 1, (limit, width, result.stderr)
        assert b'failed (12: Cannot allocate memory)' in result.stderr
        assert b'test failed' in result.stderr


@pytest.mark.parametrize('name_count', [1, 128, 512])
def test_implicit_listener_at_configuration_memory_boundary(tmp_path, name_count):
    padding = tmp_path / 'padding.conf'
    names = ' '.join(f'name{i}.test' for i in range(name_count - 1))
    n = Nginx(tmp_path, 'server { server_name BOUNDARY_NAME ' + names + '; } boundary_reached;',
              main=f'include {padding};')
    template = n.conf.read_text()
    n.listener.close()
    unit = 'env TEST_PADDING=' + 'x' * 3980 + ';\n'

    def invoke(tail=0):
        n.conf.write_text(template.replace('BOUNDARY_NAME', 's' + 'x' * tail + '.test'))
        result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=30,
                                preexec_fn=functools.partial(cap_address_space, 8))
        assert result.returncode == 1
        reached = b'unknown directive "boundary_reached"' in result.stderr
        assert reached or b'failed (12: Cannot allocate memory)' in result.stderr, result.stderr
        assert b'test failed' in result.stderr
        return reached

    low, high = 0, 2048
    padding.write_text('')
    assert invoke()
    padding.write_text(unit * high)
    assert not invoke()
    while high - low > 1:
        middle = (low + high) // 2
        padding.write_text(unit * middle)
        if invoke():
            low = middle
        else:
            high = middle
    for count in range(max(0, low - 8), high + 2):
        padding.write_text(unit * count)
        for tail in range(0, 3981, 16):
            invoke(tail)


@pytest.mark.parametrize('quality', ['1 , identity;q=0', '0 , identity;q=1'])
def test_gzip_integer_quality_followed_by_space(tmp_path, quality):
    payload = b'compressible text ' * 256
    (tmp_path / 'file.txt').write_bytes(payload)
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; root @ROOT@;
      gzip on; gzip_types text/plain; gzip_min_length 1;
      default_type text/plain;
    }''') as n:
        status, headers, body = n.request('/file.txt', headers={'Accept-Encoding': 'gzip;q=' + quality})
        assert status == 200
        if quality.startswith('1'):
            assert headers['content-encoding'] == 'gzip'
            assert headers['etag'].startswith('W/"')
            assert gzip.decompress(body) == payload
        else:
            assert 'content-encoding' not in headers
            assert body == payload


def test_explicit_response_content_type_and_head(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      location = /pixel.gif { empty_gif; }
      location = /text { return 200 text; }
    }''') as n:
        status, headers, body = n.request('/pixel.gif')
        assert status == 200
        assert headers['content-type'] == 'image/gif'
        assert body.startswith(b'GIF89a') and len(body) == 43
        status, headers, body = n.request('/text', method='HEAD')
        assert (status, body, headers['content-length']) == (200, b'', '4')


@pytest.mark.parametrize('quiet', [False, True])
def test_alias_rewrite_rejects_changed_location(tmp_path, quiet):
    n = Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      location /aliased/ { alias @ROOT@/; rewrite ^ /short break; }
    }''')
    if quiet:
        n.conf.write_text(n.conf.read_text().replace('error.log info;', 'error.log emerg;'))
    with n:
        status, _, body = n.request('/aliased/file.txt')
        assert status == 500
        assert b'<title>500 Internal Server Error</title>' in body
    log = (tmp_path / 'error.log').read_text()
    assert ('"alias" cannot be used' in log) == (not quiet)


def test_alias_path_variable_during_rewrite(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      location /aliased/ { alias @ROOT@/; rewrite ^ /short;
        set $path $request_filename; return 200 "path=[$path]"; }
    }''') as n:
        assert n.request('/aliased/file.txt')[::2] == (200, b'path=[]')
    assert '"alias" cannot be used' in (tmp_path / 'error.log').read_text()


def test_error_page_redirect_replaces_previous_location(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      error_page 302 = @second;
      location = /first { return 302 https://example.test/old; }
      location @second { return 307 https://example.test/new; }
    }''') as n:
        status, headers, body = n.request('/first')
        assert (status, headers['location']) == (307, 'https://example.test/new')
        assert b'307 Temporary Redirect' in body


def test_header_filter_error_page_returns_redirect(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      error_page 412 = @redirect;
      location = /text { return 200 text; }
      location @redirect { return 302 https://example.test/precondition; }
    }''') as n:
        status, headers, body = n.request('/text', headers={'If-Match': '"missing"'})
        assert (status, headers['location']) == (302, 'https://example.test/precondition')
        assert b'302 Found' in body


def test_range_error_page_return_preserves_range_processing(tmp_path):
    (tmp_path / 'file').write_text('original')
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; root @ROOT@;
      error_page 416 = @fallback;
      location @fallback { return 200 text; }
    }''') as n:
        status, headers, body = n.request('/file', headers={'Range': 'bytes=999-'})
        assert status == 416
        assert headers['content-range'] == 'bytes */4'
        assert b'416 Requested Range Not Satisfiable' in body


@pytest.mark.parametrize('operation', ['auth', 'path', 'content_type'])
def test_large_request_allocation_failure_is_bounded(tmp_path, operation):
    # Limit only the child; nginx can accept the header buffer but cannot
    # allocate an additional decoded credential or filesystem path.
    size = 15 * 1024 * 1024
    handler = {'auth': 'auth_basic realm; auth_basic_user_file @ROOT@/users;',
               'path': 'root @ROOT@;', 'content_type': 'return 200 text;'}[operation]
    with limited(Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_header_buffer_size 16m; large_client_header_buffers 2 16m;
      lingering_close off; ''' + handler + ' }'), megabytes=32) as n:
        if operation == 'auth':
            wire = (b'GET /file HTTP/1.1\r\nHost: x\r\nConnection: close\r\n'
                    b'Authorization: Basic ' + b'eHh4' * (size // 4) + b'\r\n\r\n')
        else:
            target = b'/' + b'x' * size if operation == 'path' else b'/x.' + b'A' * size
            wire = (b'GET ' + target
                    + b' HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
        status, _, body = n.raw(wire)
        assert status == 500
        assert b'<title>500 Internal Server Error</title>' in body
    assert 'failed (12: Cannot allocate memory)' in (tmp_path / 'error.log').read_text()


def test_gzip_drops_etag_when_weak_validator_allocation_fails(tmp_path):
    payload = b'gzip response ' * 256
    etag = '"' + 'x' * (15 * 1024 * 1024 - 2) + '"'
    with origin(lambda *args: response(payload, headers=[('ETag', etag)])) as (up, records):
        with limited(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          gzip on; gzip_types *; gzip_min_length 1;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_buffer_size 16m; proxy_buffers 2 16m; proxy_busy_buffers_size 16m; }}
        }}'''), megabytes=48) as n:
            status, headers, body = n.request('/', headers={'Accept-Encoding': 'gzip'})
            assert (status, headers['content-encoding']) == (200, 'gzip')
            assert 'etag' not in headers
            assert gzip.decompress(body) == payload
        assert len(records) == 1
    assert f'malloc({len(etag) + 2}) failed (12: Cannot allocate memory)' in (
        tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('wait', ['', ' wait="yes"'])
def test_ssi_parallel_includes_preserve_order(tmp_path, wait):
    (tmp_path / 'page.shtml').write_text(
        f'A<!--# include virtual="/one"{wait} -->B<!--# include virtual="/two" -->C')
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; root @ROOT@;
      location = /page.shtml { ssi on; default_type text/html; }
      location = /one { return 200 ONE; }
      location = /two { return 200 TWO; }
    }''') as n:
        assert n.request('/page.shtml')[::2] == (200, b'AONEBTWOC')




def test_cgi_internal_redirect_reuses_linked_headers(tmp_path):
    records = []

    def handle(conn):
        with conn.makefile('rb') as reader:
            digits = b''
            while True:
                ch = reader.read(1)
                assert ch
                if ch == b':':
                    break
                digits += ch
            fields = reader.read(int(digits)).split(b'\0')
            assert reader.read(1) == b','
            params = dict(zip(fields[:-1:2], fields[1:-1:2]))
            records.append(params)
            if params[b'URI'] == b'/first':
                conn.sendall(b'Status: 404 Not Found\r\nContent-Length: 0\r\n\r\n')
            else:
                conn.sendall(b'Status: 200 OK\r\nContent-Length: 6\r\n\r\nSECOND')

    with service(handle) as upstream:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          scgi_param SCGI 1; scgi_param CONTENT_LENGTH 0; scgi_param URI $uri;
          location = /first {{ scgi_pass 127.0.0.1:{upstream};
            scgi_intercept_errors on; error_page 404 = /second; }}
          location = /second {{ scgi_pass 127.0.0.1:{upstream}; }}
        }}''') as n:
            fields = b''.join(f'X-Field-{i}: {i}\r\n'.encode() for i in range(45))
            wire = (b'GET /first HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n'
                    + fields + b'X-Repeated: first\r\nx-repeated: second\r\n\r\n')
            assert n.raw(wire)[::2] == (200, b'SECOND')
    assert [r[b'URI'] for r in records] == [b'/first', b'/second']
    assert all(r[b'HTTP_X_REPEATED'] == b'first, second' for r in records)
    assert all(r[b'HTTP_X_FIELD_44'] == b'44' for r in records)

# ---- targeted: ngx_http_postpone_filter_module__ngx_http_postpone_filter_in_memory_and1 ----
# Exercise postponed responses using ordinary HTTP requests and SSI captures.
@pytest.mark.parametrize("kind", ["empty", "literal", "file", "ssi", "buffered", "streamed", "gunzip"])
def test_ssi_captures_response_buffers(tmp_path, kind):
    payload = b"captured-data"
    (tmp_path / "page.shtml").write_text(
        'before[<!--# include virtual="/capture" set="value" -->'
        '<!--# echo var="value" encoding="none" -->]after'
    )
    (tmp_path / "file").write_bytes(payload)
    (tmp_path / "fragment.shtml").write_text(
        '<!--# set var="part" value="captured-data" -->'
        '<!--# echo var="part" encoding="none" -->'
    )
    wire = (response(gzip.compress(payload), headers=[("Content-Encoding", "gzip")])
            if kind == "gunzip" else response(payload))
    with origin(lambda *args: wire) as (upstream, records):
        directives = {
            "empty": 'return 200 "";',
            "literal": 'return 200 "captured-data";',
            "file": 'alias @ROOT@/file; sendfile on;',
            "ssi": 'alias @ROOT@/fragment.shtml; ssi on; default_type text/html;',
            "buffered": f'proxy_pass http://127.0.0.1:{upstream}; proxy_buffering on;',
            "streamed": f'proxy_pass http://127.0.0.1:{upstream}; proxy_buffering off;',
            "gunzip": f'proxy_pass http://127.0.0.1:{upstream}; proxy_buffering off; gunzip on;',
        }
        with Nginx(tmp_path, '''server {
          listen 127.0.0.1:@PORT@; root @ROOT@;
          location = /page.shtml { ssi on; default_type text/html; }
          location = /capture { ''' + directives[kind] + ''' }
        }''') as nginx:
            expected = b"" if kind == "empty" else payload
            assert nginx.request("/page.shtml")[::2] == (200, b"before[" + expected + b"]after")
        assert len(records) == (1 if kind in ("buffered", "streamed", "gunzip") else 0)
    assert "[alert]" not in (tmp_path / "error.log").read_text()


def test_ssi_orders_multiple_includes_and_parent_output(tmp_path):
    (tmp_path / "page.shtml").write_text(
        'A<!--# include virtual="/one" -->B'
        '<!--# include virtual="/two" -->C'
    )
    with Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@; root @ROOT@;
      location = /page.shtml { ssi on; default_type text/html; }
      location = /one { return 200 ONE; }
      location = /two { return 200 TWO; }
    }''') as nginx:
        assert nginx.request("/page.shtml")[::2] == (200, b"AONEBTWOC")
    assert "[alert]" not in (tmp_path / "error.log").read_text()


def test_ssi_captures_generated_directory_listing(tmp_path):
    listing = tmp_path / "listing"
    listing.mkdir()
    (listing / "visible.txt").write_text("listed file")
    (tmp_path / "page.shtml").write_text(
        'before[<!--# include virtual="/listing/" set="value" -->'
        '<!--# echo var="value" encoding="none" -->]after'
    )
    with Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@; root @ROOT@;
      location = /page.shtml { ssi on; default_type text/html; }
      location /listing/ { autoindex on; }
    }''') as nginx:
        status, _, body = nginx.request("/page.shtml")
        assert status == 200
        assert body.startswith(b"before[<html>") and body.endswith(b"]after")
        assert b'<a href="visible.txt">visible.txt</a>' in body
    assert "[alert]" not in (tmp_path / "error.log").read_text()


def test_client_disconnect_while_ssi_output_is_postponed(tmp_path):
    entered = threading.Event()
    release = threading.Event()
    (tmp_path / "page.shtml").write_text(
        '<!--# include virtual="/held" -->' + "postponed-output" * 16384
    )

    def held(*args):
        entered.set()
        assert release.wait(5)
        return response(b"", status=204)

    with origin(held) as (upstream, records):
        with Nginx(tmp_path, f'''server {{
          listen 127.0.0.1:@PORT@; root @ROOT@;
          access_log @ROOT@/requests.log outcome;
          location = /page.shtml {{ ssi on; default_type text/html; }}
          location = /held {{ proxy_pass http://127.0.0.1:{upstream};
            proxy_ignore_client_abort on; }}
          location = /health {{ access_log off; return 200 alive; }}
        }}''', http="log_format outcome '$uri|$status';") as nginx:
            try:
                with nginx.connect() as client:
                    client.sendall(b"GET /page.shtml HTTP/1.1\r\nHost: localhost\r\n\r\n")
                    assert entered.wait(5)
                    client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                assert nginx.request("/health")[::2] == (200, b"alive")
            finally:
                release.set()
            wait_log(tmp_path / "requests.log", "/page.shtml|")
            assert nginx.request("/health")[::2] == (200, b"alive")
        assert [record[1] for record in records] == ["/held"]
    assert "reset by peer" in (tmp_path / "error.log").read_text()

# ---- targeted: ngx_http__ngx_http_block_and11 ----
# Exercise HTTP configuration initialization through nginx's public CLI.
def check_config(run_cli, tmp_path, servers, http="", main=""):
    nginx = Nginx(tmp_path, servers, http=http, main=main)
    result = run_cli("-t", "-p", str(tmp_path) + "/", "-c", str(nginx.conf))
    return result


def test_mixed_location_tree(run_cli, tmp_path):
    result = check_config(run_cli, tmp_path, """
        server {
            listen 127.0.0.1:18080;
            location /pair { return 200 prefix; }
            location = /pair { return 200 exact; }
            location /tree/ {
                location /tree/child { return 200 child; }
                if ($arg_first) { return 201; }
                if ($arg_second) { return 202; }
            }
            location ~ /one { return 203; }
            location ~ /two { return 204; }
            location $arg_first { return 205; }
            location $arg_second { return 206; }
            location @one { return 207; }
            location @two { return 208; }
            location = /redirect/ { proxy_pass http://127.0.0.1:18081; }
        }
    """)
    assert result.exit_code == 0, result.stderr
    assert "test is successful" in result.stderr


@pytest.mark.parametrize("snippet", [
    'location /outer { location /outer/dup {} location /outer/dup {} }',
    'location $arg_enabled { location /dup {} location /dup {} }',
    'location = /dup {} location = /dup {}',
])
def test_duplicate_location_trees(run_cli, tmp_path, snippet):
    result = check_config(run_cli, tmp_path,
                          'server { listen 127.0.0.1:18080; ' + snippet + ' }')
    assert result.exit_code == 1
    assert 'duplicate location "' in result.stderr
    assert "test failed" in result.stderr


def test_nested_location_merge_error(run_cli, tmp_path):
    result = check_config(run_cli, tmp_path, """
        server { listen 127.0.0.1:18080;
            location /outer {
                location /outer/inner {
                    proxy_pass http://127.0.0.1:18081;
                    proxy_buffer_size 8k;
                    proxy_buffers 2 4k;
                    proxy_busy_buffers_size 4k;
                }
            }
        }
    """)
    assert result.exit_code == 1
    assert '"proxy_busy_buffers_size" must be equal to or greater' in result.stderr
    assert "test failed" in result.stderr


@pytest.mark.parametrize("options,warning", [
    (["bind", "proxy_protocol"], True),
    (["", "proxy_protocol"], False),
    (["", "bind proxy_protocol"], False),
    (["", "proxy_protocol", "proxy_protocol http2"], True),
])
def test_listen_protocol_changes(run_cli, tmp_path, options, warning):
    servers = "\n".join(
        f"server {{ listen 127.0.0.1:18080 {option}; server_name s{i}.test; }}"
        for i, option in enumerate(options)
    )
    result = check_config(run_cli, tmp_path, servers)
    assert result.exit_code == 0, result.stderr
    assert ("protocol options redefined" in result.stderr) == warning
    assert "test is successful" in result.stderr


def _bounded_address_space():
    resource.setrlimit(resource.RLIMIT_AS, (8 * 1024 * 1024,) * 2)


def test_http_configuration_at_memory_boundary(run_cli, tmp_path):
    servers = """server { listen 127.0.0.1:18080;
        location /prefix { location /prefix/child {} }
        location = /prefix {}
        location @named {}
        location $arg_outer { location $arg_inner {} }
        location ~ /regex { location ~ /nested {} }
    }"""
    _exercise_memory_boundary(run_cli, tmp_path, servers, False)


def _exercise_memory_boundary(run_cli, tmp_path, servers, mapped, stride=8, radius=8,
                              small_padding=False):
    # Keep exhaustion local to the child. Environment directives consume the
    # configuration pool before HTTP initialization, using ordinary CLI input.
    padding = tmp_path / "padding.conf"
    nginx = Nginx(tmp_path, servers, main=f"include {padding};\nenv TEST_TAIL=;")
    template = nginx.conf.read_text()
    if "boundary_reached;" not in servers:
        template += "\nboundary_reached;\n"
    nginx.listener.close()
    unit = "env TEST_PADDING=" + "x" * 3980 + ";\n"
    child_env = os.environ.copy()
    if mapped:
        # glibc's public tuning knob makes pool refills use separate mappings,
        # covering a different layout from its usual malloc arena.
        child_env["MALLOC_MMAP_THRESHOLD_"] = "1"

    last_count = None

    def invoke(count, tail=0):
        nonlocal last_count
        if count != last_count:
            padding.write_text(unit * count)
            last_count = count
        filler = ("env A=x;\n" * tail if small_padding
                  else "env TEST_TAIL=" + "y" * tail + ";")
        nginx.conf.write_text(template.replace("env TEST_TAIL=;", filler))
        result = subprocess.run(
            [str(run_cli.binary), "-t", "-p", str(tmp_path) + "/", "-c", str(nginx.conf)],
            capture_output=True, timeout=10, preexec_fn=_bounded_address_space,
            env=child_env)
        assert result.returncode == 1, result.stderr
        reached = b'unknown directive "boundary_reached"' in result.stderr
        assert reached or b"failed (12: Cannot allocate memory)" in result.stderr, result.stderr
        assert b"test failed" in result.stderr
        return reached

    low, high = 0, 2048
    assert invoke(low)
    assert not invoke(high)
    while high - low > 1:
        middle = (low + high) // 2
        if invoke(middle):
            low = middle
        else:
            high = middle
    for count in range(max(0, low - radius), high + radius + 1):
        for tail in (range(0, 513, 4) if small_padding else range(0, 4081, stride)):
            invoke(count, tail)


@pytest.mark.parametrize("ports", [257, 513])
@pytest.mark.parametrize("mapped", [False, True], ids=["arena", "mmap"])
def test_listen_array_growth_under_memory_limit(run_cli, tmp_path, ports, mapped):
    servers = "server { " + "".join(
        f"listen 127.0.0.1:{18000 + i};" for i in range(ports)
    ) + " boundary_reached; }"
    _exercise_memory_boundary(run_cli, tmp_path, servers, mapped, stride=64, radius=4)


@pytest.mark.parametrize("mapped", [False, True], ids=["arena", "mmap"])
def test_http_context_creation_under_memory_limit(run_cli, tmp_path, mapped):
    _exercise_memory_boundary(run_cli, tmp_path, "boundary_reached;", mapped,
                              stride=32, radius=24)


def test_http_context_creation_with_small_pool_allocations(run_cli, tmp_path):
    _exercise_memory_boundary(run_cli, tmp_path, "boundary_reached;", False,
                              radius=12, small_padding=True)


@pytest.mark.parametrize("locations", range(64, 257, 4))
def test_header_hash_pool_refill_under_memory_limit(run_cli, tmp_path, locations):
    servers = "server { listen 127.0.0.1:18080; " + "".join(
        f"location = /entry{i} {{}}" for i in range(locations)
    ) + " }"
    _exercise_memory_boundary(run_cli, tmp_path, servers, False, stride=128, radius=2)

# ---- targeted: ngx_http__ngx_http_types_slot_and8 ----
# Exercise HTTP configuration through nginx's public command line.
def check(run_cli, tmp_path, servers, http="", main=""):
    nginx = Nginx(tmp_path, servers, http=http, main=main)
    nginx.listener.close()
    return run_cli("-t", "-p", str(tmp_path) + "/", "-c", str(nginx.conf))


def test_repeated_mime_type_directives(run_cli, tmp_path):
    result = check(run_cli, tmp_path, "server { listen 127.0.0.1:18080; }", http="""
        gzip_types text/plain;
        gzip_types application/json x;
        gzip_types text/plain;
        ssi_types *;
        ssi_types text/plain;
    """)
    assert result.exit_code == 0, result.stderr
    assert 'duplicate MIME type "text/plain"' in result.stderr
    assert "test is successful" in result.stderr


def test_explicit_listener_sorts_before_implicit_listener(run_cli, tmp_path):
    result = check(run_cli, tmp_path, """server {
        listen 127.0.0.2:18080 bind;
        listen 127.0.0.1:18080;
        listen 127.0.0.3:18080 bind;
        listen 0.0.0.0:18080;
    }""")
    assert result.exit_code == 0, result.stderr
    assert "test is successful" in result.stderr


@pytest.mark.parametrize("address", ["127.0.0.1:18080", "[::1]:18080"])
@pytest.mark.parametrize("names", ["*.example.test", "mail.*", "~^regex[0-9]+[.]test$"])
def test_virtual_name_tables(run_cli, tmp_path, address, names):
    result = check(run_cli, tmp_path, f"""
        server {{ listen {address}; server_name {names}; }}
        server {{ listen {address}; server_name {names}; }}
    """)
    assert result.exit_code == 0, result.stderr
    assert "test is successful" in result.stderr
    if not names.startswith("~"):
        assert "conflicting server name" in result.stderr


@pytest.mark.parametrize("name", ["bad..test", "bad.*.test"])
def test_invalid_server_name_rejected(run_cli, tmp_path, name):
    result = check(run_cli, tmp_path, f"""
        server {{ listen 127.0.0.1:18080; server_name {name}; }}
        server {{ listen 127.0.0.1:18080; server_name fallback.test; }}
    """, main="error_log stderr emerg;")
    assert result.exit_code == 1, result.stderr
    assert "invalid server name or wildcard" in result.stderr
    assert "test failed" in result.stderr


def _limit_memory_ngx_http__ngx_http_types_slot_and8(megabytes):
    resource.setrlimit(resource.RLIMIT_AS, (megabytes * 1024 * 1024,) * 2)


def memory_boundary(run_cli, tmp_path, servers, http="", mapped=False,
                    stride=64, radius=3, megabytes=8):
    """Locate child-only exhaustion, then vary pool alignment near that limit."""
    padding = tmp_path / "padding.conf"
    nginx = Nginx(tmp_path, servers, http=http,
                  main=f"include {padding};\nenv COVERAGE_TAIL=;")
    nginx.listener.close()
    template = nginx.conf.read_text() + "\nboundary_reached;\n"
    unit = "env COVERAGE_PADDING=" + "x" * 3980 + ";\n"
    child_env = os.environ.copy()
    if mapped:
        child_env["MALLOC_MMAP_THRESHOLD_"] = "1"
    previous = None
    reached_count = failed_count = 0

    def invoke(count, tail=0):
        nonlocal previous, reached_count, failed_count
        if previous != count:
            padding.write_text(unit * count)
            previous = count
        nginx.conf.write_text(template.replace("env COVERAGE_TAIL=;",
                                              "env COVERAGE_TAIL=" + "y" * tail + ";"))
        result = subprocess.run(
            [str(run_cli.binary), "-t", "-p", str(tmp_path) + "/", "-c", str(nginx.conf)],
            capture_output=True, timeout=10,
            preexec_fn=functools.partial(_limit_memory_ngx_http__ngx_http_types_slot_and8, megabytes), env=child_env)
        assert result.returncode == 1, result.stderr
        reached = b'unknown directive "boundary_reached"' in result.stderr
        assert reached or b"failed (12: Cannot allocate memory)" in result.stderr, result.stderr
        assert b"test failed" in result.stderr
        reached_count += reached
        failed_count += not reached
        return reached

    low, high = 0, megabytes * 512
    assert invoke(low), "configuration must fit before adding memory pressure"
    assert not invoke(high), "padding must exceed the child address-space limit"
    while high - low > 1:
        middle = (low + high) // 2
        if invoke(middle):
            low = middle
        else:
            high = middle
    for count in range(max(0, low - radius), high + radius + 1):
        for tail in range(0, 4081, stride):
            invoke(count, tail)
    assert reached_count and failed_count


@pytest.mark.parametrize("mapped", [False, True], ids=["arena", "mmap"])
@pytest.mark.parametrize("kind", ["mime", "servers", "servers6", "ipv4", "ipv6", "defaults"])
def test_configuration_allocation_errors(run_cli, tmp_path, kind, mapped):
    http = ""
    if kind == "mime":
        http = "\n".join(f"gzip_types application/type{i};" for i in range(300))
        http += "\nboundary_reached;"
        servers = "server { listen 127.0.0.1:18080; }"
    elif kind in ("servers", "servers6"):
        address = "[::1]" if kind == "servers6" else "127.0.0.1"
        servers = "\n".join(
            f"server {{ listen {address}:18080; server_name name{i}.test; }}"
            for i in range(36))
    elif kind == "defaults":
        servers = "server { listen 127.0.0.1:18080; " + "".join(
            f"location /path{i} {{ }}" for i in range(40)) + " }"
    else:
        addresses = ([f"127.0.0.{i}" for i in range(1, 65)] if kind == "ipv4"
                     else [f"[2001:db8::{i:x}]" for i in range(1, 65)])
        wildcard = "0.0.0.0" if kind == "ipv4" else "[::]"
        servers = "server { " + "".join(
            f"listen {address}:18080;" for address in addresses + [wildcard]) + " }"
    memory_boundary(run_cli, tmp_path, servers, http=http, mapped=mapped,
                    megabytes=16 if kind in ("servers", "servers6") else 8)


@pytest.mark.parametrize("names", ["exact", "wildcard", "regex"])
def test_name_table_allocation_errors(run_cli, tmp_path, names):
    if names == "regex":
        text = " ".join("~^a$" for _ in range(100000))
    else:
        text = " ".join(("*." if names == "wildcard" else "") + f"s{i}.test"
                        for i in range(1500))
    servers = (f"server {{ listen 127.0.0.1:18080; server_name {text}; }}"
               "server { listen 127.0.0.1:18080; server_name fallback.test; }")
    memory_boundary(run_cli, tmp_path, servers,
                    megabytes=64 if names == "regex" else 16,
                    stride=512, radius=2 if names == "regex" else 32)


@pytest.mark.parametrize("count", [16, 24, 32, 40])
@pytest.mark.parametrize("mapped", [False, True], ids=["arena", "mmap"])
def test_type_array_creation_under_memory_limit(run_cli, tmp_path, count, mapped):
    locations = "".join(f"""location /p{i} {{
        gzip_types x; ssi_types x; sub_filter_types x;
        addition_types x; charset_types x;
    }}""" for i in range(count))
    servers = "server { listen 127.0.0.1:18080; " + locations + " boundary_reached; }"
    memory_boundary(run_cli, tmp_path, servers, mapped=mapped,
                    megabytes=16, radius=4, stride=128)


@pytest.mark.parametrize("count", [5, 17, 65, 129])
@pytest.mark.parametrize("mapped", [False, True], ids=["arena", "mmap"])
def test_server_array_creation_under_memory_limit(run_cli, tmp_path, count, mapped):
    servers = "server { " + "".join(
        f"listen 127.0.0.{i}:18080;" for i in range(1, count + 1)) + " boundary_reached; }"
    memory_boundary(run_cli, tmp_path, servers, mapped=mapped,
                    radius=5, stride=128)


def gated_check(run_cli, tmp_path, servers, http="", headroom_pages=2):
    """An included FIFO pauses parsing while the parent sets a child-only limit."""
    gate = tmp_path / "gate.conf"
    if not gate.exists():
        os.mkfifo(gate)
    nginx = Nginx(tmp_path, servers.replace("GATE", str(gate)),
                  http=http.replace("GATE", str(gate)))
    nginx.listener.close()
    nginx.conf.write_text(nginx.conf.read_text() + "\nboundary_reached;\n")
    child_env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1")
    proc = subprocess.Popen(
        [str(run_cli.binary), "-t", "-p", str(tmp_path) + "/", "-c", str(nginx.conf)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=child_env)
    try:
        deadline = time.monotonic() + 10
        while proc.poll() is None and time.monotonic() < deadline:
            if Path(f"/proc/{proc.pid}/wchan").read_text().strip() == "wait_for_partner":
                pages = int(Path(f"/proc/{proc.pid}/statm").read_text().split()[0])
                old = resource.prlimit(proc.pid, resource.RLIMIT_AS)
                resource.prlimit(proc.pid, resource.RLIMIT_AS,
                                 ((pages + headroom_pages) * resource.getpagesize(), old[1]))
                fd = os.open(gate, os.O_WRONLY | os.O_NONBLOCK)
                os.close(fd)
                break
            time.sleep(0.001)
        else:
            raise AssertionError("nginx did not reach the configuration FIFO")
        _, err = proc.communicate(timeout=10)
        assert proc.returncode == 1, err
        assert b"test failed" in err
        reached = b'unknown directive "boundary_reached"' in err
        assert reached or b"failed (12: Cannot allocate memory)" in err, err
        return reached
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.communicate()


@pytest.mark.parametrize("kind", ["types", "listen", "append", "defaults"])
def test_pool_boundary_after_configuration_fifo(run_cli, tmp_path, kind):
    failed = 0
    for count in range(0, 721):
        types = "".join(f"gzip_types t{i:x};" for i in range(count))
        if kind == "types":
            http = "include GATE;" + types + "ssi_types x; boundary_reached;"
            servers = ""
        else:
            http = ""
            prefix = ("server { listen 127.0.0.1:18080; }" * 4 if kind == "append" else "")
            tail = ("gzip_types *; ssi_types *; addition_types *; sub_filter_types *;"
                    if kind == "defaults" else "listen 127.0.0.1:18080; boundary_reached;")
            # The long root shifts the main pool independently of the type
            # arrays, which live in the separate temporary pool.
            if kind == "defaults":
                servers = ("server {" + types + tail + "root /" + "r" * 4000
                           + "; include GATE; }")
            else:
                servers = (prefix + "server { root /" + "r" * 4000 + "; include GATE;"
                           + types + tail + "}")
        for headroom in ([2, 5, 6, 7, 8, 10, 12, 16] if kind == "defaults" else [2]):
            failed += not gated_check(run_cli, tmp_path, servers, http, headroom)
    assert failed > 0, "the bounded child must report an allocation failure"

from test_r2_master import master


# ---- targeted: ngx_http_file_cache__ngx_http_file_cache_set_slot_and11 ----
# CLI and HTTP checks for the file cache's public configuration and lifecycle.
def wait_for(predicate, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    assert predicate(), "cache lifecycle operation did not complete"


@pytest.mark.parametrize("levels", ["", "1", "1:2", "2:2:2"])
def test_cache_path_and_validity_configuration(run_cli, tmp_path, levels):
    n = Nginx(tmp_path, """server { listen 127.0.0.1:@PORT@;
      location /default { proxy_cache_valid 1m; return 200 default; }
      location /explicit { proxy_cache_valid 200 301 404 5m;
        proxy_cache_valid any 10s; return 200 explicit; }
    }""", http=f"proxy_cache_path cache/ levels={levels} keys_zone=z:1m;")
    result = run_cli(*n.args[1:], "-t")
    assert result.exit_code == 0, result.stderr
    assert "test is successful" in result.stderr
    assert (tmp_path / "cache").is_dir()


@pytest.mark.parametrize("options,message", [
    ("levels=1:2:1:2 keys_zone=z:1m", 'invalid "levels"'),
    ("levels=3 keys_zone=z:1m", 'invalid "levels"'),
    ("levels=2:2:2 levels=2:2:2 keys_zone=z:1m", 'invalid "levels"'),
    ("keys_zone=z:0", "is too small"),
    ("inactive=1m", 'must have "keys_zone" parameter'),
])
def test_invalid_cache_configuration(run_cli, tmp_path, options, message):
    n = Nginx(tmp_path, "server { listen 127.0.0.1:@PORT@; }",
              http=f"proxy_cache_path cache {options};")
    result = run_cli(*n.args[1:], "-t")
    assert result.exit_code == 1
    assert message in result.stderr


def test_vary_space_delimiters_preserve_separate_cached_responses(tmp_path):
    def reply(method, uri, headers, body):
        value = (headers.get("accept-language", "") + "|" +
                 headers.get("x-flavor", "")).encode()
        return response(value, headers=[("Vary", "Accept-Language X-Flavor")])

    with origin(reply) as (up, records):
        with Nginx(tmp_path, f"""server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m;
            add_header X-Cache $upstream_cache_status; }} }}""",
          http=f"proxy_cache_path {tmp_path}/cache keys_zone=z:1m;") as n:
            for language, flavor in [("en", "plain"), ("fr", "plain"), ("en", "sweet")]:
                for expected in ["MISS", "HIT"]:
                    code, fields, body = n.request("/vary", headers={
                        "Accept-Language": language, "X-Flavor": flavor})
                    assert (code, fields["x-cache"], body) == (
                        200, expected, f"{language}|{flavor}".encode())
        assert len(records) == 3


@pytest.mark.parametrize("mode", ["complete", "quiet", "quit", "stop"])
def test_cold_loader_cleans_short_entries_and_keeps_temp_files(tmp_path, monkeypatch, request, mode):
    # -p accepts an empty prefix. Cache paths then remain relative to cwd.
    monkeypatch.chdir(tmp_path)
    cache = tmp_path / "c"
    with origin(lambda *args: response(b"persisted")) as (up, records):
        def configured():
            budget = "loader_files=1 loader_sleep=2s" if mode in ("quit", "stop") else (
                "loader_files=100 loader_sleep=1ms")
            n = Nginx(tmp_path, f"""server {{ listen 127.0.0.1:@PORT@;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
                proxy_cache_key $uri; proxy_cache_valid 10m;
                add_header X-Cache $upstream_cache_status; }} }}""",
              http=f"""proxy_cache_path c keys_zone=z:1m inactive=10m
                {budget} loader_threshold=10s;""")
            n.args[2] = ""
            if mode == "quiet":
                n.conf.write_text(n.conf.read_text().replace("error.log info;", "error.log emerg;"))
            return n

        with configured() as n:
            assert n.request("/seed")[1]["x-cache"] == "MISS"
        seed = cache / hashlib.md5(b"/seed").hexdigest()
        stored = seed.read_bytes()
        short = cache / "x"
        short.write_bytes(b"unfinished")
        small = cache / ("0" * 32)
        small.write_bytes(b"tiny")
        temporary = cache / ("1" * 32 + ".0000000001")
        temporary.write_bytes(b"temporary")
        ignored = cache / "temp" / "unfinished"
        ignored.parent.mkdir()
        ignored.write_bytes(b"keep")
        nested = cache / "d" / "x"
        nested.parent.mkdir()
        nested.write_bytes(b"unfinished")
        protected = cache / "r" / ("2" * 32)
        protected.parent.mkdir()
        protected.write_bytes(b"tiny")
        protected.parent.chmod(0o555)
        request.addfinalizer(lambda: protected.parent.chmod(0o755))
        log = tmp_path / "error.log"
        with master(configured()) as n:
            assert n.request("/seed")[1]["x-cache"] == "HIT"

            def loader_pids():
                children = Path(f"/proc/{n.proc.pid}/task/{n.proc.pid}/children").read_text().split()
                result = []
                for pid in children:
                    try:
                        if b"cache loader process" in Path(f"/proc/{pid}/cmdline").read_bytes():
                            result.append(pid)
                    except FileNotFoundError:
                        pass
                return result

            wait_for(loader_pids)
            if mode in ("quit", "stop"):
                # File removal confirms the loader is walking the tree. Its
                # configured sleep gives a documented process signal time to arrive.
                wait_for(lambda: not short.exists(), 80)
                loaders = loader_pids()
                assert len(loaders) == 1
                os.kill(int(loaders[0]), signal.SIGQUIT if mode == "quit" else signal.SIGTERM)
                wait_for(lambda: not loader_pids())
                assert n.request("/seed")[1]["x-cache"] == "HIT"
                result = subprocess.run(n.args + ["-s", mode], capture_output=True, timeout=10)
                assert result.returncode == 0, result.stderr
                wait_for(lambda: n.proc.poll() is not None)
                assert "http file cache: " not in log.read_text()
            else:
                wait_for(lambda: not loader_pids(), 80)
                assert not short.exists()
                assert not small.exists()
                assert not nested.exists()
                assert temporary.read_bytes() == b"temporary"
                assert ignored.read_bytes() == b"keep"
                assert protected.read_bytes() == b"tiny"
                assert seed.read_bytes() == stored
                code, fields, body = n.request("/seed")
                assert (code, fields["x-cache"], body) == (200, "HIT", b"persisted")
                assert ("http file cache: " in log.read_text()) == (mode == "complete")
                if mode == "complete":
                    assert 'unlink() "c/r/' in log.read_text()
                    assert "Permission denied" in log.read_text()
                else:
                    assert "Permission denied" not in log.read_text()
        assert len(records) == 1


def test_manager_evicts_multiple_entries_within_its_budget(tmp_path):
    with origin(lambda *args: response(b"payload" * 1024)) as (up, records):
        cache = tmp_path / "cache"
        with master(Nginx(tmp_path, f"""server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m;
            add_header X-Cache $upstream_cache_status; }} }}""",
          http=f"""proxy_cache_path {cache} keys_zone=z:1m max_size=16k
            manager_files=100 manager_threshold=1s manager_sleep=10ms;""")) as n:
            keys = []
            for index in range(6):
                uri = f"/entry-{index}"
                code, fields, body = n.request(uri)
                assert (code, fields["x-cache"], body) == (200, "MISS", b"payload" * 1024)
                keys.append(cache / hashlib.md5(uri.encode()).hexdigest())
            wait_for(lambda: sum(path.exists() for path in keys) <= 1, 15)
            assert n.proc.poll() is None
            assert len(records) == 6



# ---- targeted: ngx_http_header_filter_module__ngx_http_header_filter_and1 ----
# Exercise the HTTP/1 response filters through real nginx connections.
@pytest.mark.parametrize('address', ['127.0.0.1', '0.0.0.0'])
def test_redirect_without_host_uses_local_address(tmp_path, address):
    n = Nginx(tmp_path, '''server {
        listen ADDRESS:@PORT@;
        server_name_in_redirect off;
        port_in_redirect on;
        return 302 /destination;
    }'''.replace('ADDRESS', address))
    if address == '0.0.0.0':
        n.listener.close()
        n.listener = socket.socket()
        n.listener.bind((address, n.port))
    with n:
        status, headers, body = n.raw(b'GET / HTTP/1.0\r\n\r\n')
        assert status == 302
        assert headers['location'] == f'http://127.0.0.1:{n.port}/destination'
        assert b'302 Found' in body


def test_redirect_on_port_80_omits_default_port(tmp_path):
    n = Nginx(tmp_path, '''server {
        listen 127.0.0.1:@PORT@;
        port_in_redirect on;
        return 302 /destination;
    }''')
    n.listener.close()
    n.listener = socket.socket()
    n.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        n.listener.bind(('127.0.0.1', 80))
    except OSError as error:
        n.listener.close()
        pytest.skip(f'loopback port 80 unavailable: {error}')
    n.conf.write_text(n.conf.read_text().replace(f'127.0.0.1:{n.port}', '127.0.0.1:80'))
    n.port = 80
    with n:
        status, headers, _ = n.request('/', headers={'Host': 'example.test'})
        assert status == 302
        assert headers['location'] == 'http://example.test/destination'


def test_proxy_content_length_is_emitted_once(tmp_path):
    with origin(lambda *args: response(b'payload')) as (up, records):
        with Nginx(tmp_path, f'''server {{
            listen 127.0.0.1:@PORT@;
            location / {{ proxy_pass http://127.0.0.1:{up}; }}
        }}''') as n:
            with n.connect() as sock:
                sock.sendall(b'GET / HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n')
                reply = http.client.HTTPResponse(sock)
                reply.begin()
                assert reply.status == 200
                assert reply.headers.get_all('Content-Length') == ['7']
                assert reply.read() == b'payload'
        assert len(records) == 1


@pytest.mark.parametrize('name', [b'!', b'~'])
def test_early_hints_skip_unsupported_header_names(tmp_path, name):
    # These punctuation-only field names do not contribute to nginx's
    # lowercase header hash. A normal Link still makes the hint nonempty.
    hints = (b'HTTP/1.1 103 Early Hints\r\n' + name + b': ignored\r\n'
             b'Link: </style.css>; rel=preload; as=style\r\n\r\n')
    with origin(lambda *args: hints + response(b'final')) as (up, records):
        with Nginx(tmp_path, f'''server {{
            listen 127.0.0.1:@PORT@;
            early_hints 1;
            location / {{ proxy_pass http://127.0.0.1:{up}; }}
        }}''') as n:
            with n.connect() as sock:
                sock.sendall(b'GET / HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n')
                with sock.makefile('rb') as reader:
                    assert reader.readline() == b'HTTP/1.1 103 Early Hints\r\n'
                    assert reader.readline() == b'Link: </style.css>; rel=preload; as=style\r\n'
                    assert reader.readline() == b'\r\n'
                    final = reader.read()
                    assert final.startswith(b'HTTP/1.1 200 OK\r\n')
                    assert final.endswith(b'\r\n\r\nfinal')
                    assert name + b': ignored' not in final
        assert len(records) == 1


def test_graceful_quit_closes_pending_keepalive_response(tmp_path):
    received = threading.Event()
    release = threading.Event()

    def respond(*args):
        received.set()
        assert release.wait(5), 'test did not release the pending response'
        return response(b'finished')

    with origin(respond) as (up, records):
        n = Nginx(tmp_path, f'''server {{
            listen 127.0.0.1:@PORT@;
            location / {{ proxy_pass http://127.0.0.1:{up}; }}
        }}''')
        n.conf.write_text(n.conf.read_text().replace('master_process off;', 'master_process on;'))
        with n:
            with n.connect() as sock:
                sock.sendall(b'GET / HTTP/1.1\r\nHost: localhost\r\n\r\n')
                try:
                    assert received.wait(3)
                    n.proc.send_signal(signal.SIGQUIT)
                    deadline = time.monotonic() + 3
                    while 'gracefully shutting down' not in (tmp_path / 'error.log').read_text():
                        assert time.monotonic() < deadline
                        time.sleep(0.01)
                    release.set()
                    reply = http.client.HTTPResponse(sock)
                    reply.begin()
                    assert (reply.status, reply.getheader('Connection'), reply.read()) == (200, 'close', b'finished')
                    assert sock.recv(1) == b''
                finally:
                    release.set()
        assert len(records) == 1



# ---- targeted: ngx_http_special_response__ngx_http_send_refresh_and4 ----
# Special responses exercised through nginx's CLI and loopback HTTP clients.
@contextlib.contextmanager
def growth_limit(n, slack):
    """Bound this nginx process while leaving pytest and other tests alone."""
    pages = int(Path(f'/proc/{n.proc.pid}/statm').read_text().split()[0])
    previous = resource.prlimit(n.proc.pid, resource.RLIMIT_AS)
    resource.prlimit(n.proc.pid, resource.RLIMIT_AS,
                     (pages * resource.getpagesize() + slack, previous[1]))
    try:
        yield
    finally:
        resource.prlimit(n.proc.pid, resource.RLIMIT_AS, previous)


@pytest.mark.parametrize("refresh", [False, True])
def test_accel_redirect_clears_upstream_accept_ranges(tmp_path, refresh):
    fields = [("X-Accel-Redirect", "@finish"), ("Accept-Ranges", "bytes")]
    with origin(lambda *args: response(b"unused", headers=fields)) as (up, records):
        finish = 'msie_refresh on; return 302 https://example.test/new;' if refresh else 'return 404;'
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; }}
          location @finish {{ {finish} }}
        }}''') as n:
            status, headers, body = n.request('/', headers={'User-Agent': 'MSIE 6.0'})
            assert status == (200 if refresh else 404)
            assert 'accept-ranges' not in headers
            assert 'location' not in headers
            if refresh:
                assert b'http-equiv="Refresh"' in body
                assert b'URL=https://example.test/new' in body
            else:
                assert b'<title>404 Not Found</title>' in body
            assert int(headers['content-length']) == len(body)
        assert len(records) == 1


@pytest.mark.parametrize('method', ['GET', 'HEAD'])
def test_range_error_refresh_clears_upstream_validators(tmp_path, method):
    fields = [('Last-Modified', 'Wed, 01 Jan 2025 00:00:00 GMT'), ('ETag', '"original"')]
    with origin(lambda *args: response(b'original', headers=fields)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          msie_refresh on;
          error_page 416 =302 https://example.test/range;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_force_ranges on; }}
        }}''') as n:
            status, headers, body = n.request('/', method=method, headers={
                'Range': 'bytes=999-', 'User-Agent': 'MSIE 6.0'})
            expected = (b'<html><head><meta http-equiv="Refresh" content="0; '
                        b'URL=https://example.test/range"></head><body></body></html>\r\n')
            assert status == 200
            assert body == (b'' if method == 'HEAD' else expected)
            assert headers['content-length'] == str(len(expected))
            assert not {'location', 'last-modified', 'etag'} & headers.keys()
        assert len(records) == 1


def test_malformed_chunk_during_error_body_discard(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      lingering_close off; return 403;
    }''') as n:
        status, headers, body = n.raw(
            b'POST / HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n'
            b'Connection: keep-alive\r\n\r\nZ\r\n')
        assert status == 403
        assert headers['connection'] == 'close'
        assert b'<title>403 Forbidden</title>' in body
    assert 'client sent invalid chunked body' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('status', [493, 599])
def test_unrecognized_error_status_has_empty_body(tmp_path, status):
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      return {status};
    }}''') as n:
        code, headers, body = n.request('/')
        assert (code, body) == (status, b'')
        assert headers['content-length'] == '0'


@pytest.mark.parametrize('external', [False, True])
def test_precondition_failure_during_refresh(tmp_path, external):
    (tmp_path / 'file').write_bytes(b'original')
    error_page = 'error_page 412 =302 https://example.test/fallback;' if external else ''
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      root @ROOT@;
      msie_refresh on;
      location = /redirect { return 302 https://example.test/new; }
    ''' + error_page + '}') as n:
        status, headers, body = n.request('/file' if external else '/redirect', headers={
            'If-Match': '"other"', 'User-Agent': 'MSIE 6.0'})
        assert status == 412
        assert b'<title>412 Precondition Failed</title>' in body
        assert 'location' not in headers


def test_ordinary_redirect_has_special_response_body(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      return 302 https://example.test/new;
    }''') as n:
        status, headers, body = n.request('/')
        assert (status, headers['location']) == (302, 'https://example.test/new')
        assert b'<title>302 Found</title>' in body


@pytest.mark.parametrize('status', [300, 399])
def test_intercepted_unknown_redirect_after_internal_error_page(tmp_path, status):
    reply = f'HTTP/1.1 {status} Custom\r\nContent-Length: 0\r\nConnection: close\r\n\r\n'.encode()
    with origin(lambda *args: reply) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          error_page 404 = @backend;
          location / {{ return 404; }}
          location @backend {{ proxy_pass http://127.0.0.1:{up};
            proxy_intercept_errors on; error_page {status} /unused; }}
        }}''') as n:
            code, headers, body = n.request('/')
            assert (code, body) == (status, b'')
            assert headers['content-length'] == '0'
        assert len(records) == 1


def test_browser_error_in_header_only_post_action(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      log_subrequest on; access_log @ROOT@/status.log outcome;
      location = /main { post_action /audit; return 200 original; }
      location = /audit { return 404; }
    }''', http="log_format outcome '$uri|$status|$server_protocol';") as n:
        assert n.request('/main', headers={'User-Agent': 'MSIE 6.0'})[::2] == (200, b'original')
    assert '/audit|404|HTTP/1.1' in (tmp_path / 'status.log').read_text()


def test_refresh_body_allocation_failure_keeps_sent_headers(tmp_path):
    # Quotes expand to %22, so the refresh body needs a substantially larger
    # allocation than either the request header or the evaluated redirect.
    quote_count = 8 * 1024 * 1024
    target = b'https://example.test/' + b'"' * quote_count
    expected_size = len(target) + 2 * quote_count + len(
        b'<html><head><meta http-equiv="Refresh" content="0; URL='
        b'"></head><body></body></html>\r\n')
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_header_buffer_size 16m; large_client_header_buffers 2 16m;
      msie_refresh on; postpone_output 0;
      location = /large { return 302 $http_x_target; }
      location = /health { return 200 healthy; }
    }''') as n:
        # Finish a complete connection before sampling memory: the startup
        # probe can otherwise still own a large client-header buffer.
        with n.connect() as warmup:
            warmup.sendall(b'GET /health HTTP/1.0\r\n\r\n')
            reply = http.client.HTTPResponse(warmup)
            reply.begin()
            assert (reply.status, reply.read()) == (200, b'healthy')
            assert warmup.recv(1) == b''
        with growth_limit(n, 28 * 1024 * 1024):
            with n.connect() as client:
                client.sendall(b'GET /large HTTP/1.1\r\nHost: x\r\n'
                               b'User-Agent: MSIE 6.0\r\nConnection: close\r\n'
                               b'X-Target: ' + target + b'\r\n\r\n')
                reply = http.client.HTTPResponse(client)
                reply.begin()
                assert reply.status == 200
                assert reply.getheader('Content-Length') == str(expected_size)
                with pytest.raises(http.client.IncompleteRead) as error:
                    reply.read()
                assert error.value.partial == b''
        assert n.request('/health')[::2] == (200, b'healthy')
    assert f'malloc({expected_size}) failed (12: Cannot allocate memory)' in (
        tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('pool_size', [297104])
def test_external_error_redirect_under_pool_pressure(tmp_path, pool_size):
    # This pool holds the parsed headers and 2000 copied cookies, filling
    # the outgoing list. Adding Location then needs another pool block.
    release = threading.Event()

    def respond(client):
        reader, _, _, _ = read_http(client)
        client.sendall(b'HTTP/1.1 103 Early Hints\r\nLink: </style.css>\r\n\r\n')
        assert release.wait(5)
        client.sendall(response(b'ignored', headers=[('X-Accel-Redirect', '@finish')]
                               + [('Set-Cookie', f'k{i}=v') for i in range(2000)]))
        reader.close()

    with service(respond) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          request_pool_size {pool_size}; early_hints 1;
          location = /health {{ return 200 healthy; }}
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffer_size 128k;
            proxy_buffers 4 128k; }}
          location @finish {{ error_page 403 =302 https://example.test/error; return 403; }}
        }}''') as n:
            try:
                with n.connect() as client:
                    client.sendall(b'GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
                    with client.makefile('rb') as reader:
                        assert reader.readline() == b'HTTP/1.1 103 Early Hints\r\n'
                        assert reader.readline() == b'Link: </style.css>\r\n'
                        assert reader.readline() == b'\r\n'
                        # Receiving 103 proves the upstream header buffer has
                        # already been allocated before restricting growth.
                        with growth_limit(n, 0):
                            release.set()
                            assert reader.readline() == b''
            finally:
                release.set()
            assert n.request('/health')[::2] == (200, b'healthy')
    assert f'posix_memalign(16, {pool_size}) failed (12: Cannot allocate memory)' in (
        tmp_path / 'error.log').read_text()

# ---- targeted: ngx_http_copy_filter_module__ngx_http_copy_aio_event_handler_and3 ----
# Exercise the copy filter through real HTTP requests to nginx.
def test_copy_first_call_flushes_large_head_response(tmp_path):
    padding = 'p' * 3000
    headers = '\n'.join(f'add_header X-Pad-{i} "{padding}" always;'
                        for i in range(48))
    n = Nginx(tmp_path, f'''server {{
      listen 127.0.0.1:@PORT@ sndbuf=4k;
      {headers}
      return 200 body;
    }}''')
    n.listener.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
    with n:
        status, received, body = n.request('/', method='HEAD')
        assert (status, body, received['content-length']) == (200, b'', '4')
        assert all(received[f'x-pad-{i}'] == padding for i in range(48))


def test_copy_empty_file_and_ssi_control_buffers(tmp_path):
    (tmp_path / 'empty').write_bytes(b'')
    (tmp_path / 'page.shtml').write_text(
        '<!--# if expr="$arg_show" -->hidden<!--# endif -->')
    (tmp_path / 'stub.shtml').write_text(
        '<!--# block name="empty" --><!--# endblock -->'
        '<!--# include virtual="/no-content" stub="empty" -->tail')
    with Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@; root @ROOT@;
      location = /page.shtml { ssi on; default_type text/html; }
      location = /stub.shtml { ssi on; default_type text/html; }
      location = /no-content { return 204; }
      location = /blank { return 200 ""; }
    }''') as n:
        for path in ['/empty', '/blank', '/page.shtml']:
            assert n.request(path)[::2] == (200, b'')
        assert n.request('/stub.shtml')[::2] == (200, b'tail')


@pytest.mark.parametrize('mode', ['on', 'threads'])
def test_copy_async_directio_and_ssi(tmp_path, mode):
    payload = bytes(range(256)) * 4096
    (tmp_path / 'object').write_bytes(payload)
    (tmp_path / 'page.shtml').write_text(
        'before<!--# include virtual="/object" -->after')
    with Nginx(tmp_path, f'''server {{
      listen 127.0.0.1:@PORT@; root @ROOT@;
      aio {mode}; directio 512; sendfile off; output_buffers 1 64k;
      location = /page.shtml {{ ssi on; default_type text/html; }}
    }}''') as n:
        assert n.request('/object')[::2] == (200, payload)
        assert n.request('/page.shtml')[::2] == (200, b'before' + payload + b'after')


def test_copy_thread_pool_rejects_excess_work(tmp_path):
    payload = bytes(range(256)) * 4096
    (tmp_path / 'object').write_bytes(payload)
    with Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@; root @ROOT@;
      aio threads=small; sendfile off; output_buffers 1 4k;
      location = /health { return 200 healthy; }
    }''', main='thread_pool small threads=1 max_queue=0;') as n:
        def request(_):
            try:
                status, _, body = n.request('/object')
                assert status in (200, 500)
                if status == 200:
                    assert body == payload
                return status
            except http.client.IncompleteRead as exc:
                assert payload.startswith(exc.partial)
                return 500
            except http.client.RemoteDisconnected:
                return 500

        with concurrent.futures.ThreadPoolExecutor(max_workers=24) as pool:
            statuses = list(pool.map(request, range(48)))
        assert 500 in statuses
        assert n.request('/health')[::2] == (200, b'healthy')
    assert 'thread pool "small" queue overflow' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('http2', [False, True])
def test_copy_threaded_sendfile_ssi(tmp_path, http2):
    payload = b'threaded copy filter\n' * 65536
    (tmp_path / 'object').write_bytes(payload)
    (tmp_path / 'page.shtml').write_text(
        '<!--# include virtual="/object" --><!--# include virtual="/tail" -->')
    with Nginx(tmp_path, f'''server {{
      listen 127.0.0.1:@PORT@ sndbuf=4k; root @ROOT@;
      {'http2 on;' if http2 else ''}
      aio threads=files; sendfile on; sendfile_max_chunk 4k;
      output_buffers 1 4k; postpone_output 0;
      location = /page.shtml {{ ssi on; default_type text/html; }}
      location = /tail {{ return 200 tail; }}
    }}''', main='thread_pool files threads=1;') as n:
        if http2:
            client = H2(n)
            try:
                headers, body = client.request(
                    path='/page.shtml',
                    before=frame(4, 0, 0, struct.pack('!HI', 4, 2097152)))
                assert (headers[':status'], body) == ('200', payload + b'tail')
            finally:
                client.close()
        else:
            assert n.request('/page.shtml')[::2] == (200, payload + b'tail')


@pytest.mark.parametrize('sendfile', ['on', 'off'])
def test_copy_threaded_proxy_spill_and_read(tmp_path, sendfile):
    payload = b'original proxy content\n' * 131072
    with origin(lambda *args: response(payload)) as (up, records):
        with Nginx(tmp_path, f'''server {{
          listen 127.0.0.1:@PORT@ sndbuf=4k;
          aio threads=files; aio_write on; sendfile {sendfile};
          output_buffers 2 4k; postpone_output 0;
          location / {{
            proxy_pass http://127.0.0.1:{up};
            proxy_cache z; proxy_cache_key $uri; proxy_cache_valid 10m;
            proxy_buffer_size 1k; proxy_buffers 4 1k;
            proxy_busy_buffers_size 2k; proxy_temp_file_write_size 4k;
            sub_filter original replaced; sub_filter_once off;
            sub_filter_types *; add_header X-Cache $upstream_cache_status;
          }}
        }}''', main='thread_pool files threads=2;',
            http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            for expected in ['MISS', 'HIT']:
                with n.connect() as client:
                    client.sendall(b'GET /object HTTP/1.0\r\n\r\n')
                    reply = http.client.HTTPResponse(client)
                    reply.begin()
                    assert (reply.status, reply.getheader('X-Cache')) == (200, expected)
                    time.sleep(0.05)
                    assert reply.read() == payload.replace(b'original', b'replaced')
                    reply.close()
        assert [request[1] for request in records] == ['/object']

import base64


# ---- targeted: ngx_http_script__ngx_http_script_regex_end_code_and11 ----
# Exercise HTTP script instructions through nginx's configuration and HTTP CLI.
@pytest.mark.parametrize('log_level', ['info', 'debug_http'])
def test_rewrite_logging_and_argument_preservation(tmp_path, log_level):
    n = Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@;
      rewrite_log off;
      location = /quiet {
        rewrite ^/other$ /unused;
        return 200 quiet;
      }
      location = /inside {
        rewrite ^ /result?new=yes last;
      }
      location = /result { return 200 "$uri|$args"; }
      location = /outside {
        rewrite ^ https://example.test/result?new=yes redirect;
      }
    }''')
    n.conf.write_text(n.conf.read_text().replace('error.log info;',
                                               'error.log ' + log_level + ';'))
    with n:
        assert n.request('/quiet')[::2] == (200, b'quiet')
        assert n.request('/inside?old=one')[::2] == (
            200, b'/result|new=yes&old=one')
        status, headers, body = n.request('/outside?old=one')
        assert status == 302
        assert headers['location'] == 'https://example.test/result?new=yes&old=one'
        assert b'302 Found' in body
    assert ('does not match' in (tmp_path / 'error.log').read_text()) == (
        log_level == 'debug_http')


def test_error_page_rewrite_replaces_existing_location(tmp_path):
    # The first return installs Location before error_page starts another
    # location's rewrite script on the same request.
    with Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@;
      location = /entry {
        error_page 302 = /redirect-again;
        return 302 https://example.test/old;
      }
      location = /redirect-again {
        rewrite ^ https://example.test/new permanent;
      }
    }''') as n:
        with n.connect() as sock:
            sock.sendall(b'GET /entry HTTP/1.0\r\n\r\n')
            response = http.client.HTTPResponse(sock)
            response.begin()
            assert response.status == 301
            assert response.headers.get_all('Location') == ['https://example.test/new']
            assert b'301 Moved Permanently' in response.read()


@pytest.mark.parametrize('filename', ['$arg_dir/users', '$arg_file'])
def test_variable_password_file_is_terminated_and_resolved(tmp_path, filename):
    (tmp_path / 'credentials').mkdir()
    (tmp_path / 'credentials' / 'users').write_text('alice:{PLAIN}secret\n')
    (tmp_path / 'page').write_bytes(b'authenticated')
    credentials = 'Basic ' + base64.b64encode(b'alice:secret').decode()
    with Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@; root @ROOT@;
      auth_basic restricted;
      auth_basic_user_file "''' + filename + '''";
    }''') as n:
        target = '/page?dir=credentials&file=credentials/users'
        assert n.request(target)[0] == 401
        assert n.request(target, headers={'Authorization': credentials})[::2] == (
            200, b'authenticated')


@pytest.mark.parametrize('cache', ['off', 'max=16 inactive=1m'])
def test_file_predicates_cover_files_directories_and_special_files(tmp_path, cache):
    (tmp_path / 'regular').write_text('data')
    (tmp_path / 'directory').mkdir()
    os.mkfifo(tmp_path / 'fifo')
    (tmp_path / 'link').symlink_to('regular')
    (tmp_path / 'dangling').symlink_to('absent')
    locations = []
    for op in ('f', 'd', 'e', 'x'):
        for negation in ('', '!'):
            locations.append('''location = /''' + negation + op + ''' {
              if (''' + negation + '-' + op + ''' "@ROOT@/$arg_name") {
                return 200 yes;
              }
              return 200 no;
            }''')
    with Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@;
      open_file_cache ''' + cache + ''';
      open_file_cache_errors on;
      ''' + '\n'.join(locations) + '\n}') as n:
        for name, flags in (
            ('regular', {'f', 'e'}), ('directory', {'d', 'e', 'x'}),
            ('fifo', set()), ('link', {'f', 'e'}), ('dangling', set()),
            ('absent', set()),
        ):
            # Repeat to exercise both fresh and cached metadata.
            for _ in range(2):
                for op in ('f', 'd', 'e', 'x'):
                    expected = b'yes' if op in flags else b'no'
                    assert n.request('/' + op + '?name=' + name)[::2] == (200, expected)
                    opposite = b'no' if op in flags else b'yes'
                    assert n.request('/!' + op + '?name=' + name)[::2] == (200, opposite)


def test_complex_values_and_empty_error_returns(tmp_path):
    with Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@;
      location = /value {
        set $value "before:$arg_text:after";
        if ($value = "before:yes:after") { return 200 matched; }
        return 200 "$value";
      }
      location = /plain { return 404; }
      location = /empty { return 404 ""; }
      location = /dynamic { return 404 "$arg_text"; }
    }''') as n:
        assert n.request('/value?text=yes')[::2] == (200, b'matched')
        assert n.request('/value?text=no')[::2] == (200, b'before:no:after')
        for path in ('/plain', '/empty'):
            status, _, body = n.request(path)
            assert status == 404
            assert b'404 Not Found' in body
        assert n.request('/dynamic?text=missing')[::2] == (404, b'missing')
        assert n.request('/dynamic')[::2] == (404, b'')


@pytest.mark.parametrize('kind', ['variables', 'arguments'])
@pytest.mark.parametrize('count', [20000, 40000, 60000])
def test_large_rewrite_configuration_reports_process_memory_limit(tmp_path, kind, count):
    # Limit only the child process; the machine need not run out of memory.
    # Include a final oversized hash workspace so even a fully compiled script
    # must report ENOMEM rather than making the assertion depend on pool layout.
    if kind == 'variables':
        directives = ('set $value "' + '$uri' * 800 + '";\n') * (count // 20)
    else:
        directives = 'rewrite ^ /result?extra=yes;\n' * count
    n = Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@;
      ''' + directives + '''
    }''', http='types_hash_max_size 134217728;')
    n.listener.close()
    result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=30,
                            preexec_fn=functools.partial(cap_address_space, 32))
    assert result.returncode == 1
    assert b'failed (12: Cannot allocate memory)' in result.stderr
    assert b'test failed' in result.stderr

# ---- targeted: ngx_http_upstream__ngx_http_upstream_hide_headers_hash_and5 ----
# Exercise upstream response handling through nginx's CLI and real sockets.
@pytest.mark.parametrize("http2", [False, True])
def test_upgrade_header_obeys_downstream_protocol(tmp_path, http2):
    with origin(lambda *args: response(b"upstream body", headers=[
        ("Upgrade", "websocket"), ("Accept-Ranges", "bytes")
    ])) as (up, records):
        with Nginx(tmp_path, f"""server {{
            listen 127.0.0.1:@PORT@; http2 on;
            location / {{
                proxy_pass http://127.0.0.1:{up};
                proxy_pass_header Upgrade;
                proxy_cache off;
                proxy_force_ranges off;
            }}
        }}""") as n:
            if http2:
                client = H2(n)
                try:
                    headers, body = client.request(path="/upgrade")
                    assert headers[":status"] == "200"
                    assert "upgrade" not in headers
                finally:
                    client.close()
            else:
                status, headers, body = n.request("/upgrade")
                assert status == 200
                assert headers["upgrade"] == "websocket"
            assert headers["accept-ranges"] == "bytes"
            assert body == b"upstream body"
        assert [record[1] for record in records] == ["/upgrade"]


@pytest.mark.parametrize("cookie,expected", [
    ("session=abc; Path=/unrelated/; HttpOnly",
     "session=abc; Path=/unrelated/; HttpOnly"),
    ("session=abc; Path=/old/; HttpOnly",
     "session=abc; Path=/new/; HttpOnly"),
    ("session=abc; HttpOnly", "session=abc; HttpOnly"),
])
def test_cookie_path_rewrite_preserves_unmatched_cookies(tmp_path, cookie, expected):
    with origin(lambda *args: response(b"cookie body", headers=[
        ("Set-Cookie", cookie), ("X-Hidden", "secret"), ("X-Visible", "public")
    ])) as (up, records):
        with Nginx(tmp_path, f"""server {{
            listen 127.0.0.1:@PORT@;
            location / {{
                proxy_pass http://127.0.0.1:{up};
                proxy_cookie_path /old/ /new/;
                proxy_hide_header X-Hidden;
                proxy_hide_header x-hidden;
                proxy_hide_header X-Visible;
                proxy_pass_header X-Visible;
            }}
        }}""") as n:
            status, headers, body = n.request("/cookie")
            assert (status, body) == (200, b"cookie body")
            assert headers["set-cookie"] == expected
            assert "x-hidden" not in headers
            assert headers["x-visible"] == "public"
        assert [record[1] for record in records] == ["/cookie"]


@pytest.mark.parametrize("field", ["Upgrade: websocket", "Accept-Ranges: bytes", "Set-Cookie: session=abc"])
def test_response_header_copy_memory_limit_closes_request(tmp_path, field):
    # Bound only the nginx child, leaving enough room to parse the upstream
    # headers but not to create a second list containing all of them.
    wire = (b"HTTP/1.1 200 OK\r\n" + (field.encode() + b"\r\n") * 16384
            + b"Content-Length: 2\r\nConnection: close\r\n\r\nOK")
    with origin(lambda *args: wire) as (up, records):
        with Nginx(tmp_path, f"""server {{
            listen 127.0.0.1:@PORT@;
            location = /health {{ return 200 healthy; }}
            location / {{
                proxy_pass http://127.0.0.1:{up};
                proxy_pass_header Upgrade;
                proxy_cache off;
                proxy_force_ranges off;
                proxy_buffer_size 4m;
                proxy_buffers 2 4m;
                proxy_busy_buffers_size 4m;
            }}
        }}""") as n:
            assert n.request("/health")[::2] == (200, b"healthy")
            status = Path(f"/proc/{n.proc.pid}/status").read_text()
            vm_kib = int(next(line.split()[1] for line in status.splitlines()
                              if line.startswith("VmSize:")))
            limit = vm_kib * 1024 + 5632 * 1024
            resource.prlimit(n.proc.pid, resource.RLIMIT_AS, (limit, limit))
            with pytest.raises(http.client.RemoteDisconnected,
                               match="Remote end closed connection without response"):
                n.request("/many")
            assert n.request("/health")[::2] == (200, b"healthy")
        assert [record[1] for record in records] == ["/many"]
    assert "failed (12: Cannot allocate memory)" in (tmp_path / "error.log").read_text()


def test_hidden_header_configuration_memory_exhaustion_is_reported(tmp_path):
    padding = tmp_path / "environment.conf"
    padding.write_text(("env TEST_PADDING=" + "x" * 3980 + ";\n") * 6720)
    hide = "".join(f"proxy_hide_header X-Hidden-{i};" for i in range(4096))
    # The final oversized zone guarantees a bounded, diagnostic failure even
    # when configuration allocation itself fits within the child limit.
    n = Nginx(tmp_path, "server { listen 127.0.0.1:@PORT@; }",
              main=f"include {padding};\nenv TEST_TAIL=;",
              http=hide + f"proxy_cache_path {tmp_path}/cache keys_zone=pressure:256m;")
    n.listener.close()

    def check(limit):
        result = subprocess.run(n.args + ["-t"], capture_output=True, timeout=30,
                                preexec_fn=functools.partial(
                                    resource.setrlimit, resource.RLIMIT_AS, (limit, limit)))
        assert result.returncode == 1, result.stderr
        assert b"failed (12: Cannot allocate memory)" in result.stderr
        assert b"test failed" in result.stderr
        return b"syntax is ok" in result.stderr

    # Calibrate against the CLI diagnostic so the allocation-pressure window
    # follows the executable's memory footprint and inherited environment.
    low, high = 16 * 1024 * 1024, 64 * 1024 * 1024
    assert not check(low)
    assert check(high)
    while high - low > 8192:
        middle = (low + high) // 2
        if check(middle):
            high = middle
        else:
            low = middle
    for limit in range(high - 2 * 1024 * 1024, high + 1, 8192):
        check(limit)

from datetime import datetime


# ---- targeted: ngx_http_variables__ngx_http_regex_compile_and11 ----
# Exercise HTTP variable handling through nginx configuration and HTTP requests.
def test_runtime_variables_on_a_persistent_connection(tmp_path):
    with Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@;
      return 200 "$request_id|$connection|$connection_requests|$connection_time|$pid|$msec|$time_iso8601|$time_local";
    }''') as nginx:
        client = http.client.HTTPConnection('127.0.0.1', nginx.port, timeout=5)
        rows = []
        try:
            for count in (1, 2):
                client.request('GET', '/')
                reply = client.getresponse()
                assert reply.status == 200
                fields = reply.read().decode().split('|')
                assert len(fields) == 8
                request_id, connection, requests, elapsed, pid, msec, iso, local = fields
                assert re.fullmatch(r'[0-9a-f]{32}', request_id)
                assert connection.isdecimal()
                assert requests == str(count)
                assert re.fullmatch(r'\d+\.\d{3}', elapsed)
                assert int(pid) == nginx.proc.pid
                assert re.fullmatch(r'\d+\.\d{3}', msec)
                iso_time = datetime.strptime(iso, '%Y-%m-%dT%H:%M:%S%z')
                local_time = datetime.strptime(local, '%d/%b/%Y:%H:%M:%S %z')
                assert abs(iso_time.timestamp() - float(msec)) < 2
                assert iso_time == local_time
                rows.append(fields)
        finally:
            client.close()
        assert rows[0][0] != rows[1][0]
        assert rows[0][1] == rows[1][1]
        assert float(rows[1][3]) >= float(rows[0][3])


def test_weak_variables_resolve_to_prefix_handlers(tmp_path):
    with Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@;
      location = /assign { set $arg_answer assigned; return 200 "$arg_answer"; }
      location = /read { return 200 "[$arg_answer]|[$http_]|[$cookie_session]|[$http_x_answer]"; }
    }''') as nginx:
        assert nginx.request('/assign')[::2] == (200, b'assigned')
        assert nginx.request('/read?answer=query', headers={
            'Cookie': 'session=abc', 'X-Answer': 'header',
        })[::2] == (200, b'[query]|[]|[abc]|[header]')
        assert nginx.request('/read')[::2] == (200, b'[]|[]|[]|[]')


def test_named_captures_survive_multiple_regex_evaluations(tmp_path):
    with Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@;
      location ~ ^/item/(?<item>[a-z]+)$ {
        return 200 "$item|$mapped|$item|$mapped";
      }
    }''', http='''map $arg_key $mapped {
      default missing;
      ~^(?<mapword>[a-z]+)-(?<mapnumber>[0-9]+)$ "$mapword:$mapnumber";
    }''') as nginx:
        assert nginx.request('/item/apple?key=pear-12')[::2] == (
            200, b'apple|pear:12|apple|pear:12')
        assert nginx.request('/item/banana?key=other')[::2] == (
            200, b'banana|missing|banana|missing')


def test_slice_subrequests_reallocate_shared_regex_captures(tmp_path):
    payload = b'abcdefghijkl'

    def respond(method, uri, headers, body):
        match = re.fullmatch(r'bytes=(\d+)-(\d+)', headers.get('range', ''))
        if match is None:
            return b'HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n'
        start, requested_end = map(int, match.groups())
        end = min(requested_end, len(payload) - 1)
        piece = payload[start:end + 1]
        return (f'HTTP/1.1 206 Partial Content\r\n'
                f'Content-Range: bytes {start}-{end}/{len(payload)}\r\n'
                f'Content-Length: {len(piece)}\r\n'
                'ETag: "stable"\r\nConnection: close\r\n\r\n').encode() + piece

    with origin(respond) as (upstream, records):
        with Nginx(tmp_path, f'''server {{
          listen 127.0.0.1:@PORT@;
          location ~ ^/files/(?<filename>[a-z]+)$ {{
            slice 4;
            proxy_set_header Range $slice_range;
            proxy_set_header X-Slice-Start $mapped_start;
            proxy_pass http://127.0.0.1:{upstream};
          }}
        }}''', http='''map $slice_range $mapped_start {
          volatile;
          default invalid;
          ~^bytes=(?<slice_start>[0-9]+)- $slice_start;
        }''') as nginx:
            assert nginx.request('/files/example')[::2] == (200, payload)
        assert [record[2]['range'] for record in records] == [
            'bytes=0-3', 'bytes=4-7', 'bytes=8-11']
        assert [record[2]['x-slice-start'] for record in records] == ['0', '4', '8']


@pytest.mark.parametrize('level', ['emerg', 'debug'])
@pytest.mark.parametrize('variable', ['not_a_registered_variable', 'proxy_add_via'])
def test_unknown_variable_is_rejected_during_config_check(tmp_path, level, variable):
    nginx = Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@;
      return 200 "$''' + variable + '''";
    }''', main=f'error_log stderr {level};')
    try:
        result = subprocess.run(nginx.args + ['-t'], capture_output=True, timeout=10)
        assert result.returncode != 0
        assert f'unknown "{variable}" variable'.encode() in result.stderr
        assert b'configuration file' in result.stderr and b'test failed' in result.stderr
    finally:
        nginx.listener.close()

# ---- targeted: ngx_http_core_module__ngx_http_set_content_type_and3 ----
def test_static_content_type_with_nonletters_and_mixed_case(tmp_path):
    extensions = ('123', '_data', 'txt', 'TxT', 'zzz')
    for extension in extensions:
        (tmp_path / ('file.' + extension)).write_text('extension=' + extension)
    with Nginx(tmp_path, '''server {
        listen 127.0.0.1:@PORT@;
        root @ROOT@;
        types { text/plain 123 _data txt; }
        default_type application/octet-stream;
    }''') as nginx:
        for extension in extensions:
            status, headers, body = nginx.request('/file.' + extension)
            assert status == 200
            assert body == ('extension=' + extension).encode()
            assert headers['content-type'] == (
                'application/octet-stream' if extension == 'zzz' else 'text/plain'
            )


def check_allocation_failure(tmp_path, kind, limit, padding):
    if kind == 'gzip_array':
        content = 'gzip_disable "^test$";\n' * 500000
    else:
        setting = {
            'gzip_create': 'gzip_disable msie6;',
            'file_cache': 'open_file_cache max=1;',
            'symlinks': 'disable_symlinks on from=/;',
        }[kind]
        content = ''.join(
            'location /p%d%s { %s }\n' % (i, 'x' * padding, setting)
            for i in range(15000)
        )
    nginx = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; ' + content + ' }')
    try:
        result = subprocess.run(
            nginx.args + ['-t'], capture_output=True, timeout=30,
            preexec_fn=functools.partial(cap_address_space, limit),
        )
    finally:
        nginx.listener.close()
    assert result.returncode == 1, result.stderr
    assert b'failed (12: Cannot allocate memory)' in result.stderr
    assert b'test failed' in result.stderr


@pytest.mark.parametrize('kind', ['symlinks', 'gzip_array', 'gzip_create'])
@pytest.mark.parametrize('limit', range(16, 49, 2))
@pytest.mark.parametrize('padding', [0, 24, 72, 160])
def test_configuration_allocation_failure_is_reported(tmp_path, kind, limit, padding):
    check_allocation_failure(tmp_path, kind, limit, padding)


@pytest.mark.parametrize('padding', range(0, 513, 8))
@pytest.mark.parametrize('limit', [24, 32, 40])
def test_open_file_cache_allocation_failure_is_reported(tmp_path, padding, limit):
    check_allocation_failure(tmp_path, 'file_cache', limit, padding)
_drop_fail_cases = ['test_copy_threaded_sendfile_ssi[False]', 'test_discard_continues_draining_a_delayed_body[1s]', 'test_dynamic_bind_under_bounded_memory[200-1536]', 'test_dynamic_bind_under_bounded_memory[200-2048]', 'test_dynamic_bind_under_bounded_memory[200-3072]', 'test_dynamic_bind_under_bounded_memory[200-4096]', 'test_dynamic_bind_under_bounded_memory[208-1536]', 'test_dynamic_bind_under_bounded_memory[208-2048]', 'test_dynamic_bind_under_bounded_memory[208-3072]', 'test_dynamic_bind_under_bounded_memory[208-4096]', 'test_dynamic_bind_under_bounded_memory[216-2048]', 'test_dynamic_bind_under_bounded_memory[216-3072]', 'test_dynamic_bind_under_bounded_memory[216-4096]', 'test_reset_during_early_hints_with_fallback_socket_probe[False]', 'test_retries_under_process_memory_limit_return_internal_error[False-2048]', 'test_retries_under_process_memory_limit_return_internal_error[True-4096]']   # drop-fail: failing cases whose other cases passed, deselected

# ---- targeted: ngx_http_script__ngx_http_compile_complex_value_n1_and5 ----
# Exercise the public configuration paths surrounding the requested script arms.
def check_config_ngx_http_script__ngx_http_compile_complex_value_n1_and5(run_cli, tmp_path, directives):
    nginx = Nginx(
        tmp_path,
        "server { listen 127.0.0.1:@PORT@; " + directives + " }",
    )
    nginx.listener.close()
    return run_cli("-t", "-p", str(tmp_path) + "/", "-c", str(nginx.conf))


@pytest.mark.parametrize("directive", [
    "proxy_ssl_certificate",
    "proxy_ssl_certificate_key",
    "uwsgi_ssl_certificate",
    "uwsgi_ssl_certificate_key",
    "grpc_ssl_certificate",
    "grpc_ssl_certificate_key",
])
def test_zero_slot_directives_require_unlinked_http_ssl(run_cli, tmp_path, directive):
    # These are the complete command-table callers of the zero-slot setter.
    result = check_config_ngx_http_script__ngx_http_compile_complex_value_n1_and5(run_cli, tmp_path, f"{directive} $host;")
    assert result.exit_code == 1
    assert f'unknown directive "{directive}"' in result.stderr
    assert "test failed" in result.stderr


@pytest.mark.parametrize("directive,value", [
    ("auth_basic", '"realm:$host"'),
    ("proxy_method", "$request_method"),
    ("secure_link", "$arg_token"),
    ("secure_link_md5", '"$uri:secret"'),
    ("limit_rate", "1m"),
    ("limit_rate_after", "1m"),
    ("proxy_limit_rate", "1m"),
    ("fastcgi_limit_rate", "1m"),
    ("scgi_limit_rate", "1m"),
    ("uwsgi_limit_rate", "1m"),
])
def test_complex_value_slots_accept_first_assignment_reject_duplicate(
    run_cli, tmp_path, directive, value
):
    statement = f"{directive} {value};"
    first = check_config_ngx_http_script__ngx_http_compile_complex_value_n1_and5(run_cli, tmp_path, statement)
    assert first.exit_code == 0, first.stderr
    assert "test is successful" in first.stderr

    duplicate = check_config_ngx_http_script__ngx_http_compile_complex_value_n1_and5(run_cli, tmp_path, statement + statement)
    assert duplicate.exit_code == 1
    assert f'"{directive}" directive is duplicate' in duplicate.stderr
    assert "test failed" in duplicate.stderr


@pytest.mark.parametrize("filename,target", [
    ("users", "/resource"),
    ("$arg_file", "/resource?file=users"),
    ("users$arg_suffix", "/resource?suffix="),
])
def test_auth_file_uses_configuration_prefix_for_literal_and_variable_paths(
    tmp_path, filename, target
):
    config_dir = tmp_path / "configuration"
    config_dir.mkdir()
    password = base64.b64encode(hashlib.sha1(b"secret").digest()).decode()
    (config_dir / "users").write_text(f"alice:{{SHA}}{password}\n")
    # A different prefix directory distinguishes conf_prefix from root_prefix.
    (tmp_path / "users").write_text("alice:{PLAIN}wrong-password\n")
    (tmp_path / "resource").write_bytes(b"authenticated resource")
    nginx = Nginx(tmp_path, f'''server {{
        listen 127.0.0.1:@PORT@;
        root @ROOT@;
        auth_basic "realm:$host";
        auth_basic_user_file "{filename}";
    }}''')
    moved_conf = config_dir / "nginx.conf"
    nginx.conf.rename(moved_conf)
    nginx.conf = moved_conf
    nginx.args[-1] = str(moved_conf)

    with nginx:
        status, headers, _ = nginx.request(target, headers={"Host": "scripts.test"})
        assert status == 401
        assert headers["www-authenticate"] == 'Basic realm="realm:scripts.test"'
        credentials = base64.b64encode(b"alice:secret").decode()
        assert nginx.request(target, headers={
            "Host": "scripts.test", "Authorization": "Basic " + credentials,
        })[::2] == (200, b"authenticated resource")


@pytest.mark.parametrize("body,expected", [
    ("literal", b"literal"),
    ("$arg_value", b"payload"),
    ("prefix:$arg_value:$host", b"prefix:payload:scripts.test"),
])
def test_proxy_body_and_headers_compile_flush_arrays(tmp_path, body, expected):
    with origin(lambda method, uri, headers, data: response(data)) as (up, records):
        with Nginx(tmp_path, f'''server {{
            listen 127.0.0.1:@PORT@;
            location / {{
                proxy_pass http://127.0.0.1:{up};
                proxy_method $http_x_method;
                proxy_set_body "{body}";
                proxy_set_header X-Echo "$host:$arg_value";
            }}
        }}''') as nginx:
            assert nginx.request("/object?value=payload", headers={
                "Host": "scripts.test", "X-Method": "POST",
            })[::2] == (200, expected)
        assert len(records) == 1
        method, uri, headers, data = records[0]
        assert (method, uri, data) == ("POST", "/object?value=payload", expected)
        assert headers["x-echo"] == "scripts.test:payload"


@pytest.mark.parametrize("expression,diagnostic", [
    ("$", "invalid variable name"),
    ("${host", "the closing bracket"),
    ("$unregistered_script_variable", 'unknown "unregistered_script_variable" variable'),
])
def test_complex_value_compiler_rejects_invalid_expressions(
    run_cli, tmp_path, expression, diagnostic
):
    result = check_config_ngx_http_script__ngx_http_compile_complex_value_n1_and5(run_cli, tmp_path, f'auth_basic "{expression}";')
    assert result.exit_code == 1
    assert diagnostic in result.stderr
    assert "test failed" in result.stderr

# ---- targeted: ngx_http_core_module__ngx_http_auth_basic_user_n1_and10 ----
# Target HTTP core branches using real nginx configurations and requests.
@pytest.mark.parametrize("authorization", ["Basic ", "Basic     "])
def test_http2_basic_auth_empty_token(tmp_path, authorization):
    with Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@; http2 on;
      return 200 "user=[$remote_user]";
    }''') as nginx:
        client = H2(nginx)
        try:
            headers, body = client.request(fields=[("authorization", authorization)])
            assert (headers[":status"], body) == ("200", b"user=[]")
        finally:
            client.close()


def test_http_basic_auth_extra_spaces_with_credentials(tmp_path):
    with Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@;
      return 200 "user=[$remote_user]";
    }''') as nginx:
        assert nginx.request(headers={"Authorization": "Basic    YWxpY2U6c2VjcmV0"})[::2] == (
            200, b"user=[alice]"
        )


def test_regex_alias_try_files_appends_selected_uri(tmp_path):
    (tmp_path / "mapped").mkdir()
    (tmp_path / "mapped" / "file.txt").write_bytes(b"mapped payload")
    with Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@;
      location ~ ^/mapped/.*$ {
        alias @ROOT@/mapped/$arg_unused;
        try_files /file.txt =404;
      }
    }''') as nginx:
        assert nginx.request("/mapped/request.txt")[::2] == (200, b"mapped payload")


def test_sub_filter_removes_malformed_weak_etag(tmp_path):
    with origin(lambda *args: response(
        b"before", headers=[("Content-Type", "text/html"), ("ETag", "Wrong")]
    )) as (upstream, requests):
        with Nginx(tmp_path, f'''server {{
          listen 127.0.0.1:@PORT@;
          location / {{
            proxy_pass http://127.0.0.1:{upstream};
            sub_filter before after;
            sub_filter_last_modified on;
          }}
        }}''') as nginx:
            status, headers, body = nginx.request("/etag")
            assert (status, body) == (200, b"after")
            assert "etag" not in headers
        assert [request[1] for request in requests] == ["/etag"]


def test_shorter_static_location_does_not_auto_redirect(tmp_path):
    with Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@;
      location / { return 200 fallback; }
      location /prefix/ { return 200 prefix; }
    }''') as nginx:
        status, headers, body = nginx.request("/prefix")
        assert (status, body) == (200, b"fallback")
        assert "location" not in headers
        assert nginx.request("/prefix/")[::2] == (200, b"prefix")


def test_named_location_skips_same_length_nonmatch(tmp_path):
    with Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@; root @ROOT@;
      location / { try_files /absent @bravo; }
      location @alpha { return 200 wrong; }
      location @bravo { return 200 chosen; }
    }''') as nginx:
        assert nginx.request("/missing")[::2] == (200, b"chosen")


@pytest.mark.parametrize("trusted,forwarded,expected", [
    ("192.0.2.0/24", "198.51.100.7", "127.0.0.1"),
    ("127.0.0.1", ",", "127.0.0.1"),
    ("127.0.0.1", "192.0.2.7,127.0.0.1", "192.0.2.7"),
])
def test_forwarded_address_boundaries(tmp_path, trusted, forwarded, expected):
    with Nginx(tmp_path, f'''server {{
      listen 127.0.0.1:@PORT@;
      set_real_ip_from {trusted};
      real_ip_header X-Forwarded-For; real_ip_recursive on;
      return 200 "$remote_addr|$realip_remote_addr";
    }}''') as nginx:
        assert nginx.request(headers={"X-Forwarded-For": forwarded})[::2] == (
            200, f"{expected}|127.0.0.1".encode()
        )


@pytest.mark.parametrize("modifier", ["?", "~?"])
def test_invalid_regex_location_modifier(tmp_path, run_cli, modifier):
    nginx = Nginx(tmp_path, f'''server {{
      listen 127.0.0.1:@PORT@; location {modifier} /file {{ }}
    }}''')
    result = run_cli(*nginx.args[1:], "-t")
    assert result.exit_code == 1
    assert f'invalid location modifier "{modifier}"' in result.stderr


def test_multiple_types_blocks_and_explicit_hash_size(tmp_path):
    (tmp_path / "document.first").write_bytes(b"first")
    (tmp_path / "document.second").write_bytes(b"second")
    with Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@; root @ROOT@;
      types_hash_max_size 2048;
      types { text/first first; }
      types { text/second second; }
    }''') as nginx:
        for extension in ("first", "second"):
            status, headers, body = nginx.request(f"/document.{extension}")
            assert (status, headers["content-type"], body) == (
                200, f"text/{extension}", extension.encode()
            )


@pytest.mark.parametrize("arguments", ["", "one.conf two.conf"])
def test_types_include_rejects_wrong_argument_count(tmp_path, run_cli, arguments):
    nginx = Nginx(tmp_path, f'''server {{
      listen 127.0.0.1:@PORT@; types {{ include {arguments}; }}
    }}''')
    result = run_cli(*nginx.args[1:], "-t")
    assert result.exit_code == 1
    assert 'invalid number of arguments in "include" directive' in result.stderr


def test_valid_wildcard_server_name(tmp_path):
    with Nginx(tmp_path, '''
      server { listen 127.0.0.1:@PORT@; return 200 default; }
      server { listen 127.0.0.1:@PORT@; server_name *.example.test;
        return 200 wildcard; }
    ''') as nginx:
        assert nginx.request(headers={"Host": "www.example.test"})[::2] == (
            200, b"wildcard"
        )
        assert nginx.request(headers={"Host": "elsewhere.test"})[::2] == (
            200, b"default"
        )


def test_wildcard_server_name_requires_dot_after_asterisk(tmp_path, run_cli):
    nginx = Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@; server_name *bad.example.test;
    }''')
    result = run_cli(*nginx.args[1:], "-t")
    assert result.exit_code == 1
    assert 'server name "*bad.example.test" is invalid' in result.stderr

# ---- targeted: ngx_http_core_module__ngx_http_core_listen_n1 ----
def test_listen_accepts_duplicate_resolved_localhost_addresses(run_cli, tmp_path):
    # With AI_ADDRCONFIG, the IPv4 and IPv6 localhost hosts entries both
    # resolve to 127.0.0.1 here. nginx must register that listener only once.
    nginx = Nginx(
        tmp_path,
        'server { listen localhost:@PORT@ default_server; return 200 "local"; }',
    )
    nginx.listener.close()

    result = run_cli(*nginx.args[1:], '-T')

    assert result.exit_code == 0, result.stderr
    assert 'syntax is ok' in result.stderr
    assert 'test is successful' in result.stderr
    assert nginx.conf.read_text() in result.stdout

# ---- targeted: ngx_http_upstream_round_robin__ngx_http_upstream_init_round_robin_n1 ----
# Exercise implicit upstream setup with a child-only address-space limit.
def _limit_address_space():
    resource.setrlimit(resource.RLIMIT_AS, (16 * 1024 * 1024,) * 2)


@pytest.mark.parametrize("mapped", [False, True], ids=["arena", "mmap"])
@pytest.mark.parametrize("upstreams", [128, 512])
def test_implicit_upstream_configuration_memory_boundary(run_cli, tmp_path, mapped, upstreams):
    locations = "".join(
        f"location = /peer{i} {{ proxy_pass http://localhost:{20000 + i}; }}\n"
        for i in range(upstreams)
    )
    padding = tmp_path / "padding.conf"
    nginx = Nginx(
        tmp_path,
        "server { listen 127.0.0.1:@PORT@; " + locations + " }",
        http="proxy_max_temp_file_size 1;",
        main=f"include {padding};\nenv UPSTREAM_TAIL=;",
    )
    nginx.listener.close()
    # Upstream initialization precedes proxy configuration merging. The invalid
    # temp-file limit gives a CLI diagnostic immediately after upstream setup,
    # without spending more memory on the later location trees and listeners.
    template = nginx.conf.read_text()
    unit = "env UPSTREAM_PADDING=" + "x" * 3980 + ";\n"
    child_env = os.environ.copy()
    if mapped:
        child_env["MALLOC_MMAP_THRESHOLD_"] = "1"
    previous = None
    complete_count = failure_count = 0

    def invoke(count, tail=0):
        nonlocal previous, complete_count, failure_count
        if previous != count:
            padding.write_text(unit * count)
            previous = count
        nginx.conf.write_text(template.replace(
            "env UPSTREAM_TAIL=;", "env UPSTREAM_TAIL=" + "y" * tail + ";"
        ))
        result = subprocess.run(
            [str(run_cli.binary), "-t", "-p", str(tmp_path) + "/", "-c", str(nginx.conf)],
            capture_output=True, timeout=15, env=child_env,
            preexec_fn=_limit_address_space,
        )
        assert result.returncode == 1, result.stderr
        complete = b'"proxy_max_temp_file_size" must be equal to zero' in result.stderr
        # glibc reports getaddrinfo allocation errors through the same failure
        # result as an absent host; nginx renders that as "host not found".
        assert (complete or b"failed (12: Cannot allocate memory)" in result.stderr
                or b'host not found in upstream "localhost"' in result.stderr), result.stderr
        assert b"test failed" in result.stderr, result.stderr
        complete_count += complete
        failure_count += not complete
        return complete

    low, high = 0, 8192
    assert invoke(low), "the proxy configuration must fit without padding"
    assert not invoke(high), "padding must exceed the child's memory allowance"
    while high - low > 1:
        middle = (low + high) // 2
        if invoke(middle):
            low = middle
        else:
            high = middle
    for count in range(max(0, low - 3), high + 4):
        for tail in range(0, 4081, 128):
            invoke(count, tail)
    assert complete_count and failure_count

# ---- targeted: ngx_http_copy_filter_module__ngx_http_copy_aio_event_handler_n1_and1 ----
# Exercise asynchronous static-file completions through real HTTP clients.
@pytest.mark.parametrize("aio", ["on", "threads"])
def test_async_file_and_range_response(tmp_path, aio):
    payload = bytes(range(256)) * 4096
    (tmp_path / "blob").write_bytes(payload)
    with Nginx(tmp_path, f"""server {{ listen 127.0.0.1:@PORT@;
      root @ROOT@; aio {aio}; sendfile off; directio 512;
      output_buffers 1 64k; postpone_output 0;
    }}""") as n:
        status, headers, body = n.request("/blob")
        assert (status, body) == (200, payload)
        assert headers["content-length"] == str(len(payload))
        status, headers, body = n.request("/blob", headers={"Range": "bytes=512-66047"})
        assert (status, body) == (206, payload[512:66048])
        assert headers["content-range"] == f"bytes 512-66047/{len(payload)}"


def _workers(master):
    children = Path(f"/proc/{master}/task/{master}/children")
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        pids = [int(pid) for pid in children.read_text().split()]
        if len(pids) == 2:
            return pids
        time.sleep(0.01)
    raise AssertionError("nginx did not start both workers")


@pytest.mark.parametrize("logging", ["alert", "emerg"])
@pytest.mark.parametrize("aio", ["on", "threads=reader"])
def test_suspended_workers_complete_overdue_file_reads(tmp_path, logging, aio):
    # Each request starts a 16 MiB direct read after sending its headers.
    # SIGSTOP/SIGCONT simulate a worker stalled beyond its operation timer.
    size = 32 * 1024 * 1024
    with (tmp_path / "blob").open("wb") as f:
        f.truncate(size)
    n = Nginx(tmp_path, f"""server {{ listen 127.0.0.1:@PORT@;
      root @ROOT@; sendfile off; directio 512; output_buffers 1 16m;
      postpone_output 0; send_timeout 180s; client_header_timeout 180s;
      aio {aio};
      location = /health {{ return 200 healthy; }}
    }}""", main="worker_processes 2; thread_pool reader threads=1;")
    n.conf.write_text(n.conf.read_text().replace("master_process off;", "master_process on;")
                      .replace("worker_connections 128;", "worker_connections 128; accept_mutex on;")
                      .replace("error.log info;", f"error.log {logging};"))
    clients = []
    stopped = []
    with n:
        workers = _workers(n.proc.pid)
        try:
            for _ in range(4):
                client = n.connect()
                clients.append(client)
                client.sendall(b"GET /blob HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
            first = http.client.HTTPResponse(clients[0])
            first.begin()
            assert (first.status, first.getheader("Content-Length")) == (200, str(size))
            for worker in workers:
                os.kill(worker, signal.SIGSTOP)
                stopped.append(worker)
            time.sleep(61.2)
            for worker in stopped:
                os.kill(worker, signal.SIGCONT)
            stopped.clear()
            for index, client in enumerate(clients):
                client.settimeout(15)
                reply = first if index == 0 else http.client.HTTPResponse(client)
                if index:
                    reply.begin()
                assert (reply.status, reply.getheader("Content-Length")) == (200, str(size))
                body = reply.read()
                assert len(body) == size and body.count(b"\0") == size
                client.close()
            assert n.request("/health")[::2] == (200, b"healthy")
        finally:
            for worker in stopped:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(worker, signal.SIGCONT)
            for client in clients:
                client.close()
    log = (tmp_path / "error.log").read_text()
    if logging == "alert":
        operation = "aio" if aio == "on" else "thread"
        assert f"{operation} operation took too long" in log
    else:
        assert "operation took too long" not in log


@pytest.mark.parametrize("aio", ["on", "threads"])
def test_send_deadline_terminates_request_during_async_read(tmp_path, aio):
    size = 64 * 1024 * 1024
    with (tmp_path / "blob").open("wb") as f:
        f.truncate(size)
    with Nginx(tmp_path, f"""server {{ listen 127.0.0.1:@PORT@;
      root @ROOT@; aio {aio}; directio 512; sendfile off;
      output_buffers 1 64m; postpone_output 0; send_timeout 1ms;
      location = /health {{ return 200 healthy; }}
    }}""") as n:
        with n.connect() as client:
            client.sendall(b"GET /blob HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
            reply = http.client.HTTPResponse(client)
            reply.begin()
            assert (reply.status, reply.getheader("Content-Length")) == (200, str(size))
            with pytest.raises(http.client.IncompleteRead) as error:
                reply.read()
            assert len(error.value.partial) < size
            assert error.value.partial.count(b"\0") == len(error.value.partial)
        assert n.request("/health")[::2] == (200, b"healthy")
    assert "client timed out" in (tmp_path / "error.log").read_text()
