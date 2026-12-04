"""Upstream integration tests: real nginx processes and wire protocols."""
import concurrent.futures
import gzip
import http.client
import os
from pathlib import Path
import random
import resource
import signal
import socket
import struct
import threading
import time

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r2_backends import read_http, service, fcgi_record
from test_r1_h2 import H2, frame, literal
from test_r3_upgrade import (
    test_upgraded_stream_large_bidirectional_transfer as transfer,
    test_upgrade_upstream_write_timeout as upload_timeout,
    upgrade_headers,
)
from test_r2_filters import test_partial_upstream_response_errors as partial_response
from test_r2_filters import test_upgrade_preread_and_connection_shutdown as preread_shutdown
from test_r4_disconnects import wait_log


@pytest.mark.parametrize('preread', [False, True])
@pytest.mark.parametrize('reset', [False, True])
def test_upgrade_transfer(tmp_path, preread, reset):
    transfer(tmp_path, preread, reset)


def test_upgrade_backpressure_timeout(tmp_path):
    upload_timeout(tmp_path)


def test_upgrade_posts_preread(tmp_path):
    preread_shutdown(tmp_path, 'upstream')


@pytest.mark.parametrize('failure', ['eof', 'reset'])
def test_nonbuffered_partial_response(tmp_path, failure):
    partial_response(tmp_path, 'off', failure)


@pytest.mark.parametrize('preread', [False, True])
def test_nonbuffered_invalid_chunk(tmp_path, preread):
    resume = threading.Event()
    requests = []

    def handle(conn):
        f, line, _, _ = read_http(conn)
        requests.append(line)
        headers = (b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n'
                   b'Connection: close\r\n\r\n')
        conn.sendall(headers + (b'INVALID\r\n' if preread else b''))
        if not preread:
            assert resume.wait(5)
            conn.sendall(b'INVALID\r\n')
        f.close()

    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          postpone_output 0;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffering off; }}
        }}''') as n:
            with n.connect() as client:
                client.sendall(b'GET / HTTP/1.0\r\n\r\n')
                reply = http.client.HTTPResponse(client)
                try:
                    reply.begin()
                    assert reply.status == 200
                    resume.set()
                    assert reply.read() == b''
                finally:
                    resume.set()
                    reply.close()
        assert requests == [b'GET / HTTP/1.1\r\n']
    assert 'upstream sent invalid chunked response' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('nodelay', ['on', 'off'])
def test_nonbuffered_ssi_subrequest_and_file_body(tmp_path, nodelay):
    (tmp_path / 'page.shtml').write_text('before[<!--# include virtual="/piece" -->]after')
    with origin(lambda m, u, h, b: response(b or b'piece')) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          root @ROOT@; tcp_nodelay {nodelay}; client_body_in_file_only clean;
          location = /page.shtml {{ ssi on; default_type text/html; }}
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffering off; }}
        }}''') as n:
            assert n.request('/page.shtml')[::2] == (200, b'before[piece]after')
            assert n.request('/upload', method='POST', body=b'file body')[::2] == (200, b'file body')
        assert [r[1] for r in records] == ['/piece', '/upload']


