import socket
import struct
import subprocess

import pytest

from test_r1_http import Nginx
from test_r4_disconnects import wait_log


@pytest.mark.parametrize('size', ['8k', '12k'])
def test_cache_zone_has_room_for_its_diagnostic_context(tmp_path, size):
    # The context needs a full slab page; the cache metadata already uses one.
    name = 'z' * 3800
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; }',
              http=f'proxy_cache_path {tmp_path}/cache keys_zone={name}:{size};')
    result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    if size == '8k':
        assert result.returncode == 1
        assert b'ngx_slab_alloc() failed: no memory' in result.stderr
        assert b'test failed' in result.stderr
    else:
        assert result.returncode == 0
        assert b'syntax is ok' in result.stderr
        assert b'test is successful' in result.stderr


@pytest.mark.parametrize('directive', ['limit_rate', 'limit_rate_after', 'proxy_limit_rate'])
def test_duplicate_complex_size_directive_is_a_configuration_error(tmp_path, directive):
    n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      {directive} 1k; {directive} $arg_rate; }}''')
    result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert result.returncode == 1
    assert f'"{directive}" directive is duplicate'.encode() in result.stderr
    assert b'test failed' in result.stderr


def test_aborted_large_header_logs_zero_body_bytes(tmp_path):
    expansion = '$padding' * 256
    n = Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@ sndbuf=4k;
      access_log @ROOT@/status.log result;
      add_header X-Padding "''' + expansion + '''";
      return 200 body;
    }''', http='map $uri $padding { default "' + 'x' * 2048 + '"; } '
               "map $body_bytes_sent $sent_body { default $body_bytes_sent; } "
               "log_format result '$uri|$status|$sent_body';")
    n.listener.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
    with n:
        with n.connect() as client:
            client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024)
            client.sendall(b'GET /big HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
            with client.makefile('rb') as reader:
                assert reader.readline() == b'HTTP/1.1 200 OK\r\n'
            client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
        wait_log(tmp_path / 'status.log', '/big|200|0\n')
    assert (tmp_path / 'status.log').read_text() == '/big|200|0\n'


@pytest.mark.parametrize('directive', ['set $ value;', 'map $uri $ { default value; }'])
def test_registered_variable_requires_a_nonempty_name(tmp_path, directive):
    setting = directive if directive.startswith('set') else ''
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; ' + setting + ' }',
              http=directive if directive.startswith('map') else '')
    result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert result.returncode == 1
    assert b'invalid variable name "$"' in result.stderr
    assert b'test failed' in result.stderr
