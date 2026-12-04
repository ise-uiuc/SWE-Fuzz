import subprocess

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


def quiet(n):
    n.conf.write_text(n.conf.read_text().replace('error.log info;', 'error.log crit;'))
    return n


@pytest.mark.parametrize('wire,status,title', [
    (b'get / HTTP/1.1\r\nHost: x\r\n\r\n', 400, 'Bad Request'),
    (b'GET / HTTP/2.0\r\nHost: x\r\n\r\n', 505, 'HTTP Version Not Supported'),
    (b'GET / HTTP/1.1\r\n\r\n', 400, 'Bad Request'),
    (b'GET / HTTP/1.1\r\nHost: x\r\nHost: y\r\n\r\n', 400, 'Bad Request'),
    (b'GET http://a..b/ HTTP/1.0\r\n\r\n', 400, 'Bad Request'),
    (b'GET / HTTP/1.0\r\nHost: a..b\r\n\r\n', 400, 'Bad Request'),
    (b'GET /%zz HTTP/1.0\r\n\r\n', 400, 'Bad Request'),
    (b'GET / HTTP/1.0\r\nX: a\x00b\r\n\r\n', 400, 'Bad Request'),
    (b'POST / HTTP/1.1\r\nHost: x\r\nContent-Length: invalid\r\n\r\n', 400, 'Bad Request'),
    (b'POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 0\r\nTransfer-Encoding: chunked\r\n\r\n', 400, 'Bad Request'),
    (b'POST / HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: gzip\r\n\r\n', 501, 'Not Implemented'),
    (b'POST / HTTP/1.0\r\nTransfer-Encoding: chunked\r\n\r\n', 400, 'Bad Request'),
    (b'TRACE / HTTP/1.0\r\n\r\n', 405, 'Not Allowed'),
    (b'CONNECT host:80 HTTP/1.1\r\nHost: host\r\n\r\n', 405, 'Not Allowed'),
    (b'GET /' + b'x' * 1500 + b' HTTP/1.0\r\n\r\n', 414, 'Request-URI Too Large'),
    (b'GET / HTTP/1.0\r\nX: ' + b'x' * 1500 + b'\r\n\r\n', 400, 'Request Header Or Cookie Too Large'),
    (b'GET / HTTP/1.0\r\n' + b'X: x\r\n' * 8 + b'\r\n', 400, 'Request Header Or Cookie Too Large'),
])
def test_rejected_requests_respect_error_log_level(tmp_path, wire, status, title):
    with quiet(Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      large_client_header_buffers 2 1k; max_headers 5; lingering_timeout 50ms;
      return 200 accepted; }''')) as n:
        code, _, body = n.raw(wire)
        assert code == status
        assert f'<title>{status} {title}</title>'.encode() in body
    assert (tmp_path / 'error.log').read_bytes() == b''


@pytest.mark.parametrize('failure', ['length', 'transfer', 'duplicate', 'unsafe', 'oversized'])
def test_upstream_diagnostics_can_be_suppressed(tmp_path, failure):
    data = {
        'length': b'HTTP/1.1 200 OK\r\nContent-Length: nope\r\n\r\n',
        'transfer': b'HTTP/1.1 200 OK\r\nTransfer-Encoding: gzip\r\n\r\n',
        'duplicate': b'HTTP/1.1 200 OK\r\nContent-Length: 0\r\nContent-Length: 0\r\n\r\n',
        'unsafe': response(b'ignored', headers=[('X-Accel-Redirect', '/../unsafe')]),
        'oversized': response(b'ignored', headers=[('X-Large', 'x' * 4096)]),
    }[failure]
    with origin(lambda *a: data) as (up, records):
        with quiet(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_buffer_size 1k; proxy_buffers 4 1k; proxy_busy_buffers_size 2k;
            proxy_next_upstream off; }} }}''')) as n:
            code, _, body = n.request('/')
            assert code == (404 if failure == 'unsafe' else 502)
            assert (b'<title>404 Not Found</title>' if failure == 'unsafe' else b'<title>502 Bad Gateway</title>') in body
        assert len(records) == 1
    assert (tmp_path / 'error.log').read_bytes() == b''


@pytest.mark.parametrize('auth', [False, True])
def test_satisfy_any_failure_runs_post_access_phase(tmp_path, auth):
    (tmp_path / 'file').write_bytes(b'protected')
    (tmp_path / 'users').write_text('alice:{PLAIN}secret\n')
    authentication = 'auth_basic realm; auth_basic_user_file @ROOT@/users;' if auth else ''
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; root @ROOT@;
      location / { satisfy any; deny all; @AUTH@ } }'''.replace('@AUTH@', authentication)) as n:
        code, h, body = n.request('/file')
        assert code == (401 if auth else 403)
        assert (b'<title>401 Authorization Required</title>' if auth else b'<title>403 Forbidden</title>') in body
        assert h.get('www-authenticate') == ('Basic realm="realm"' if auth else None)
    if not auth:
        assert 'access forbidden by rule' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('http,message', [
    ('map $uri $result { ~(?<host>.+) value; default other; }', 'the duplicate "host" variable'),
    ('proxy_cache_path @ROOT@/cache keys_zone=a:1m levels=1:2; '
     'proxy_cache_path @ROOT@/cache keys_zone=b:1m levels=2:1;', 'the same path name'),
    ('limit_req_zone $binary_remote_addr zone=z:1m rate=1r/s; '
     'proxy_cache_path @ROOT@/cache keys_zone=z:1m;', 'is already declared for a different use'),
])
def test_config_hash_and_zone_conflicts(tmp_path, http, message):
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; }', http=http.replace('@ROOT@', str(tmp_path)))
    r = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert r.returncode == 1
    assert message.encode() in r.stderr


def test_duplicate_and_wildcard_mime_lists(tmp_path):
    n = Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      gzip_types text/html text/plain text/plain;
      addition_types *; addition_types text/plain;
      location / { gzip_types *; gzip_types text/xml; return 200 valid; } }''')
    r = subprocess.run(n.args + ['-T'], capture_output=True, timeout=10)
    assert r.returncode == 0
    assert r.stderr.count(b'duplicate MIME type "text/html"') == 1
    assert r.stderr.count(b'duplicate MIME type "text/plain"') == 1
    assert n.conf.read_bytes() in r.stdout


def test_location_comparison_with_multiple_unnamed_blocks(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      if ($arg_first) { return 200 first; }
      if ($arg_second) { return 200 second; }
      location /same { return 200 prefix; }
      location = /same { return 200 exact; }
      location / { return 200 ordinary; }
    }''') as n:
        assert n.request('/?first=1')[::2] == (200, b'first')
        assert n.request('/?second=1')[::2] == (200, b'second')
        assert n.request('/same')[::2] == (200, b'exact')
        assert n.request('/same/more')[::2] == (200, b'prefix')
