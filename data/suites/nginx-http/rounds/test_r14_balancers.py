import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('method', [
    'least_time header inflight', 'least_time last_byte inflight',
    'hash $request_uri', 'hash $request_uri consistent',
    'ip_hash', 'random', 'random two least_conn',
])
@pytest.mark.parametrize('down', [False, True])
def test_sticky_routes_and_down_peer_fallback_with_other_balancers(tmp_path, method, down):
    with origin(lambda *args: response(b'alpha')) as (a, first), \
         origin(lambda *args: response(b'beta')) as (b, second):
        with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
          location / { proxy_pass http://peers; add_header X-Status $upstream_status; } }''',
          http=f'''upstream peers {{ zone peers 64k; {method};
            sticky route $http_x_route;
            server 127.0.0.1:{a} route=alpha;
            server 127.0.0.1:{b} route=beta {'down' if down else ''}; }}''') as n:
            for route in ('alpha', 'beta', 'alpha', 'beta'):
                code, headers, body = n.request('/object', headers={'X-Route': route})
                expected = b'alpha' if down or route == 'alpha' else b'beta'
                assert (code, headers['x-status'], body) == (200, '200', expected)
        assert len(first) == (4 if down else 2)
        assert len(second) == (0 if down else 2)
