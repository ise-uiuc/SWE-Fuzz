import gzip
import http.client
import socket
import struct

import pytest

from test_r1_http import Nginx
from test_r1_upstream import response
from test_r2_backends import service
from test_r6_diagnostics import quiet


def test_tcp_information_variables_are_absent_on_unix_connections(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; return 200 ready; }
      server { listen unix:@ROOT@/http.sock;
        return 200 "[$tcpinfo_rtt][$tcpinfo_rttvar][$tcpinfo_snd_cwnd][$tcpinfo_rcv_space]";
      }''') as n:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(5)
            sock.connect(str(tmp_path / 'http.sock'))
            sock.sendall(b'GET / HTTP/1.0\r\n\r\n')
            r = http.client.HTTPResponse(sock)
            r.begin()
            assert (r.status, r.read()) == (200, b'[][][][]')


@pytest.mark.parametrize('mode', ['rewrite', 'condition'])
def test_rewrite_regex_match_limit_failure(tmp_path, mode):
    pattern = '(*LIMIT_MATCH=1)^(a+)+$'
    rule = ('rewrite ' + pattern + ' /matched last;' if mode == 'rewrite'
            else 'if ($arg_value ~ ' + pattern + ') { return 200 matched; }')
    if mode == 'rewrite':
        pattern = '(*LIMIT_MATCH=1)^/(a+)+$'
        rule = 'rewrite ' + pattern + ' /matched last;'
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; ' + rule +
               ' return 200 ordinary; }') as n:
        target = '/' + 'a' * 32 + 'b' if mode == 'rewrite' else '/?value=' + 'a' * 32 + 'b'
        code, _, body = n.request(target)
        assert code == 500
        assert b'<title>500 Internal Server Error</title>' in body
    assert 'pcre2_match() failed: -47' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('encoding,compressed', [('gzip;', True), ('gzip;    ', True),
    ('gzip; z=1', False), ('gzip; Q=1', True), ('gzip; q', False),
    ('gzip , br', True), ('br,gzip,deflate', True), ('br gzip , deflate', True)])
def test_gzip_empty_and_invalid_parameter_names(tmp_path, encoding, compressed):
    payload = b'repeated compressible response ' * 128
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      gzip on; gzip_types text/plain; gzip_min_length 1;
      return 200 "''' + payload.decode() + '''"; }''') as n:
        code, h, body = n.request('/', headers={'Accept-Encoding': encoding})
        assert (code, h.get('content-encoding')) == (200, 'gzip' if compressed else None)
        assert (gzip.decompress(body) if compressed else body) == payload


@pytest.mark.parametrize('chunk', [b'1;extension\n', b'1 extension\n',
    b'7fffffffffffffff\r\n', b'7ffffffffffffff8\r\n', b'@\r\n', b':\r\n',
    b'1Z\r\n', b'1@\r\n', b'/\r\n', b'7fffffffffffffff'])
def test_chunk_extensions_and_signed_size_overflow(tmp_path, chunk):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_max_body_size 0; client_body_early_read 1;
      lingering_close off; return 200 accepted; }''') as n:
        code, _, body = n.raw(b'POST / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n'
                             b'Transfer-Encoding: chunked\r\n\r\n' + chunk)
        assert code == 400
        assert b'<title>400 Bad Request</title>' in body
    assert 'client sent invalid chunked body' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('protocol', ['scgi', 'uwsgi'])
@pytest.mark.parametrize('kind', ['unknown', 'long', 'zero', 'short'])
def test_nonbuffered_cgi_response_length_boundaries(tmp_path, protocol, kind):
    records = []

    def handle(conn):
        with conn.makefile('rb') as reader:
            if protocol == 'scgi':
                digits = b''
                while True:
                    ch = reader.read(1)
                    assert ch
                    if ch == b':':
                        break
                    digits += ch
                fields = reader.read(int(digits))
                assert reader.read(1) == b','
            else:
                _, size, _ = struct.unpack('<BHB', reader.read(4))
                fields = reader.read(size)
            records.append(fields)
            length = {'unknown': b'', 'long': b'Content-Length: 3\r\n',
                      'zero': b'Content-Length: 0\r\n', 'short': b'Content-Length: 10\r\n'}[kind]
            conn.sendall(b'Status: 200 OK\r\nContent-Type: text/plain\r\n' + length + b'\r\nabcdef')

    with service(handle) as up:
        with quiet(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ {protocol}_pass 127.0.0.1:{up}; {protocol}_buffering off;
            {protocol}_param CONTENT_LENGTH 0; {protocol}_param SCGI 1;
          }} }}''')) as n:
            if kind == 'short':
                with n.connect() as sock:
                    sock.sendall(b'GET / HTTP/1.0\r\n\r\n')
                    r = http.client.HTTPResponse(sock)
                    r.begin()
                    assert (r.status, r.getheader('Content-Length')) == (200, '10')
                    with pytest.raises(http.client.IncompleteRead) as error:
                        r.read()
                    assert error.value.partial == b'abcdef'
            else:
                assert n.request('/')[::2] == (200, {'unknown': b'abcdef', 'long': b'abc', 'zero': b''}[kind])
        assert len(records) == 1
    assert (tmp_path / 'error.log').read_bytes() == b''
