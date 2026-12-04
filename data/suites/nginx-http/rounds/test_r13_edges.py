import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('target,expected', [
    (b'/%/0', None), (b'/%:0', None), (b'/%0/', None), (b'/%0:', None),
    (b'/a/.%01', b'/a/.\x01'), (b'/a/%01%01', b'/a/\x01\x01'),
])
def test_percent_decoding_lower_character_boundaries(tmp_path, target, expected):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      return 200 "$uri"; }''') as n:
        code, _, body = n.raw(b'GET ' + target + b' HTTP/1.0\r\n\r\n')
        if expected is None:
            assert code == 400
            assert b'<title>400 Bad Request</title>' in body
        else:
            assert (code, body) == (200, expected)


@pytest.mark.parametrize('root', ['@ROOT@/', ''])
def test_root_with_trailing_slash_or_empty_value_uses_prefix(tmp_path, root):
    (tmp_path / 'file').write_bytes(b'prefix file')
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; root "' + root + '"; }') as n:
        assert n.request('/file')[::2] == (200, b'prefix file')


def test_unknown_header_variable_scans_multiple_list_parts(tmp_path):
    fields = b''.join(f'X-Padding-{i}: v{i}\r\n'.encode() for i in range(45))
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      return 200 "$http_x_padding_44|$http_x_repeated|[$http_x_absent]"; }''') as n:
        wire = (b'GET / HTTP/1.1\r\nHost: x\r\nX-Repeated: first\r\n' + fields
                + b'X-Repeated: second\r\nConnection: close\r\n\r\n')
        assert n.raw(wire)[::2] == (200, b'v44|first, second|[]')


@pytest.mark.parametrize('value', ['0o', 'n0', '0es', 'y0s', 'ye0', 'yes', 'No'])
def test_accel_buffering_ascii_lower_bound_controls_cache(tmp_path, value):
    with origin(lambda *a: response(b'body', headers=[('X-Accel-Buffering', value)])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffering off;
            proxy_cache z; proxy_cache_key $uri; proxy_cache_valid 10m;
            add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            for expected in ['MISS', 'HIT' if value == 'yes' else 'MISS']:
                code, headers, body = n.request('/object')
                assert (code, headers['x-cache'], body) == (200, expected, b'body')
        assert len(records) == (1 if value == 'yes' else 2)


def test_header_port_rejects_character_below_zero(tmp_path):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; return 200 wrong; }') as n:
        code, _, body = n.request('/', headers={'Host': 'example.test:/'})
        assert code == 400
        assert b'<title>400 Bad Request</title>' in body
