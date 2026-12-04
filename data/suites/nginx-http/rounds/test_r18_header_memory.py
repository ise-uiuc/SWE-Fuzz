import pytest

from test_r1_http import Nginx
from test_r13_memory import limited


@pytest.mark.parametrize('mode', ['unknown', 'cookie', 'ssi_unknown', 'ssi_cookie', 'map'])
def test_header_variable_memory_failures_preserve_small_response(tmp_path, mode):
    value = b'x' * (1024 * 1024)
    cookie = mode.endswith('cookie')
    variable = 'http_cookie' if cookie else 'http_x_bulk'
    key = b'Cookie' if cookie else b'X-Bulk'
    fields = (key + b': ' + value + b'\r\n') * 15
    expected_allocation = 15 * len(value) + 14 * 2
    http = ''
    if mode == 'map':
        fields = b'X-Bulk: ' + value * 15 + b'\r\n'
        expected_allocation = 15 * len(value)
        http = 'map $http_x_bulk $selection { default fallback; }'
        handler = 'return 200 $selection;'
        expected = b'fallback'
    elif mode.startswith('ssi_'):
        (tmp_path / 'page.shtml').write_text(
            'A<!--# echo var="' + variable + '" encoding="none" -->B')
        handler = 'root @ROOT@; ssi on; default_type text/html;'
        expected = b'A[an error occurred while processing the directive]B'
    else:
        handler = 'return 200 "[$' + variable + ']";'
        expected = b'[]'
    with limited(Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_header_buffer_size 16m; large_client_header_buffers 2 16m;
      location / { ''' + handler + ''' }
      location = /health { return 200 healthy; }
    }''', http=http), megabytes=48 if mode == 'map' else 32) as n:
        assert n.raw(b'GET /page.shtml HTTP/1.1\r\nHost: x\r\n'
                     b'Connection: close\r\n' + fields + b'\r\n')[::2] == (200, expected)
        assert n.request('/health')[::2] == (200, b'healthy')
    assert f'malloc({expected_allocation}) failed (12: Cannot allocate memory)' in (
        tmp_path / 'error.log').read_text()
