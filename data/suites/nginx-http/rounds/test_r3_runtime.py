import gzip
import http.client

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('args', ['', '?a=1&b=two%20words'])
@pytest.mark.parametrize('predicate', [False, True])
def test_proxy_location_automatic_slash_redirect(tmp_path, args, predicate):
    fragment = 'location "/space here/" { proxy_pass http://127.0.0.1:1; }'
    if predicate:
        fragment = 'location $http_x_choose { ' + fragment + ' }'
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; ' + fragment + ' }') as n:
        code, h, body = n.request('/space%20here' + args, headers={'X-Choose': '1'})
        assert (code, h['location']) == (301, f'http://127.0.0.1:{n.port}/space%20here/' + args)
        assert b'<title>301 Moved Permanently</title>' in body


@pytest.mark.parametrize('overwrite,expected', [('', 302), ('=200', 302), ('=301', 301),
    ('=302', 302), ('=303', 303), ('=307', 307), ('=308', 308), ('=404', 302)])
@pytest.mark.parametrize('method', ['GET', 'HEAD', 'POST'])
def test_external_error_page_status(tmp_path, overwrite, expected, method):
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      error_page 404 {overwrite} https://example.test/error?x=$arg_x;
      return 404;
    }}''') as n:
        code, h, body = n.request('/?x=one', method=method, body=b'abc' if method == 'POST' else None)
        assert (code, h['location']) == (expected, 'https://example.test/error?x=one')
        if method == 'HEAD':
            assert body == b''
        else:
            assert f'<title>{expected} '.encode() in body


@pytest.mark.parametrize('mode', ['length', 'unknown', 'nested', 'cycle'])
def test_ssi_capture_limits_and_nested_subrequests(tmp_path, mode):
    marker = b'[an error occurred while processing the directive]'
    (tmp_path / 'outer.shtml').write_text('A<!--# include virtual="/fragment" set="x" --><!--# echo var="x" encoding="none" -->B')
    if mode == 'nested':
        (tmp_path / 'fragment').write_text('C<!--# include virtual="/leaf" set="y" --><!--# echo var="y" encoding="none" -->D')
        fragment = 'location = /fragment { ssi on; default_type text/html; } location = /leaf { return 200 leaf; }'
        with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; root @ROOT@; '
                    'location = /outer.shtml { ssi on; default_type text/html; } ' + fragment + ' }') as n:
            assert n.request('/outer.shtml')[::2] == (200, b'AC' + marker + b'DB')
        assert 'nested in-memory subrequest "/leaf"' in (tmp_path / 'error.log').read_text()
        return
    if mode == 'cycle':
        (tmp_path / 'cycle.shtml').write_text('<!--# include virtual="/cycle.shtml" -->')
        with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; root @ROOT@; '
                    'location / { ssi on; default_type text/html; } }') as n:
            assert n.request('/cycle.shtml')[::2] == (200, marker)
        assert 'subrequests cycle while processing "/cycle.shtml"' in (tmp_path / 'error.log').read_text()
        return
    data = response(b'x' * 65) if mode == 'length' else b'HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n' + b'x' * 65
    with origin(lambda *a: data) as (up, _):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; root @ROOT@;
          location = /outer.shtml {{ ssi on; default_type text/html; }}
          location = /fragment {{ proxy_pass http://127.0.0.1:{up}; subrequest_output_buffer_size 64; }}
        }}''') as n:
            with pytest.raises(http.client.RemoteDisconnected):
                n.request('/outer.shtml')
        assert 'too big subrequest response' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('headers,policy,compressed', [
    ([('Expires', 'not-a-date')], 'expired', False),
    ([('Expires', 'Wed, 21 Oct 2015 07:28:00 GMT'), ('Date', 'not-a-date')], 'expired', False),
    ([('Expires', 'Wed, 21 Oct 2015 07:28:00 GMT')], 'no-cache', False),
    ([('ETag', '"tag"')], 'no_etag', False),
    ([('Last-Modified', 'Wed, 21 Oct 2015 07:28:00 GMT')], 'no_last_modified', False),
    ([], 'no_etag no_last_modified', True),
])
def test_gzip_proxied_invalid_dates_and_validator_policies(tmp_path, headers, policy, compressed):
    payload = b'compressible ' * 256
    with origin(lambda *a: response(payload, headers=headers)) as (up, _):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          gzip on; gzip_types *; gzip_min_length 1; gzip_proxied {policy};
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_pass_header Date; }} }}''') as n:
            code, h, body = n.request('/', headers={'Via': '1.1 proxy', 'Accept-Encoding': 'gzip'})
            assert (code, h.get('content-encoding')) == (200, 'gzip' if compressed else None)
            assert (gzip.decompress(body) if compressed else body) == payload


@pytest.mark.parametrize('sendfile', ['on', 'off'])
def test_dynamic_aio_pool_and_unknown_pool_error(tmp_path, sendfile):
    payload = b'threaded-output' * 1024
    (tmp_path / 'data').write_bytes(payload)
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; root @ROOT@;
      aio threads=$arg_pool; sendfile {sendfile}; output_buffers 1 512; postpone_output 0;
    }}''', main='thread_pool chosen threads=1;') as n:
        assert n.request('/data?pool=chosen')[::2] == (200, payload)
        with n.connect() as s:
            s.sendall(b'GET /data?pool=unknown HTTP/1.0\r\n\r\n')
            r = http.client.HTTPResponse(s)
            r.begin()
            assert (r.status, r.getheader('Content-Length')) == (200, str(len(payload)))
            with pytest.raises(http.client.IncompleteRead) as exc:
                r.read()
            assert exc.value.partial == b''
    assert 'thread pool "unknown" not found' in (tmp_path / 'error.log').read_text()
