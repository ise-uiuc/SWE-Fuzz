import contextlib
import fcntl
import http.client
import resource
import socket
import struct
import subprocess
import threading
from unittest.mock import patch

import pytest

from test_r1_http import Nginx
from test_r1_upstream import response
from test_r2_backends import service, read_http
from test_r4_disconnects import wait_log


@contextlib.contextmanager
def without_rdhup(n):
    # Leave the inherited listening descriptor outside the small startup
    # allocation range, independent of pytest's own open descriptors.
    descriptor = fcntl.fcntl(n.listener.fileno(), fcntl.F_DUPFD_CLOEXEC, 64)
    n.listener.close()
    n.listener = socket.socket(fileno=descriptor)
    original = subprocess.Popen
    old = resource.getrlimit(resource.RLIMIT_NOFILE)

    def limit_descriptors():
        resource.setrlimit(resource.RLIMIT_NOFILE, (8, old[1]))

    def start(*args, **kwargs):
        return original(*args, preexec_fn=limit_descriptors, **kwargs)

    with patch('test_r1_http.subprocess.Popen', start):
        n.__enter__()
    try:
        wait_log(n.path / 'error.log', 'socketpair() failed (24: Too many open files)')
        resource.prlimit(n.proc.pid, resource.RLIMIT_NOFILE, old)
        assert n.request('/barrier')[::2] == (200, b'barrier')
        yield n
    finally:
        resource.prlimit(n.proc.pid, resource.RLIMIT_NOFILE, old)
        n.__exit__(None, None, None)


@pytest.mark.parametrize('reset', [False, True])
def test_upstream_client_abort_with_rdhup_probe_unavailable(tmp_path, reset):
    entered = threading.Event()
    cancelled = threading.Event()
    requests = []

    def handle(conn):
        reader, line, headers, body = read_http(conn)
        requests.append(line)
        entered.set()
        assert reader.read(1) == b''
        reader.close()
        cancelled.set()

    with service(handle) as up:
        with without_rdhup(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          access_log @ROOT@/status.log outcome;
          location / {{ proxy_pass http://127.0.0.1:{up}; }}
          location = /barrier {{ access_log off; return 200 barrier; }}
        }}''', http="log_format outcome '$uri|$status';")) as n:
            with n.connect() as client:
                client.sendall(b'GET /pending HTTP/1.1\r\nHost: x\r\n\r\n')
                assert entered.wait(5)
                if reset:
                    client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
                else:
                    client.shutdown(socket.SHUT_WR)
            assert cancelled.wait(5)
            wait_log(tmp_path / 'status.log', '/pending|499\n')
        assert requests == [b'GET /pending HTTP/1.1\r\n']
    assert (tmp_path / 'status.log').read_text() == '/pending|499\n'
    assert 'client prematurely closed connection, so upstream connection is closed too' in (
        tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('reset', [False, True])
def test_authentication_delay_checks_eof_without_rdhup(tmp_path, reset):
    (tmp_path / 'users').write_text('alice:{PLAIN}secret\n')
    with without_rdhup(Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      root @ROOT@; auth_basic realm; auth_basic_user_file @ROOT@/users;
      auth_delay 5s; access_log @ROOT@/status.log outcome;
      location = /barrier { auth_basic off; access_log off; return 200 barrier; }
    }''', http="log_format outcome '$uri|$status';")) as n:
        with n.connect() as client:
            client.sendall(b'GET /held HTTP/1.1\r\nHost: x\r\n\r\n')
            wait_log(tmp_path / 'error.log', 'delaying unauthorized request')
            if reset:
                client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
            else:
                client.shutdown(socket.SHUT_WR)
                assert client.recv(1) == b''
        wait_log(tmp_path / 'status.log', '/held|499\n')
    assert (tmp_path / 'status.log').read_text() == '/held|499\n'
    assert 'client prematurely closed connection' in (tmp_path / 'error.log').read_text()


