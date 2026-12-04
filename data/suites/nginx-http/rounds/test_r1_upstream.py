import contextlib
import http.client
import socket
import socketserver
import subprocess
import threading

import pytest

from test_r1_http import Nginx, port


@contextlib.contextmanager
def origin(respond):
    records = []

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.connection.settimeout(5)
            line = self.rfile.readline()
            if not line:
                return
            method, uri, version = line.decode().strip().split(' ')
            headers = {}
            while True:
                line = self.rfile.readline()
                if line == b'\r\n' or not line:
                    break
                key, value = line.decode('latin1').split(':', 1)
                headers[key.lower()] = value.strip()
            body = b''
            if headers.get('transfer-encoding') == 'chunked':
                while True:
                    size = int(self.rfile.readline().split(b';')[0], 16)
                    if not size:
                        while self.rfile.readline() != b'\r\n':
                            pass
                        break
                    body += self.rfile.read(size)
                    assert self.rfile.read(2) == b'\r\n'
            elif 'content-length' in headers:
                body = self.rfile.read(int(headers['content-length']))
            records.append((method, uri, headers, body))
            response = respond(method, uri, headers, body)
            self.wfile.write(response)
            self.wfile.flush()
            if response.startswith(b'HTTP/1.1 101'):
                data = self.rfile.read(4)
                self.wfile.write(data.upper())
                self.wfile.flush()

    class Server(socketserver.ThreadingTCPServer):
        daemon_threads = True
        allow_reuse_address = True

    server = Server(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
    thread.start()
    try:
        yield server.server_address[1], records
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def response(body=b'origin', status=200, headers=()):
    reason = {200: 'OK', 201: 'Created', 204: 'No Content', 301: 'Moved Permanently',
              302: 'Found', 304: 'Not Modified', 404: 'Not Found', 503: 'Service Unavailable'}[status]
    return (f'HTTP/1.1 {status} {reason}\r\n'.encode() +
            b''.join(f'{k}: {v}\r\n'.encode() for k, v in headers) +
            f'Content-Length: {len(body)}\r\nConnection: close\r\n\r\n'.encode() + body)


@pytest.mark.parametrize('buffering,file_only', [('on', 'off'), ('off', 'off'), ('on', 'on'), ('on', 'clean')])
def test_body_buffering_chunking_and_expect(tmp_path, buffering, file_only):
    with origin(lambda m, u, h, b: response(b)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          client_body_buffer_size 1k; client_max_body_size 128k;
          client_body_in_file_only {file_only}; client_body_in_single_buffer on;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_http_version 1.1;
            proxy_request_buffering {buffering}; proxy_buffering {buffering}; }}
          location = /discard {{ return 200 discarded; }}
        }}''') as n:
            for body in [b'', b'small', b'a' * 32768]:
                assert n.request('/echo', method='POST', body=body)[::2] == (200, body)
            chunks = b'3;name=value\r\nabc\r\na\r\n0123456789\r\n0\r\nTrailer: value\r\n\r\n'
            status, _, body = n.raw(b'POST /echo HTTP/1.1\r\nHost: x\r\nConnection: close\r\nTransfer-Encoding: chunked\r\n\r\n' + chunks)
            assert (status, body) == (200, b'abc0123456789')
            with n.connect() as s:
                s.sendall(b'POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: 4\r\nExpect: 100-continue\r\nConnection: close\r\n\r\n')
                interim = b''
                while not interim.endswith(b'\r\n\r\n'):
                    interim += s.recv(1)
                assert interim == b'HTTP/1.1 100 Continue\r\n\r\n'
                s.sendall(b'data')
                r = http.client.HTTPResponse(s)
                r.begin()
                assert (r.status, r.read()) == (200, b'data')
            assert n.raw(b'POST /discard HTTP/1.1\r\nHost: x\r\nConnection: close\r\nTransfer-Encoding: chunked\r\n\r\n' + chunks)[::2] == (200, b'discarded')
            assert [r[3] for r in records] == [b'', b'small', b'a' * 32768, b'abc0123456789', b'data']
        files = [p for p in (tmp_path / 'body').rglob('*') if p.is_file()]
        if file_only == 'on':
            contents = [p.read_bytes() for p in files]
            assert b'a' * 32768 in contents and b'data' in contents
        else:
            assert files == []


@pytest.mark.parametrize('chunk,status', [
    (b'Z\r\n', 400), (b'1\r\naX\r\n0\r\n\r\n', 400),
    (b'fffffffffffffffff\r\n', 400), (b'20\r\n' + b'a' * 32 + b'\r\n0\r\n\r\n', 413),
    (b'0\n\n', 400), (b'1; x\nA\n0;end\nT: v\n\n', 400),
    (b'0\r\n\r\n', 200), (b'1; x\r\nA\r\n0;end\r\nT: v\r\n\r\n', 200),
])
def test_chunked_body_validation(tmp_path, chunk, status):
    with origin(lambda m, u, h, b: response(b)) as (up, _):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          client_max_body_size 16; lingering_close off;
          location / {{ proxy_pass http://127.0.0.1:{up}; }} }}''') as n:
            actual, _, body = n.raw(b'POST / HTTP/1.1\r\nHost: x\r\nConnection: close\r\nTransfer-Encoding: chunked\r\n\r\n' + chunk)
            assert actual == status
            if status == 200:
                assert body == (b'A' if chunk.startswith(b'1;') else b'')
            else:
                assert f'<title>{status} '.encode() in body
            assert n.request('/', method='POST', body=b'x' * 17)[0] == 413


