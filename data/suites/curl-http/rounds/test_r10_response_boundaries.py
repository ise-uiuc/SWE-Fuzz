import hashlib
import hmac
import json

import pytest

from test_r1_caches import cache_rows, cookie_rows
from test_r1_http import cli, response, server, tls_context


@pytest.mark.parametrize('secure,caches', [(False, False), (False, True), (True, True)])
def test_short_response_field_names_reach_keyword_length_checks(run_cli, tmp_path, tls_context, secure, caches):
    context, cert = tls_context
    jar, alt, hsts = [tmp_path / name for name in ('cookies', 'altsvc', 'hsts')]
    # These are legal extension fields. Their initial letters select curl's
    # specialized handlers, but none is long enough to name a known field.
    fields = ['A', 'C', 'L', 'P', 'R', 'S', 'T', 'W']
    headers = [name + ': short' for name in fields]
    with server([response(headers=headers)], tls=context if secure else None) as (url, requests):
        options = ['-c', str(jar), '--alt-svc', str(alt), '--hsts', str(hsts)] if caches else []
        result = cli(run_cli, '--cacert', str(cert), '-R',
                     '-z', 'Wed, 21 Oct 2015 07:28:00 GMT', *options,
                     '-w', '|%{header_json}|%{content_type}',
                     url.replace('127.0.0.1', 'localhost') if secure else url)
    assert (result.exit_code, result.stderr) == (0, '')
    body, encoded, content_type = result.stdout.split('|')
    assert (body, content_type) == ('ok', '')
    assert json.loads(encoded) == {
        'content-length': ['2'], 'connection': ['close'],
        **{name.lower(): ['short'] for name in fields},
    }
    assert requests[0]['line'] == 'GET / HTTP/1.1'
    assert requests[0]['headers']['if-modified-since'] == ['Wed, 21 Oct 2015 07:28:00 GMT']
    if caches:
        assert cookie_rows(jar) == cache_rows(alt) == cache_rows(hsts) == []


@pytest.mark.parametrize('version,header,proxy', [
    ('1.0', 'Connection:keep-alive', False),
    ('1.0', 'Connection:', False),
    ('1.0', 'Proxy-Connection:keep-alive', True),
    ('1.0', 'Proxy-Connection:', True),
    ('1.1', 'Proxy-Connection:close', True),
    ('1.1', 'Proxy-Connection:', True),
])
def test_connection_values_at_keyword_minimum_length(run_cli, version, header, proxy):
    raw = (f'HTTP/{version} 200 OK\r\nContent-Length: 2\r\n{header}\r\n\r\nok').encode()
    with server([raw]) as (url, requests):
        opts = ['--noproxy', '', '-x', url] if proxy else []
        target = 'http://origin.test/' if proxy else url
        result = cli(run_cli, '-v', *opts, '-w', '|%header{' + header.split(':')[0] + '}', target)
    assert (result.exit_code, result.stdout) == (0, 'ok|' + header.split(':', 1)[1])
    assert ('HTTP/1.0 connection set to keep alive' in result.stderr) == (header == 'Connection:keep-alive')
    assert ('HTTP/1.0 proxy connection set to keep alive' in result.stderr) == (header == 'Proxy-Connection:keep-alive')
    assert ('HTTP/1.1 proxy connection set close' in result.stderr) == (header == 'Proxy-Connection:close')
    assert requests[0]['line'] == 'GET ' + ('http://origin.test/' if proxy else '/') + ' HTTP/1.1'


@pytest.mark.parametrize('timestamp', ['/', ':', '@', '[', '`', '{', '20250101T010203Z:', 'abcdefghijklmnop'])
def test_sigv4_date_alphanumeric_boundaries_have_exact_signatures(run_cli, timestamp):
    # Curl accepts a 16-byte alphanumeric prefix, with no calendar validation.
    signing_time = timestamp[:16] if len(timestamp) >= 16 else ''
    date = signing_time[:8]
    scope = date + '/r/svc/aws4_request'
    names = 'host;x-amz-date'
    canonical = ('GET\n/\n\nhost:fixed.test\nx-amz-date:' + timestamp + '\n\n' + names + '\n'
                 + hashlib.sha256(b'').hexdigest())
    to_sign = 'AWS4-HMAC-SHA256\n' + signing_time + '\n' + scope + '\n' + hashlib.sha256(canonical.encode()).hexdigest()
    key = b'AWS4SECRET'
    for part in [date, 'r', 'svc', 'aws4_request']:
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
    with server([response()]) as (url, requests):
        result = cli(run_cli, '--aws-sigv4', 'aws:amz:r:svc', '-u', 'KEY:SECRET',
                     '-H', 'Host: fixed.test', '-H', 'X-Amz-Date: ' + timestamp, url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[0]['headers']['x-amz-date'] == [timestamp]
    assert requests[0]['headers']['authorization'] == [
        f'AWS4-HMAC-SHA256 Credential=KEY/{scope}, SignedHeaders={names}, Signature={signature}']


@pytest.mark.parametrize('raw,allow09,code,body,message', [
    (b'other\n', False, 52, '', 'Empty reply from server'),
    (b'other', False, 52, '', 'Empty reply from server'),
    (b'other\n', True, 52, '', 'Empty reply from server'),
    (b'RTSP/1.0\r\n\r\n', False, 8, '', 'Weird server reply'),
])
def test_rtsp_bad_protocol_prefix_and_missing_status(run_cli, raw, allow09, code, body, message):
    with server([raw]) as (url, requests):
        result = cli(run_cli, *(['--http0.9'] if allow09 else []), url.replace('http:', 'rtsp:'))
    assert (result.exit_code, result.stdout) == (code, body)
    assert result.stderr == (f'curl: ({code}) {message}\n' if message else '')
    assert requests[0]['line'] == 'OPTIONS * RTSP/1.0'


@pytest.mark.parametrize('url', ['http://:80/', 'http://:bad/', 'http://user@:80/'])
def test_empty_authority_hostname_overrides_port_errors(run_cli, url):
    result = cli(run_cli, '-g', url)
    assert (result.exit_code, result.stdout, result.stderr) == (3, '', 'curl: (3) URL rejected: No host present\n')


@pytest.mark.parametrize('header', ['=' + '":443"', 'x' * 4096 + '="dest.test:443"',
                                  'h1="dest.test:443"; ' + 'x' * 4096 + '=1'])
def test_altsvc_protocol_and_parameter_name_limits(run_cli, tmp_path, tls_context, header):
    context, _ = tls_context
    cache = tmp_path / 'altsvc'
    row = 'h1 untouched.test 443 h1 dest.test 8443 "20990101 00:00:00" 0 0'
    cache.write_text(row + '\n')
    # An unknown protocol leaves the cache untouched; an overlong parameter
    # stops parameter parsing but still accepts the preceding destination.
    with server([response(headers=['Alt-Svc: ' + header])], tls=context) as (url, requests):
        result = cli(run_cli, '-k', '--alt-svc', str(cache), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    rows = cache_rows(cache)
    assert rows[0] == row
    if header.startswith('h1='):
        # Default expiry is clock-dependent; the routing and persistence
        # fields are fully specified, and no generated timestamp is asserted.
        assert len(rows) == 2
        parts = rows[1].split()
        assert parts[:6] == ['h1', '127.0.0.1', url.rsplit(':', 1)[1], 'h1', 'dest.test', '443']
        assert parts[-2:] == ['0', '0']
    else:
        assert rows == [row]
    assert requests[0]['line'] == 'GET / HTTP/1.1'
