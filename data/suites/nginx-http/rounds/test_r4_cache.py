import hashlib
import struct

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r2_backends import service, read_http


@pytest.mark.parametrize('status', [502, 504])
def test_cache_retains_upstream_failure_without_a_disk_file(tmp_path, status):
    records = []

    def handle(conn):
        f, line, headers, body = read_http(conn)
        records.append(line)
        if status == 504:
            assert f.read(1) == b''
        f.close()

    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 502 504 10m;
            proxy_read_timeout 50ms; add_header X-Cache $upstream_cache_status always; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            for cache in ['MISS', 'HIT', 'HIT']:
                code, h, body = n.request('/failure')
                assert (code, h['x-cache']) == (status, cache)
                assert f'<title>{status} '.encode() in body
        assert records == [b'GET /failure HTTP/1.1\r\n']
        assert list((tmp_path / 'cache').iterdir()) == []


@pytest.mark.parametrize('vary', ['', 'Accept-Encoding'])
def test_changed_vary_on_secondary_cache_key_replaces_main_key(tmp_path, vary):
    def reply(method, uri, headers, body):
        language = headers.get('accept-language', '')
        field = 'Accept-Language' if language == 'en' else vary
        return response(language.encode(), headers=[('Vary', field)] if field else [])

    with origin(reply) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m;
            add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            for language, cache, expected in [('en', 'MISS', b'en'), ('en', 'HIT', b'en'),
                                               ('fr', 'MISS', b'fr'), ('fr', 'HIT', b'fr'),
                                               ('en', 'HIT', b'fr')]:
                code, h, body = n.request('/object', headers={'Accept-Language': language})
                assert (code, h['x-cache'], body) == (200, cache, expected)
        assert len(records) == 2


@pytest.mark.parametrize('corruption', ['header_start', 'bad_header', 'incomplete_header', 'early_hint'])
def test_cache_rejects_invalid_stored_http_headers(tmp_path, corruption):
    with origin(lambda *a: response(b'fresh')) as (up, records):
        def server():
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
                proxy_cache_key $uri; proxy_cache_valid 10m;
                add_header X-Cache $upstream_cache_status; }} }}''',
              http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')

        with server() as n:
            code, h, body = n.request('/object')
            assert (code, h['x-cache'], body) == (200, 'MISS', b'fresh')
        file = tmp_path / 'cache' / hashlib.md5(b'/object').hexdigest()
        data = bytearray(file.read_bytes())
        header_start = struct.unpack_from('@H', data, 54)[0]
        body_start = struct.unpack_from('@H', data, 56)[0]
        if corruption == 'header_start':
            struct.pack_into('@H', data, 54, header_start + 1)
        elif corruption == 'bad_header':
            start = data.index(b'Content-Length: 5', header_start)
            data[start + len(b'Content-Length: ')] = ord('x')
        elif corruption == 'early_hint':
            data[header_start:header_start + 12] = b'HTTP/1.1 103'
        else:
            prefix = b'HTTP/1.1 200 OK\r\nX-Unfinished: '
            data[header_start:body_start] = prefix + b'X' * (body_start - header_start - len(prefix))
        file.write_bytes(data)
        with server() as n:
            code, h, body = n.request('/object')
            assert (code, h['x-cache'], body) == (200, 'MISS', b'fresh')
        assert len(records) == 2
        log = (tmp_path / 'error.log').read_text()
        assert ('has md5 collision' if corruption == 'header_start' else 'contains invalid header') in log


def test_http09_upstream_response_is_cached_without_http_headers(tmp_path):
    payload = b'bare cached response'
    with origin(lambda *a: payload) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid any 10m; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            for _ in range(2):
                with n.connect() as s:
                    s.sendall(b'GET /raw HTTP/1.0\r\n\r\n')
                    f = s.makefile('rb')
                    assert f.read() == payload
                    f.close()
        assert len(records) == 1
        file = tmp_path / 'cache' / hashlib.md5(b'/raw').hexdigest()
        data = file.read_bytes()
        start, end = struct.unpack_from('@HH', data, 54)
        assert start == end
        assert data[end:] == payload


@pytest.mark.parametrize('kind', ['directory', 'loop'])
def test_cache_file_open_errors_are_reported_to_client(tmp_path, kind):
    with origin(lambda *a: response(b'original')) as (up, records):
        def server():
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
                proxy_cache_key $uri; proxy_cache_valid 10m; }} }}''',
              http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')
        with server() as n:
            assert n.request('/object')[::2] == (200, b'original')
        file = tmp_path / 'cache' / hashlib.md5(b'/object').hexdigest()
        file.unlink()
        if kind == 'directory':
            file.mkdir()
        else:
            file.symlink_to(file.name)
        with server() as n:
            code, _, body = n.request('/object')
            assert code == 500 and b'<title>500 Internal Server Error</title>' in body
        assert len(records) == 1
        if kind == 'loop':
            assert 'Too many levels of symbolic links' in (tmp_path / 'error.log').read_text()
        else:
            assert file.is_dir()
            assert 'failed (9: Bad file descriptor)' in (tmp_path / 'error.log').read_text()
