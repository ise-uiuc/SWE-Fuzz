import gzip
import hashlib
import http.client
import subprocess

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r6_diagnostics import quiet


@pytest.mark.parametrize('wire,mode,expected', [
    (b'GET /unfinished', 'eof', 'GET /unfinished'),
    (b'GET / HTTP/1.', 'timeout', 'GET / HTTP/1.'),
    (b'G3T / HTTP/1.1\r\n', 'reply', 'G3T / HTTP/1.1'),
    (b'G3T / HTTP/1.1\n', 'reply', 'G3T / HTTP/1.1'),
    (b'\r\n\r\n', 'eof', ''),
])
def test_request_variable_reconstruction_without_error_logging(tmp_path, wire, mode, expected):
    with quiet(Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_header_timeout 50ms; lingering_close off;
      access_log @ROOT@/requests.log result; return 200 accepted; }''',
      http="map $request $line { default '[$request]'; } log_format result '$line|$status';")) as n:
        with n.connect() as sock:
            sock.sendall(wire)
            if mode == 'reply':
                r = http.client.HTTPResponse(sock)
                r.begin()
                assert r.status == 400
                assert b'<title>400 Bad Request</title>' in r.read()
            else:
                if mode == 'eof':
                    sock.shutdown(1)
                assert sock.recv(1) == b''
    assert (tmp_path / 'requests.log').read_text() == f'[{expected}]|{408 if mode == "timeout" else 400}\n'
    assert (tmp_path / 'error.log').read_bytes() == b''


@pytest.mark.parametrize('http,server,message', [
    ('', 'server_name bad/name;', 'server name "bad/name" has suspicious symbols'),
    ('', 'server_name ~[;', 'pcre2_compile() failed'),
    ('types { text/plain ' + 'x' * 80 + '; }', 'types_hash_bucket_size 1;',
     'could not build types_hash, you should increase types_hash_bucket_size: 64'),
    ('', 'auth_basic one; auth_basic two;', '"auth_basic" directive is duplicate'),
    ('', 'auth_basic "${}";', 'invalid variable name'),
    ('', 'secure_link "${}";', 'invalid variable name'),
    ('', 'early_hints "${}";', 'invalid variable name'),
    ('', 'client_body_early_read "${}";', 'invalid variable name'),
])
def test_configuration_diagnostics_in_core_and_complex_values(tmp_path, http, server, message):
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; ' + server + ' }', http=http)
    r = subprocess.run(n.args + ['-T'], capture_output=True, timeout=10)
    assert r.returncode == (0 if 'suspicious' in message else 1)
    assert message.encode() in r.stderr
    if r.returncode == 0:
        assert n.conf.read_bytes() in r.stdout


def test_uppercase_regex_server_name_matches_case_insensitively(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; return 200 default; }
      server { listen 127.0.0.1:@PORT@; server_name ~^UPPER[0-9]+[.]TEST$;
        return 200 matched; }''') as n:
        assert n.request('/', headers={'Host': 'upper12.test'})[::2] == (200, b'matched')
        assert n.request('/', headers={'Host': 'different.test'})[::2] == (200, b'default')


@pytest.mark.parametrize('encoding,compressed', [
    ('gzi', False), ('gzip; q=1 ', True), ('gzip; q=0.01 ', True),
    ('gzip; q=0.01, br', True), ('gzip; q=0.00, br', False),
])
def test_gzip_quantity_delimiter_boundaries(tmp_path, encoding, compressed):
    payload = b'compressible content ' * 128
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      gzip on; gzip_types text/plain; gzip_min_length 1; return 200 "''' + payload.decode() + '''"; }''') as n:
        code, h, body = n.request('/', headers={'Accept-Encoding': encoding})
        assert code == 200
        assert h.get('content-encoding') == ('gzip' if compressed else None)
        assert (gzip.decompress(body) if compressed else body) == payload


def test_gzip_proxied_expiration_with_invalid_upstream_date(tmp_path):
    payload = b'compressible content ' * 128
    with origin(lambda *a: response(payload, headers=[('Content-Type', 'text/plain'),
        ('Date', 'invalid-date'), ('Expires', 'Wed, 21 Oct 2015 07:28:00 GMT')])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          gzip on; gzip_types text/plain; gzip_min_length 1; gzip_proxied expired;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_pass_header Date; }} }}''') as n:
            code, h, body = n.request('/', headers={'Via': '1.1 proxy', 'Accept-Encoding': 'gzip'})
            assert (code, h['date'], h.get('content-encoding'), body) == (200, 'invalid-date', None, payload)
        assert len(records) == 1


@pytest.mark.parametrize('destination', ['directory', 'parent_file'])
def test_cache_commit_failure_does_not_create_a_hit(tmp_path, destination):
    cache = tmp_path / 'cache'
    key = hashlib.md5(b'/object').hexdigest()
    target = cache / (key[-1:] if destination == 'parent_file' else '') / key

    def reply(*args):
        if destination == 'directory':
            target.mkdir(exist_ok=True)
        else:
            parent = target.parent
            if parent.is_dir():
                parent.rmdir()
            parent.write_bytes(b'blocked')
        return response(b'uncached')

    with origin(reply) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_valid 10m;
            add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {cache} keys_zone=z:1m ' + ('levels=1;' if destination == 'parent_file' else ';')) as n:
            for _ in range(2):
                code, h, body = n.request('/object')
                assert (code, h['x-cache'], body) == (200, 'MISS', b'uncached')
        assert len(records) == 2
    log = (tmp_path / 'error.log').read_text()
    assert ('Is a directory' if destination == 'directory' else 'Not a directory') in log
    assert target.is_dir() if destination == 'directory' else target.parent.read_bytes() == b'blocked'


@pytest.mark.parametrize('status', [301, 302, 303, 307, 308])
def test_external_error_page_discard_rejects_invalid_chunked_body(tmp_path, status):
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      lingering_close off; error_page 404 ={status} https://example.test/error;
      return 404; }}''') as n:
        code, h, body = n.raw(b'POST / HTTP/1.1\r\nHost: x\r\nConnection: close\r\nTransfer-Encoding: chunked\r\n\r\nZ\r\n')
        assert (code, h['location'], h['connection']) == (status, 'https://example.test/error', 'close')
        assert f'<title>{status} '.encode() in body
    assert 'client sent invalid chunked body' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('error_page', [False, True])
def test_msie_refresh_escapes_quotes_in_redirect(tmp_path, error_page):
    directive = 'error_page 404 =302 "https://example.test/a\\\"b"; return 404;' if error_page else 'return 302 "https://example.test/a\\\"b";'
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; msie_refresh on; ' + directive + ' }') as n:
        code, h, body = n.request('/', headers={'User-Agent': 'MSIE 6.0'})
        expected = b'<html><head><meta http-equiv="Refresh" content="0; URL=https://example.test/a%22b"></head><body></body></html>\r\n'
        assert (code, h.get('location'), h['content-length'], body) == (200, None, str(len(expected)), expected)
