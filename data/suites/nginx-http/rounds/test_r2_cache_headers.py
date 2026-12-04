import http.client

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('name,normalized', [
    ('Accept-Charset', True), ('Accept-Encoding', True),
    ('Accept-Language', True), ('X-Flavor', False),
])
def test_cache_vary_duplicate_headers_and_normalization(tmp_path, name, normalized):
    with origin(lambda *a: response(b'variant', headers=[('Vary', name + ', X-Absent, ')])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache zone;
            proxy_cache_key $uri; proxy_cache_valid 10m;
            add_header X-Cache $upstream_cache_status; }} }}''',
                   http=f'proxy_cache_path {tmp_path}/cache keys_zone=zone:1m;') as n:
            def request(fields):
                # Put the Vary field in a later list part, beyond the first 20 entries.
                headers = ''.join(f'X-Fill-{i}: ignored\r\n' for i in range(45))
                headers += ''.join(f'{name}: {value}\r\n' for value in fields)
                status, h, body = n.raw(('GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n' + headers + '\r\n').encode())
                assert (status, body) == (200, b'variant')
                return h['x-cache']
            assert request(['one', 'two']) == 'MISS'
            assert request(['one', 'two']) == 'HIT'
            assert request(['one,two']) == 'HIT'
            assert request([' , one,  two , ']) == ('HIT' if normalized else 'MISS')
            assert request([' , one,  two , ']) == 'HIT'
            assert request([' , , ']) == 'MISS'
            assert request([' , , ']) == 'HIT'
        assert len(records) == (2 if normalized else 3)


@pytest.mark.parametrize('status,policy,cached', [
    (401, '', True), (403, '', True), (404, '', True), (500, '', True),
    (401, 'Cache-Control: no-cache\r\n', False),
    (404, 'Expires: Thu, 01 Jan 1970 00:00:01 GMT\r\n', False),
])
def test_intercepted_errors_and_negative_cache(tmp_path, status, policy, cached):
    wire = (f'HTTP/1.1 {status} Error\r\n{policy}'
            'WWW-Authenticate: Basic realm="first"\r\n'
            'WWW-Authenticate: Bearer realm="second"\r\n'
            'Content-Length: 6\r\nConnection: close\r\n\r\norigin').encode()
    with origin(lambda *a: wire) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          add_header X-Cache $upstream_cache_status always;
          error_page 402 /unrelated; error_page {status} = /repaired;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_intercept_errors on;
            proxy_cache zone; proxy_cache_key $uri; proxy_cache_valid any 10m; }}
          location = /unrelated {{ return 200 unrelated; }}
          location = /repaired {{ return 200 repaired; }} }}''',
                   http=f'proxy_cache_path {tmp_path}/cache keys_zone=zone:1m;') as n:
            c = http.client.HTTPConnection('127.0.0.1', n.port, timeout=5)
            try:
                c.request('GET', '/')
                r = c.getresponse()
                assert (r.status, r.getheader('X-Cache'), r.read()) == (200, 'MISS', b'repaired')
                if status == 401:
                    assert [v for k, v in r.getheaders() if k.lower() == 'www-authenticate'] == [
                        'Basic realm="first"', 'Bearer realm="second"']
            finally:
                c.close()
            status_out, h, body = n.request('/')
            assert (status_out, h['x-cache'], body) == (200, 'HIT' if cached else 'MISS', b'repaired')
        assert len(records) == (1 if cached else 2)


@pytest.mark.parametrize('error_pages', ['', 'error_page 404 /repair;'])
def test_interception_without_matching_error_page(tmp_path, error_pages):
    with origin(lambda *a: response(b'unmatched', 503)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; {error_pages}
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_intercept_errors on; }}
          location = /repair {{ return 200 repaired; }} }}''') as n:
            assert n.request('/')[::2] == (503, b'unmatched')
        assert len(records) == 1


def test_implicit_named_upstream_and_header_rule_inheritance(tmp_path):
    headers = [('X-Hidden', 'hidden'), ('X-Visible', 'visible'), ('X-Accel-Buffering', 'yes')]
    with origin(lambda *a: response(b'implicit', headers=headers)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          proxy_hide_header X-Hidden; proxy_hide_header X-Hidden;
          proxy_pass_header X-Visible; proxy_pass_header X-Visible;
          location / {{ proxy_pass http://localhost:{up}; }}
          location /override {{ proxy_pass http://localhost:{up};
            proxy_pass_header X-Hidden; proxy_pass_header X-Accel-Buffering; }} }}''') as n:
            status, h, body = n.request('/')
            assert (status, body, h['x-visible']) == (200, b'implicit', 'visible')
            assert 'x-hidden' not in h and 'x-accel-buffering' not in h
            status, h, body = n.request('/override')
            assert (status, body, h['x-hidden'], h['x-accel-buffering']) == (200, b'implicit', 'hidden', 'yes')
        assert len(records) == 2
