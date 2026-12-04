import http.client
import signal
import socket
import struct
import threading

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r2_backends import service, read_http
from test_r2_master import master
from test_r4_disconnects import wait_log


@pytest.mark.parametrize('reset', [False, True])
def test_client_abort_during_authentication_delay(tmp_path, reset):
    (tmp_path / 'users').write_text('alice:{PLAIN}secret\n')
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      auth_basic realm; auth_basic_user_file @ROOT@/users;
      auth_delay 5s; access_log @ROOT@/status.log outcome;
      root @ROOT@;
    }''', http="log_format outcome '$uri|$status';") as n:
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


def test_graceful_shutdown_closes_keepalive_after_outstanding_response(tmp_path):
    entered = threading.Event()
    release = threading.Event()
    def reply(*args):
        entered.set()
        assert release.wait(5)
        return response(b'completed during shutdown')

    with origin(reply) as (up, records):
        with master(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; }} }}''')) as n:
            with n.connect() as client:
                client.sendall(b'GET /held HTTP/1.1\r\nHost: x\r\n\r\n')
                try:
                    assert entered.wait(5)
                    n.proc.send_signal(signal.SIGQUIT)
                    wait_log(tmp_path / 'error.log', 'gracefully shutting down')
                finally:
                    release.set()
                reply = http.client.HTTPResponse(client)
                reply.begin()
                assert (reply.status, reply.getheader('Connection'), reply.read()) == (
                    200, 'close', b'completed during shutdown')
                assert client.recv(1) == b''
                assert n.proc.wait(timeout=5) == 0
        assert len(records) == 1


@pytest.mark.parametrize('policy', ['', 'proxy_ignore_client_abort on;', 'proxy_store @ROOT@/saved;'])
def test_large_early_hints_resume_after_partial_socket_writes(tmp_path, policy):
    received = threading.Event()
    release = threading.Event()
    value = b'x' * (512 * 1024)
    hints = b'HTTP/1.1 103 Early Hints\r\nX-Hint: ' + value + b'\r\n\r\n'
    requests = []

    def handle(conn):
        reader, line, headers, body = read_http(conn)
        requests.append(line)
        conn.sendall(hints)
        received.set()
        assert release.wait(10)
        conn.sendall(response(b'final'))
        reader.close()

    with service(handle) as up:
        n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@ sndbuf=4k;
          early_hints 1; limit_rate 1m;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_buffer_size 1m; proxy_buffers 4 1m; proxy_busy_buffers_size 2m;
            {policy} }} }}''')
        n.listener.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        with n:
            try:
                with n.connect() as client:
                    client.sendall(b'GET /hints HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
                    assert received.wait(5)
                    with client.makefile('rb') as reader:
                        assert reader.readline() == b'HTTP/1.1 103 Early Hints\r\n'
                        assert reader.readline() == b'X-Hint: ' + value + b'\r\n'
                        assert reader.readline() == b'\r\n'
                        release.set()
                        final = reader.read()
                        assert final.startswith(b'HTTP/1.1 200 OK\r\n')
                        assert b'Content-Length: 5\r\n' in final
                        assert final.endswith(b'\r\n\r\nfinal')
            finally:
                release.set()
        assert requests == [b'GET /hints HTTP/1.1\r\n']
    if policy.startswith('proxy_store'):
        assert (tmp_path / 'saved').read_bytes() == b'final'