def test_client_abort_during_resolution_without_rdhup(tmp_path):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as dns:
        dns.bind(('127.0.0.1', 0))
        dns.settimeout(5)
        with without_rdhup(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          access_log @ROOT@/status.log outcome;
          resolver 127.0.0.1:{dns.getsockname()[1]} ipv6=off;
          resolver_timeout 5s;
          location / {{ proxy_pass http://$arg_target; }}
          location = /barrier {{ access_log off; return 200 barrier; }}
        }}''', http="log_format outcome '$uri|$status';")) as n:
            with n.connect() as client:
                client.sendall(b'GET /pending?target=unanswered.test HTTP/1.1\r\nHost: x\r\n\r\n')
                query, _ = dns.recvfrom(4096)
                assert query[12:] == b'\x0aunanswered\x04test\0\0\x01\0\x01'
                client.shutdown(socket.SHUT_WR)
                assert client.recv(1) == b''
            wait_log(tmp_path / 'status.log', '/pending|499\n')
    assert (tmp_path / 'status.log').read_text() == '/pending|499\n'
    assert 'client prematurely closed connection, client: 127.0.0.1, server: , request: "GET /pending?target=unanswered.test HTTP/1.1"' in (
        tmp_path / 'error.log').read_text()


def test_cache_completes_after_client_eof_without_rdhup(tmp_path):
    entered = threading.Event()
    release = threading.Event()
    records = []
    payload = b'cached after eof'

    def handle(conn):
        reader, line, headers, body = read_http(conn)
        records.append(line)
        conn.sendall(response(payload)[:-len(payload)])
        entered.set()
        assert release.wait(10)
        conn.sendall(payload)
        reader.close()

    with service(handle) as up:
        with without_rdhup(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          access_log @ROOT@/status.log outcome; postpone_output 0;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m; proxy_cache_lock on;
            add_header X-Cache $upstream_cache_status; }}
          location = /barrier {{ access_log off; return 200 barrier; }}
        }}''', http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m; '
                    "log_format outcome '$uri|$status';")) as n:
            try:
                with n.connect() as client:
                    client.sendall(b'GET /object HTTP/1.1\r\nHost: x\r\n\r\n')
                    assert entered.wait(5)
                    reply = http.client.HTTPResponse(client)
                    reply.begin()
                    assert (reply.status, reply.getheader('X-Cache')) == (200, 'MISS')
                    reply.close()
                    client.shutdown(socket.SHUT_WR)
                wait_log(tmp_path / 'error.log', 'client prematurely closed connection while')
            finally:
                release.set()
            code, fields, body = n.request('/object')
            assert (code, fields['x-cache'], body) == (200, 'HIT', payload)
        assert records == [b'GET /object HTTP/1.1\r\n']


def test_pipelined_bytes_are_preserved_by_fallback_connection_probe(tmp_path):
    entered = threading.Event()
    release = threading.Event()
    records = []

    def handle(conn):
        reader, line, fields, body = read_http(conn)
        records.append(line)
        entered.set()
        assert release.wait(10)
        conn.sendall(response(b'first'))
        reader.close()

    with service(handle) as up:
        with without_rdhup(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          access_log @ROOT@/status.log outcome;
          location = /first {{ proxy_pass http://127.0.0.1:{up}; }}
          location = /second {{ return 200 second; }}
          location = /barrier {{ access_log off; return 200 barrier; }}
        }}''', http="log_format outcome '$uri|$status';")) as n:
            with n.connect() as client:
                try:
                    client.sendall(b'GET /first HTTP/1.1\r\nHost: x\r\n\r\n')
                    assert entered.wait(5)
                    client.sendall(b'GET /second HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
                    assert n.request('/barrier')[::2] == (200, b'barrier')
                finally:
                    release.set()
                with client.makefile('rb') as reader:
                    for expected in (b'first', b'second'):
                        assert reader.readline() == b'HTTP/1.1 200 OK\r\n'
                        headers = {}
                        while True:
                            field = reader.readline()
                            assert field
                            if field == b'\r\n':
                                break
                            key, value = field.split(b':', 1)
                            headers[key.lower()] = value.strip()
                        assert headers[b'content-length'] == str(len(expected)).encode()
                        assert reader.read(len(expected)) == expected
                    assert reader.read() == b''
        assert records == [b'GET /first HTTP/1.1\r\n']
    assert (tmp_path / 'status.log').read_text() == '/first|200\n/second|200\n'
