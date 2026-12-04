import http.client

import pytest

from test_r1_http import Nginx
from test_r13_memory import limited


@pytest.mark.parametrize('kind', ['uri', 'host', 'absolute_host'])
def test_parser_copy_allocation_failure_closes_request(tmp_path, kind):
    size = 15 * 1024 * 1024
    if kind == 'uri':
        wire = (b'GET /%41' + b'x' * (size - 4) + b' HTTP/1.1\r\n'
                b'Host: x\r\nConnection: close\r\n\r\n')
    elif kind == 'host':
        wire = (b'GET / HTTP/1.1\r\nHost: ' + b'A' * size +
                b'\r\nConnection: close\r\n\r\n')
    else:
        wire = (b'GET http://' + b'A' * size + b'/ HTTP/1.1\r\n'
                b'Host: x\r\nConnection: close\r\n\r\n')
    with limited(Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_header_buffer_size 16m; large_client_header_buffers 2 16m;
      return 200 healthy;
    }'''), megabytes=32) as n:
        with pytest.raises(http.client.RemoteDisconnected,
                           match='Remote end closed connection without response'):
            n.raw(wire)
        assert n.request('/health')[::2] == (200, b'healthy')
    assert f'malloc({size}) failed (12: Cannot allocate memory)' in (
        tmp_path / 'error.log').read_text()
