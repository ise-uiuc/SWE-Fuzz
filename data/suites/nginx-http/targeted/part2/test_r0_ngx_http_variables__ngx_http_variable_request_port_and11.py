"""Exercise HTTP variables through a running nginx and real HTTP requests."""

import resource
from pathlib import Path

import pytest

from test_r1_http import Nginx
from test_r13_memory import limited


def test_request_port_validation(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      return 200 "[$request_port]"; }''') as n:
        for host, expected in [('example.test:0', b'[]'),
                               ('example.test:65535', b'[65535]')]:
            assert n.request('/', headers={'Host': host})[::2] == (200, expected)
        for host in ('example.test:65536', 'example.test:99999'):
            assert n.request('/', headers={'Host': host})[0] == 400


def test_request_body_file_after_body_read(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_body_early_read 1;
      client_body_in_file_only off;
      return 200 "[$request_body_file]"; }''') as n:
        code, _, body = n.request('/', method='POST', body=b'body on disk or in memory')
        assert code == 200
        assert body == b'[]'


def test_request_body_file_before_body_read(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      return 200 "[$request_body_file]"; }''') as n:
        assert n.request('/')[::2] == (200, b'[]')


def test_remote_user_allocation_failure(tmp_path):
    size = 15 * 1024 * 1024
    with limited(Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_header_buffer_size 16m; large_client_header_buffers 2 16m;
      location = /user { return 200 "[$remote_user]"; }
      location = /health { return 200 healthy; }
    }'''), megabytes=32) as n:
        wire = (b'GET /user HTTP/1.1\r\nHost: x\r\nConnection: close\r\n'
                b'Authorization: Basic ' + b'YWFh' * (size // 4) + b'\r\n\r\n')
        assert n.raw(wire)[::2] == (200, b'[]')
        assert n.request('/health')[::2] == (200, b'healthy')
    assert f'malloc({size // 4 * 3 + 1}) failed (12: Cannot allocate memory)' in (
        tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('variable', ['document_root', 'realpath_root'])
def test_relative_root_full_name_allocation_failure(tmp_path, variable):
    size = 8 * 1024 * 1024
    with limited(Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_header_buffer_size 16m; large_client_header_buffers 2 16m;
      location = /root { root $http_x_root; return 200 "[$''' + variable + ''']"; }
      location = /health { return 200 healthy; }
    }'''), megabytes=36) as n:
        wire = (b'GET /root HTTP/1.1\r\nHost: x\r\nConnection: close\r\n'
                b'X-Root: ' + b'x' * size + b'\r\n\r\n')
        code, _, body = n.raw(wire)
        assert (code, body) == (200, b'[]')
        assert n.request('/health')[::2] == (200, b'healthy')
    allocation = size + len(str(tmp_path)) + 2 + (variable == 'realpath_root')
    assert f'malloc({allocation}) failed (12: Cannot allocate memory)' in (
        tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('variable,pool_size', [
    (variable, pool_size)
    for variable in ('bytes_sent', 'body_bytes_sent', 'status', 'realpath_root',
                     'sent_http_keep_alive', 'request_length',
                     'sent_http_content_length', 'sent_http_last_modified')
    for pool_size in range(1024, 3073 if variable == 'bytes_sent' else 1537, 16)
])
def test_ssi_variable_under_process_memory_limit(tmp_path, variable, pool_size):
    directive = '<!--# echo var="' + variable + '" encoding="none" -->'
    (tmp_path / 'page.shtml').write_text('BEGIN' + directive * 2000 + 'END')
    subrequest = variable in ('sent_http_content_length', 'sent_http_last_modified')
    (tmp_path / 'main.shtml').write_text('MAIN<!--# include virtual="/page.shtml" -->END')
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      request_pool_size ''' + str(pool_size) + ''';
      root @ROOT@; keepalive_timeout 60 60;
      ssi on; ssi_last_modified on; default_type text/html;
      location = /health { return 200 healthy; }
    }''') as n:
        # Cap just this running process, leaving Python and the host unaffected.
        old_limit = resource.prlimit(n.proc.pid, resource.RLIMIT_AS)
        pages = int(Path(f'/proc/{n.proc.pid}/statm').read_text().split()[0])
        resource.prlimit(n.proc.pid, resource.RLIMIT_AS,
                         (pages * resource.getpagesize(), old_limit[1]))
        try:
            with n.connect() as client:
                target = b'/main.shtml' if subrequest else b'/page.shtml'
                client.sendall(b'GET ' + target + b' HTTP/1.1\r\nHost: example.test:80\r\n\r\n')
                received = bytearray()
                while True:
                    part = client.recv(65536)
                    if not part:
                        break
                    received.extend(part)
                assert not received or received.startswith(b'HTTP/1.1 200 OK\r\n')
        finally:
            resource.prlimit(n.proc.pid, resource.RLIMIT_AS, old_limit)
        assert n.request('/health')[::2] == (200, b'healthy')
    assert f'posix_memalign(16, {pool_size}) failed (12: Cannot allocate memory)' in (
        tmp_path / 'error.log').read_text()


def test_request_port_after_pool_padding(tmp_path):
    # A 100 Continue response provides a synchronization point after nginx has
    # created the request pool, before the body triggers the rewrite handler.
    fillers = 'set $fill "x$http_x_fill";\n' * 64
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      request_pool_size 256k; client_header_buffer_size 16k;
      client_body_early_read 1;
      location = /port { ''' + fillers + '''
        set $tail "$http_x_tail!";
        return 200 "[$request_port]";
      }
      location = /health { return 200 healthy; }
    }''') as n:
        old_limit = resource.prlimit(n.proc.pid, resource.RLIMIT_AS)
        outcomes = set()
        def padded_request(width, tail):
            with n.connect() as client:
                client.sendall(b'POST /port HTTP/1.1\r\nHost: example.test:80\r\n'
                               b'Expect: 100-continue\r\nContent-Length: 1\r\n'
                               b'Connection: close\r\nX-Fill: ' + b'x' * width +
                               b'\r\nX-Tail: ' + b't' * tail + b'\r\n\r\n')
                interim = bytearray()
                while not interim.endswith(b'\r\n\r\n'):
                    part = client.recv(1)
                    assert part
                    interim.extend(part)
                assert interim == b'HTTP/1.1 100 Continue\r\n\r\n'
                pages = int(Path(f'/proc/{n.proc.pid}/statm').read_text().split()[0])
                resource.prlimit(n.proc.pid, resource.RLIMIT_AS,
                                 (pages * resource.getpagesize(), old_limit[1]))
                try:
                    client.sendall(b'b')
                    result = bytearray()
                    while True:
                        part = client.recv(65536)
                        if not part:
                            break
                        result.extend(part)
                    if result:
                        assert result.startswith((b'HTTP/1.1 200 OK\r\n',
                                                  b'HTTP/1.1 500 Internal Server Error\r\n'))
                        outcomes.add(bytes(result).split(b'\r\n', 1)[0])
                    return bytes(result)
                finally:
                    resource.prlimit(n.proc.pid, resource.RLIMIT_AS, old_limit)

        successful = []
        for width in range(3990, 4070):
            if padded_request(width, 0).endswith(b'[80]'):
                successful.append(width)
        assert successful
        width = max(successful)
        for tail in range(1024):
            padded_request(width, tail)
        assert b'HTTP/1.1 200 OK' in outcomes
        assert n.request('/health')[::2] == (200, b'healthy')
    assert 'posix_memalign(16, 262144) failed (12: Cannot allocate memory)' in (
        tmp_path / 'error.log').read_text()