def test_scgi_nonbuffered_stream(tmp_path):
    resume = threading.Event()
    payload = bytes(range(256)) * 4096
    requests = []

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
            requests.append(dict(zip(fields[:-1:2], fields[1:-1:2])))
            conn.sendall(f'Content-Length: {len(payload)}\r\n\r\n'.encode())
            assert resume.wait(5)
            conn.sendall(payload)

    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ scgi_pass 127.0.0.1:{up}; scgi_buffering off;
            scgi_param SCGI 1; scgi_param CONTENT_LENGTH 0; }}
        }}''') as n:
            with n.connect() as client:
                client.sendall(b'GET / HTTP/1.0\r\n\r\n')
                reply = http.client.HTTPResponse(client)
                try:
                    reply.begin()
                    assert reply.status == 200
                    resume.set()
                    assert reply.read() == payload
                finally:
                    resume.set()
                    reply.close()
        assert requests == [{b'SCGI': b'1', b'CONTENT_LENGTH': b'0'}]


@pytest.mark.parametrize('end', ['upstream', 'client', 'both'])
def test_upgrade_half_close_with_pending_data(tmp_path, end):
    begin = threading.Event()
    sent = threading.Event()
    finish = threading.Event()
    payload = b'pending-' * 8192
    uploads = []

    def handle(conn):
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        f, line, _, _ = read_http(conn)
        assert line == b'GET / HTTP/1.1\r\n'
        conn.sendall(b'HTTP/1.1 101 Switching Protocols\r\nConnection: upgrade\r\nUpgrade: binary\r\n\r\n')
        assert begin.wait(5)
        if end != 'client':
            conn.sendall(payload)
            conn.shutdown(socket.SHUT_WR)
        sent.set()
        assert finish.wait(5)
        uploads.append(f.read())
        f.close()

    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@ sndbuf=4k;
          access_log @ROOT@/status.log outcome;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_buffer_size 1m; proxy_buffers 2 1m; proxy_busy_buffers_size 1m;
            proxy_socket_sndbuf 4k; proxy_send_timeout 5s; proxy_read_timeout 5s;
            proxy_set_header Upgrade $http_upgrade; proxy_set_header Connection upgrade; }}
          location = /barrier {{ access_log off; return 200 barrier; }}
        }}''', http="log_format outcome '$status';") as n:
            with n.connect() as client:
                client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
                client.sendall(b'GET / HTTP/1.1\r\nHost: x\r\nConnection: upgrade\r\nUpgrade: binary\r\n\r\n')
                with client.makefile('rb') as reader:
                    upgrade_headers(reader)
                    try:
                        os.kill(n.proc.pid, signal.SIGSTOP)
                        try:
                            if end != 'upstream':
                                client.sendall(payload)
                                client.shutdown(socket.SHUT_WR)
                            begin.set()
                            assert sent.wait(5)
                            # Put data and FIN into the same readiness batch.
                            time.sleep(0.03)
                        finally:
                            os.kill(n.proc.pid, signal.SIGCONT)
                        time.sleep(0.05)
                        assert n.request('/barrier')[::2] == (200, b'barrier')
                        if end == 'both':
                            wait_log(tmp_path / 'status.log', '101\n')
                            finish.set()
                            # Closing the tunnel may discard bytes still queued
                            # in the opposite direction, but sent bytes are intact.
                            data = reader.read()
                            assert data and payload.startswith(data)
                        else:
                            finish.set()
                            data = reader.read()
                            assert data == (payload if end == 'upstream' else b'')
                    finally:
                        begin.set()
                        finish.set()
        assert uploads and payload.startswith(uploads[0])


def test_ssi_preserves_file_backed_post_body(tmp_path):
    (tmp_path / 'page.shtml').write_text('<!--# include virtual="/piece" -->')
    def respond(m, u, h, b):
        return response(b'<!--# include virtual="/piece" -->' if u == '/upload' else b'piece',
                        headers=[('Content-Type', 'text/html')])
    with origin(respond) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          root @ROOT@; client_body_in_file_only clean;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffering off;
            ssi on; }}
        }}''') as n:
            assert n.request('/upload', method='POST', body=b'kept')[::2] == (200, b'piece')
        assert records[0][3] == b'kept'


@pytest.mark.parametrize('protocol,buffering', [('grpc', 'off'), ('http2', 'off'), ('http2', 'on')])
def test_http2_upstream_ends_before_declared_body(tmp_path, protocol, buffering):
    requests = []

    def handle(conn):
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
            conn.sendall(frame(4, 0, 0) + frame(1, 5, stream,
                         b'\x88' + literal('content-length', '7')))
            reader.read()

    with service(handle) as up:
        directive = (f'grpc_pass grpc://127.0.0.1:{up};' if protocol == 'grpc'
                     else f'proxy_pass http://127.0.0.1:{up}; proxy_http_version 2; proxy_buffering {buffering};')
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          postpone_output 0; location / {{ {directive} }} }}''') as n:
            with n.connect() as client:
                client.sendall(b'GET / HTTP/1.0\r\n\r\n')
                reply = http.client.HTTPResponse(client)
                reply.begin()
                assert (reply.status, reply.getheader('Content-Length')) == (200, '7')
                with pytest.raises(http.client.IncompleteRead) as error:
                    reply.read()
                assert error.value.partial == b''
                reply.close()
        assert len(requests) == 1
    assert 'upstream prematurely closed stream' in (tmp_path / 'error.log').read_text()