def test_upstream_headers_redirects_interception_and_storage(tmp_path):
    def respond(method, uri, headers, body):
        if uri == '/redirect':
            return response(b'redirect', 302, [('Location', 'http://origin.test/path'), ('Refresh', '0; url=http://origin.test/refresh'), ('Set-Cookie', 'a=b; Domain=origin.test; Path=/old/; HttpOnly'), ('Set-Cookie', 'c=d; Path=/old/')])
        if uri == '/internal':
            return response(b'ignored', headers=[('X-Accel-Redirect', '/target?q=1')])
        if uri == '/failure':
            return response(b'failure', 404)
        if uri == '/chunked':
            return b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nTrailer: X-End\r\nConnection: close\r\n\r\n3\r\nabc\r\n0\r\nX-End: done\r\n\r\n'
        return response(b'payload', headers=[('Content-Type', 'text/plain; charset=utf-8'), ('Last-Modified', 'Wed, 21 Oct 2015 07:28:00 GMT'), ('ETag', '"origin"'), ('Accept-Ranges', 'bytes'), ('X-Accel-Buffering', 'no'), ('X-Accel-Charset', 'utf-8'), ('Priority', 'u=1, i'), ('X-Custom', 'yes')])
    with origin(respond) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_intercept_errors on;
            proxy_redirect http://origin.test/ /new/;
            proxy_cookie_domain origin.test public.test; proxy_cookie_path /old/ /new/;
            proxy_pass_trailers on; proxy_set_header TE trailers;
            error_page 404 = @error; }}
          location @error {{ return 200 intercepted; }}
          location = /target {{ return 200 "target:$args:$request_method"; }}
          location /store/ {{ proxy_pass http://127.0.0.1:{up}; proxy_store @ROOT@/saved;
            proxy_ignore_headers X-Accel-Buffering;
            proxy_store_access user:rw group:r all:r; }}
        }}''') as n:
            status, h, body = n.request('/')
            assert (status, body, h['x-custom'], h['content-type'], h['etag'], h['priority']) == (200, b'payload', 'yes', 'text/plain; charset=utf-8', '"origin"', 'u=1, i')
            status, h, body = n.request('/redirect')
            assert status == 302 and body == b'redirect'
            assert h['location'] == f'http://127.0.0.1:{n.port}/new/path'
            assert h['refresh'] == '0; url=/new/refresh'
            assert h['set-cookie'] == 'c=d; Path=/new/'
            assert n.request('/internal', method='POST', body=b'x')[::2] == (200, b'target:q=1:GET')
            assert n.request('/failure')[::2] == (200, b'intercepted')
            assert n.request('/chunked')[::2] == (200, b'abc')
            assert n.request('/store/a')[::2] == (200, b'payload')
        assert (tmp_path / 'saved').read_bytes() == b'payload'


def test_round_robin_weights_down_backup_and_retry(tmp_path):
    with origin(lambda *a: response(b'A')) as (a, _), origin(lambda *a: response(b'B')) as (b, _), socket.socket() as dead_socket:
        dead_socket.bind(('127.0.0.1', 0))
        dead = dead_socket.getsockname()[1]
        with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
          location /weighted { proxy_pass http://weighted; }
          location /backup { proxy_pass http://backup; }
          location /retry { proxy_pass http://retry; }
          location /unavailable { proxy_pass http://unavailable; }
          location /dynamic { proxy_pass http://$arg_dest; }
        }''', http=f'''
          upstream weighted {{ server 127.0.0.1:{a} weight=2 max_conns=4 max_fails=0; server 127.0.0.1:{b}; }}
          upstream backup {{ server 127.0.0.1:{dead} down; server 127.0.0.1:{b} backup; }}
          upstream retry {{ server 127.0.0.1:{dead} max_fails=1 fail_timeout=60s; server 127.0.0.1:{a} backup; }}
          upstream unavailable {{ server 127.0.0.1:{dead} down; }}
        ''') as n:
            assert [n.request('/weighted')[2] for _ in range(6)] == [b'A', b'B', b'A', b'A', b'B', b'A']
            assert n.request('/backup')[::2] == (200, b'B')
            assert n.request('/retry')[::2] == (200, b'A')
            assert n.request('/retry')[::2] == (200, b'A')
            assert n.request('/unavailable')[0] == 502
            assert n.request(f'/dynamic?dest=127.0.0.1:{a}')[::2] == (200, b'A')
            assert n.request('/dynamic?dest=unresolved.invalid')[0] == 502


