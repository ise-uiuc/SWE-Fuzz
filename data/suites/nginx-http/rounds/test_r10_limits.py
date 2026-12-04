import socket
import threading

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('decision', [204, 403])
def test_connect_satisfy_any_clears_or_preserves_proxy_authentication_challenge(tmp_path, decision):
    (tmp_path / 'users').write_text('alice:{PLAIN}secret\n')
    with socket.socket() as refused:
        refused.bind(('127.0.0.1', 0))
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          satisfy any; deny all; auth_basic proxy; auth_basic_user_file @ROOT@/users;
          auth_request /check;
          location $is_request_port {{ tunnel_pass 127.0.0.1:{refused.getsockname()[1]}; }}
          location = /check {{ return {decision}; }}
        }}''') as n:
            code, h, body = n.raw(b'CONNECT localhost:1234 HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
            if decision == 204:
                assert (code, h.get('proxy-authenticate')) == (502, None)
                assert b'<title>502 Bad Gateway</title>' in body
            else:
                assert (code, h['proxy-authenticate']) == (407, 'Basic realm="proxy"')
                assert b'<title>407 Proxy Authentication Required</title>' in body


def test_many_ssi_cache_waiters_fall_back_when_pending_operation_limit_is_reached(tmp_path):
    release = threading.Event()
    lock = threading.Lock()
    count = [0]
    def reply(*args):
        with lock:
            count[0] += 1
            number = count[0]
        if number == 1:
            assert release.wait(5)
        else:
            release.set()
        return response(b'piece')

    # One updater, 250 cache-lock waiters, and one request over the limit.
    total = 252
    (tmp_path / 'page.shtml').write_text('<!--# include virtual="/piece" wait="no" -->' * total)
    with origin(reply) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; root @ROOT@;
          location = /page.shtml {{ ssi on; default_type text/html; }}
          location = /piece {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m; proxy_cache_lock on;
            proxy_cache_lock_age 10s; proxy_cache_lock_timeout 4s; }}
        }}''', http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            try:
                assert n.request('/page.shtml')[::2] == (200, b'piece' * total)
            finally:
                release.set()
            assert n.request('/piece')[::2] == (200, b'piece')
        assert len(records) == 2


def test_cached_file_thread_pool_complex_value_failure_is_reported_as_500(tmp_path):
    with origin(lambda *a: response(b'cached')) as (up, records):
        def server(pool):
            return Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
              location ~ ^/(x)$ {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
                proxy_cache_key $uri; proxy_cache_valid 10m;
                aio threads={pool}; }}
            }}''', http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m; '
                       'map $arg_value $mapped { ~^(.*)$ ""; }')
        with server('default') as n:
            assert n.request('/x')[::2] == (200, b'cached')
        with server('$1$mapped') as n:
            code, _, body = n.request('/x?value=' + 'a' * 100)
            assert code == 500
            assert b'<title>500 Internal Server Error</title>' in body
        assert len(records) == 1
    assert 'no buffer space in script copy' in (tmp_path / 'error.log').read_text()
