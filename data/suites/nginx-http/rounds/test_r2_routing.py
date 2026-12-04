import gzip
import subprocess
import threading

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


def test_predicate_location_precedence_and_nested_matches(tmp_path):
    servers = '''server { listen 127.0.0.1:@PORT@;
      location $http_x_first { return 200 first;
        location = /inside { return 200 nested; }
        location ~inner { return 200 inner-regex; }
        location $http_x_nested { return 200 inner-predicate; }
      }
      location /ordinary { return 200 ordinary; }
      location ~^/regex { return 200 regex; }
      location @b { return 200 named-b; }
      location $http_x_second { return 200 second; }
      location = /exact { return 200 exact; }
      location ^~ /protected/ { return 200 protected; }
      location @a { return 200 named-a; }
      location / { return 200 default; }
    }'''
    with Nginx(tmp_path, servers) as n:
        for uri, headers, expected in [
            ('/', {}, b'default'), ('/ordinary', {}, b'ordinary'),
            ('/', {'X-First': '0', 'X-Second': '1'}, b'second'),
            ('/', {'X-First': '', 'X-Second': '0'}, b'default'),
            ('/', {'X-First': '00', 'X-Second': '1'}, b'first'),
            ('/inside', {'X-First': 'yes'}, b'nested'),
            ('/inner', {'X-First': 'yes'}, b'inner-regex'),
            ('/other', {'X-First': 'yes', 'X-Nested': 'yes'}, b'inner-predicate'),
            ('/ordinary', {'X-First': 'yes'}, b'first'),
            ('/regex', {'X-First': 'yes'}, b'regex'),
            ('/exact', {'X-First': 'yes'}, b'exact'),
            ('/protected/file', {'X-First': 'yes'}, b'protected'),
        ]:
            assert n.request(uri, headers=headers)[::2] == (200, expected)


def test_regex_alias_dynamic_root_and_rewritten_alias_error(tmp_path):
    (tmp_path / 'files').mkdir()
    (tmp_path / 'files' / 'item.txt').write_text('ALIAS')
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      location ~^/rx/(?<name>.+)$ { alias @ROOT@/files/$name; }
      location /dynamic/ { alias @ROOT@/$arg_dir/; }
      location /bad/ { alias @ROOT@/files/; rewrite ^ /item.txt break; }
      location /relative/ { root $arg_dir; }
    }''') as n:
        assert n.request('/rx/item.txt')[::2] == (200, b'ALIAS')
        assert n.request('/dynamic/item.txt?dir=files')[::2] == (200, b'ALIAS')
        code, _, body = n.request('/bad/item.txt')
        assert code == 500 and b'<title>500 Internal Server Error</title>' in body
        assert n.request('/relative/missing?dir=files')[0] == 404
    assert '"alias" cannot be used in location "/bad/" where URI was rewritten' in (tmp_path / 'error.log').read_text()


def test_rewrite_capture_lengths_clear_args_and_empty_uri(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      rewrite_log on;
      location /plain/ { rewrite ^/plain/(.*)$ /final/$1; }
      location /twice/ { rewrite ^/twice/(.*)$ /final/$1/$1?x=$arg_x last; }
      location /drop { rewrite ^ /final? last; }
      location /external { rewrite ^ http://example.test/%41%20b? permanent; }
      location /r/ { rewrite ^/r/(.*)$ /final/$1 redirect; }
      location /empty { rewrite ^ $arg_destination last; }
      location /final { return 200 "$uri|$args"; }
      location /negative { set $x no; if ($arg_v !~* ^a) { set $x yes; }
        return 200 $x; }
    }''') as n:
        assert n.request('/plain/a+b?old=1')[::2] == (200, b'/final/a+b|old=1')
        assert n.request('/twice/a%20b?x=value&old=1')[::2] == (200, b'/final/a b/a b|x=value&x=value&old=1')
        assert n.request('/drop?old=1')[::2] == (200, b'/final|')
        code, h, _ = n.request('/external?old=1')
        assert (code, h['location']) == (301, 'http://example.test/A%20b')
        code, h, _ = n.request('/r/a+b?old=1')
        assert (code, h['location']) == (302, f'http://127.0.0.1:{n.port}/final/a+b?old=1')
        code, _, body = n.request('/empty')
        assert code == 500 and b'<title>500 Internal Server Error</title>' in body
        for value, expected in [('abc', b'no'), ('Abc', b'no'), ('other', b'yes')]:
            assert n.request('/negative?v=' + value)[::2] == (200, expected)
    log = (tmp_path / 'error.log').read_text()
    assert 'the rewritten URI has a zero length' in log
    assert 'rewritten redirect:' in log and 'rewritten data:' in log


def test_subrequest_parallel_postponement_and_empty_fragment(tmp_path):
    (tmp_path / 'page.shtml').write_text('A<!--# include virtual="/one" -->B<!--# include virtual="/two" -->C<!--# include virtual="/empty" -->D')
    second = threading.Event()
    def respond(m, u, h, b):
        if u == '/one':
            assert second.wait(5)
            return response(b'ONE')
        second.set()
        return response(b'TWO')
    with origin(respond) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          root @ROOT@; location = /page.shtml {{ ssi on; default_type text/html; }}
          location / {{ proxy_pass http://127.0.0.1:{up}; }}
          location = /empty {{ return 200 ""; }} }}''') as n:
            assert n.request('/page.shtml')[::2] == (200, b'AONEBTWOC D'.replace(b' ', b''))
        assert sorted(r[1] for r in records) == ['/one', '/two']


@pytest.mark.parametrize('ua,compress', [
    ('MSIE 4.01', False), ('MSIE 5.0', False), ('MSIE 6.0', False),
    ('MSIE 6.0; SV1', True), ('MSIE 7.0', True), ('MSIE 10.0', True),
    ('MSIE 6.0 Opera', True), ('Mozilla Gecko/20100101', True),
    ('Mozilla Safari/123 Mac OS X', True), ('Mozilla Konqueror', True),
    ('BlockedBrowser', False),
])
def test_browser_flags_gzip_disable(tmp_path, ua, compress):
    payload = b'compressible' * 512
    (tmp_path / 'data').write_bytes(payload)
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; root @ROOT@;
      gzip on; gzip_min_length 1; gzip_types text/plain;
      gzip_disable msie6 BlockedBrowser; }
    ''') as n:
        code, h, body = n.request('/data', headers={'Accept-Encoding': 'gzip', 'User-Agent': ua})
        assert code == 200
        assert h.get('content-encoding') == ('gzip' if compress else None)
        assert (gzip.decompress(body) if compress else body) == payload


@pytest.mark.parametrize('snippet,message', [
    ('location ~$ {}', None),
    ('location ~*"[" {}', 'pcre2_compile() failed'),
    ('location $unknown {}', 'unknown "unknown" variable'),
        ('location / { limit_except CONNECT { deny all; } }', 'invalid method "CONNECT"'),
    ('types_hash_bucket_size 1; types { text/plain ' + 'x' * 80 + '; }', 'could not build types_hash'),
])
def test_additional_location_config(tmp_path, snippet, message):
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; ' + snippet + ' }')
    result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert result.returncode == (1 if message else 0)
    assert (message or 'test is successful').encode() in result.stderr
