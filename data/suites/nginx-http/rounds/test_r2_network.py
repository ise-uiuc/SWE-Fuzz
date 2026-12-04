import http.client
import socket
import struct

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('recursive,fields,expected', [
    ('off', [('X-Forwarded-For', '192.0.2.1, 127.0.0.2')], '127.0.0.2'),
    ('on', [('X-Forwarded-For', '192.0.2.1, 127.0.0.2')], '192.0.2.1'),
    ('on', [('X-Forwarded-For', '192.0.2.1, 198.51.100.1')], '198.51.100.1'),
    ('on', [('X-Forwarded-For', 'bad, 127.0.0.2')], '127.0.0.2'),
    ('on', [('X-Forwarded-For', 'bad')], '127.0.0.1'),
    ('on', [('X-Forwarded-For', '192.0.2.1, , 127.0.0.2, ,')], '192.0.2.1'),
    ('on', [('X-Forwarded-For', '192.0.2.1'), ('X-Forwarded-For', '127.0.0.2')], '192.0.2.1'),
    ('off', [('X-Forwarded-For', '192.0.2.1'), ('X-Forwarded-For', '127.0.0.2')], '127.0.0.2'),
    ('on', [('X-Forwarded-For', 'bad'), ('X-Forwarded-For', '127.0.0.2')], '127.0.0.2'),
    ('on', [('X-Forwarded-For', '192.0.2.1'), ('X-Forwarded-For', 'bad')], '127.0.0.1'),
    ('on', [('X-Forwarded-For', '[2001:db8::1]:1234')], '2001:db8::1'),
    ('on', [('X-Forwarded-For', '192.0.2.1:1234')], '192.0.2.1'),
])
def test_recursive_realip_headers(tmp_path, recursive, fields, expected):
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      set_real_ip_from 127.0.0.0/8; real_ip_header X-Forwarded-For;
      real_ip_recursive {recursive}; return 200 "$remote_addr|$realip_remote_addr";
    }}''') as n:
        wire = b'GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n'
        wire += b''.join(f'{key}: {val}\r\n'.encode() for key, val in fields) + b'\r\n'
        assert n.raw(wire)[::2] == (200, (expected + '|127.0.0.1').encode())


@pytest.mark.parametrize('cookies,expected', [
    ([], ''), (['id'], ''), (['xid=value'], ''), (['other=value', 'id=second'], 'second'),
    (['ID=value'], 'value'), (['id  =  spaced; Path=/'], 'spaced'),
    (['id='], ''), (['id=; Path=/'], ''), (['id=value  ; HttpOnly'], 'value  '),
    (['id   '], ''), (['id!bad', 'id=good'], 'good'), (['id=first', 'id=second'], 'first'),
])
def test_upstream_cookie_variables(tmp_path, cookies, expected):
    with origin(lambda *a: response(b'body', headers=[('Set-Cookie', v) for v in cookies])) as (up, _):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up};
            add_header X-Cookie "[$upstream_cookie_id]|[$upstream_cookie_missing]"; }}
          location = /local {{ return 200 "[$upstream_cookie_id]"; }}
        }}''') as n:
            status, headers, body = n.request('/')
            assert (status, body, headers['x-cookie']) == (200, b'body', f'[{expected}]|[]')
            assert n.request('/local')[::2] == (200, b'[]')


@pytest.mark.parametrize('status', [403, 404, 429, 500, 502, 503, 504])
@pytest.mark.parametrize('method', ['GET', 'POST'])
def test_retry_status_and_file_body_reinitialization(tmp_path, status, method):
    bad = f'HTTP/1.1 {status} Failed\r\nContent-Length: 0\r\nConnection: close\r\n\r\n'.encode()
    with origin(lambda *a: bad) as (first, r1), origin(lambda m, u, h, b: response(b or b'ok')) as (second, r2):
        with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
          client_body_buffer_size 32; client_body_in_file_only clean;
          location / { proxy_pass http://retry; proxy_http_version 1.1;
            proxy_next_upstream error timeout http_403 http_404 http_429 http_500 http_502 http_503 http_504 non_idempotent;
            proxy_next_upstream_tries 2; proxy_next_upstream_timeout 10s;
            add_header X-Statuses $upstream_status; }
        }''', http=f'upstream retry {{ server 127.0.0.1:{first}; server 127.0.0.1:{second} backup; }}') as n:
            payload = b'body-' * 1000 if method == 'POST' else None
            code, headers, body = n.request('/', method=method, body=payload)
            assert (code, headers['x-statuses'], body) == (200, f'{status}, 200', payload or b'ok')
        assert len(r1) == len(r2) == 1
        assert r1[0][3] == r2[0][3] == (payload or b'')


def test_named_accel_redirect_between_upstreams(tmp_path):
    with origin(lambda *a: response(b'ignored', headers=[('X-Accel-Redirect', '@next')])) as (first, r1), origin(lambda m, u, h, b: response(b or b'ok')) as (second, r2):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{first}; }}
          location @next {{ proxy_pass http://127.0.0.1:{second};
            add_header X-Statuses $upstream_status; }}
        }}''') as n:
            status, headers, body = n.request('/original', method='POST', body=b'keep-body')
            assert (status, headers['x-statuses'], body) == (200, '200 : 200', b'keep-body')
        assert [(v[0], v[1], v[3]) for v in r1 + r2] == [('POST', '/original', b'keep-body')] * 2