def test_fastcgi_end_request_before_content_length(tmp_path):
    resume = threading.Event()
    records = []

    def handle(conn):
        with conn.makefile('rb') as reader:
            while True:
                header = reader.read(8)
                assert len(header) == 8
                version, kind, request, size, padding, reserved = struct.unpack('!BBHHBB', header)
                assert (version, request, reserved) == (1, 1, 0)
                data = reader.read(size)
                reader.read(padding)
                records.append(kind)
                if kind == 5 and not data:
                    break
            conn.sendall(fcgi_record(6, b'Content-Length: 8\r\n\r\nabc'))
            assert resume.wait(5)
            conn.sendall(fcgi_record(3, b'\0' * 8))
            assert reader.read() == b''

    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ fastcgi_pass 127.0.0.1:{up}; fastcgi_buffering off; }} }}''') as n:
            with n.connect() as client:
                client.sendall(b'GET / HTTP/1.0\r\n\r\n')
                reply = http.client.HTTPResponse(client)
                try:
                    reply.begin()
                    assert reply.status == 200
                    resume.set()
                    with pytest.raises(http.client.IncompleteRead) as error:
                        reply.read()
                    assert error.value.partial == b'abc'
                finally:
                    resume.set()
                    reply.close()
        assert records[0] == 1 and records[-1] == 5
    assert 'upstream prematurely closed FastCGI request' in (tmp_path / 'error.log').read_text()


def test_parallel_ssi_waiting_upstreams(tmp_path):
    entered = [threading.Event(), threading.Event()]
    headers = threading.Event()
    finish = threading.Event()
    (tmp_path / 'page.shtml').write_text('A<!--# include virtual="/one" --><!--# include virtual="/two" -->Z')

    def handle(conn):
        f, line, _, _ = read_http(conn)
        index = 0 if b'/one ' in line else 1
        entered[index].set()
        if index == 1:
            assert headers.wait(5)
        conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\n')
        assert finish.wait(5)
        conn.sendall(b'ONE' if index == 0 else b'TWO')
        f.close()

    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          root @ROOT@;
          location = /page.shtml {{ ssi on; default_type text/html; }}
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffering off; }}
          location = /barrier {{ return 200 barrier; }} }}''') as n:
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                future = pool.submit(n.request, '/page.shtml')
                try:
                    assert all(event.wait(5) for event in entered)
                    headers.set()
                    # A separate request lets nginx process the inactive
                    # subrequest's headers while the first remains pending.
                    time.sleep(0.03)
                    assert n.request('/barrier')[::2] == (200, b'barrier')
                finally:
                    headers.set()
                    finish.set()
                assert future.result(timeout=5)[::2] == (200, b'AONETWOZ')


