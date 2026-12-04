import subprocess

import pytest

from test_r1_http import Nginx
from test_r1_h2 import H2


@pytest.mark.parametrize('options,warnings', [
    (('', 'proxy_protocol'), 0),
    (('bind', 'proxy_protocol'), 1),
    (('proxy_protocol', ''), 0),
    (('proxy_protocol', 'bind'), 1),
    (('http2', 'proxy_protocol'), 1),
    (('', 'proxy_protocol', 'proxy_protocol'), 1),
    (('proxy_protocol', '', ''), 0),
    (('proxy_protocol', '', 'proxy_protocol'), 1),
    (('', 'proxy_protocol', 'bind proxy_protocol'), 1),
    (('proxy_protocol', 'proxy_protocol', ''), 1),
    (('', '', 'proxy_protocol'), 0),
])
def test_listen_protocol_options_merge(tmp_path, options, warnings):
    servers = '\n'.join(
        f'server {{ listen 127.0.0.1:@PORT@ {opt}; server_name s{i}.test; }}'
        for i, opt in enumerate(options))
    n = Nginx(tmp_path, servers)
    r = subprocess.run(n.args + ['-T'], capture_output=True, timeout=10)
    assert r.returncode == 0
    assert b'test is successful' in r.stderr
    assert r.stderr.count(b'protocol options redefined') == warnings
    assert n.conf.read_bytes() in r.stdout


@pytest.mark.parametrize('listen', [
    '127.0.0.1:@PORT@ default',
    '127.0.0.1:@PORT@ so_keepalive=on',
    '127.0.0.1:@PORT@ so_keepalive=off',
    '127.0.0.1:@PORT@ so_keepalive=10',
    '127.0.0.1:@PORT@ so_keepalive=:2',
    '127.0.0.1:@PORT@ so_keepalive=::3',
    '127.0.0.1:@PORT@ so_keepalive=10:',
    '127.0.0.1:@PORT@ so_keepalive=10:2:',
    '127.0.0.1:@PORT@ fastopen=4 reuseport',
    '[::1]:@PORT@ ipv6only=off',
    'localhost:@PORT@',
    '127.0.0.1:@PORT@ accept_filter=dataready',
])
def test_valid_listen_options(tmp_path, listen):
    n = Nginx(tmp_path, f'server {{ listen {listen}; return 200 ready; }}')
    r = subprocess.run(n.args + ['-T'], capture_output=True, timeout=10)
    assert r.returncode == 0
    assert b'test is successful' in r.stderr
    assert n.conf.read_bytes() in r.stdout
    if 'accept_filter=' in listen:
        assert b'accept filters "accept_filter=dataready" are not supported on this platform, ignored' in r.stderr


def test_server_without_explicit_listen(tmp_path):
    n = Nginx(tmp_path, 'server { server_name implicit.test; return 200 implicit; }')
    r = subprocess.run(n.args + ['-T'], capture_output=True, timeout=10)
    assert r.returncode == 0
    assert b'test is successful' in r.stderr
    assert b'server_name implicit.test;' in r.stdout


@pytest.mark.parametrize('method', [
    'GEX', 'PUX', 'POSX', 'COPX', 'MOVX', 'LOCX', 'HEAR', 'MKCOX',
    'PATCX', 'TRACX', 'DELEXE', 'UNLOXX', 'OPTIOXX', 'CONNECX',
    'PROPFINX', 'PROPPATCX', '_', '-', 'XX_XX-XX',
])
def test_unknown_uppercase_methods_preserved(tmp_path, method):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; return 200 "$request_method"; }') as n:
        assert n.raw(f'{method} / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n'.encode())[::2] == (200, method.encode())


@pytest.mark.parametrize('value', [
    'aaaaaaaaaaBB', 'a' * 64, 'a' * 11, 'a' * 13, '~' * 32,
    bytes(range(128, 256)).decode('latin1'),
])
def test_hpack_response_huffman_boundaries(tmp_path, value):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; http2 on; '
               'add_header X-Encoded $http_x_input; return 200 encoded; }') as n:
        c = H2(n)
        try:
            h, body = c.request(fields=[('x-input', value.encode('latin1'))])
            assert (h[':status'], h['x-encoded'], body) == ('200', value, b'encoded')
        finally:
            c.close()
