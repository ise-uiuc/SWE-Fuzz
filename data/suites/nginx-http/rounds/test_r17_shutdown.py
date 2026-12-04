import signal
import threading

import pytest

from test_r1_http import Nginx
from test_r2_backends import read_http, service
from test_r2_master import master
from test_r4_disconnects import wait_log


@pytest.mark.parametrize('stage', ['upstream', 'body'])
def test_worker_shutdown_deadline_terminates_outstanding_request(tmp_path, stage):
    entered = threading.Event()
    cancelled = threading.Event()
    records = []

    def handle(conn):
        reader, line, headers, body = read_http(conn)
        records.append(line)
        entered.set()
        assert reader.read(1) == b''
        reader.close()
        cancelled.set()

    with service(handle) as up:
        with master(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          client_body_early_read 1; client_body_timeout 10s;
          access_log @ROOT@/status.log outcome;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_http_version 1.0; proxy_read_timeout 10s; }}
        }}''', main='worker_shutdown_timeout 50ms;',
            http="log_format outcome '$uri|$status';")) as n:
            with n.connect() as client:
                if stage == 'upstream':
                    client.sendall(b'GET /pending HTTP/1.1\r\nHost: x\r\n\r\n')
                    assert entered.wait(5)
                else:
                    client.sendall(b'POST /pending HTTP/1.1\r\nHost: x\r\n'
                                   b'Content-Length: 8\r\nExpect: 100-continue\r\n\r\n')
                    with client.makefile('rb') as reader:
                        assert reader.readline() == b'HTTP/1.1 100 Continue\r\n'
                        assert reader.readline() == b'\r\n'
                n.proc.send_signal(signal.SIGQUIT)
                assert client.recv(1) == b''
            if stage == 'upstream':
                assert cancelled.wait(5)
            wait_log(tmp_path / 'status.log', '/pending|000\n')
            assert n.proc.wait(timeout=5) == 0
        assert records == ([b'GET /pending HTTP/1.0\r\n']
                           if stage == 'upstream' else [])
    assert (tmp_path / 'status.log').read_text() == '/pending|000\n'
    assert 'gracefully shutting down' in (tmp_path / 'error.log').read_text()
