import contextlib
import http.client
import socket
import socketserver
import struct
import threading

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


def test_subrequest_capture_ssi_variables_and_addition(tmp_path):
    (tmp_path / 'capture.shtml').write_text('A<!--# include virtual="/fragment" set="part" --><!--# echo var="part" encoding="none" -->B<!--# echo var="unknown" default="missing" -->C<!--# echo var="arg_q" -->D')
    with origin(lambda *a: b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n4\r\nDATA\r\n0\r\n\r\n') as (up, _):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; root @ROOT@;
          location = /capture.shtml {{ ssi on; default_type text/html; }}
          location = /fragment {{ proxy_pass http://127.0.0.1:{up}; subrequest_output_buffer_size 1k; }}
          location /add {{ addition_types *; add_before_body /before; add_after_body /after; return 200 CORE; }}
          location = /before {{ return 200 BEFORE; }} location = /after {{ return 200 AFTER; }}
        }}''') as n:
            assert n.request('/capture.shtml?q=argument')[::2] == (200, b'ADATABmissingCargumentD')
            assert n.request('/add')[::2] == (200, b'BEFORECOREAFTER')


def test_static_in_memory_subrequest(tmp_path):
    (tmp_path / 'small.txt').write_text('static')
    (tmp_path / 'capture.shtml').write_text('<!--# include virtual="/small.txt" set="x" --><!--# echo var="x" -->')
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; root @ROOT@; location /capture.shtml { ssi on; default_type text/html; } }') as n:
        assert n.request('/capture.shtml')[::2] == (200, b'static')


@pytest.mark.parametrize('rate,after', [('8k', '0'), ('8k', '4k'), ('invalid', '0')])
def test_output_rate_complex_values_and_saved_buffers(tmp_path, rate, after):
    payload = b'0123456789abcdef' * 1024
    (tmp_path / 'data.bin').write_bytes(payload)
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; root @ROOT@;
      sendfile on; limit_rate $arg_rate; limit_rate_after $arg_after;
      sendfile_max_chunk 2k; tcp_nopush on; output_buffers 2 512;
    }''') as n:
        assert n.request(f'/data.bin?rate={rate}&after={after}')[::2] == (200, payload)
    if rate == 'invalid':
        assert 'invalid size "invalid"' in (tmp_path / 'error.log').read_text()


def test_large_headers_reuse_keepalive_and_body_pipeline(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_header_buffer_size 64; large_client_header_buffers 4 1k;
      keepalive_requests 3; keepalive_timeout 5s 3s;
      location / { return 200 "$uri|$connection_requests|$http_x_long"; }
    }''') as n:
        long_uri = '/' + 'a' * 800
        headers = {'X-Long': 'v' * 800, 'X-Other': 'o' * 800}
        c = http.client.HTTPConnection('127.0.0.1', n.port, timeout=5)
        try:
            for i, uri in enumerate([long_uri, '/short', long_uri], 1):
                c.request('GET', uri, headers=headers)
                r = c.getresponse()
                assert r.status == 200
                assert r.read() == f'{uri}|{i}|'.encode() + b'v' * 800
                assert r.getheader('Connection') == ('close' if i == 3 else 'keep-alive')
        finally:
            c.close()
        with n.connect() as s:
            s.sendall(b'POST /one HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n0\r\n\r\nGET /two HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
            result = b''
            while True:
                data = s.recv(8192)
                if not data:
                    break
                result += data
            assert result.count(b'HTTP/1.1 200 OK\r\n') == 2
            assert b'/one|1|' in result and result.endswith(b'/two|2|')


@pytest.mark.parametrize('phase', ['header', 'body', 'keepalive'])
def test_socket_timeouts_without_sleep(tmp_path, phase):
    with origin(lambda *a: response()) as (up, _):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          client_header_timeout 50ms; client_body_timeout 50ms;
          access_log @ROOT@/status.log timeouts;
          keepalive_timeout 50ms; lingering_close off;
          location / {{ proxy_pass http://127.0.0.1:{up}; }} }}''', http="log_format timeouts '$status';") as n:
            with n.connect() as s:
                if phase == 'header':
                    s.sendall(b'GET / HTTP/1.1\r\nHost:')
                elif phase == 'body':
                    s.sendall(b'POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 20\r\n\r\npartial')
                else:
                    s.sendall(b'GET / HTTP/1.1\r\nHost: x\r\n\r\n')
                    r = http.client.HTTPResponse(s)
                    r.begin()
                    assert (r.status, r.read()) == (200, b'origin')
                assert s.recv(1024) == b''
        assert (tmp_path / 'status.log').read_text() == ('200\n' if phase == 'keepalive' else '408\n')


