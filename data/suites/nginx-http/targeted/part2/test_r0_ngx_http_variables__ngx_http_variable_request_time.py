"""Exercise request-time variable allocation through HTTP and SSI."""

import resource
from pathlib import Path

import pytest

from test_r1_http import Nginx


@pytest.mark.parametrize("pool_size", range(1024, 2049, 16))
def test_request_time_ssi_under_address_space_limit(tmp_path, pool_size):
    (tmp_path / "page.shtml").write_text(
        'BEGIN' + '<!--# echo var="request_time" encoding="none" -->' * 2000 + 'END'
    )
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      request_pool_size ''' + str(pool_size) + ''';
      root @ROOT@; ssi on; default_type text/html;
      location = /health { return 200 healthy; }
    }''') as n:
        previous = resource.prlimit(n.proc.pid, resource.RLIMIT_AS)
        pages = int(Path(f"/proc/{n.proc.pid}/statm").read_text().split()[0])
        resource.prlimit(n.proc.pid, resource.RLIMIT_AS,
                         (pages * resource.getpagesize(), previous[1]))
        try:
            with n.connect() as client:
                client.sendall(b'GET /page.shtml HTTP/1.1\r\nHost: localhost\r\n'
                               b'Connection: close\r\n\r\n')
                received = bytearray()
                while True:
                    part = client.recv(65536)
                    if not part:
                        break
                    received.extend(part)
                assert not received or received.startswith(b'HTTP/1.1 200 OK\r\n')
                assert b'END' not in received
        finally:
            resource.prlimit(n.proc.pid, resource.RLIMIT_AS, previous)
        assert n.request('/health')[::2] == (200, b'healthy')
    assert f'posix_memalign(16, {pool_size}) failed (12: Cannot allocate memory)' in (
        tmp_path / 'error.log').read_text()
