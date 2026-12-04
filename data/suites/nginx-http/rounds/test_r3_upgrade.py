import concurrent.futures
import socket
import struct
import threading

import pytest

from test_r1_http import Nginx
from test_r2_backends import service, read_http


def upgrade_headers(f):
    assert f.readline() == b'HTTP/1.1 101 Switching Protocols\r\n'
    fields = []
    while True:
        line = f.readline()
        if line == b'\r\n':
            break
        assert line
        fields.append(line.lower())
    assert b'upgrade: binary\r\n' in fields
    assert b'connection: upgrade\r\n' in fields


@pytest.mark.parametrize('preread', [False, True])
@pytest.mark.parametrize('reset', [False, True])
def test_upgraded_stream_large_bidirectional_transfer(tmp_path, preread, reset):
    payload = bytes(range(256)) * 4096
    translation = bytes(reversed(range(256)))
    received = threading.Event()
    uploads = []
    def handle(conn):
        f, line, h, body = read_http(conn)
        assert line == b'GET / HTTP/1.1\r\n'
        assert h[b'upgrade'] == b'binary'
        conn.sendall(b'HTTP/1.1 101 Switching Protocols\r\nConnection: upgrade\r\nUpgrade: binary\r\n\r\n')
        data = b''
        while len(data) < len(payload):
            part = f.read(min(4096, len(payload) - len(data)))
            assert part
            data += part
            conn.sendall(part.translate(translation))
        uploads.append(data)
        if reset:
            assert received.wait(5)
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
        f.close()
    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@ sndbuf=4k;
          client_header_buffer_size 128; tcp_nodelay off;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_http_version 1.1;
            proxy_buffer_size 512; proxy_buffers 4 512; proxy_busy_buffers_size 1k;
            proxy_socket_sndbuf 4k; proxy_socket_rcvbuf 4k;
            proxy_send_timeout 5s; proxy_read_timeout 5s;
            proxy_set_header Upgrade $http_upgrade; proxy_set_header Connection upgrade; }} }}''') as n:
            with n.connect() as s:
                head = b'GET / HTTP/1.1\r\nHost: x\r\nConnection: upgrade\r\nUpgrade: binary\r\n\r\n'
                initial = payload[:1024] if preread else b''
                s.sendall(head + initial)
                f = s.makefile('rb')
                upgrade_headers(f)
                with concurrent.futures.ThreadPoolExecutor(1) as pool:
                    sending = pool.submit(s.sendall, payload[len(initial):])
                    assert f.read(len(payload)) == payload.translate(translation)
                    sending.result(timeout=5)
                    received.set()
                    assert f.read() == b''
                f.close()
        assert uploads == [payload]


def test_upgrade_upstream_write_timeout(tmp_path):
    release = threading.Event()
    def handle(conn):
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024)
        f, line, headers, body = read_http(conn)
        conn.sendall(b'HTTP/1.1 101 Switching Protocols\r\nConnection: upgrade\r\nUpgrade: binary\r\n\r\n')
        assert release.wait(5)
        f.read()
        f.close()
    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_http_version 1.1;
            proxy_socket_sndbuf 1k; proxy_buffer_size 512; proxy_buffers 4 512;
            proxy_busy_buffers_size 1k; proxy_send_timeout 30ms; proxy_read_timeout 5s;
            proxy_set_header Upgrade $http_upgrade; proxy_set_header Connection upgrade; }} }}''') as n:
            with n.connect() as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
                s.sendall(b'GET / HTTP/1.1\r\nHost: x\r\nConnection: upgrade\r\nUpgrade: binary\r\n\r\n')
                f = s.makefile('rb')
                upgrade_headers(f)
                with concurrent.futures.ThreadPoolExecutor(1) as pool:
                    sending = pool.submit(s.sendall, b'X' * (2 * 1024 * 1024))
                    try:
                        assert f.read() == b''
                    finally:
                        release.set()
                        s.shutdown(socket.SHUT_RDWR)
                    with pytest.raises(OSError) as exc:
                        sending.result(timeout=5)
                    assert exc.value.errno in (32, 104)
                f.close()
        assert 'upstream timed out (110: Connection timed out)' in (tmp_path / 'error.log').read_text()
