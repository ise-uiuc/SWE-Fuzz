import http.client
import subprocess

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('redirect', [False, True])
def test_upstream_headers_cross_multiple_list_parts(tmp_path, redirect):
    fields = [(f'X-Field-{i}', f'value-{i}') for i in range(65)]
    if redirect:
        fields += [('X-Accel-Redirect', '/target'), ('Content-Type', 'text/custom')]
    else:
        fields += [('Server', ''), ('Date', '')]
    with origin(lambda *a: response(b'origin', headers=fields)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location = /entry {{ proxy_pass http://127.0.0.1:{up};
            proxy_pass_header Server; proxy_pass_header Date; }}
          location = /target {{ return 200 target; }} }}''') as n:
            code, headers, body = n.request('/entry')
            assert (code, body) == (200, b'target' if redirect else b'origin')
            if redirect:
                assert headers['content-type'] == 'text/custom'
                assert all(f'x-field-{i}' not in headers for i in range(65))
            else:
                assert {f'x-field-{i}': headers[f'x-field-{i}'] for i in range(65)} == {
                    f'x-field-{i}': f'value-{i}' for i in range(65)}
                assert headers['server'] == headers['date'] == ''
        assert [r[1] for r in records] == ['/entry']


@pytest.mark.parametrize('target', ['..', '../', '%2e%2e', '%2e%2e/', '.', '.x', '%2e', '%2ex'])
def test_accel_redirect_relative_dot_boundaries(tmp_path, target):
    unsafe = target in ('..', '../', '%2e%2e', '%2e%2e/')
    with origin(lambda *a: response(b'ignored', headers=[('X-Accel-Redirect', target)])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location = /entry {{ proxy_pass http://127.0.0.1:{up}; }}
          location / {{ return 200 "$uri|$request_method"; }} }}''') as n:
            code, _, body = n.request('/entry')
            assert code == 404
            assert b'<title>404 Not Found</title>' in body
        assert len(records) == 1
        if unsafe:
            assert 'unsafe URI' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('size', [0, 64, 65])
@pytest.mark.parametrize('filtered', [False, True])
def test_static_ssi_capture_buffer_limits(tmp_path, size, filtered):
    (tmp_path / 'page.shtml').write_text('A<!--# include virtual="/piece" set="x" --><!--# echo var="x" encoding="none" -->B')
    (tmp_path / 'piece').write_bytes(b'x' * size)
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; root @ROOT@;
      location = /page.shtml { ssi on; default_type text/html; }
      location = /piece { subrequest_output_buffer_size 64; @FILTER@ }
    }'''.replace('@FILTER@', 'ssi on; default_type text/html;' if filtered else '')) as n:
        if size > 64:
            with n.connect() as sock:
                sock.sendall(b'GET /page.shtml HTTP/1.0\r\n\r\n')
                assert sock.recv(1) == b''
        else:
            assert n.request('/page.shtml')[::2] == (200, b'A' + b'x' * size + b'B')
    if size > 64:
        assert 'too big subrequest response' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('status', [201, 202, 204, 301, 404])
def test_static_error_page_overwrite_clears_last_modified(tmp_path, status):
    (tmp_path / 'error.txt').write_bytes(b'error file')
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; root @ROOT@;
      location = /entry {{ error_page 418 ={status} /error.txt; return 418; }}
    }}''') as n:
        code, headers, body = n.request('/entry')
        assert (code, body) == (status, b'' if status == 204 else b'error file')
        assert 'last-modified' not in headers
        if status == 204:
            assert 'content-type' not in headers
            assert 'content-length' not in headers


@pytest.mark.parametrize('target,expected', [
    (b'/a/.#fragment', b'/a/|'), (b'/a/..#fragment', b'/|'),
    (b'/a/.?x=1#tail', b'/a/|x=1'), (b'/a/..?x=1#tail', b'/|x=1'),
    (b'/a/%23', b'/a/#|'), (b'/a/%25', b'/a/%|'),
    (b'/a/%2b', b'/a/+|'), (b'/a/..%41', b'/a/..A|'),
])
def test_complex_uri_terminal_states(tmp_path, target, expected):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; return 200 "$uri|$args"; }') as n:
        assert n.raw(b'GET ' + target + b' HTTP/1.0\r\n\r\n')[::2] == (200, expected)


@pytest.mark.parametrize('snippet,message', [
    ('types_hash_bucket_size 1; types { text/plain ' + 'x' * 80 + '; }',
     'could not build types_hash, you should increase types_hash_bucket_size: 64'),
    ('location / { location ~[ {} }', 'pcre2_compile() failed'),
    ('location / { location ~*[ {} }', 'pcre2_compile() failed'),
    ('location $ { return 200 invalid; }', 'invalid variable name'),
])
def test_configuration_failure_after_partial_http_initialization(tmp_path, snippet, message):
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; ' + snippet + ' }')
    r = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert r.returncode == 1
    assert message.encode() in r.stderr


@pytest.mark.parametrize('reverse', [False, True])
def test_predicate_locations_sort_and_recurse_with_unnamed_locations(tmp_path, reverse):
    locations = [
        'if ($arg_stop) { return 200 stopped; }',
        'location $http_x_one { location /deep { return 200 deep; } return 200 one; }',
        'location $http_x_two { return 200 two; }',
        'location @fallback { return 200 fallback; }',
        'location ~ ^/regex { return 200 regex; }',
        'location / { try_files /absent @fallback; }',
        'location = /exact { return 200 exact; }',
    ]
    if reverse:
        locations.reverse()
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; ' + ' '.join(locations) + ' }') as n:
        assert n.request('/?stop=1')[::2] == (200, b'stopped')
        assert n.request('/other', headers={'X-One': '1'})[::2] == (200, b'one')
        assert n.request('/deep', headers={'X-One': '1'})[::2] == (200, b'deep')
        assert n.request('/other', headers={'X-Two': '1'})[::2] == (200, b'two')
        assert n.request('/regex')[::2] == (200, b'regex')
        assert n.request('/exact')[::2] == (200, b'exact')
        assert n.request('/other')[::2] == (200, b'fallback')
