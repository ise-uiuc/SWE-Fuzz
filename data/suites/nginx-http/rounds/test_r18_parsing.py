import pytest

from test_r1_http import Nginx
from test_r1_h2 import H2


@pytest.mark.parametrize('target', [b'/\x01', b'/a\x01', b'/\x1f', b'/a\x1f'])
def test_request_line_rejects_controls_in_both_simple_uri_states(tmp_path, target):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      lingering_close off; return 200 accepted; }''') as n:
        code, _, body = n.raw(b'GET ' + target +
                             b' HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
        assert code == 400
        assert b'<title>400 Bad Request</title>' in body
    assert 'client sent invalid request while reading client request line' in (
        tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('method', ['_METHOD', '-METHOD'])
def test_extension_methods_starting_with_allowed_token_characters(tmp_path, method):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      return 200 "$request_method|$uri"; }''') as n:
        assert n.raw((method + ' /target HTTP/1.1\r\nHost: x\r\n'
                     'Connection: close\r\n\r\n').encode())[::2] == (
                         200, (method + '|/target').encode())


@pytest.mark.parametrize('target', [b'/\x01', b'/a\x01', b'/\x7f', b'/a\x7f'])
@pytest.mark.parametrize('compressed', [False, True])
def test_h2_path_controls_reach_uri_validation(tmp_path, target, compressed):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      http2 on; return 200 accepted; }''') as n:
        client = H2(n)
        try:
            fields, body = client.request(path=target, compressed=compressed)
            assert fields[':status'] == '400'
            assert b'<title>400 Bad Request</title>' in body
        finally:
            client.close()


@pytest.mark.parametrize('order', ['early', 'late', 'mixed'])
def test_location_sort_preserves_predicate_order_and_nested_matching(tmp_path, order):
    predicates = '''location $arg_first { return 200 first; }
      location $arg_second { return 200 second; }'''
    static = '''location = /fixed { return 200 exact; }
      location /fixed { return 200 prefix; }
      location @fallback { return 200 named; }
      location ~ ^/regex$ { return 200 regex; }
      location /nested/ {
        if ($arg_a) { set $unused a; }
        if ($arg_b) { set $unused b; }
        location /nested/child { return 200 child; }
        return 200 parent;
      }'''
    if order == 'early':
        locations = predicates + static
    elif order == 'late':
        locations = static + predicates
    else:
        locations = '''location $arg_first { return 200 first; }''' + static + '''
          location $arg_second { return 200 second; }'''
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; ' + locations + '''
      location / { try_files /absent @fallback; } }''') as n:
        for uri, expected in [('/fixed', b'exact'), ('/fixedmore', b'prefix'),
                              ('/regex', b'regex'), ('/unknown', b'named'),
                              ('/unknown?first=1&second=1', b'first'),
                              ('/unknown?first=0&second=1', b'second'),
                              ('/nested/child', b'child'),
                              ('/nested/child?a=1&b=1', b'child'),
                              ('/nested/?a=1&b=1', b'parent')]:
            assert n.request(uri)[::2] == (200, expected)
