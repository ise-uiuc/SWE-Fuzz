import hashlib
import struct

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('target,expected', [
    (b'/a///b/./c', b'/a///b/c|'),
    (b'//a//../b', b'//a/b|'),
    (b'/%af/%F0', b'/\xaf/\xf0|'),
])
def test_unmerged_slashes_and_high_hex_uri_bytes(tmp_path, target, expected):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      merge_slashes off; return 200 "$uri|$args"; }''') as n:
        assert n.raw(b'GET ' + target + b' HTTP/1.0\r\n\r\n')[::2] == (200, expected)


@pytest.mark.parametrize('version,status', [(b'01.1', 400), (b'0001.0', 400),
    (b'1./', 400), (b'1.:', 400)])
def test_leading_zero_major_and_minor_digit_boundaries(tmp_path, version, status):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      lingering_close off; return 200 accepted; }''') as n:
        code, _, body = n.raw(b'GET / HTTP/' + version + b'\r\nHost: x\r\nConnection: close\r\n\r\n')
        assert code == status
        if status == 200:
            assert body == b'accepted'
        else:
            assert b'<title>400 Bad Request</title>' in body


@pytest.mark.parametrize('host,expected', [(b'[V1.A-B]', b'[v1.a-b]'),
    (b'[v1.a..b]', None), (b'[v1.a%20]', None)])
def test_ip_literal_case_folding_and_invalid_delimiters(tmp_path, host, expected):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      lingering_close off; return 200 "$host"; }''') as n:
        code, _, body = n.raw(b'GET / HTTP/1.0\r\nHost: ' + host + b'\r\n\r\n')
        assert code == (400 if expected is None else 200)
        if expected is None:
            assert b'<title>400 Bad Request</title>' in body
        else:
            assert body == expected


@pytest.mark.parametrize('name,first,second', [
    ('Last-Modified', 'Wed, 21 Oct 2015 07:28:00 GMT', 'Thu, 22 Oct 2015 07:28:00 GMT'),
    ('Date', 'Wed, 21 Oct 2015 07:28:00 GMT', 'Thu, 22 Oct 2015 07:28:00 GMT'),
    ('Server', 'first-server', 'second-server'),
    ('ETag', '"first"', '"second"'),
])
@pytest.mark.parametrize('logging', [True, False])
def test_duplicate_upstream_single_value_headers_keep_first(tmp_path, name, first, second, logging):
    with origin(lambda *a: response(b'payload', headers=[(name, first), (name, second)])) as (up, records):
        n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_pass_header {name}; }} }}''')
        if not logging:
            n.conf.write_text(n.conf.read_text().replace('error.log info;', 'error.log crit;'))
        with n:
            code, h, body = n.request('/')
            assert (code, h[name.lower()], body) == (200, first, b'payload')
        assert len(records) == 1
    log = (tmp_path / 'error.log').read_text()
    if logging:
        assert f'upstream sent duplicate header line: "{name}: {second}", previous value: "{name}: {first}", ignored' in log
    else:
        assert log == ''


@pytest.mark.parametrize('protocol', ['fastcgi', 'uwsgi', 'scgi'])
@pytest.mark.parametrize('host', ['127.0.0.1', 'origin.test'])
def test_variable_cgi_upstream_requires_explicit_port(tmp_path, protocol, host):
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      location / {{ {protocol}_pass $arg_target; }} }}''') as n:
        code, _, body = n.request('/?target=' + host)
        assert code == 500
        assert b'<title>500 Internal Server Error</title>' in body
    assert f'no port in upstream "{host}"' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('corrupt', ['incomplete', 'hints', 'bad_length'])
def test_cache_with_invalid_http_header_is_refetched(tmp_path, corrupt):
    with origin(lambda *a: response(b'fresh response')) as (up, records):
        def server():
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
                proxy_cache_key $uri; proxy_cache_valid 10m;
                add_header X-Cache $upstream_cache_status; }} }}''',
                http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')
        with server() as n:
            assert n.request('/object')[::2] == (200, b'fresh response')
        file = tmp_path / 'cache' / hashlib.md5(b'/object').hexdigest()
        data = bytearray(file.read_bytes())
        start, end = struct.unpack_from('@HH', data, 54)
        replacement = {'incomplete': b'HTTP/1.1 200 OK\r\nX: ',
                       'hints': b'HTTP/1.1 103 Early Hints\r\n\r\n',
                       'bad_length': b'HTTP/1.1 200 OK\r\nContent-Length: bad\r\n\r\n'}[corrupt]
        assert len(replacement) <= end - start
        data[start:end] = replacement + b'x' * (end - start - len(replacement))
        file.write_bytes(data)
        with server() as n:
            for cache in ['MISS', 'HIT']:
                code, h, body = n.request('/object')
                assert (code, h['x-cache'], body) == (200, cache, b'fresh response')
        assert len(records) == 2
    assert f'cache file "{file}" contains invalid header' in (tmp_path / 'error.log').read_text()
