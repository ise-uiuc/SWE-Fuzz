import http.client

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r13_memory import limited


@pytest.mark.parametrize('mode', [
    'return', 'set', 'rewrite', 'root', 'alias', 'header', 'error_page',
    'cache_bypass', 'proxy_pass',
])
def test_complex_value_allocation_failure_has_defined_http_result(tmp_path, mode):
    size = 15 * 1024 * 1024
    doubled = '$http_x_bulk$http_x_bulk'
    with origin(lambda *a: response(b'unexpected')) as (up, records):
        handler = {
            'return': f'return 200 "{doubled}";',
            'set': f'set $joined "{doubled}"; return 200 $joined;',
            'rewrite': f'rewrite ^ /{doubled} break; return 200 unexpected;',
            'root': f'root /{doubled};',
            'alias': f'alias /{doubled};',
            'header': f'add_header X-Joined "{doubled}"; return 200 small;',
            'error_page': f'error_page 404 /{doubled}; return 404;',
            'cache_bypass': f'proxy_pass http://127.0.0.1:{up}; proxy_cache z; '
                            f'proxy_cache_bypass "{doubled}";',
            'proxy_pass': f'proxy_pass http://127.0.0.1:{up}/{doubled};',
        }[mode]
        with limited(Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
          client_header_buffer_size 16m; large_client_header_buffers 2 16m;
          location = /object { ''' + handler + ''' }
          location = /health { return 200 healthy; }
        }''', http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;'),
          megabytes=32) as n:
            wire = (b'GET /object HTTP/1.1\r\nHost: x\r\n'
                    b'Connection: close\r\nX-Bulk: ' + b'x' * size + b'\r\n\r\n')
            if mode in ('header', 'error_page'):
                # These handlers propagate NGX_ERROR, which closes the request.
                with pytest.raises(http.client.RemoteDisconnected,
                                   match='Remote end closed connection without response'):
                    n.raw(wire)
            else:
                code, _, body = n.raw(wire)
                assert code == 500
                assert b'<title>500 Internal Server Error</title>' in body
            assert n.request('/health')[::2] == (200, b'healthy')
        assert records == []
    log = (tmp_path / 'error.log').read_text()
    extra = {'rewrite': 1, 'root': len('/object') + 2, 'alias': 2,
             'error_page': 1, 'proxy_pass': len(f'http://127.0.0.1:{up}/')}.get(mode, 0)
    assert f'malloc({2 * size + extra}) failed (12: Cannot allocate memory)' in log
