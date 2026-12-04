import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('buffering', ['on', 'off'])
@pytest.mark.parametrize('value', ['NO', 'YES', 'xx', 'nx', 'xxx', 'yxx', 'yex', 'yesx', ''])
def test_upstream_buffering_control_values(tmp_path, buffering, value):
    with origin(lambda *a: response(b'controlled', headers=[('X-Accel-Buffering', value)])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffering {buffering};
            proxy_pass_header X-Accel-Buffering; }} }}''') as n:
            status, headers, body = n.request('/')
            assert (status, headers['x-accel-buffering'], body) == (200, value, b'controlled')
        assert len(records) == 1


@pytest.mark.parametrize('ignore,policy,vary,cached', [
    ('', '', ['X-One', 'X-Two'], True),
    ('', '', ['X-One', 'X-Two', 'X-Three'], True),
    ('', '', ['X-' + 'a' * 65, 'X-' + 'b' * 65], False),
    ('Vary', '', ['X-' + 'a' * 65, 'X-' + 'b' * 65], True),
    ('', 'no-store', ['X-One', 'X-Two'], False),
    ('Vary', '', ['*'], True),
])
def test_combined_vary_cache_rules(tmp_path, ignore, policy, vary, cached):
    headers = [('Vary', v) for v in vary]
    if policy:
        headers.append(('Cache-Control', policy))
    with origin(lambda *a: response(b'combined', headers=headers)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_cache zone; proxy_cache_key $uri; proxy_cache_valid 10m;
            {'proxy_ignore_headers ' + ignore + ';' if ignore else ''}
            add_header X-Cache $upstream_cache_status; }} }}''',
                   http=f'proxy_cache_path {tmp_path}/cache keys_zone=zone:1m;') as n:
            status, h, body = n.request('/')
            assert (status, h['x-cache'], body) == (200, 'MISS', b'combined')
            status, h, body = n.request('/')
            assert (status, h['x-cache'], body) == (200, 'HIT' if cached else 'MISS', b'combined')
        assert len(records) == (1 if cached else 2)


def test_ignored_accel_buffering_and_charset(tmp_path):
    headers = [('X-Accel-Buffering', 'no'), ('X-Accel-Charset', 'utf-8'),
               ('Content-Type', 'text/plain')]
    with origin(lambda *a: response(b'ignored', headers=headers)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffering on;
            proxy_ignore_headers X-Accel-Buffering X-Accel-Charset;
            proxy_pass_header X-Accel-Buffering; proxy_pass_header X-Accel-Charset; }} }}''') as n:
            status, h, body = n.request('/')
            assert (status, h['content-type'], h['x-accel-buffering'], h['x-accel-charset'], body) == (
                200, 'text/plain', 'no', 'utf-8', b'ignored')
        assert len(records) == 1
