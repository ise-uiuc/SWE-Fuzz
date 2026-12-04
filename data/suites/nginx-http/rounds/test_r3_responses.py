import gzip
import http.client

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('protocol,fields', [('HTTP/1.1', b''), ('HTTP/1.0', b'Accept-Encoding: gzip\r\n')])
def test_gzip_without_encoding_header_and_with_old_http_version(tmp_path, protocol, fields):
    payload = b'compressible' * 512
    (tmp_path / 'data').write_bytes(payload)
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; root @ROOT@; gzip on; gzip_min_length 1; }') as n:
        code, h, body = n.raw(f'GET /data {protocol}\r\nHost: x\r\nConnection: close\r\n'.encode() + fields + b'\r\n')
        assert (code, h.get('content-encoding'), body) == (200, None, payload)


@pytest.mark.parametrize('cache', [False, True])
@pytest.mark.parametrize('status', [200, 201, 202, 404])
def test_upstream_last_modified_on_success_and_error_statuses(tmp_path, status, cache):
    reason = {200: 'OK', 201: 'Created', 202: 'Accepted', 404: 'Not Found'}[status]
    data = f'HTTP/1.1 {status} {reason}\r\nLast-Modified: Wed, 21 Oct 2015 07:28:00 GMT\r\nContent-Length: 4\r\nConnection: close\r\n\r\nbody'.encode()
    with origin(lambda *a: data) as (up, _):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; location / {{ proxy_pass http://127.0.0.1:{up};
          {'proxy_cache z; proxy_cache_valid any 10m;' if cache else ''} }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;' if cache else '') as n:
            code, h, body = n.request('/')
            assert (code, body) == (status, b'body')
            assert h.get('last-modified') == 'Wed, 21 Oct 2015 07:28:00 GMT'


@pytest.mark.parametrize('mode', ['normal', 'special', 'http09'])
def test_status_variable_before_headers_and_in_header_filter(tmp_path, mode):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      set $before $status; add_header X-Before $before always; add_header X-After $status always;
      location / { return 200 "[$before]"; }
      location = /special { return 404; } }''') as n:
        if mode == 'http09':
            with n.connect() as s:
                s.sendall(b'GET /\r\n')
                f = s.makefile('rb')
                assert f.read() == b'[009]'
                f.close()
        else:
            code, h, body = n.request('/special' if mode == 'special' else '/')
            assert (code, h['x-before'], h['x-after']) == (404 if mode == 'special' else 200, '000', '404' if mode == 'special' else '200')
            if mode == 'normal':
                assert body == b'[000]'
            else:
                assert b'<title>404 Not Found</title>' in body


@pytest.mark.parametrize('value,ignored,duplicate', [('0', False, False), ('1000000', False, False),
    ('invalid', False, False), ('1000000', True, False), ('1000000', False, True)])
def test_accel_limit_rate_header_handling(tmp_path, value, ignored, duplicate):
    headers = [('X-Accel-Limit-Rate', value)] + ([('X-Accel-Limit-Rate', '0')] if duplicate else [])
    with origin(lambda *a: response(b'rate-header', headers=headers)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_pass_header X-Accel-Limit-Rate;
            {'proxy_ignore_headers X-Accel-Limit-Rate;' if ignored else ''} }} }}''') as n:
            code, h, body = n.request('/')
            assert (code, h['x-accel-limit-rate'], body) == (200, value, b'rate-header')
        assert len(records) == 1
        if duplicate:
            assert 'upstream sent duplicate header line: "X-Accel-Limit-Rate: 0"' in (tmp_path / 'error.log').read_text()


def test_directory_without_index_exhausts_content_phase(tmp_path):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; root @ROOT@; }') as n:
        code, h, body = n.request('/')
        assert code == 403 and b'<title>403 Forbidden</title>' in body
    assert 'directory index of "' + str(tmp_path) + '/" is forbidden' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('cache', [False, True])
def test_buffered_head_without_cacheable_response(tmp_path, cache):
    with origin(lambda *a: response(b'discarded')) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up};
            {'proxy_cache z; proxy_cache_valid 10m; proxy_no_cache 1;' if cache else ''} }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;' if cache else '') as n:
            code, h, body = n.request('/', method='HEAD')
            assert (code, h['content-length'], body) == (200, '9', b'')
        assert len(records) == 1
        if cache:
            assert list((tmp_path / 'cache').iterdir()) == []


@pytest.mark.parametrize('snippet,message', [('error_page =404 /x;', 'invalid value "=404"'),
    ('error_page 404 ${bad;', 'the closing bracket in "bad" variable is missing')])
def test_additional_error_page_config_errors(tmp_path, snippet, message):
    import subprocess
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; ' + snippet + ' }')
    r = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert r.returncode == 1 and message.encode() in r.stderr