@pytest.mark.parametrize('buffering', ['on', 'off'])
def test_proxy_large_and_eof_delimited_output(tmp_path, buffering):
    payload = b'0123456789' * 30000
    with origin(lambda m, u, h, b: response(payload) if u == '/large' else b'HTTP/1.0 200 OK\r\nContent-Type: text/plain\r\n\r\nEOF BODY') as (up, _):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffering {buffering};
            proxy_buffer_size 1k; proxy_buffers 4 1k; proxy_busy_buffers_size 2k;
            proxy_temp_file_write_size 2k; proxy_max_temp_file_size 1m; }} }}''') as n:
            assert n.request('/large')[::2] == (200, payload)
            assert n.request('/eof')[::2] == (200, b'EOF BODY')


def test_upstream_upgrade_bidirectional(tmp_path):
    with origin(lambda *a: b'HTTP/1.1 101 Switching Protocols\r\nConnection: upgrade\r\nUpgrade: echo\r\n\r\n') as (up, _):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_http_version 1.1;
            proxy_set_header Upgrade $http_upgrade; proxy_set_header Connection upgrade; }} }}''') as n:
            with n.connect() as s:
                s.sendall(b'GET / HTTP/1.1\r\nHost: x\r\nConnection: upgrade\r\nUpgrade: echo\r\n\r\n')
                f = s.makefile('rb')
                assert f.readline() == b'HTTP/1.1 101 Switching Protocols\r\n'
                headers = []
                while True:
                    line = f.readline()
                    if line == b'\r\n':
                        break
                    headers.append(line.lower())
                assert b'upgrade: echo\r\n' in headers
                s.sendall(b'ping')
                assert f.read(4) == b'PING'
                f.close()


@pytest.mark.parametrize('shared', [False, True])
def test_sticky_routes_and_unavailable_hint(tmp_path, shared):
    with origin(lambda *a: response(b'A')) as (a, _), origin(lambda *a: response(b'B')) as (b, _):
        zone = 'zone routed 64k;' if shared else ''
        with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; location / { proxy_pass http://routed; } }',
                   http=f'upstream routed {{ {zone} sticky route $cookie_peer; server 127.0.0.1:{a} route=alpha; server 127.0.0.1:{b} route=beta; server 127.0.0.1:1 route=down down; }}') as n:
            for hint, body in [('beta', b'B'), ('alpha', b'A'), ('beta', b'B'), ('alpha', b'A')]:
                assert n.request('/', headers={'Cookie': 'peer=' + hint})[::2] == (200, body)
            assert n.request('/', headers={'Cookie': 'peer=missing'})[::2] == (200, b'A')
            assert n.request('/', headers={'Cookie': 'peer=down'})[::2] == (200, b'B')
