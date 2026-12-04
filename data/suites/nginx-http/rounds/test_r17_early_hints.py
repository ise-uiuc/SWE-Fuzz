import http.client

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r13_memory import limited


def test_early_hints_output_buffer_allocation_failure(tmp_path):
    hints = (b'HTTP/1.1 103 Early Hints\r\nX-Hint: '
             + b'x' * (40 * 1024 * 1024) + b'\r\n\r\n')
    with origin(lambda *args: hints + response(b'final')) as (up, records):
        with limited(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          early_hints 1;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_buffer_size 48m; proxy_buffers 4 48m;
            proxy_busy_buffers_size 96m; }}
          location = /health {{ return 200 healthy; }}
        }}'''), megabytes=96) as n:
            with pytest.raises(http.client.RemoteDisconnected,
                               match='Remote end closed connection without response'):
                n.request('/hints')
            assert n.request('/health')[::2] == (200, b'healthy')
        assert [r[1] for r in records] == ['/hints']
    assert f'malloc({len(hints)}) failed (12: Cannot allocate memory)' in (
        tmp_path / 'error.log').read_text()
