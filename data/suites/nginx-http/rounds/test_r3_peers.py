import concurrent.futures
import threading

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('shared', [False, True])
def test_sticky_drain_peer_only_accepts_explicit_route(tmp_path, shared):
    with origin(lambda *a: response(b'drained')) as (a, ra), origin(lambda *a: response(b'normal')) as (b, rb):
        with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; '
                    'location / { proxy_pass http://peers; } }',
                    http=f'''upstream peers {{ {'zone peers 64k;' if shared else ''}
                      sticky route $http_x_route;
                      server 127.0.0.1:{a} route=drained drain;
                      server 127.0.0.1:{b} route=normal; }}''') as n:
            assert n.request('/')[::2] == (200, b'normal')
            assert n.request('/', headers={'X-Route': 'drained'})[::2] == (200, b'drained')
            assert n.request('/', headers={'X-Route': 'normal'})[::2] == (200, b'normal')
        assert len(ra) == 1 and len(rb) == 2


@pytest.mark.parametrize('shared', [False, True])
@pytest.mark.parametrize('backup', [False, True])
def test_sticky_failed_route_falls_back_without_retrying_same_peer(tmp_path, shared, backup):
    failure = b'HTTP/1.1 503 Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n'
    with origin(lambda *a: failure) as (a, ra), origin(lambda *a: response(b'healthy')) as (b, rb):
        with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
          location / { proxy_pass http://peers; proxy_next_upstream http_503;
            add_header X-Statuses $upstream_status; } }''',
            http=f'''upstream peers {{ {'zone peers 64k;' if shared else ''}
              sticky route $http_x_route;
              server 127.0.0.1:{a} route=failed max_fails=1 fail_timeout=1h;
              server 127.0.0.1:{b} route=healthy {'backup' if backup else ''}; }}''') as n:
            code, h, body = n.request('/', headers={'X-Route': 'failed'})
            assert (code, h['x-statuses'], body) == (200, '503, 200', b'healthy')
            code, h, body = n.request('/', headers={'X-Route': 'failed'})
            assert (code, h['x-statuses'], body) == (200, '200', b'healthy')
        assert len(ra) == 1
        assert len(rb) == 2


@pytest.mark.parametrize('single', [False, True])
@pytest.mark.parametrize('shared', [False, True])
def test_route_max_connections_with_request_in_flight(tmp_path, single, shared):
    entered = threading.Event()
    release = threading.Event()
    def blocked(*args):
        entered.set()
        assert release.wait(5)
        return response(b'first')
    with origin(blocked) as (a, ra), origin(lambda *a: response(b'second')) as (b, rb):
        extra = '' if single else f'server 127.0.0.1:{b} route=second;'
        with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; '
                    'location / { proxy_pass http://peers; } }',
                    http=f'''upstream peers {{ {'zone peers 64k;' if shared else ''}
                      sticky route $http_x_route;
                      server 127.0.0.1:{a} route=first max_conns=1; {extra} }}''') as n:
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                first = pool.submit(n.request, '/', headers={'X-Route': 'first'})
                try:
                    assert entered.wait(5)
                    code, h, body = n.request('/', headers={'X-Route': 'first'})
                    if single:
                        assert code == 502 and b'<title>502 Bad Gateway</title>' in body
                    else:
                        assert (code, body) == (200, b'second')
                finally:
                    release.set()
                assert first.result(timeout=5)[::2] == (200, b'first')
        assert len(ra) == 1 and len(rb) == (0 if single else 1)


@pytest.mark.parametrize('backup', [False, True])
def test_round_robin_tried_bitset_crosses_machine_word(tmp_path, backup):
    with origin(lambda *a: response(b'last-peer')) as (up, records):
        down = '\n'.join(f'server 127.0.0.1:{10000+i} down route=d{i};' for i in range(70))
        if backup:
            peers = 'server 127.0.0.1:1 down;' + down.replace(' down ', ' backup down ')
            peers += f'server 127.0.0.1:{up} backup route=target;'
        else:
            peers = down + f'server 127.0.0.1:{up} route=target;'
        with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; location / { proxy_pass http://peers; } }',
                   http='upstream peers { sticky route $http_x_route; ' + peers + ' }') as n:
            assert n.request('/', headers={'X-Route': 'target'})[::2] == (200, b'last-peer')
            assert n.request('/')[::2] == (200, b'last-peer')
        assert len(records) == 2
