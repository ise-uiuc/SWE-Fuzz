import pytest

from test_r1_http import Nginx
from test_r1_h2 import H2
from test_r1_upstream import origin, response


@pytest.mark.parametrize('value', ['i;=1', 'i;A=1', 'i;p=', 'i;p=?2'])
def test_priority_boolean_member_rejects_invalid_parameters(tmp_path, value):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; http2 on;
      return 200 "$http_priority"; }''') as n:
        client = H2(n)
        try:
            headers, body = client.request(fields=[('priority', value)])
            assert (headers[':status'], body) == ('200', value.encode())
        finally:
            client.close()


def test_dynamic_error_page_without_query_discards_old_args(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      location = /entry { error_page 404 = $arg_target; return 404; }
      location = /final { return 200 "$uri|$args"; }
    }''') as n:
        assert n.request('/entry?target=/final&old=discarded')[::2] == (200, b'/final|')


def test_request_completion_variable_before_response_is_empty(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      return 200 "[$request_completion]"; }''') as n:
        assert n.request('/')[::2] == (200, b'[]')


def test_unset_numeric_regex_captures_expand_to_empty(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      return 200 "[$1|$9]"; }''') as n:
        assert n.request('/')[::2] == (200, b'[|]')


def test_later_server_can_become_the_default_for_an_existing_listener(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      server_name first.test; return 200 first; }
    server { listen 127.0.0.1:@PORT@ default_server;
      server_name second.test; return 200 second; }''') as n:
        assert n.request('/', headers={'Host': 'unmatched.test'})[::2] == (200, b'second')
        assert n.request('/', headers={'Host': 'first.test'})[::2] == (200, b'first')


def test_cache_without_validity_directive_does_not_store_unexpired_response(tmp_path):
    with origin(lambda *a: response(b'fresh')) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;') as n:
            for _ in range(2):
                code, headers, body = n.request('/object')
                assert (code, headers['x-cache'], body) == (200, 'MISS', b'fresh')
        assert [r[1] for r in records] == ['/object', '/object']
    assert list((tmp_path / 'cache').iterdir()) == []
