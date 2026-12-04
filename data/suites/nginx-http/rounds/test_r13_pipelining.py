import pytest

from test_r1_http import Nginx
from test_r4_disconnects import wait_log


@pytest.mark.parametrize('long_third', [False, True])
def test_pipeline_reuses_header_buffers_of_different_virtual_servers(tmp_path, long_third):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@ default_server;
      server_name large.test; client_header_buffer_size 128;
      large_client_header_buffers 4 8k;
      access_log @ROOT@/status.log outcome; return 200 big;
    }
    server { listen 127.0.0.1:@PORT@; server_name small.test;
      client_header_buffer_size 128; large_client_header_buffers 4 512;
      access_log @ROOT@/status.log outcome; return 200 sml;
    }''', http="log_format outcome '$status';") as n:
        first = (b'GET /one HTTP/1.1\r\nHost: small.test\r\nX-First: ' + b'a' * 450
                 + b'\r\nX-Second: ' + b'b' * 450 + b'\r\n\r\n')
        second = b'GET /' + b'c' * 700 + b' HTTP/1.1\r\nHost: large.test\r\n\r\n'
        third = b'GET /' + b'd' * 10000 if long_third else b'GET /three HTTP/1.1\r\nHost: large.test\r\n\r\n'
        with n.connect() as client:
            client.sendall(first + second + third)
            with client.makefile('rb') as reader:
                for expected in [b'sml', b'big'] + ([] if long_third else [b'big']):
                    assert reader.readline() == b'HTTP/1.1 200 OK\r\n'
                    fields = {}
                    while True:
                        line = reader.readline()
                        assert line
                        if line == b'\r\n':
                            break
                        key, value = line.rstrip(b'\r\n').split(b': ', 1)
                        fields[key.lower()] = value
                    assert fields[b'content-length'] == b'3'
                    assert reader.read(3) == expected
                if long_third:
                    wait_log(tmp_path / 'error.log', 'too large header to copy')
                wait_log(tmp_path / 'status.log', '200\n200\n' + ('500\n' if long_third else '200\n'))
    assert (tmp_path / 'status.log').read_text() == '200\n200\n' + ('500\n' if long_third else '200\n')


def test_complete_header_line_at_initial_buffer_boundary(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_header_buffer_size 128; large_client_header_buffers 2 1k;
      return 200 "$http_x_pad"; }''') as n:
        prefix = b'GET / HTTP/1.1\r\nHost: x\r\nX-Pad: '
        value = b'x' * (128 - len(prefix) - 2)
        assert n.raw(prefix + value + b'\r\n\r\n')[::2] == (200, value)


def test_many_short_headers_exhaust_large_header_buffer_count(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_header_buffer_size 128; large_client_header_buffers 2 1k;
      lingering_close off; return 200 unexpected; }''') as n:
        # Every line is shorter than a buffer; the sum exhausts the count.
        fields = b''.join(f'X-{i}: '.encode() + b'x' * 94 + b'\r\n' for i in range(50))
        code, _, body = n.raw(b'GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n' + fields + b'\r\n')
        assert code == 400
        assert b'<title>400 Request Header Or Cookie Too Large</title>' in body
    assert 'client sent too long header line' in (tmp_path / 'error.log').read_text()
