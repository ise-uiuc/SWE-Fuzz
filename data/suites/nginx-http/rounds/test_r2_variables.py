import base64
import json
import re
import socket

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


def test_map_runtime_hash_wildcards_regex_and_empty(tmp_path):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; return 200 "$mapped|$plain"; }', http='''
      map $http_x_key $mapped { hostnames; default absent; "" empty;
        exact.test exact; .example.test wildcard; mail.* tail;
        ~^first$ first; ~^prefix-(?<capture>.+)$ "captured:$capture"; }
      map $http_x_key $plain { default plain; exact.test match; }
    ''') as n:
        for key, expected in [('', b'empty|plain'), ('exact.test', b'exact|match'),
                              ('EXACT.TEST', b'exact|match'), ('example.test', b'wildcard|plain'),
                              ('a.example.test', b'wildcard|plain'), ('mail.test', b'tail|plain'),
                              ('first', b'first|plain'), ('prefix-value', b'captured:value|plain'),
                              ('unknown', b'absent|plain')]:
            assert n.request('/', headers={'X-Key': key})[::2] == (200, expected)


@pytest.mark.parametrize('where', ['location', 'rewrite', 'map'])
def test_regex_match_limit_errors(tmp_path, where):
    pattern = '(*LIMIT_MATCH=1)^/a+(a+)+$'
    http = ''
    if where == 'location':
        snippet = f'location ~ "{pattern}" {{ return 200 matched; }} location / {{ return 200 fallback; }}'
    elif where == 'rewrite':
        snippet = f'rewrite "{pattern}" /matched last; return 200 fallback;'
    else:
        http = f'map $uri $mapped {{ default fallback; ~{pattern} matched; }}'
        snippet = 'return 200 $mapped;'
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; ' + snippet + ' }', http=http) as n:
        code, _, body = n.request('/' + 'a' * 32 + 'b')
        if where == 'map':
            assert (code, body) == (200, b'fallback')
        else:
            assert code == 500 and b'<title>500 Internal Server Error</title>' in body
    assert 'pcre2_match() failed: -47' in (tmp_path / 'error.log').read_text()


def test_upstream_state_variables_retry_and_redirect_logging(tmp_path):
    with origin(lambda *a: response(b'ignored', headers=[('X-Accel-Redirect', '@next')])) as (first, r1), origin(lambda *a: response(b'final')) as (second, r2):
        fields = ['upstream_addr', 'upstream_status', 'upstream_response_time', 'upstream_header_time',
                  'upstream_connect_time', 'upstream_response_length', 'upstream_bytes_received', 'upstream_bytes_sent']
        log = '{' + ','.join(f'"{name}":"${name}"' for name in fields) + '}'
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          access_log @ROOT@/access.json states;
          location / {{ proxy_pass http://127.0.0.1:{first}; }}
          location @next {{ proxy_pass http://127.0.0.1:{second}; }}
          location = /local {{ return 200 "$upstream_addr|$upstream_response_time|$upstream_response_length|$upstream_status"; }}
        }}''', http="log_format states escape=json '" + log + "';") as n:
            assert n.request('/')[::2] == (200, b'final')
            assert n.request('/local')[::2] == (200, b'|||')
        proxied, local = [json.loads(line) for line in (tmp_path / 'access.json').read_text().splitlines()]
        assert proxied['upstream_addr'] == f'127.0.0.1:{first} : 127.0.0.1:{second}'
        assert proxied['upstream_status'] == '200 : 200'
        assert proxied['upstream_response_length'] == '0 : 5'
        for name in ['upstream_response_time', 'upstream_header_time', 'upstream_connect_time']:
            assert re.fullmatch(r'\d+\.\d{3} : \d+\.\d{3}', proxied[name])
        assert proxied['upstream_bytes_received'] == f'{len(response(b"ignored", headers=[("X-Accel-Redirect", "@next")]))} : {len(response(b"final"))}'
        assert local == {name: '' for name in fields}


def test_connect_proxy_authorization_and_auth_delay(tmp_path):
    (tmp_path / 'passwords').write_text('alice:{PLAIN}password\n')
    with socket.socket() as dead:
        dead.bind(('127.0.0.1', 0))
        n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          auth_basic "proxy"; auth_basic_user_file @ROOT@/passwords; auth_delay 10ms;
          location $is_request_port {{ tunnel_pass 127.0.0.1:{dead.getsockname()[1]};
            add_header X-User $remote_user always; }}
          location / {{ return 200 "$remote_user"; }} }}''')
        with n:
            code, h, body = n.raw(b'CONNECT 127.0.0.1:1234 HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
            assert code == 407 and h['proxy-authenticate'] == 'Basic realm="proxy"'
            assert b'<title>407 Proxy Authentication Required</title>' in body
            good = base64.b64encode(b'alice:password').decode()
            code, h, body = n.raw(f'CONNECT 127.0.0.1:1234 HTTP/1.1\r\nHost: x\r\nProxy-Authorization: Basic {good}\r\nConnection: close\r\n\r\n'.encode())
            assert code == 502 and h['x-user'] == 'alice'
            assert b'<title>502 Bad Gateway</title>' in body


@pytest.mark.parametrize('from_kind', ['empty', 'long', 'different', 'equal', 'boundary', 'slash', 'middle'])
def test_disable_symlinks_from_prefixes(tmp_path, from_kind):
    (tmp_path / 'file').write_text('plain')
    (tmp_path / 'link').symlink_to(tmp_path / 'file')
    from_value = {'empty': '', 'long': str(tmp_path / 'file' / 'more'), 'different': '/unrelated',
                  'equal': str(tmp_path / 'file'), 'boundary': str(tmp_path), 'slash': str(tmp_path) + '/',
                  'middle': str(tmp_path)[:-1]}[from_kind]
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; root @ROOT@;
      disable_symlinks on from=$http_x_from; }''') as n:
        assert n.request('/file', headers={'X-From': from_value})[::2] == (200, b'plain')
        code, _, body = n.request('/link', headers={'X-From': from_value})
        assert code == 403 and b'<title>403 Forbidden</title>' in body
