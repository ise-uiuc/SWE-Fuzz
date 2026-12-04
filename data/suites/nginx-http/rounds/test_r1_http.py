import contextlib
import http.client
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import time

import pytest


def port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class Nginx:
    def __init__(self, path, servers, http='', main=''):
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=True)
        (self.path / 'logs').mkdir(exist_ok=True)
        (self.path / 'body').mkdir(exist_ok=True)
        self.listener = socket.socket()
        self.listener.bind(('127.0.0.1', 0))
        self.port = self.listener.getsockname()[1]
        self.conf = self.path / 'nginx.conf'
        self.conf.write_text(f'''daemon off;
master_process off;
pid {self.path}/nginx.pid;
error_log {self.path}/error.log info;
{main}
events {{ worker_connections 128; }}
http {{
 access_log off;
 client_body_temp_path {self.path}/body;
 proxy_temp_path {self.path}/proxy;
 fastcgi_temp_path {self.path}/fastcgi;
 uwsgi_temp_path {self.path}/uwsgi;
 scgi_temp_path {self.path}/scgi;
 {http}
 {servers.replace('@PORT@', str(self.port)).replace('@ROOT@', str(self.path))}
}}
''')
        self.args = [shutil.which('nginx'), '-p', str(self.path) + '/', '-c', str(self.conf)]

    def __del__(self):
        if hasattr(self, 'listener'):
            self.listener.close()

    def __enter__(self):
        self.listener.listen(128)
        child_env = os.environ.copy()
        child_env['NGINX'] = str(self.listener.fileno()) + ';'
        self.proc = subprocess.Popen(self.args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     env=child_env, pass_fds=(self.listener.fileno(),))
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                out, err = self.proc.communicate()
                raise AssertionError((out, err, self.conf.read_text()))
            try:
                pidfile = self.path / 'nginx.pid'
                if not pidfile.exists() or pidfile.read_text().strip() != str(self.proc.pid):
                    continue
                with self.connect():
                    return self
            except OSError:
                continue
        self.proc.terminate()
        self.proc.communicate(timeout=5)
        raise AssertionError('nginx did not listen')

    def __exit__(self, *exc):
        self.proc.send_signal(signal.SIGTERM)
        # Wake the event loop even when the signal arrived between iterations.
        with contextlib.suppress(OSError):
            self.connect().close()
        try:
            out, err = self.proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.communicate()
            raise
        self.listener.close()
        assert self.proc.returncode == 0, (out, err)

    def connect(self):
        s = socket.create_connection(('127.0.0.1', self.port), timeout=3)
        s.settimeout(5)
        return s

    def request(self, target='/', method='GET', headers=None, body=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        try:
            c.request(method, target, body=body, headers=headers or {})
            r = c.getresponse()
            return r.status, dict((k.lower(), v) for k, v in r.getheaders()), r.read()
        finally:
            c.close()

    def raw(self, data):
        with self.connect() as s:
            s.sendall(data)
            r = http.client.HTTPResponse(s)
            r.begin()
            return r.status, dict((k.lower(), v) for k, v in r.getheaders()), r.read()


def test_routing_rewrites_variables_and_subrequests(tmp_path):
    (tmp_path / 'index.html').write_text('INDEX')
    (tmp_path / 'piece.txt').write_text('PIECE')
    (tmp_path / 'page.shtml').write_text('before[<!--# include virtual="/piece.txt" -->]after')
    (tmp_path / 'alias').mkdir()
    (tmp_path / 'alias' / 'file.txt').write_text('ALIAS')
    servers = '''
    server {
      listen 127.0.0.1:@PORT@ default_server;
      server_name default.test;
      root @ROOT@;
      default_type text/plain;
      location = /exact { return 200 exact; }
      location /prefix/ { return 200 prefix; }
      location ^~ /protected/ { return 200 protected; }
      location ~ ^/regex/(?<word>[a-z]+)$ { return 200 "regex:$word:$1"; }
      location ~ /protected/ { return 200 wrong; }
      location /alias/ { alias @ROOT@/alias/; }
      location = /variables {
        return 200 "$request_method|$uri|$args|$arg_q|$http_x_multi|$cookie_session|$host|$server_name|$scheme|$server_protocol|$is_args|$content_length|$content_type";
      }
      location = /rewrite { rewrite ^ /regex/done last; }
      location = /redirect { return 302 /exact?q=$arg_q; }
      location = /missing { error_page 404 =200 /exact; return 404; }
      location = /named { try_files /absent @fallback; }
      location @fallback { return 200 "named:$uri"; }
      location = /loop { rewrite ^ /loop last; }
      location = /private { internal; return 200 private; }
      location = /denied { deny all; }
      location = /method { limit_except GET { deny all; } }
      location = /page.shtml { ssi on; default_type text/html; }
      location = /plus { add_before_body /piece.txt; add_after_body /piece.txt; return 200 CORE; }
      location = /auth { auth_request /check; return 200 authorised; }
      location = /check { internal; return 204; }
    }
    server { listen 127.0.0.1:@PORT@; server_name *.wild.test; return 200 wildcard; }
    server { listen 127.0.0.1:@PORT@; server_name mail.*; return 200 mail; }
    server { listen 127.0.0.1:@PORT@; server_name ~^capture[0-9]+\\.test$; return 200 regexhost; }
    server { listen 127.0.0.1:@PORT@; server_name exact.test; return 200 exacthost; }
    '''
    with Nginx(tmp_path, servers) as n:
        for uri, expected in [('/exact', b'exact'), ('/prefix/a', b'prefix'),
                              ('/protected/a', b'protected'), ('/regex/foo', b'regex:foo:foo'),
                              ('/rewrite', b'regex:done:done'), ('/missing', b'exact'),
                              ('/named', b'named:/named'), ('/alias/file.txt', b'ALIAS'),
                              ('/', b'INDEX'), ('/page.shtml', b'before[PIECE]after'),
                              ('/auth', b'authorised')]:
            status, _, body = n.request(uri)
            assert (status, body) == (200, expected)
        for host, expected in [('a.wild.test', b'wildcard'), ('mail.example', b'mail'),
                               ('capture12.test', b'regexhost'), ('EXACT.TEST.:80', b'exacthost')]:
            assert n.request('/', headers={'Host': host})[::2] == (200, expected)
        status, headers, _ = n.request('/redirect?q=a%20b')
        assert status == 302
        assert headers['location'] == f'http://127.0.0.1:{n.port}/exact?q=a%20b'
        assert n.request('/variables?q=one&Q=two', headers={'Host': 'default.test', 'X-Multi': 'x', 'Cookie': 'a=b; session=abc', 'Content-Type': 'text/plain'}, body='hi')[2] == b'GET|/variables|q=one&Q=two|one|x|abc|default.test|default.test|http|HTTP/1.1|?|2|text/plain'
        for uri, status in [('/private', 404), ('/denied', 403), ('/loop', 500)]:
            assert n.request(uri)[0] == status
        assert n.request('/method', method='POST', body='')[0] == 403


def test_static_filters_ranges_and_conditions(tmp_path):
    payload = bytes(range(256)) * 1024
    (tmp_path / 'blob.bin').write_bytes(payload)
    with Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@; root @ROOT@; sendfile on; default_type application/octet-stream;
      output_buffers 2 1k; sendfile_max_chunk 4k;
      location /thread/ { alias @ROOT@/; aio threads; }
      location /copy/ { alias @ROOT@/; sendfile off; directio 512; }
    }''') as n:
        status, h, body = n.request('/blob.bin')
        assert status == 200 and body == payload
        assert h['content-length'] == str(len(payload))
        assert h['accept-ranges'] == 'bytes'
        assert n.request('/blob.bin', method='HEAD')[::2] == (200, b'')
        assert n.request('/blob.bin', headers={'If-None-Match': h['etag']})[::2] == (304, b'')
        assert n.request('/blob.bin', headers={'If-Modified-Since': h['last-modified']})[0] == 304
        assert n.request('/blob.bin', headers={'If-Match': '"wrong"'})[0] == 412
        status, rh, body = n.request('/blob.bin', headers={'Range': 'bytes=3-9'})
        assert (status, body, rh['content-range']) == (206, payload[3:10], f'bytes 3-9/{len(payload)}')
        assert n.request('/blob.bin', headers={'Range': 'bytes=-4'})[::2] == (206, payload[-4:])
        assert n.request('/blob.bin', headers={'Range': 'bytes=999999-'})[0] == 416
        assert n.request('/blob.bin', headers={'Range': 'bytes=0-2', 'If-Range': '"wrong"'})[::2] == (200, payload)
        status, rh, body = n.request('/blob.bin', headers={'Range': 'bytes=0-1,4-5'})
        assert status == 206
        boundary = rh['content-type'].split('boundary=')[1].encode()
        assert body == (b'\r\n--' + boundary + b'\r\nContent-Type: application/octet-stream\r\nContent-Range: bytes 0-1/262144\r\n\r\n' + payload[:2] + b'\r\n--' + boundary + b'\r\nContent-Type: application/octet-stream\r\nContent-Range: bytes 4-5/262144\r\n\r\n' + payload[4:6] + b'\r\n--' + boundary + b'--\r\n')
        for uri in ['/thread/blob.bin', '/copy/blob.bin']:
            assert n.request(uri)[::2] == (200, payload)


@pytest.mark.parametrize('target,expected', [
    (b'/a//b/./c/../d', b'/a/b/d|'), (b'/a%2fb/%41?q=%20', b'/a/b/A|q=%20'),
    (b'/a+b?q=x+y', b'/a+b|q=x+y'), (b'/a%3fb', b'/a?b|'),
    (b'http://localhost:80/x?q=1', b'/x|q=1'), (b'/x#frag', b'/x|'),
])
def test_uri_normalization(tmp_path, target, expected):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; return 200 "$uri|$args"; }') as n:
        assert n.raw(b'GET ' + target + b' HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n')[::2] == (200, expected)


@pytest.mark.parametrize('wire,status', [
    (b'get / HTTP/1.1\r\nHost: x\r\n\r\n', 400),
    (b'GET / HTTP/1.2\r\nHost: x\r\n\r\n', 200),
    (b'GET / HTTP/2.0\r\nHost: x\r\n\r\n', 505),
    (b'GET / HTTP/1.1\r\n\r\n', 400),
    (b'GET / HTTP/1.1\r\nHost: x\r\nHost: y\r\n\r\n', 400),
    (b'GET / HTTP/1.1\r\nHost: bad/host\r\n\r\n', 400),
    (b'GET /%zz HTTP/1.1\r\nHost: x\r\n\r\n', 400),
    (b'GET /%00 HTTP/1.1\r\nHost: x\r\n\r\n', 400),
    (b'GET /../x HTTP/1.1\r\nHost: x\r\n\r\n', 400),
    (b'POST / HTTP/1.1\r\nHost: x\r\nContent-Length: -1\r\n\r\n', 400),
    (b'POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 0\r\nContent-Length: 0\r\n\r\n', 400),
    (b'POST / HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: gzip\r\n\r\n', 501),
    (b'POST / HTTP/1.0\r\nTransfer-Encoding: chunked\r\n\r\n', 400),
    (b'POST / HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\nContent-Length: 0\r\n\r\n', 400),
    (b'CONNECT localhost:80 HTTP/1.1\r\nHost: x\r\n\r\n', 405),
    (b'TRACE / HTTP/1.1\r\nHost: x\r\n\r\n', 405),
    (b'GET / HTTP/1.1\r\nHost: [::1]\r\nX-Header: a\x00b\r\n\r\n', 400),
    (b'GET / HTTP/1.1\r\nHost: x\r\nX: ' + b'x' * 3000 + b'\r\n\r\n', 400),
    (b'GET /' + b'a' * 3000 + b' HTTP/1.1\r\nHost: x\r\n\r\n', 414),
])
def test_request_validation(tmp_path, wire, status):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      large_client_header_buffers 2 1k; lingering_close off; keepalive_timeout 0;
      return 200 accepted; }''') as n:
        actual, _, body = n.raw(wire)
        assert actual == status
        if status == 200:
            assert body == b'accepted'
        else:
            assert f'<title>{status} '.encode() in body


def test_http09_pipeline_discard_and_header_rules(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      ignore_invalid_headers on; underscores_in_headers on;
      location / { return 200 "$uri|$http_x_bad|$http_x_test|$http_cookie"; }
      location = /empty { return 204; }
    }''') as n:
        with n.connect() as s:
            s.sendall(b'GET /old\r\n')
            result = b''
            while True:
                part = s.recv(1024)
                if not part:
                    break
                result += part
            assert result == b'/old|||'
        assert n.raw(b'\r\nGET /h HTTP/1.0\nX_Test: good\nX-Bad: one\nX-Bad: two\nCookie: a=b\nCookie: c=d\n\n')[2] == b'/h|one, two|good|a=b; c=d'
        with n.connect() as s:
            s.sendall(b'POST /one HTTP/1.1\r\nHost: x\r\nContent-Length: 4\r\n\r\nBODYGET /two HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
            data = b''
            while True:
                chunk = s.recv(4096)
                if not chunk:
                    break
                data += chunk
            assert data.count(b'HTTP/1.1 200 OK\r\n') == 2
            assert b'/one|||' in data and data.endswith(b'/two|||')
        assert n.request('/empty')[::2] == (204, b'')
