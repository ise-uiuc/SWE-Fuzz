import contextlib
import http.client
import socket
import socketserver
import struct
import threading

import pytest

from test_r1_http import Nginx


@contextlib.contextmanager
def service(handle):
    errors = []
    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.settimeout(5)
            try:
                handle(self.request)
            except Exception as exc:
                errors.append(exc)
    class Server(socketserver.ThreadingTCPServer):
        daemon_threads = True
        allow_reuse_address = True
    server = Server(('127.0.0.1', 0), Handler)
    worker = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
    worker.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
    assert errors == []


def read_http(conn):
    f = conn.makefile('rb')
    line = f.readline()
    headers = {}
    while True:
        entry = f.readline()
        if entry == b'\r\n':
            break
        assert entry
        key, val = entry.split(b':', 1)
        headers[key.lower()] = val.strip()
    body = f.read(int(headers.get(b'content-length', b'0')))
    return f, line, headers, body


def fcgi_record(kind, data=b''):
    return struct.pack('!BBHHBB', 1, kind, 1, len(data), 0, 0) + data


@pytest.mark.parametrize('protocol', ['scgi', 'uwsgi', 'fastcgi'])
@pytest.mark.parametrize('many_headers', [False, True])
def test_cgi_multi_header_linking(tmp_path, protocol, many_headers):
    records = []
    def handle(conn):
        f = conn.makefile('rb')
        params = {}
        if protocol == 'scgi':
            digits = b''
            while True:
                ch = f.read(1)
                if ch == b':':
                    break
                assert ch
                digits += ch
            fields = f.read(int(digits)).split(b'\0')
            assert fields[-1] == b'' and f.read(1) == b','
            params = dict(zip(fields[:-1:2], fields[1:-1:2]))
            body = f.read(int(params[b'CONTENT_LENGTH']))
        elif protocol == 'uwsgi':
            modifier1, length, modifier2 = struct.unpack('<BHB', f.read(4))
            assert (modifier1, modifier2) == (0, 0)
            data = f.read(length)
            pos = 0
            while pos < len(data):
                size = struct.unpack_from('<H', data, pos)[0]
                pos += 2
                key = data[pos:pos+size]
                pos += size
                size = struct.unpack_from('<H', data, pos)[0]
                pos += 2
                params[key] = data[pos:pos+size]
                pos += size
            body = f.read(int(params[b'CONTENT_LENGTH']))
        else:
            data = b''
            body = b''
            while True:
                version, kind, request, length, padding, reserved = struct.unpack('!BBHHBB', f.read(8))
                assert (version, request, reserved) == (1, 1, 0)
                record = f.read(length)
                assert len(f.read(padding)) == padding
                if kind == 4:
                    data += record
                elif kind == 5:
                    body += record
                    if not length:
                        break
            pos = 0
            def size():
                nonlocal pos
                n = data[pos]
                pos += 1
                if n & 128:
                    n = int.from_bytes(bytes([n & 127]) + data[pos:pos+3], 'big')
                    pos += 3
                return n
            while pos < len(data):
                keylen, vallen = size(), size()
                key = data[pos:pos+keylen]
                pos += keylen
                params[key] = data[pos:pos+vallen]
                pos += vallen
        records.append((params, body))
        result = b'Status: 201 Created\r\nContent-Type: text/plain\r\nContent-Length: 3\r\n\r\nCGI'
        if protocol == 'fastcgi':
            conn.sendall(fcgi_record(6, result) + fcgi_record(6) + fcgi_record(3, b'\0' * 8))
        else:
            conn.sendall(result)
        f.close()
    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ {protocol}_pass 127.0.0.1:{up};
            {protocol}_param CONTENT_LENGTH $content_length;
            {protocol}_param REQUEST_METHOD $request_method;
            {protocol}_param SCGI 1;
            {protocol}_param CUSTOM "${{uri}}:$arg_x"; }} }}''') as n:
            wire = b'POST /cgi?x=value HTTP/1.1\r\nHost: x\r\nConnection: close\r\nContent-Length: 4\r\n'
            if many_headers:
                wire += b''.join(f'X-Field-{i}: {i}\r\n'.encode() for i in range(45))
            wire += b'X-Repeated: first\r\nx-repeated: second\r\nX-Repeated: third\r\nCookie: a=b\r\nCookie: c=d\r\n\r\nBODY'
            assert n.raw(wire)[::2] == (201, b'CGI')
    assert len(records) == 1
    params, body = records[0]
    assert body == b'BODY'
    assert params[b'HTTP_X_REPEATED'] == b'first, second, third'
    assert params[b'HTTP_COOKIE'] == b'a=b; c=d'
    assert params[b'CUSTOM'] == b'/cgi:value'
    assert params[b'REQUEST_METHOD'] == b'POST'
    if many_headers:
        assert params[b'HTTP_X_FIELD_44'] == b'44'


@pytest.mark.parametrize('reset', [False, True])
def test_client_abort_closes_upstream(tmp_path, reset):
    entered = threading.Event()
    closed = threading.Event()
    def handle(conn):
        f, line, headers, body = read_http(conn)
        assert line == b'GET /blocked HTTP/1.0\r\n'
        entered.set()
        assert f.read(1) == b''
        closed.set()
        f.close()
    with service(handle) as up:
        n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          access_log @ROOT@/access.log outcome;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_http_version 1.0; }} }}''',
          http="log_format outcome '$status';")
        with n:
            with n.connect() as s:
                s.sendall(b'GET /blocked HTTP/1.1\r\nHost: x\r\n\r\n')
                assert entered.wait(5)
                if reset:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
                    s.close()
                else:
                    s.shutdown(socket.SHUT_WR)
                    assert s.recv(1024) == b''
                assert closed.wait(5)
        assert (tmp_path / 'access.log').read_text() == '499\n'


@pytest.mark.parametrize('buffering', ['on', 'off'])
def test_upstream_read_timeout(tmp_path, buffering):
    def handle(conn):
        f, line, headers, body = read_http(conn)
        assert f.read(1) == b''
        f.close()
    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_read_timeout 30ms; proxy_buffering {buffering}; }} }}''') as n:
            status, _, body = n.request('/')
            assert status == 504 and b'<title>504 Gateway Time-out</title>' in body
        assert 'upstream timed out' in (tmp_path / 'error.log').read_text()


def test_upstream_switches_buffering_and_passes_trailers(tmp_path):
    def handle(conn):
        f, line, headers, body = read_http(conn)
        conn.sendall(b'HTTP/1.1 200 OK\r\nX-Accel-Buffering: yes\r\nTransfer-Encoding: chunked\r\nTrailer: X-End\r\n\r\n3\r\nabc\r\n0\r\nX-End: done\r\n\r\n')
        f.close()
    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffering off;
            proxy_pass_trailers on; proxy_set_header TE trailers; }} }}''') as n:
            with n.connect() as s:
                s.sendall(b'GET / HTTP/1.1\r\nHost: x\r\nTE: trailers\r\nConnection: close\r\n\r\n')
                f = s.makefile('rb')
                assert f.readline() == b'HTTP/1.1 200 OK\r\n'
                lines = []
                while True:
                    line = f.readline()
                    if line == b'\r\n':
                        break
                    lines.append(line.lower())
                assert b'transfer-encoding: chunked\r\n' in lines
                assert f.read() == b'3\r\nabc\r\n0\r\nX-End: done\r\n\r\n'
                f.close()
