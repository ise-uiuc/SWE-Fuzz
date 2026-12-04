import datetime
import email.utils
import hashlib
import http.client
import struct

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


def test_time_and_counter_variables_used_in_response_complex_values(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      return 200 "$msec|$time_iso8601|$time_local|$request_time|$bytes_sent|$body_bytes_sent|$request_length|$connection|$connection|$connection_requests";
    }''') as n:
        wire = b'GET /clock HTTP/1.0\r\n\r\n'
        code, h, body = n.raw(wire)
        assert code == 200
        msec, iso, local, elapsed, sent, sent_body, length, conn, repeated, count = body.decode().split('|')
        seconds, milliseconds = msec.split('.')
        assert msec == f'{int(seconds)}.{int(milliseconds):03d}'
        instant = datetime.datetime.fromtimestamp(int(seconds), datetime.timezone.utc)
        assert iso == instant.isoformat(timespec='seconds')
        assert local == instant.strftime('%d/%b/%Y:%H:%M:%S %z')
        assert h['date'] == email.utils.format_datetime(instant, usegmt=True)
        whole, fraction = elapsed.split('.')
        assert elapsed == f'{int(whole)}.{int(fraction):03d}'
        assert (sent, sent_body, length, repeated, count) == ('0', '0', str(len(wire)), conn, '1')
        assert conn == str(int(conn))


def test_many_early_hints_headers_and_hidden_fields(tmp_path):
    fields = [(f'X-Hint-{i}', f'value-{i}') for i in range(30)]
    fields += [('X-Secret', 'hidden'), ('Link', '</style.css>; rel=preload')]
    hints = b'HTTP/1.1 103 Early Hints\r\n' + b''.join(f'{k}: {v}\r\n'.encode() for k, v in fields) + b'\r\n'
    with origin(lambda *a: hints + response(b'final')) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          early_hints 1; location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_hide_header X-Secret; }} }}''') as n:
            with n.connect() as sock:
                sock.sendall(b'GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
                reader = sock.makefile('rb')
                assert reader.readline() == b'HTTP/1.1 103 Early Hints\r\n'
                got = {}
                while True:
                    line = reader.readline()
                    assert line
                    if line == b'\r\n':
                        break
                    key, value = line.rstrip(b'\r\n').split(b': ', 1)
                    got[key.decode()] = value.decode()
                assert got == dict(fields[:-2] + fields[-1:])
                # A second response can already be in the buffered reader.
                remaining = reader.read()
                reader.close()
                assert remaining.startswith(b'HTTP/1.1 200 OK\r\n')
                assert remaining.endswith(b'\r\n\r\nfinal')
                assert b'X-Hint-' not in remaining and b'X-Secret:' not in remaining
        assert len(records) == 1


@pytest.mark.parametrize('method', ['GET', 'HEAD'])
@pytest.mark.parametrize('redirect', ['/relative', 'https://example.test/destination', ''])
def test_unrewritten_upstream_location_preserves_absolute_and_relative_values(tmp_path, method, redirect):
    with origin(lambda *a: response(b'redirect body', 302, [('Location', redirect)])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_redirect off; }} }}''') as n:
            code, h, body = n.request('/', method=method)
            assert (code, h['location'], body) == (302, redirect, b'' if method == 'HEAD' else b'redirect body')
        assert len(records) == 1


@pytest.mark.parametrize('extra', [0, 1])
def test_cache_body_offset_at_and_past_end_of_file(tmp_path, extra):
    with origin(lambda *a: response(b'payload')) as (up, records):
        def server():
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; sendfile on;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
                proxy_cache_key $uri; proxy_cache_valid 10m;
                add_header X-Cache $upstream_cache_status; }} }}''',
                http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')
        with server() as n:
            assert n.request('/object')[::2] == (200, b'payload')
        file = tmp_path / 'cache' / hashlib.md5(b'/object').hexdigest()
        data = bytearray(file.read_bytes())
        struct.pack_into('@H', data, 56, len(data) + extra)
        file.write_bytes(data)
        with server() as n:
            with n.connect() as sock:
                sock.sendall(b'GET /object HTTP/1.0\r\n\r\n')
                reply = http.client.HTTPResponse(sock)
                if extra:
                    with pytest.raises(http.client.RemoteDisconnected, match='Remote end closed connection without response'):
                        reply.begin()
                else:
                    reply.begin()
                    assert (reply.status, reply.getheader('X-Cache'), reply.getheader('Content-Length')) == (200, 'HIT', '7')
                    with pytest.raises(http.client.IncompleteRead) as error:
                        reply.read()
                    assert error.value.partial == b''
        assert len(records) == 1
    if extra:
        assert 'negative size buf in writer' in (tmp_path / 'error.log').read_text()
