import http.client
import socket
import struct
import threading
import time

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r2_backends import service, read_http


def wait_log(path, message):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if path.exists() and message in path.read_text():
            return
    raise AssertionError((message, path.read_text()))


def event_method(n, method):
    n.conf.write_text(n.conf.read_text().replace(
        'events { worker_connections 128; }',
        f'events {{ use {method}; worker_connections 128; }}'))
    return n


@pytest.mark.parametrize('events,pipeline', [('epoll', False), ('epoll', True)])
@pytest.mark.parametrize('reset', [False, True])
def test_client_abort_cancels_waiting_upstream(tmp_path, events, reset, pipeline):
    entered = threading.Event()
    cancelled = threading.Event()
    requests = []

    def handle(conn):
        f, line, headers, body = read_http(conn)
        requests.append(line)
        entered.set()
        assert f.read(1) == b''
        f.close()
        cancelled.set()

    with service(handle) as up:
        n = event_method(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          access_log @ROOT@/status.log results;
          location / {{ proxy_pass http://127.0.0.1:{up}; }}
          location = /barrier {{ access_log off; return 200 barrier; }}
        }}''', http="log_format results '$uri|$status';"), events)
        with n:
            with n.connect() as s:
                s.sendall(b'GET /pending HTTP/1.1\r\nHost: x\r\n\r\n')
                assert entered.wait(5)
                if pipeline:
                    s.sendall(b'GET /next HTTP/1.1\r\nHost: x\r\n\r\n')
                    assert n.request('/barrier')[::2] == (200, b'barrier')
                if reset:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
                else:
                    s.shutdown(socket.SHUT_WR)
            assert cancelled.wait(5)
            wait_log(tmp_path / 'status.log', '/pending|499\n')
        assert requests == [b'GET /pending HTTP/1.1\r\n']
        assert (tmp_path / 'status.log').read_text() == '/pending|499\n'
        assert 'client prematurely closed connection' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('events', ['epoll'])
def test_cacheable_response_completes_after_client_disconnect(tmp_path, events):
    entered = threading.Event()
    release = threading.Event()

    records = []
    payload = b'saved despite disconnect'

    def reply(conn):
        f, line, headers, body = read_http(conn)
        records.append(line)
        conn.sendall(response(payload)[:-len(payload)])
        entered.set()
        assert release.wait(5)
        conn.sendall(payload)
        f.close()

    with service(reply) as up:
        n = event_method(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          postpone_output 0;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m; proxy_cache_lock on;
            add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;'), events)
        with n:
            try:
                with n.connect() as s:
                    s.sendall(b'GET /cached HTTP/1.1\r\nHost: x\r\n\r\n')
                    assert entered.wait(5)
                    r = http.client.HTTPResponse(s)
                    r.begin()
                    assert (r.status, r.getheader('X-Cache')) == (200, 'MISS')
                    r.close()
                    s.shutdown(socket.SHUT_WR)
                wait_log(tmp_path / 'error.log', 'client prematurely closed connection')
            finally:
                release.set()
            # A cache lock makes a following request wait for cache completion.
            code, h, body = n.request('/cached')
            assert (code, h['x-cache'], body) == (200, 'HIT', b'saved despite disconnect')
        assert len(records) == 1
