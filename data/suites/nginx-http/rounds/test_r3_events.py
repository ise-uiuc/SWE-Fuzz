import concurrent.futures
import http.client
import socket
import threading

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


def test_cache_lock_waiters_share_completed_response(tmp_path):
    entered = threading.Event()
    mirrored = threading.Event()
    release = threading.Event()

    def reply(method, uri, headers, body):
        if uri == '/marker':
            if headers.get('x-sequence') == 'second':
                mirrored.set()
            return response(b'', 204)
        entered.set()
        assert release.wait(5)
        return response(b'one origin response')

    (tmp_path / 'passwords').write_text('alice:{PLAIN}password\n')
    (tmp_path / 'protected').write_text('secret')
    with origin(reply) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location = /protected {{ root @ROOT@; auth_basic "lock clock";
            auth_basic_user_file @ROOT@/passwords; auth_delay 650ms; }}
          location = /marker {{ internal; proxy_pass http://127.0.0.1:{up};
            proxy_set_header X-Sequence $http_x_sequence; }}
          location = /entry {{ mirror /marker; mirror_request_body off;
            proxy_pass http://127.0.0.1:{up}; proxy_cache z; proxy_cache_key $uri;
            proxy_cache_valid 10m; proxy_cache_lock on; proxy_cache_lock_age 10s;
            proxy_cache_lock_timeout 3s; add_header X-Cache $upstream_cache_status; }}
        }}''', http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                first = pool.submit(n.request, '/entry', headers={'X-Sequence': 'first'})
                try:
                    assert entered.wait(5)
                    second = pool.submit(n.request, '/entry', headers={'X-Sequence': 'second'})
                    assert mirrored.wait(5)
                    # The mirror runs after the main request enters the cache lock.
                    # A real nginx auth timer lets the 500 ms lock timer fire once.
                    code, h, body = n.request('/protected')
                    assert code == 401 and h['www-authenticate'] == 'Basic realm="lock clock"'
                    assert b'<title>401 Authorization Required</title>' in body
                finally:
                    release.set()
                code, h, body = first.result(timeout=5)
                assert (code, h['x-cache'], body) == (200, 'MISS', b'one origin response')
                code, h, body = second.result(timeout=5)
                assert (code, h['x-cache'], body) == (200, 'HIT', b'one origin response')
            code, h, body = n.request('/entry')
            assert (code, h['x-cache'], body) == (200, 'HIT', b'one origin response')
        assert [r[1] for r in records].count('/entry') == 1
        assert 'delaying unauthorized request' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('proxy_protocol', [False, True])
def test_inherited_deferred_accept_socket(tmp_path, proxy_protocol):
    option = 'proxy_protocol' if proxy_protocol else ''
    n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@ deferred {option};
      return 200 "$remote_addr|$proxy_protocol_addr|$uri"; }}''')
    n.listener.setsockopt(socket.IPPROTO_TCP, socket.TCP_DEFER_ACCEPT, 1)
    with n:
        wire = b'GET /deferred HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n'
        if proxy_protocol:
            wire = b'PROXY TCP4 192.0.2.10 127.0.0.1 12345 80\r\n' + wire
        expected = b'127.0.0.1|192.0.2.10|/deferred' if proxy_protocol else b'127.0.0.1||/deferred'
        assert n.raw(wire)[::2] == (200, expected)


@pytest.mark.parametrize('kind', ['http10', 'empty', 'subrequest'])
def test_early_hints_suppressed_for_old_http_empty_headers_and_subrequests(tmp_path, kind):
    hints = b'' if kind == 'empty' else b'Link: </resource>; rel=preload\r\n'
    with origin(lambda *args: b'HTTP/1.1 103 Early Hints\r\n' + hints + b'\r\n' + response(b'piece')) as (up, records):
        (tmp_path / 'page.shtml').write_text('before[<!--# include virtual="/piece" -->]after')
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          early_hints 1; root @ROOT@;
          location = /page.shtml {{ ssi on; default_type text/html; }}
          location = /piece {{ proxy_pass http://127.0.0.1:{up}; }}
        }}''') as n:
            if kind == 'subrequest':
                assert n.request('/page.shtml')[::2] == (200, b'before[piece]after')
            else:
                version = b'1.0' if kind == 'http10' else b'1.1'
                # HTTPResponse exposes an unexpected 103 instead of skipping it.
                assert n.raw(b'GET /piece HTTP/' + version + b'\r\nHost: x\r\nConnection: close\r\n\r\n')[::2] == (200, b'piece')
        assert [(r[0], r[1]) for r in records] == [('GET', '/piece')]