def test_incomplete_body_halfclose_and_lingering_discard(tmp_path):
    with origin(lambda *a: response()) as (up, _):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          lingering_close always; lingering_timeout 50ms; lingering_time 100ms;
          location / {{ proxy_pass http://127.0.0.1:{up}; }}
          location /discard {{ return 200 discarded; }} }}''') as n:
            with n.connect() as s:
                s.sendall(b'POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 20\r\n\r\npartial')
                s.shutdown(socket.SHUT_WR)
                assert s.recv(1024) == b''
            with n.connect() as s:
                s.sendall(b'POST /discard HTTP/1.1\r\nHost: x\r\nConnection: close\r\nContent-Length: 20\r\n\r\n')
                r = http.client.HTTPResponse(s)
                r.begin()
                assert (r.status, r.read()) == (200, b'discarded')
                s.sendall(b'x' * 20)
                s.shutdown(socket.SHUT_WR)
                try:
                    assert s.recv(1024) == b''
                except ConnectionResetError as exc:
                    assert exc.errno == 104


def test_unix_upstreams_and_local_bind(tmp_path):
    with Nginx(tmp_path, '''
      server { listen 127.0.0.1:@PORT@;
        location / { proxy_pass http://unixgroup; }
        location /var { proxy_pass http://unix:@ROOT@/origin.sock:/; proxy_bind $arg_local; }
      }
      server { listen unix:@ROOT@/origin.sock; return 200 "$remote_addr|$remote_port|$server_addr|$server_port"; }
    ''', http='upstream unixgroup { server unix:' + str(tmp_path / 'origin.sock') + '; }') as n:
        assert n.request('/')[::2] == (200, b'unix:||unix:' + str(tmp_path / 'origin.sock').encode() + b'|')
        assert n.request('/var?local=')[0] == 200
        assert n.request('/var?local=127.0.0.1')[0] == 500


@contextlib.contextmanager
def dns():
    queries = []
    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            packet, s = self.request
            queries.append(packet)
            pos = 12
            labels = []
            while packet[pos]:
                size = packet[pos]
                labels.append(packet[pos+1:pos+1+size])
                pos += size + 1
            pos += 1
            kind = int.from_bytes(packet[pos:pos+2], 'big')
            question = packet[12:pos+4]
            name = b'.'.join(labels)
            if name == b'origin.test' and kind == 1:
                answer = b'\xc0\x0c' + struct.pack('!HHIH', 1, 1, 60, 4) + socket.inet_aton('127.0.0.1')
                result = packet[:2] + struct.pack('!HHHHH', 0x8180, 1, 1, 0, 0) + question + answer
            else:
                result = packet[:2] + struct.pack('!HHHHH', 0x8183, 1, 0, 0, 0) + question
            s.sendto(result, self.client_address)
    server = socketserver.UDPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
    thread.start()
    try:
        yield server.server_address[1], queries
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_runtime_upstream_dns_resolution(tmp_path):
    with dns() as (dp, queries), origin(lambda *a: response(b'resolved')) as (up, _):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          resolver 127.0.0.1:{dp} ipv6=off; resolver_timeout 1s;
          location / {{ proxy_pass http://$arg_dest; }} }}''') as n:
            assert n.request(f'/?dest=origin.test:{up}')[::2] == (200, b'resolved')
            assert n.request(f'/?dest=missing.test:{up}')[0] == 502
            assert n.request('/?dest=missing.test')[0] == 502
        assert [q[12:q.index(b'\x00', 12)+1] for q in queries] == [b'\x06origin\x04test\x00', b'\x07missing\x04test\x00', b'\x07missing\x04test\x00']


@pytest.mark.parametrize('allow', ['on', 'off'])
def test_upstream_early_hints(tmp_path, allow):
    early = b'HTTP/1.1 103 Early Hints\r\nLink: </style.css>; rel=preload\r\nX-Hint: first\r\n\r\n'
    with origin(lambda *a: early + response(b'final')) as (up, _):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          early_hints {"1" if allow == "on" else "0"};
          location / {{ proxy_pass http://127.0.0.1:{up}; }} }}''') as n:
            with n.connect() as s:
                s.sendall(b'GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
                f = s.makefile('rb')
                if allow == 'on':
                    assert f.readline() == b'HTTP/1.1 103 Early Hints\r\n'
                    lines = []
                    while True:
                        line = f.readline()
                        if line == b'\r\n':
                            break
                        lines.append(line)
                    assert b'Link: </style.css>; rel=preload\r\n' in lines
                assert f.readline() == b'HTTP/1.1 200 OK\r\n'
                data = f.read()
                assert b'Content-Length: 5\r\n' in data and data.endswith(b'\r\n\r\nfinal')
                f.close()
