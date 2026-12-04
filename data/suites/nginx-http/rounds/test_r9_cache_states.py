import hashlib
import socket
import struct

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('target', ['/target', '@target', '/../unsafe'])
def test_cached_accel_redirect_reenters_request_processing(tmp_path, target):
    with origin(lambda *a: response(b'original', headers=[('X-Reserved', 'x' * 100)])) as (up, records):
        def server():
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location = /entry {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
                proxy_cache_key $uri; proxy_cache_valid 10m; }}
              location = /target {{ return 200 redirected; }}
              location @target {{ return 200 named; }} }}''',
                http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')
        with server() as n:
            assert n.request('/entry')[::2] == (200, b'original')
        file = tmp_path / 'cache' / hashlib.md5(b'/entry').hexdigest()
        data = bytearray(file.read_bytes())
        start, end = struct.unpack_from('@HH', data, 54)
        header = ('HTTP/1.1 200 OK\r\nX-Accel-Redirect: ' + target + '\r\n\r\n').encode()
        assert len(header) <= end - start
        data[start:end] = header + b'x' * (end - start - len(header))
        file.write_bytes(data)
        with server() as n:
            code, _, body = n.request('/entry')
            if target == '/../unsafe':
                assert code == 404
                assert b'<title>404 Not Found</title>' in body
            else:
                assert (code, body) == (200, b'named' if target[0] == '@' else b'redirected')
        assert len(records) == 1


@pytest.mark.parametrize('failure', ['no_resolver', 'no_port'])
def test_upstream_variable_lists_end_at_an_unused_redirect_state(tmp_path, failure):
    with origin(lambda *a: response(b'ignored', 503)) as (up, records):
        directive = ('proxy_pass http://$arg_target;' if failure == 'no_resolver'
                     else 'scgi_pass $arg_target;')
        fields = '$upstream_addr|$upstream_status|$upstream_response_length|$upstream_header_time|$upstream_connect_time|$upstream_response_time|$upstream_bytes_received|$upstream_bytes_sent'
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          access_log @ROOT@/states.log states;
          location = /entry {{ proxy_pass http://127.0.0.1:{up}; proxy_pass_request_headers off;
            proxy_intercept_errors on; error_page 503 = /fallback?target=$arg_target; }}
          location = /fallback {{ {directive} }} }}''',
          http="log_format states '" + fields + "';") as n:
            code, _, body = n.request('/entry?target=missing.test')
            assert code == (502 if failure == 'no_resolver' else 500)
            assert (b'<title>502 Bad Gateway</title>' if failure == 'no_resolver'
                    else b'<title>500 Internal Server Error</title>') in body
        assert len(records) == 1
    values = (tmp_path / 'states.log').read_text().strip('\n').split('|')
    assert values[0] == f'127.0.0.1:{up} : '
    assert values[1] == '503 : '
    assert values[2] == '0 : '
    # Milliseconds are clock-dependent, but the trailing empty group is exact.
    for value in values[3:6]:
        assert value.endswith(' : ')
        whole, fraction = value[:-3].split('.')
        assert whole.isdecimal() and len(fraction) == 3 and fraction.isdecimal()
    assert values[6] == f'{len(response(b"ignored", 503))} : '
    method, uri, headers, _ = records[0]
    sent = len(f'{method} {uri} HTTP/1.1\r\n'.encode()) + 2
    sent += sum(len(key.encode()) + len(value.encode()) + 4 for key, value in headers.items())
    assert values[7] == f'{sent} : '


def test_upstream_retry_variables_include_missing_header_and_connect_times(tmp_path):
    with socket.socket() as refused, origin(lambda *a: response(b'final')) as (up, records):
        refused.bind(('127.0.0.1', 0))
        first = refused.getsockname()[1]
        with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
          access_log @ROOT@/retry.log retry;
          location / { proxy_pass http://peers; } }''', http=f'''
          upstream peers {{ server 127.0.0.1:{first}; server 127.0.0.1:{up} backup; }}
          log_format retry '$upstream_addr|$upstream_status|$upstream_response_length|$upstream_header_time|$upstream_connect_time';
        ''') as n:
            assert n.request('/retry')[::2] == (200, b'final')
        assert len(records) == 1
    address, status, length, header_time, connect_time = (tmp_path / 'retry.log').read_text().strip().split('|')
    assert address == f'127.0.0.1:{first}, 127.0.0.1:{up}'
    assert status == '502, 200'
    assert length == '0, 5'
    for value in (header_time, connect_time):
        missing, successful = value.split(', ')
        assert missing == '-'
        whole, fraction = successful.split('.')
        assert whole.isdecimal() and len(fraction) == 3 and fraction.isdecimal()
