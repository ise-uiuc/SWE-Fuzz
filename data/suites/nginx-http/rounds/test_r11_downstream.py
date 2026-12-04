import socket
import threading

import pytest

from test_r1_http import Nginx
from test_r2_backends import read_http, service
from test_r4_disconnects import wait_log


@pytest.mark.parametrize('buffering', ['on', 'off', 'upgrade'])
def test_upstream_response_times_out_when_client_stops_reading(tmp_path, buffering):
    closed = threading.Event()
    requests = []
    payload = b'x' * (4 * 1024 * 1024)
    status = 101 if buffering == 'upgrade' else 200
    wire_header = (b'HTTP/1.1 101 Switching Protocols\r\nUpgrade: binary\r\nConnection: upgrade\r\n\r\n'
                   if status == 101 else b'HTTP/1.1 200 OK\r\nContent-Length: 16777216\r\n\r\n')

    def handle(conn):
        reader, line, headers, body = read_http(conn)
        requests.append(line)
        try:
            conn.sendall(wire_header + payload)
            # Keep the upstream open: nginx must close it when its client stalls.
            assert reader.read(1) == b''
        except OSError as error:
            assert error.errno in (32, 104)
        finally:
            reader.close()
            closed.set()

    with service(handle) as up:
        n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@ sndbuf=4k;
          send_timeout 100ms; postpone_output 0;
          access_log @ROOT@/status.log outcome;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_buffering {'on' if status == 101 else buffering}; proxy_buffer_size 1k;
            proxy_set_header Upgrade $http_upgrade; proxy_set_header Connection upgrade;
            proxy_buffers 4 1k; proxy_busy_buffers_size 2k;
            proxy_max_temp_file_size 0; proxy_read_timeout 5s; }} }}''',
          http="log_format outcome '$uri|$status';")
        n.listener.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        with n:
            with n.connect() as client:
                client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024)
                client.sendall(b'GET /slow HTTP/1.1\r\nHost: x\r\nUpgrade: binary\r\nConnection: close\r\n\r\n')
                assert closed.wait(5)
                wait_log(tmp_path / 'status.log', f'/slow|{status}\n')
                # Drain the bytes queued before the timeout closed the socket.
                with client.makefile('rb') as reader:
                    assert reader.readline() == wire_header.split(b'\r\n')[0] + b'\r\n'
                    fields = {}
                    while True:
                        line = reader.readline()
                        assert line
                        if line == b'\r\n':
                            break
                        key, value = line.split(b':', 1)
                        fields[key.lower()] = value.strip()
                    if status == 101:
                        assert fields[b'upgrade'] == b'binary'
                        assert fields[b'connection'] == b'upgrade'
                    else:
                        assert fields[b'content-length'] == b'16777216'
                    partial = reader.read()
                    assert 0 < len(partial) < len(payload)
                    assert partial == payload[:len(partial)]
        assert requests == [b'GET /slow HTTP/1.1\r\n']
    assert (tmp_path / 'status.log').read_text() == f'/slow|{status}\n'
    action = 'proxying upgraded connection' if status == 101 else 'sending to client'
    assert f'client timed out (110: Connection timed out) while {action}' in (tmp_path / 'error.log').read_text()