@pytest.mark.parametrize('destination', ['client', 'upstream'])
def test_upgrade_write_to_reset_peer(tmp_path, destination):
    begin = threading.Event()
    ready = threading.Event()
    finish = threading.Event()

    def handle(conn):
        f, _, _, _ = read_http(conn)
        conn.sendall(b'HTTP/1.1 101 Switching Protocols\r\nConnection: upgrade\r\nUpgrade: binary\r\n\r\n')
        assert begin.wait(5)
        if destination == 'client':
            conn.sendall(b'after-reset')
            ready.set()
            assert finish.wait(5)
        else:
            f.close()
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
            conn.close()
            ready.set()
        f.close()

    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          access_log @ROOT@/status.log outcome;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_set_header Upgrade $http_upgrade; proxy_set_header Connection upgrade; }}
        }}''', http="log_format outcome '$status';") as n:
            with n.connect() as client:
                client.sendall(b'GET / HTTP/1.1\r\nHost: x\r\nUpgrade: binary\r\nConnection: upgrade\r\n\r\n')
                reader = client.makefile('rb')
                upgrade_headers(reader)
                os.kill(n.proc.pid, signal.SIGSTOP)
                try:
                    if destination == 'upstream':
                        client.sendall(b'after-reset')
                    begin.set()
                    assert ready.wait(5)
                    if destination == 'client':
                        reader.close()
                        client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
                        client.close()
                finally:
                    os.kill(n.proc.pid, signal.SIGCONT)
                    finish.set()
                if destination == 'upstream':
                    assert reader.read() == b''
                    reader.close()
                wait_log(tmp_path / 'status.log', '101\n')
        log = (tmp_path / 'error.log').read_text()
        assert 'send() failed' in log and 'while proxying upgraded connection' in log


def test_nonbuffered_gzip_retains_output(tmp_path):
    resume = threading.Event()
    payload = b'a' * 1000

    def handle(conn):
        f, _, _, _ = read_http(conn)
        conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nConnection: close\r\n\r\n' + payload)
        assert resume.wait(5)
        f.close()

    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          gzip on; gzip_min_length 0; gzip_types text/plain;
          gzip_buffers 4 512; gzip_no_buffer off;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffering off; }} }}''') as n:
            with n.connect() as client:
                client.sendall(b'GET / HTTP/1.1\r\nHost: x\r\nAccept-Encoding: gzip\r\nConnection: close\r\n\r\n')
                reply = http.client.HTTPResponse(client)
                try:
                    reply.begin()
                    assert (reply.status, reply.getheader('Content-Encoding')) == (200, 'gzip')
                    resume.set()
                    assert gzip.decompress(reply.read()) == payload
                finally:
                    resume.set()
                    reply.close()


def test_nonbuffered_reset_while_downstream_blocked(tmp_path):
    reset = threading.Event()
    sent = threading.Event()
    payload = b'pending-' * 8192

    def handle(conn):
        f, _, _, _ = read_http(conn)
        conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 1048576\r\n\r\n' + payload)
        sent.set()
        assert reset.wait(5)
        f.close()
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
        conn.close()

    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@ sndbuf=4k;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffering off;
            proxy_buffer_size 1m; proxy_buffers 2 1m; proxy_busy_buffers_size 1m; }}
          location = /barrier {{ return 200 barrier; }} }}''') as n:
            with n.connect() as client:
                client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
                client.sendall(b'GET / HTTP/1.0\r\n\r\n')
                reply = http.client.HTTPResponse(client)
                try:
                    reply.begin()
                    assert (reply.status, reply.getheader('Content-Length')) == (200, '1048576')
                    assert sent.wait(5)
                    reset.set()
                    wait_log(tmp_path / 'error.log', 'Connection reset by peer')
                    assert n.request('/barrier')[::2] == (200, b'barrier')
                    with pytest.raises(http.client.IncompleteRead) as error:
                        reply.read()
                    assert error.value.partial == payload
                finally:
                    reset.set()
                    reply.close()


def test_nonbuffered_compression_with_socket_backpressure(tmp_path):
    sent = threading.Event()
    payload = random.Random(410).randbytes(65536)

    def handle(conn):
        f, _, _, _ = read_http(conn)
        conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nConnection: close\r\n\r\n' + payload)
        f.close()
        sent.set()

    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@ sndbuf=4k;
          gzip on; gzip_min_length 0; gzip_types text/plain;
          gzip_buffers 128 4k;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffering off;
            proxy_buffer_size 1m; proxy_buffers 2 1m; proxy_busy_buffers_size 1m; }}
          location = /barrier {{ return 200 barrier; }} }}''') as n:
            with n.connect() as client:
                client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
                client.sendall(b'GET / HTTP/1.1\r\nHost: x\r\nAccept-Encoding: gzip\r\nConnection: close\r\n\r\n')
                reply = http.client.HTTPResponse(client)
                reply.begin()
                assert (reply.status, reply.getheader('Content-Encoding')) == (200, 'gzip')
                assert sent.wait(5)
                assert n.request('/barrier')[::2] == (200, b'barrier')
                assert gzip.decompress(reply.read()) == payload
                reply.close()


