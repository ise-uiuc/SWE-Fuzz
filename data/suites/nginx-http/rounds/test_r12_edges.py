import gzip
import subprocess

import pytest

from test_r1_http import Nginx
from test_r1_h2 import H2
from test_r1_upstream import origin, response


@pytest.mark.parametrize('version', [b'01.0', b'01.1', b'001.1'])
def test_http_major_version_rejects_leading_zeroes(tmp_path, version):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      return 200 "$server_protocol"; }''') as n:
        code, _, body = n.raw(b'GET / HTTP/' + version + b'\r\nHost: x\r\nConnection: close\r\n\r\n')
        assert code == 400
        assert b'<title>400 Bad Request</title>' in body


@pytest.mark.parametrize('priority', ['*', 'z9_a-b.c*;p=1', 'u=1;   ', 'u=1; p', 'u=1; p=1'])
def test_priority_parameter_spaces_and_key_boundaries(tmp_path, priority):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; http2 on;
      return 200 "$http_priority"; }''') as n:
        c = H2(n)
        try:
            headers, body = c.request(fields=[('priority', priority)])
            assert (headers[':status'], body) == ('200', priority.encode())
        finally:
            c.close()


@pytest.mark.parametrize('encoding', ['gzip;q=0,br', 'gzip;q=1,br', 'gzip;q=0.1,br', 'gzip;q=0.1 br'])
def test_gzip_quantity_delimiters_after_single_fraction_digit(tmp_path, encoding):
    payload = b'compress this response ' * 100
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      gzip on; gzip_min_length 1; gzip_types text/plain;
      return 200 "''' + payload.decode() + '''"; }''') as n:
        code, headers, body = n.request('/', headers={'Accept-Encoding': encoding})
        compressed = encoding != 'gzip;q=0,br'
        assert (code, headers.get('content-encoding')) == (200, 'gzip' if compressed else None)
        assert (gzip.decompress(body) if compressed else body) == payload


@pytest.mark.parametrize('directive,message', [
    ('upstream peers { server 127.0.0.1:80 route=; }', 'route is empty'),
    ('upstream peers { server 127.0.0.1:80 route=' + 'x' * 33 + '; }', 'route is longer than 32'),
    ('upstream peers { zone peers 64k; server 127.0.0.1 service=http resolve; }',
     'service upstream "127.0.0.1" requires domain name'),
    ('proxy_cache_path @ROOT@/cache keys_zone=z:1m; proxy_cache_path @ROOT@/second keys_zone=z:1m;',
     'duplicate zone "z"'),
])
def test_upstream_route_service_and_cache_zone_validation(tmp_path, directive, message):
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; }',
              http=directive.replace('@ROOT@', str(tmp_path)))
    result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert result.returncode == 1
    assert message.encode() in result.stderr
    assert b'test failed' in result.stderr


@pytest.mark.parametrize('root', ['${document_root}', '${realpath_root}'])
@pytest.mark.parametrize('directive', ['root', 'alias'])
def test_braced_root_variables_cannot_reference_themselves(tmp_path, root, directive):
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; location / { '
              + directive + ' "' + root + '/child"; } }')
    result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert result.returncode == 1
    variable = root[2:-1]
    assert f'the ${variable} variable cannot be used in the "{directive}" directive'.encode() in result.stderr


@pytest.mark.parametrize('body_size', [128, 129, 256])
def test_chunk_coalescing_crosses_small_chunk_threshold(tmp_path, body_size):
    payload = b'A' + b'B' * body_size + b'final'
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_body_early_read 1; client_max_body_size 0;
      return 200 "$request_body"; }''') as n:
        chunks = b'1\r\nA\r\n' + f'{body_size:x}\r\n'.encode() + b'B' * body_size + b'\r\n5\r\nfinal\r\n0\r\n\r\n'
        assert n.raw(b'POST / HTTP/1.1\r\nHost: x\r\nConnection: close\r\nTransfer-Encoding: chunked\r\n\r\n' + chunks)[::2] == (200, payload)


@pytest.mark.parametrize('buffering', ['on', 'off'])
def test_cache_context_survives_upstream_protocol_upgrade(tmp_path, buffering):
    with origin(lambda *a: b'HTTP/1.1 101 Switching Protocols\r\nUpgrade: echo\r\nConnection: upgrade\r\n\r\n') as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m; proxy_buffering {buffering};
            proxy_set_header Upgrade $http_upgrade; proxy_set_header Connection upgrade; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            with n.connect() as sock:
                sock.sendall(b'GET / HTTP/1.1\r\nHost: x\r\nUpgrade: echo\r\nConnection: upgrade\r\n\r\n')
                with sock.makefile('rb') as reader:
                    assert reader.readline() == b'HTTP/1.1 101 Switching Protocols\r\n'
                    fields = {}
                    while True:
                        line = reader.readline()
                        assert line
                        if line == b'\r\n':
                            break
                        key, value = line.rstrip(b'\r\n').split(b': ', 1)
                        fields[key.lower()] = value
                    assert fields[b'upgrade'] == b'echo'
                    assert fields[b'connection'] == b'upgrade'
                    sock.sendall(b'abcd')
                    assert reader.read(4) == b'ABCD'
        assert len(records) == 1
    assert list((tmp_path / 'cache').iterdir()) == []


@pytest.mark.parametrize('names', [
    ('*.one.test', '*.two.test'),
    ('one.*', 'two.*'),
    ('~^one[.]test$', '~^two[.]test$'),
    ('*.one.test', 'two.*'),
])
def test_ipv6_virtual_host_tables_with_only_wildcard_or_regex_names(tmp_path, names):
    first, second = names
    n = Nginx(tmp_path, f'''server {{ listen [::1]:@PORT@; server_name {first}; }}
      server {{ listen [::1]:@PORT@; server_name {second}; }}''')
    result = subprocess.run(n.args + ['-T'], capture_output=True, timeout=10)
    assert result.returncode == 0
    assert b'test is successful' in result.stderr
    assert n.conf.read_bytes() in result.stdout
