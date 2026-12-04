import http.client
import threading

import pytest

from test_r1_http import Nginx
from test_r1_h2 import H2, frame, literal
from test_r1_upstream import origin, response
from test_r2_backends import service
from test_r6_diagnostics import quiet


def test_http2_body_is_streamed_before_end_stream(tmp_path):
    entered = threading.Event()
    first_byte = threading.Event()
    records = []

    def handle(conn):
        with conn.makefile('rb') as f:
            assert f.readline() == b'POST / HTTP/1.1\r\n'
            headers = {}
            while True:
                line = f.readline()
                if line == b'\r\n':
                    break
                assert line
                key, value = line.split(b':', 1)
                headers[key.lower()] = value.strip()
            assert headers[b'content-length'] == b'4'
            entered.set()
            start = f.read(1)
            assert start == b'a'
            first_byte.set()
            body = start + f.read(3)
            records.append(body)
            conn.sendall(response(body))

    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; http2 on;
          client_body_buffer_size 32;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_http_version 1.1;
            proxy_request_buffering off; }} }}''') as n:
            c = H2(n)
            try:
                c.send(frame(1, 4, 1, b'\x83\x86\x84' + literal(':authority', 'x') + literal('content-length', '4')))
                assert entered.wait(5)
                c.send(frame(0, 0, 1, b'ab'))
                assert first_byte.wait(5)
                c.send(frame(0, 1, 1, b'cd'))
                headers, body = {}, b''
                while True:
                    kind, flags, sid, payload = c.read()
                    if kind == 4 and not flags & 1:
                        c.send(frame(4, 1, 0))
                    if sid != 1:
                        continue
                    assert kind != 3
                    if kind == 1:
                        headers.update(c.headers(payload))
                    elif kind == 0:
                        body += payload
                    if kind in (0, 1) and flags & 1:
                        break
                assert (headers[':status'], body) == ('200', b'abcd')
            finally:
                c.close()
        assert records == [b'abcd']


@pytest.mark.parametrize('proxied', [False, True])
def test_charset_is_appended_to_a_bare_content_type(tmp_path, proxied):
    with origin(lambda *a: response(b'charset', headers=[('Content-Type', 'text/plain'), ('X-Accel-Charset', 'utf-8')])) as (up, records):
        content = f'charset utf-8; proxy_pass http://127.0.0.1:{up};' if proxied else 'charset utf-8; return 200 charset;'
        with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; location / { ' + content + ' } }') as n:
            code, h, body = n.request('/')
            assert (code, h['content-type'], body) == (200, 'text/plain; charset=utf-8', b'charset')
        assert len(records) == int(proxied)


@pytest.mark.parametrize('port_in_redirect', ['on', 'off'])
def test_http10_redirect_uses_local_address_without_host(tmp_path, port_in_redirect):
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      port_in_redirect {port_in_redirect}; return 302 /next; }}''') as n:
        code, h, body = n.raw(b'GET / HTTP/1.0\r\n\r\n')
        suffix = ':' + str(n.port) if port_in_redirect == 'on' else ''
        assert (code, h['location']) == (302, 'http://127.0.0.1' + suffix + '/next')
        assert b'<title>302 Found</title>' in body


@pytest.mark.parametrize('failure', ['truncated', 'chunked'])
def test_incomplete_upstream_body_is_not_committed_to_cache(tmp_path, failure):
    phase = [0]

    def reply(*args):
        if phase[0]:
            return response(b'complete')
        if failure == 'truncated':
            return b'HTTP/1.1 200 OK\r\nContent-Length: 8\r\n\r\nabc'
        return b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nZ\r\n'

    with origin(reply) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m; proxy_cache_lock on;
            add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            with n.connect() as sock:
                sock.sendall(b'GET /object HTTP/1.0\r\n\r\n')
                r = http.client.HTTPResponse(sock)
                if failure == 'chunked':
                    # Invalid input is rejected before any buffered bytes are sent.
                    with pytest.raises(http.client.RemoteDisconnected,
                                       match='Remote end closed connection without response'):
                        r.begin()
                else:
                    r.begin()
                    assert r.status == 200
                    assert r.getheader('X-Cache') == 'MISS'
                    with pytest.raises(http.client.IncompleteRead) as error:
                        r.read()
                    assert error.value.partial == b'abc'
            phase[0] = 1
            for cache in ['MISS', 'HIT']:
                code, h, body = n.request('/object')
                assert (code, h['x-cache'], body) == (200, cache, b'complete')
        assert len(records) == 2
        message = 'upstream prematurely closed connection' if failure == 'truncated' else 'upstream sent invalid chunked response'
        assert message in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('failure', ['chunk', 'large', 'alias', 'rewrite'])
def test_error_log_level_also_applies_to_body_and_script_errors(tmp_path, failure):
    n = quiet(Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_body_early_read 1; client_max_body_size 4; lingering_timeout 50ms;
      location = /body { return 200 body; }
      location /alias/ { alias @ROOT@/; rewrite ^ /other break; }
      location = /rewrite { rewrite ^ $arg_dest last; }
    }'''))
    # The invalid alias reports ALERT, above the CRIT threshold.
    n.conf.write_text(n.conf.read_text().replace('error.log crit;', 'error.log emerg;'))
    with n:
        if failure in ('chunk', 'large'):
            chunk = b'Z\r\n' if failure == 'chunk' else b'5\r\nabcde\r\n0\r\n\r\n'
            code, _, body = n.raw(b'POST /body HTTP/1.1\r\nHost: x\r\nConnection: close\r\nTransfer-Encoding: chunked\r\n\r\n' + chunk)
            expected = 400 if failure == 'chunk' else 413
        else:
            code, _, body = n.request('/alias/file' if failure == 'alias' else '/rewrite')
            expected = 500
        assert code == expected
        assert {400: b'<title>400 Bad Request</title>', 413: b'<title>413 Request Entity Too Large</title>',
                500: b'<title>500 Internal Server Error</title>'}[expected] in body
    assert (tmp_path / 'error.log').read_bytes() == b''
