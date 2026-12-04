import http.client

import pytest

from test_r1_http import Nginx

from test_r1_upstream import origin, response

@pytest.mark.parametrize('padding', [40, 600])
def test_chunked_body_followed_by_pipelined_header__r7(tmp_path, padding):
    with origin(lambda m, u, h, b: response(b)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          client_header_buffer_size 256; large_client_header_buffers 2 1k;
          client_body_buffer_size 8k; lingering_close off;
          location = /body {{ proxy_pass http://127.0.0.1:{up}; }}
          location = /next {{ return 200 next; }} }}''') as n:
            with n.connect() as sock:
                sock.sendall(b'POST /body HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\nExpect: 100-continue\r\n\r\n')
                interim = b''
                while not interim.endswith(b'\r\n\r\n'):
                    interim += sock.recv(1)
                assert interim == b'HTTP/1.1 100 Continue\r\n\r\n'
                sock.sendall(b'3\r\nabc\r\n0\r\n\r\nGET /next HTTP/1.1\r\nHost: x\r\nConnection: close\r\nX-Pad: '
                             + b'x' * padding + b'\r\n\r\n')
                # Keep one reader for both replies: a fresh HTTPResponse can
                # lose the next status line already buffered by the first.
                with sock.makefile('rb') as reader:
                    for expected in (b'abc', b'next'):
                        assert reader.readline() == b'HTTP/1.1 200 OK\r\n'
                        headers = {}
                        while True:
                            line = reader.readline()
                            if line == b'\r\n':
                                break
                            assert line
                            key, value = line.split(b':', 1)
                            headers[key.lower()] = value.strip()
                        assert reader.read(int(headers[b'content-length'])) == expected
        assert len(records) == 1
