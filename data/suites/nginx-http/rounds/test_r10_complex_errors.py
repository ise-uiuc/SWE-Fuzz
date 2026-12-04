import base64
import http.client

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('directive', [
    'return 200 "$1$mapped";',
    'root "@ROOT@/$1$mapped";',
    'auth_basic "$1$mapped"; auth_basic_user_file @ROOT@/users;',
    'auth_basic realm; auth_basic_user_file "@ROOT@/$1$mapped";',
    'disable_symlinks on "from=$1$mapped";',
    'disable_symlinks on "from=$1$mapped"; if (-f $request_filename) { return 200 wrong; }',
    'error_page 404 = "/$1$mapped"; return 404;',
    'aio "threads=$1$mapped"; sendfile on;',
])
def test_complex_value_failure_propagates_from_core_directives(tmp_path, directive):
    (tmp_path / 'users').write_text('alice:{PLAIN}secret\n')
    (tmp_path / 'x').write_bytes(b'file content')
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; root @ROOT@;
      location ~ ^/(x)$ { ''' + directive + ''' }
    }''', http='map $arg_value $mapped { ~^(.*)$ ""; }') as n:
        headers = {'Authorization': 'Basic ' + base64.b64encode(b'alice:secret').decode()}
        target = '/x?value=' + 'a' * 100
        if directive.startswith(('auth_basic', 'error_page')):
            with pytest.raises(http.client.RemoteDisconnected, match='Remote end closed connection without response'):
                n.request(target, headers=headers)
        elif directive.startswith('aio '):
            with n.connect() as sock:
                sock.sendall(f'GET {target} HTTP/1.0\r\n\r\n'.encode())
                reply = http.client.HTTPResponse(sock)
                reply.begin()
                assert (reply.status, reply.getheader('Content-Length')) == (200, '12')
                with pytest.raises(http.client.IncompleteRead) as error:
                    reply.read()
                assert error.value.partial == b''
        else:
            code, _, body = n.request(target, headers=headers)
            assert code == 500
            assert b'<title>500 Internal Server Error</title>' in body
    assert 'no buffer space in script copy' in (tmp_path / 'error.log').read_text()


def test_named_capture_variable_growth_is_checked_by_variable_copy_script(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      location ~ ^/(?<piece>x)$ { return 200 "$piece$mapped"; }
    }''', http='map $arg_value $mapped { ~^(?<piece>.*)$ ""; }') as n:
        code, _, body = n.request('/x?value=' + 'a' * 100)
        assert code == 500
        assert b'<title>500 Internal Server Error</title>' in body
    assert 'no buffer space in script copy' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('kind', ['pass', 'bind', 'key', 'zone', 'bypass', 'no_cache', 'early_hints', 'store', 'rate'])
def test_complex_value_failure_propagates_from_upstream_directives(tmp_path, kind):
    hints = b'HTTP/1.1 103 Early Hints\r\nLink: </file>; rel=preload\r\n\r\n' if kind == 'early_hints' else b''
    with origin(lambda *a: hints + response(b'origin content')) as (up, records):
        setting = {
            'pass': 'proxy_pass "http://$1$mapped";',
            'bind': 'proxy_bind "$1$mapped";',
            'key': 'proxy_cache z; proxy_cache_key "$1$mapped";',
            'zone': 'proxy_cache "$1$mapped";',
            'bypass': 'proxy_cache z; proxy_cache_key $uri; proxy_cache_bypass "$1$mapped";',
            'no_cache': 'proxy_cache z; proxy_cache_key $uri; proxy_no_cache "$1$mapped";',
            'early_hints': 'early_hints "$1$mapped";',
            'store': 'proxy_store "@ROOT@/$1$mapped";',
            'rate': 'proxy_limit_rate "$1$mapped";',
        }[kind]
        passed = '' if kind == 'pass' else f'proxy_pass http://127.0.0.1:{up};'
        with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
          location ~ ^/(x)$ { ''' + passed + setting + ''' proxy_cache_valid 10m; }
        }''', http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m; '
                   'map $arg_value $mapped { ~^(.*)$ ""; }') as n:
            target = '/x?value=' + 'a' * 100
            if kind == 'no_cache':
                with pytest.raises(http.client.RemoteDisconnected, match='Remote end closed connection without response'):
                    n.request(target)
            else:
                code, _, body = n.request(target)
                if kind in ('store', 'rate'):
                    assert (code, body) == (200, b'origin content')
                else:
                    assert code == 500
                    assert b'<title>500 Internal Server Error</title>' in body
        assert len(records) == (1 if kind in ('no_cache', 'early_hints', 'store', 'rate') else 0)
    assert 'no buffer space in script copy' in (tmp_path / 'error.log').read_text()
    assert list((tmp_path / 'cache').iterdir()) == []


def test_early_body_predicate_failure_uses_regex_server_captures(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      server_name ~^(x)$; client_body_early_read "$1$mapped";
      return 200 wrong;
    }''', http='map $arg_value $mapped { ~^(.*)$ ""; }') as n:
        code, _, body = n.request('/?value=' + 'a' * 100, headers={'Host': 'x'})
        assert code == 500
        assert b'<title>500 Internal Server Error</title>' in body
    assert 'no buffer space in script copy' in (tmp_path / 'error.log').read_text()