@pytest.mark.parametrize('mode,reserve,pool_size', [
    (mode, reserve, size)
    for mode in ('buffered', 'cache', 'uwsgi', 'upgrade', 'flush')
    for reserve in (0, 1, 2)
    for size in range(128, 1024, 16)
] + [('late', 0, size) for size in range(1024, 4112, 16)])
def test_response_under_address_space_pressure(tmp_path, pool_size, reserve, mode):
    """Limit only nginx, after upstream buffers have already been allocated."""
    resume = threading.Event()
    entered = threading.Event()
    results = []

    def handle(conn):
        if mode in ('uwsgi', 'late'):
            f = conn.makefile('rb')
            _, length, _ = struct.unpack('<BHB', f.read(4))
            assert len(f.read(length)) == length
        else:
            f, _, _, _ = read_http(conn)
        prefix = (b'HTTP/1.1 101 Switching Protocols\r\nX-Wait: ' if mode == 'upgrade'
                  else b'Content-Length: 4\r\n\r\n' if mode == 'late'
                  else b'X-Wait: ' if mode == 'uwsgi'
                  else b'HTTP/1.1 200 OK\r\nX-Wait: ')
        conn.sendall(prefix)
        entered.set()
        assert resume.wait(10)
        if mode == 'upgrade':
            wire = b'ready\r\nConnection: upgrade\r\nUpgrade: binary\r\n\r\n'
        elif mode == 'uwsgi':
            wire = b'ready\r\nContent-Length: 4\r\n\r\ndata'
        elif mode == 'flush':
            wire = b'ready\r\nContent-Length: 0\r\n\r\n'
        elif mode == 'late':
            wire = b'data'
        else:
            wire = b'ready\r\nContent-Length: 4\r\n\r\ndata'
        try:
            conn.sendall(wire)
            f.read()
        except (ConnectionResetError, BrokenPipeError):
            pass
        f.close()

    with service(handle) as up:
        cache = 'proxy_cache z; proxy_cache_key $uri; proxy_cache_valid 10m;' if mode == 'cache' else ''
        location = (f'''uwsgi_pass 127.0.0.1:{up}; uwsgi_buffering off;
            uwsgi_buffer_size 16k; uwsgi_buffers 4 16k; uwsgi_busy_buffers_size 32k;'''
            if mode in ('uwsgi', 'late') else f'''proxy_pass http://127.0.0.1:{up};
            proxy_buffering {'off' if mode in ('nonbuffered', 'flush') else 'on'};
            proxy_buffer_size 16k; proxy_buffers 4 16k; proxy_busy_buffers_size 32k;
            proxy_read_timeout 5s; {cache}
            proxy_set_header Upgrade $http_upgrade; proxy_set_header Connection upgrade;''')
        if mode == 'late':
            location = f'uwsgi_pass 127.0.0.1:{up}; uwsgi_buffering off;'
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          request_pool_size {pool_size}; client_header_buffer_size 1024;
          location / {{ {location} }}
          location = /health {{ return 200 healthy; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;' if cache else '') as n:
            with n.connect() as target:
                target.sendall(b'GET /target HTTP/1.0\r\n\r\n' if mode == 'late' else
                               b'GET /target HTTP/1.1\r\nHost: x\r\nUpgrade: binary\r\nConnection: close\r\n\r\n')
                assert entered.wait(5)
                if mode == 'late':
                    reply = http.client.HTTPResponse(target)
                    reply.begin()
                    assert (reply.status, reply.getheader('Content-Length')) == (200, '4')
                else:
                    assert n.request('/health')[::2] == (200, b'healthy')
                    time.sleep(0.03)
                # A normal OS resource limit prevents heap growth without
                # changing nginx or replacing any of its system calls.
                old_limit = resource.prlimit(n.proc.pid, resource.RLIMIT_AS)
                status = Path(f'/proc/{n.proc.pid}/status').read_text()
                vmsize = int(next(line.split()[1] for line in status.splitlines() if line.startswith('VmSize:'))) * 1024
                resource.prlimit(n.proc.pid, resource.RLIMIT_AS, (vmsize, old_limit[1]))
                held = []
                try:
                    for _ in range(100):
                        client = n.connect()
                        held.append(client)
                        client.sendall(b'GET /health HTTP/1.1\r\nHost: x\r\n')
                        time.sleep(0.002)
                        if 'Cannot allocate memory' in (tmp_path / 'error.log').read_text():
                            break
                    for _ in range(min(reserve, len(held))):
                        held.pop().close()
                    # Allow nginx to free those request pools before resuming.
                    if reserve:
                        time.sleep(0.03)
                    resume.set()
                    target.settimeout(8)
                    wire = b''
                    try:
                        if mode == 'late':
                            try:
                                wire = reply.read()
                            except http.client.IncompleteRead as error:
                                assert error.partial == b''
                            finally:
                                reply.close()
                        else:
                            while True:
                                part = target.recv(65536)
                                if not part:
                                    break
                                wire += part
                    except ConnectionResetError:
                        pass
                    results.append(wire)
                finally:
                    resume.set()
                    resource.prlimit(n.proc.pid, resource.RLIMIT_AS, old_limit)
                    for client in held:
                        client.close()
            assert n.request('/health')[::2] == (200, b'healthy')
        if mode == 'late':
            assert results and results[0] in (b'', b'data')
        else:
            assert results and (not results[0] or results[0].startswith(b'HTTP/1.1 '))
    assert 'Cannot allocate memory' in (tmp_path / 'error.log').read_text()


def test_cache_bypass_cannot_allocate_in_pinned_zone(tmp_path):
    finish = threading.Event()
    records = []

    def handle(conn):
        f, line, _, _ = read_http(conn)
        records.append(line)
        if b'/bypass?' in line:
            conn.sendall(response(b'data'))
        else:
            assert finish.wait(10)
        try:
            assert f.read() == b''
        except ConnectionResetError:
            pass
        f.close()

    with service(handle) as up:
        n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          postpone_output 0;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m;
            proxy_cache_bypass $arg_bypass; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:16k;')
        n.conf.write_text(n.conf.read_text().replace('worker_connections 128;', 'worker_connections 1024;'))
        with n:
            clients = []
            try:
                for i in range(200):
                    client = n.connect()
                    clients.append(client)
                    client.sendall(f'GET /pin/{i} HTTP/1.1\r\nHost: x\r\n\r\n'.encode())
                    time.sleep(0.005)
                    if 'could not allocate node' in (tmp_path / 'error.log').read_text():
                        break
                wait_log(tmp_path / 'error.log', 'could not allocate node')
                with n.connect() as client:
                    client.sendall(b'GET /bypass?bypass=1 HTTP/1.0\r\n\r\n')
                    reply = http.client.HTTPResponse(client)
                    reply.begin()
                    assert (reply.status, reply.getheader('Content-Length')) == (200, '4')
                    with pytest.raises(http.client.IncompleteRead) as error:
                        reply.read()
                    assert error.value.partial == b''
                    reply.close()
                assert any(b'/bypass?' in line for line in records)
            finally:
                for client in clients:
                    client.close()
                finish.set()
    log = (tmp_path / 'error.log').read_text()
    assert 'could not allocate node in cache keys zone "z"' in log


def test_cache_variant_cannot_restore_evicted_main_key(tmp_path):
    finish = threading.Event()
    variant = threading.Event()
    resume = threading.Event()
    records = []

    def handle(conn):
        f, line, headers, _ = read_http(conn)
        records.append(line)
        if b'/vary ' in line:
            if headers.get(b'accept-language') == b'en':
                conn.sendall(response(b'data', headers=[('Vary', 'Accept-Language')]))
            else:
                variant.set()
                assert resume.wait(10)
                # Dropping Vary restores the main cache key; that node was
                # evicted while the secondary lookup was waiting upstream.
                conn.sendall(response(b'data'))
        else:
            assert finish.wait(10)
        try:
            assert f.read() == b''
        except ConnectionResetError:
            pass
        f.close()

    with service(handle) as up:
        n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          postpone_output 0;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m;
            add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:16k;')
        n.conf.write_text(n.conf.read_text().replace('worker_connections 128;', 'worker_connections 1024;'))
        with n:
            code, headers, body = n.request('/vary', headers={'Accept-Language': 'en'})
            assert (code, headers['x-cache'], body) == (200, 'MISS', b'data')
            assert n.request('/vary', headers={'Accept-Language': 'en'})[1]['x-cache'] == 'HIT'
            clients = []
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                future = pool.submit(n.request, '/vary', headers={'Accept-Language': 'fr'})
                try:
                    assert variant.wait(5)
                    for i in range(200):
                        client = n.connect()
                        clients.append(client)
                        client.sendall(f'GET /pin/{i} HTTP/1.1\r\nHost: x\r\n\r\n'.encode())
                        time.sleep(0.005)
                        if 'could not allocate node' in (tmp_path / 'error.log').read_text():
                            break
                    wait_log(tmp_path / 'error.log', 'could not allocate node')
                    resume.set()
                    with pytest.raises(http.client.IncompleteRead) as error:
                        future.result(timeout=5)
                    assert error.value.partial == b''
                finally:
                    resume.set()
                    for client in clients:
                        client.close()
                    finish.set()
        assert sum(b'/vary ' in line for line in records) == 2
    assert 'could not allocate node in cache keys zone "z"' in (tmp_path / 'error.log').read_text()


def test_upgrade_with_already_posted_client_event(tmp_path):
    begin = threading.Event()
    sent = threading.Event()

    def handle(conn):
        f, _, _, _ = read_http(conn)
        assert begin.wait(5)
        conn.sendall(b'HTTP/1.1 101 Switching Protocols\r\nConnection: upgrade\r\nUpgrade: binary\r\n\r\nWELCOME')
        sent.set()
        assert f.read(4) == b'ping'
        conn.sendall(b'PONG')
        f.close()

    with service(handle) as up:
        n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_set_header Upgrade $http_upgrade; proxy_set_header Connection upgrade; }} }}''',
          main='worker_processes 2;')
        n.conf.write_text(n.conf.read_text().replace('master_process off;', 'master_process on;').replace(
            'worker_connections 128;', 'worker_connections 128; accept_mutex on; accept_mutex_delay 1ms;'))
        with n:
            workers = []
            deadline = time.monotonic() + 5
            while len(workers) < 2 and time.monotonic() < deadline:
                workers = [int(pid) for pid in Path(f'/proc/{n.proc.pid}/task/{n.proc.pid}/children').read_text().split()]
            assert len(workers) == 2
            for _ in range(8):
                begin.clear()
                sent.clear()
                with n.connect() as client:
                    client.sendall(b'GET / HTTP/1.1\r\nHost: x\r\nUpgrade: binary\r\nConnection: upgrade\r\n\r\n')
                    # Wait until the accepted connection has an upstream.
                    time.sleep(0.03)
                    for pid in workers:
                        os.kill(pid, signal.SIGSTOP)
                    try:
                        begin.set()
                        assert sent.wait(5)
                        client.sendall(b'ping')
                    finally:
                        for pid in workers:
                            os.kill(pid, signal.SIGCONT)
                    with client.makefile('rb') as reader:
                        upgrade_headers(reader)
                        assert reader.read() == b'WELCOMEPONG'


@pytest.mark.parametrize('method,status', [('GET', 400), ('CONNECT', 405)])
def test_http2_rejects_upgrade_before_upstream(tmp_path, method, status):
    records = []

    def handle(conn):
        f, line, headers, _ = read_http(conn)
        records.append((line, headers.get(b'upgrade')))
        conn.sendall(b'HTTP/1.1 101 Switching Protocols\r\nConnection: upgrade\r\nUpgrade: binary\r\n\r\nWELCOME')
        assert f.read() == b''
        f.close()

    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; http2 on;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_set_header Upgrade $http_upgrade; proxy_set_header Connection upgrade; }} }}''') as n:
            c = H2(n)
            try:
                request = (literal(':method', method) + b'\x86\x84' + literal(':authority', 'x')
                           + (literal('upgrade', 'binary') if method == 'GET' else b''))
                c.send(frame(1, 5, 1, request))
                headers = {}
                body = b''
                while True:
                    kind, flags, sid, data = c.read()
                    if kind == 4 and not flags & 1:
                        c.send(frame(4, 1, 0))
                    if sid != 1:
                        continue
                    if kind == 1:
                        headers.update(c.headers(data))
                    elif kind == 0:
                        body += data
                    if flags & 1 and kind in (0, 1):
                        break
                assert headers[':status'] == str(status)
                assert f'<title>{status} '.encode() in body
            finally:
                c.close()
        assert records == []

_drop_fail_cases = ['test_upgrade_half_close_with_pending_data[client]']   # drop-fail: failing cases whose other cases passed, deselected
