import contextlib
import functools
import hashlib
import http.client
import resource
import subprocess
from unittest.mock import patch

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r2_backends import read_http, service


BUFFER = 256 * 1024 * 1024


def cap_address_space(megabytes=128):
    # A per-process limit makes oversized user-configured buffers fail without
    # consuming the machine's memory or depending on its available RAM.
    resource.setrlimit(resource.RLIMIT_AS, (megabytes * 1024 * 1024,) * 2)


@contextlib.contextmanager
def limited(n, megabytes=128):
    popen = subprocess.Popen

    def start(*args, **kwargs):
        return popen(*args, preexec_fn=functools.partial(cap_address_space, megabytes), **kwargs)

    with patch('test_r1_http.subprocess.Popen', start):
        n.__enter__()
    try:
        yield n
    finally:
        n.__exit__(None, None, None)


@pytest.mark.parametrize('kind', ['pool', 'initial_header', 'large_uri', 'large_header'])
def test_oversized_request_allocations_close_connection(tmp_path, kind):
    setting = {
        'pool': 'request_pool_size 256m;',
        'initial_header': 'client_header_buffer_size 256m; large_client_header_buffers 2 256m;',
        'large_uri': 'client_header_buffer_size 128; large_client_header_buffers 2 256m;',
        'large_header': 'client_header_buffer_size 128; large_client_header_buffers 2 256m;',
    }[kind]
    with limited(Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; '
                       + setting + ' return 200 unexpected; }')) as n:
        with n.connect() as client:
            if kind == 'large_uri':
                wire = b'GET /' + b'x' * 123
            elif kind == 'large_header':
                prefix = b'GET / HTTP/1.1\r\nHost: x\r\nX-Large: '
                wire = prefix + b'x' * (128 - len(prefix))
            elif kind == 'pool':
                wire = b'GET /'
            else:
                wire = b'G'
            if wire:
                client.sendall(wire)
            if kind == 'initial_header':
                with pytest.raises(ConnectionResetError, match='Connection reset by peer'):
                    client.recv(1)
            else:
                assert client.recv(1) == b''
    log = (tmp_path / 'error.log').read_text()
    allocation = f'posix_memalign(16, {BUFFER})' if kind == 'pool' else f'malloc({BUFFER})'
    assert allocation + ' failed (12: Cannot allocate memory)' in log


@pytest.mark.parametrize('chunked', [False, True])
def test_oversized_body_buffer_returns_500_before_reading_payload(tmp_path, chunked):
    with limited(Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_max_body_size 0; client_body_buffer_size 256m;
      client_body_early_read 1; lingering_close off;
      return 200 "$request_body"; }''')) as n:
        field = b'Transfer-Encoding: chunked' if chunked else f'Content-Length: {BUFFER}'.encode()
        code, _, body = n.raw(b'POST / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n' + field + b'\r\n\r\n')
        assert code == 500
        assert b'<title>500 Internal Server Error</title>' in body
    assert f'malloc({BUFFER}) failed (12: Cannot allocate memory)' in (tmp_path / 'error.log').read_text()


def test_upgrade_second_large_buffer_allocation_fails_after_101(tmp_path):
    requests = []

    def handle(conn):
        reader, line, headers, body = read_http(conn)
        requests.append(line)
        conn.sendall(b'HTTP/1.1 101 Switching Protocols\r\nUpgrade: echo\r\n'
                     b'Connection: upgrade\r\n\r\n')
        assert reader.read(1) == b''
        reader.close()

    with service(handle) as up:
        with limited(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          access_log @ROOT@/status.log outcome;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffer_size 256m;
            proxy_buffers 2 256m; proxy_busy_buffers_size 256m;
            proxy_set_header Upgrade $http_upgrade; proxy_set_header Connection upgrade; }} }}''',
          http="log_format outcome '$status';"), megabytes=384) as n:
            with n.connect() as client:
                client.sendall(b'GET / HTTP/1.1\r\nHost: x\r\nUpgrade: echo\r\nConnection: upgrade\r\n\r\n')
                with client.makefile('rb') as reader:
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
                    assert reader.read() == b''
        assert requests == [b'GET / HTTP/1.1\r\n']
    assert (tmp_path / 'status.log').read_text() == '101\n'
    assert f'malloc({BUFFER}) failed (12: Cannot allocate memory)' in (tmp_path / 'error.log').read_text()


def test_oversized_upstream_header_buffer_returns_500(tmp_path):
    with origin(lambda *a: response(b'origin')) as (up, records):
        with limited(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffer_size 256m;
            proxy_buffers 2 256m; proxy_busy_buffers_size 256m; }} }}''')) as n:
            code, _, body = n.request('/object')
            assert code == 500
            assert b'<title>500 Internal Server Error</title>' in body
        assert [r[1] for r in records] == ['/object']
    assert f'malloc({BUFFER}) failed (12: Cannot allocate memory)' in (tmp_path / 'error.log').read_text()


def test_oversized_cache_read_buffer_returns_500(tmp_path):
    with origin(lambda *a: response(b'cached')) as (up, records):
        def server(large=False):
            buffers = 'proxy_buffer_size 256m; proxy_buffers 2 256m; proxy_busy_buffers_size 256m;' if large else ''
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
                proxy_cache_key $uri; proxy_cache_valid 10m; {buffers} }} }}''',
              http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')
        with server() as n:
            assert n.request('/object')[::2] == (200, b'cached')
        with limited(server(True)) as n:
            code, _, body = n.request('/object')
            assert code == 500
            assert b'<title>500 Internal Server Error</title>' in body
        assert len(records) == 1
    file = tmp_path / 'cache' / hashlib.md5(b'/object').hexdigest()
    assert file.read_bytes().endswith(b'cached')
    assert f'malloc({BUFFER}) failed (12: Cannot allocate memory)' in (tmp_path / 'error.log').read_text()


def test_copy_filter_allocation_failure_runs_post_action(tmp_path):
    with (tmp_path / 'large').open('wb') as file:
        file.truncate(BUFFER)
    with limited(Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      root @ROOT@; sendfile off; output_buffers 1 256m;
      log_subrequest on; access_log @ROOT@/status.log outcome;
      location = /large { post_action /audit; }
      location = /audit { return 204; }
    }''', http="log_format outcome '$uri|$status';")) as n:
        # The write filter postpones the small header until the body arrives.
        # Failure to allocate the body buffer therefore closes before any bytes.
        with pytest.raises(http.client.RemoteDisconnected, match='Remote end closed connection without response'):
            n.request('/large')
    assert (tmp_path / 'status.log').read_text() == '/audit|204\n'
    assert f'malloc({BUFFER}) failed (12: Cannot allocate memory)' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('setting', [
    'variables_hash_max_size 134217728;',
    'types_hash_max_size 134217728;',
    'server_names_hash_max_size 134217728;',
    'proxy_headers_hash_max_size 134217728;',
])
def test_hash_workspace_allocation_failure_is_a_config_error(tmp_path, setting):
    n = Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; server_name one.test; }
      server { listen 127.0.0.1:@PORT@; server_name two.test; }''', http=setting)
    result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10,
                            preexec_fn=cap_address_space)
    assert result.returncode == 1
    assert f'malloc({BUFFER}) failed (12: Cannot allocate memory)'.encode() in result.stderr
    assert b'test failed' in result.stderr
