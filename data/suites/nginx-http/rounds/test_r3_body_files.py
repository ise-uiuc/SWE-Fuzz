import http.client
import threading

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r2_backends import service


@pytest.mark.parametrize('kind', ['chunked', 'length'])
def test_streaming_body_variables_while_body_is_still_being_read(tmp_path, kind):
    entered = threading.Event()
    records = []
    def handle(conn):
        f = conn.makefile('rb')
        assert f.readline() == b'POST / HTTP/1.1\r\n'
        headers = {}
        while True:
            line = f.readline()
            if line == b'\r\n':
                break
            key, value = line.split(b':', 1)
            headers[key.lower()] = value.strip()
        entered.set()
        body = b''
        if b'transfer-encoding' in headers:
            while True:
                size = int(f.readline(), 16)
                if size == 0:
                    assert f.readline() == b'\r\n'
                    break
                body += f.read(size)
                assert f.read(2) == b'\r\n'
        else:
            body = f.read(int(headers[b'content-length']))
        records.append((headers, body))
        conn.sendall(response(body))
        f.close()
    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          client_body_buffer_size 32;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_http_version 1.1;
            proxy_request_buffering off; proxy_set_header X-Length "[$content_length]";
            add_header X-Length "[$content_length]"; }} }}''') as n:
            with n.connect() as s:
                prefix = b'POST / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n'
                first = b'a' * 1024
                if kind == 'chunked':
                    s.sendall(prefix + b'Transfer-Encoding: chunked\r\n\r\n400\r\n' + first + b'\r\n')
                    final = b'4\r\nlast\r\n0\r\n\r\n'
                else:
                    s.sendall(prefix + b'Content-Length: 1028\r\n\r\n' + first)
                    final = b'last'
                assert entered.wait(5)
                s.sendall(final)
                r = http.client.HTTPResponse(s)
                r.begin()
                assert (r.status, r.getheader('X-Length'), r.read()) == (200, '[1028]', first + b'last')
        assert records[0][0][b'x-length'] == (b'[]' if kind == 'chunked' else b'[1028]')
        assert records[0][1] == first + b'last'


@pytest.mark.parametrize('empty', [False, True])
def test_client_body_temp_file_creation_failure(tmp_path, empty):
    with origin(lambda *a: response(b'wrong')) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          client_body_in_file_only clean; client_body_buffer_size 32;
          location / {{ proxy_pass http://127.0.0.1:{up}; }} }}''') as n:
            bodydir = tmp_path / 'body'
            bodydir.rmdir()
            bodydir.write_text('not a directory')
            try:
                if empty:
                    code, h, body = n.raw(b'POST / HTTP/1.1\r\nHost: x\r\nConnection: close\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n')
                else:
                    code, h, body = n.request('/', method='POST', body=b'x' * 1024)
                assert code == 500 and b'<title>500 Internal Server Error</title>' in body
            finally:
                bodydir.unlink()
                bodydir.mkdir()
        assert records == []
        assert '(20: Not a directory)' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('payload', [b'', b'dav-upload' * 2048])
def test_dav_put_uses_persistent_group_access_body_file(tmp_path, payload):
    (tmp_path / 'files').mkdir()
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; root @ROOT@/files;
      client_body_buffer_size 32; dav_methods PUT DELETE MKCOL;
      dav_access user:rw group:rw all:r; create_full_put_path on; }''') as n:
        code, h, body = n.request('/nested/upload', method='PUT', body=payload)
        assert (code, h['location'], body) == (201, f'http://127.0.0.1:{n.port}/nested/upload', b'')
        file = tmp_path / 'files' / 'nested' / 'upload'
        assert file.read_bytes() == payload
        assert file.stat().st_mode & 0o777 == 0o664
        assert n.request('/nested/upload')[::2] == (200, payload)
        assert n.request('/nested/upload', method='PUT', body=b'replaced')[::2] == (204, b'')
        assert file.read_bytes() == b'replaced'
        assert n.request('/nested/upload', method='DELETE')[::2] == (204, b'')
        assert not file.exists()
    assert list((tmp_path / 'body').iterdir()) == []
