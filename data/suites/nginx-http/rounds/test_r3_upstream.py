import http.client
import struct
import threading

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r2_backends import service


def read_cgi(conn, protocol):
    f = conn.makefile('rb')
    if protocol == 'scgi':
        digits = b''
        while True:
            ch = f.read(1)
            if ch == b':':
                break
            assert ch
            digits += ch
        fields = f.read(int(digits)).split(b'\0')
        assert f.read(1) == b','
        params = dict(zip(fields[:-1:2], fields[1:-1:2]))
    else:
        modifier, size, modifier2 = struct.unpack('<BHB', f.read(4))
        assert (modifier, modifier2) == (0, 0)
        data = f.read(size)
        params = {}
        pos = 0
        while pos < len(data):
            size = int.from_bytes(data[pos:pos+2], 'little')
            pos += 2
            key = data[pos:pos+size]
            pos += size
            size = int.from_bytes(data[pos:pos+2], 'little')
            pos += 2
            params[key] = data[pos:pos+size]
            pos += size
    assert params[b'CONTENT_LENGTH'] == b'0'
    return f, params


@pytest.mark.parametrize('protocol', ['scgi', 'uwsgi'])
@pytest.mark.parametrize('mode', ['length', 'unknown', 'extra', 'zero', 'head'])
@pytest.mark.parametrize('delayed', [False, True])
def test_cgi_nonbuffered_response_filter(tmp_path, protocol, mode, delayed):
    release = threading.Event()
    seen = []
    body = b'CGI-body'
    size = {'length': len(body), 'extra': 3, 'zero': 0, 'head': len(body)}.get(mode)
    def handle(conn):
        f, params = read_cgi(conn, protocol)
        seen.append(params[b'REQUEST_METHOD'])
        headers = b'Status: 200 OK\r\nContent-Type: text/plain\r\n'
        if size is not None:
            headers += f'Content-Length: {size}\r\n'.encode()
        headers += b'\r\n'
        if delayed and mode not in ['head', 'zero']:
            conn.sendall(headers)
            assert release.wait(5)
            conn.sendall(body)
        else:
            conn.sendall(headers + body)
        f.close()
    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          postpone_output 0;
          location / {{ {protocol}_pass 127.0.0.1:{up}; {protocol}_buffering off;
            {protocol}_param CONTENT_LENGTH 0;
            {protocol}_param REQUEST_METHOD $request_method; {protocol}_param SCGI 1; }} }}''') as n:
            method = 'HEAD' if mode == 'head' else 'GET'
            c = http.client.HTTPConnection('127.0.0.1', n.port, timeout=5)
            try:
                c.request(method, '/')
                r = c.getresponse()
                release.set()
                expected = b'' if mode in ['head', 'zero'] else body[:size] if size is not None else body
                assert (r.status, r.read()) == (200, expected)
                assert r.getheader('Content-Type') == 'text/plain'
            finally:
                release.set()
                c.close()
        assert seen == [method.encode()]
        if mode in ['extra', 'zero']:
            assert 'upstream sent more data than specified in "Content-Length" header' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('cache', [False, True])
def test_early_hints_header_lists_hiding_and_total_limit(tmp_path, cache):
    fields = [(f'X-Hint-{i}', 'v' * 16) for i in range(12)]
    early = b'HTTP/1.1 103 Early Hints\r\n' + b''.join(f'{k}: {v}\r\n'.encode() for k, v in fields)
    early += b'X-Hidden: secret\r\nLink: </style>; rel=preload\r\n\r\n'
    # Two complete hint blocks fit the 1k cumulative limit; the third exceeds it.
    assert len(early) * 2 <= 1024 < len(early) * 3
    with origin(lambda *a: early * 3 + response(b'final')) as (up, records):
        http = f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;' if cache else ''
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          early_hints 1; location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_buffer_size 1k; proxy_buffers 4 1k; proxy_busy_buffers_size 2k;
            proxy_hide_header X-Hidden;
            {'proxy_cache z; proxy_cache_valid 10m; proxy_cache_key $uri;' if cache else ''}
            add_header X-Cache "[$upstream_cache_status]"; }} }}''', http=http) as n:
            with n.connect() as s:
                s.sendall(b'GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
                f = s.makefile('rb')
                # With caching, the cache header is included in each cumulative block.
                expected_hints = 1 if cache else 2
                for _ in range(expected_hints):
                    assert f.readline() == b'HTTP/1.1 103 Early Hints\r\n'
                    headers = []
                    while True:
                        line = f.readline()
                        if line == b'\r\n':
                            break
                        assert line
                        headers.append(line)
                    assert headers == [f'{k}: {v}\r\n'.encode() for k, v in fields] + [b'Link: </style>; rel=preload\r\n']
                assert f.readline() == b'HTTP/1.1 200 OK\r\n'
                tail = f.read()
                assert tail.endswith(b'\r\n\r\nfinal')
                assert b'X-Cache: ' + (b'[MISS]' if cache else b'[]') + b'\r\n' in tail
                f.close()
            if cache:
                code, h, body = n.request('/')
                assert (code, h['x-cache'], body) == (200, '[HIT]', b'final')
        assert len(records) == 1
        assert 'upstream sent too big early hints' in (tmp_path / 'error.log').read_text()
