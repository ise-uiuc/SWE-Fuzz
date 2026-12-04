import gzip

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('policy,upstream_headers,request_headers,extra', [
    ('expired', [('Expires', 'Wed, 21 Oct 2015 07:28:00 GMT')], {}, ''),
    ('no_etag', [], {'Authorization': 'Basic dXNlcjpwYXNz'}, ''),
    ('no_last_modified', [], {}, ''),
    ('any', [], {'User-Agent': 'Mozilla/4.0 (compatible; MSIE 6.0; Windows NT 5.1)'}, ''),
    ('any', [], {}, 'gzip_disable BlockedBrowser;'),
])
def test_gzip_without_origin_date_and_optional_request_headers(
        tmp_path, policy, upstream_headers, request_headers, extra):
    payload = b'compressible policy response ' * 128
    with origin(lambda *a: response(payload, headers=[('Content-Type', 'text/plain')]
                                   + upstream_headers)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          gzip on; gzip_types text/plain; gzip_min_length 1; gzip_proxied {policy};
          {extra}
          location / {{ proxy_pass http://127.0.0.1:{up}; }} }}''') as n:
            code, headers, body = n.request('/', headers={
                'Accept-Encoding': 'gzip', 'Via': '1.1 proxy', **request_headers})
            assert (code, headers['content-encoding']) == (200, 'gzip')
            assert gzip.decompress(body) == payload
        assert len(records) == 1


def test_document_root_with_constant_root_and_alias(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      root @ROOT@/root;
      location / { return 200 "$document_root|$request_filename"; }
      location /alias/ { alias @ROOT@/target/;
        return 200 "$document_root|$request_filename"; }
    }''') as n:
        assert n.request('/file')[::2] == (
            200, f'{tmp_path}/root|{tmp_path}/root/file'.encode())
        assert n.request('/alias/file')[::2] == (
            200, f'{tmp_path}/target/|{tmp_path}/target/file'.encode())


@pytest.mark.parametrize('target', [b'/a\x00b', b'/a%00b'])
def test_ssi_include_rejects_literal_and_escaped_nul(tmp_path, target):
    (tmp_path / 'page.shtml').write_bytes(
        b'before<!--# include virtual="' + target + b'" -->after')
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      root @ROOT@; ssi on; default_type text/html;
    }''') as n:
        assert n.request('/page.shtml')[::2] == (
            200, b'before[an error occurred while processing the directive]after')
    assert b'unsafe URI "/a\x00b" was detected' in (tmp_path / 'error.log').read_bytes()


@pytest.mark.parametrize('vary', ['on', 'off'])
def test_gzip_static_subrequest_uses_uncompressed_file(tmp_path, vary):
    payload = b'fragment contents'
    compressed = gzip.compress(payload, mtime=0)
    (tmp_path / 'piece.txt').write_bytes(payload)
    (tmp_path / 'piece.txt.gz').write_bytes(compressed)
    (tmp_path / 'page.shtml').write_bytes(
        b'before<!--# include virtual="/piece.txt" -->after')
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; root @ROOT@;
      gzip_static on; gzip_vary {vary}; default_type text/plain;
      location = /page.shtml {{ gzip_static off; ssi on; default_type text/html; }}
    }}''') as n:
        code, headers, body = n.request('/piece.txt', headers={'Accept-Encoding': 'gzip'})
        assert (code, headers['content-encoding'], body) == (200, 'gzip', compressed)
        code, headers, body = n.request('/page.shtml', headers={'Accept-Encoding': 'gzip'})
        assert (code, body) == (200, b'before' + payload + b'after')
        assert 'content-encoding' not in headers
