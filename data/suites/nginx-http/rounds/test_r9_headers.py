import gzip

import pytest

from test_r1_http import Nginx
from test_r1_h2 import H2
from test_r1_upstream import origin, response


@pytest.mark.parametrize('h2', [False, True])
def test_long_header_name_exceeds_parser_lowercase_ring(tmp_path, h2):
    key = 'X-' + 'AbCd' * 16
    variable = '$http_' + key.lower().replace('-', '_')
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; http2 on; return 200 "[' + variable + ']"; }') as n:
        if h2:
            c = H2(n)
            try:
                headers, body = c.request(fields=[(key.lower(), 'value')])
                assert (headers[':status'], body) == ('200', b'[value]')
            finally:
                c.close()
        else:
            assert n.request('/', headers={key: 'value'})[::2] == (200, b'[value]')


@pytest.mark.parametrize('headers,ignore', [
    ([('Cache-Control', 'max-age=600'), ('Cache-Control', 'stale-if-error=30')], ''),
    ([('X-Accel-Expires', '600'), ('Cache-Control', 'private, stale-while-revalidate=30')], ''),
    ([('Cache-Control', 'private')], 'Cache-Control'),
    ([('Expires', 'Thu, 01 Jan 1970 00:00:01 GMT')], 'Expires'),
    ([('Expires', 'Thu, 01 Jan 2037 00:00:00 GMT'), ('Expires', 'Thu, 01 Jan 1970 00:00:01 GMT')], ''),
    ([('Vary', '*')], 'Vary'),
])
def test_cache_header_precedence_ignoring_and_duplicate_expires(tmp_path, headers, ignore):
    with origin(lambda *a: response(b'cacheable', headers=headers)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m;
            {'proxy_ignore_headers ' + ignore + ';' if ignore else ''}
            add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            for cache in ['MISS', 'HIT']:
                code, h, body = n.request('/object')
                assert (code, h['x-cache'], body) == (200, cache, b'cacheable')
                if headers[0][0] == 'Expires':
                    assert h['expires'] == headers[0][1]
        assert len(records) == 1
    if len(headers) == 2 and headers[1][0] == 'Expires':
        assert 'upstream sent duplicate header line: "Expires: Thu, 01 Jan 1970 00:00:01 GMT"' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('seconds', ['9223372036854775806', '9223372036854775807',
    '9223372036854775808', '92233720368547758090', '600;', '600,', '600 ', '600/'])
def test_cache_max_age_integer_saturation_and_delimiters(tmp_path, seconds):
    cacheable = seconds != '600/'
    with origin(lambda *a: response(b'delta', headers=[('Cache-Control', 'max-age=' + seconds)])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m;
            add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            for cache in ['MISS', 'HIT' if cacheable else 'MISS']:
                code, h, body = n.request('/object')
                assert (code, h['x-cache'], body) == (200, cache, b'delta')
        assert len(records) == (1 if cacheable else 2)


@pytest.mark.parametrize('agent,connection', [('MSIE 6', 'keep-alive'),
    ('Safari/1 Linux', 'keep-alive'), ('Safari/1 Mac OS X', 'close')])
def test_short_msie_and_safari_platform_detection(tmp_path, agent, connection):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      keepalive_disable safari; location / { return 200 browser; } }''') as n:
        code, h, body = n.request('/', headers={'User-Agent': agent})
        assert (code, h['connection'], body) == (200, connection, b'browser')


def test_duplicate_user_agent_values_are_linked(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      lingering_close off; return 200 "$http_user_agent"; }''') as n:
        code, _, body = n.raw(b'GET / HTTP/1.0\r\nUser-Agent: first\r\nUser-Agent: second\r\n\r\n')
        assert (code, body) == (200, b'first, second')


@pytest.mark.parametrize('encoding,compressed', [('gzip;q=1,br', True),
    ('gzip;q=0./', False), ('gzip;q=0.01/', False), ('gzip;q=0.01:', False)])
def test_gzip_fraction_character_and_comma_boundaries(tmp_path, encoding, compressed):
    payload = b'compressible response ' * 128
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      gzip on; gzip_min_length 1; gzip_types text/plain;
      return 200 "''' + payload.decode() + '''"; }''') as n:
        code, h, body = n.request('/', headers={'Accept-Encoding': encoding})
        assert (code, h.get('content-encoding')) == (200, 'gzip' if compressed else None)
        assert (gzip.decompress(body) if compressed else body) == payload
