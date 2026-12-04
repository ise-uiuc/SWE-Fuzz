import hashlib
import hmac

import pytest

from test_r1_http import cli, response, server
from test_r1_auth_redirect import verify_digest


def assert_signature(request, names, canonical_headers, timestamp, date, service='execute-api', payload_hash=None):
    scope = f'{date}/r/{service}/aws4_request'
    canonical = (f'GET\n/\n\n{canonical_headers}\n{names}\n'
                 + (hashlib.sha256(b'').hexdigest() if payload_hash is None else payload_hash))
    to_sign = f'AWS4-HMAC-SHA256\n{timestamp}\n{scope}\n{hashlib.sha256(canonical.encode()).hexdigest()}'
    key = b'AWS4SECRET'
    for component in [date, 'r', service, 'aws4_request']:
        key = hmac.new(key, component.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
    assert request['headers']['authorization'] == [
        f'AWS4-HMAC-SHA256 Credential=KEY/{scope}, SignedHeaders={names}, Signature={signature}']


@pytest.mark.parametrize('date_header', ['Date', 'X-Amz-Date'])
def test_sigv4_fallback_date_and_header_name_prefixes(run_cli, date_header):
    headers = [f'{date_header}: 20250101T010203Z', 'Host: custom.test',
               'X-Z: last', 'X: one', 'X-A: two', 'x: three', 'x: four',
               'X-Empty;', 'X-Tab:\t\t', 'X-Remove:', 'no-separator', 'X-Space: \t a\t b \t']
    with server([response()]) as (url, requests):
        result = cli(run_cli, '--aws-sigv4', 'aws:amz:r:execute-api', '-u', 'KEY:SECRET',
                     *[arg for value in headers for arg in ['-H', value]], url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    expected = {date_header.lower(): '20250101T010203Z', 'host': 'custom.test',
                'x': 'one,three,four', 'x-a': 'two', 'x-empty': '', 'x-space': 'a b', 'x-z': 'last'}
    names = ';'.join(sorted(expected))
    canonical = ''.join(f'{name}:{expected[name]}\n' for name in sorted(expected))
    assert_signature(requests[0], names, canonical, '20250101T010203Z', '20250101')
    assert requests[0]['headers']['x'] == ['one', 'three', 'four']
    assert 'x-tab' not in requests[0]['headers']
    assert requests[0]['headers'].get('x-amz-date', []) == (['20250101T010203Z'] if date_header == 'X-Amz-Date' else [])


@pytest.mark.parametrize('params,service', [
    ('aws:', 'service'), ('aws::r:execute-api', 'service'),
    ('aws:amz:', 'service'), ('aws:amz:r:', 'service'),
    ('aws:amz:r:execute-api:ignored', 'execute-api'),
    ('aws:amz:r:' + 's' * 64, 's' * 64),
    ('aws:amz:r:' + 's' * 65, 'service'),
])
def test_sigv4_empty_and_bounded_parameter_parts(run_cli, params, service):
    host = 'service.r.example.test'
    # An empty provider1 falls back to provider0, so the signing date key is x-aws-date.
    date_key = 'x-aws-date' if params.startswith('aws:') and (params == 'aws:' or params.startswith('aws::')) else 'x-amz-date'
    with server([response()]) as (url, requests):
        port = url.rsplit(':', 1)[1]
        result = cli(run_cli, '--resolve', f'{host}:{port}:127.0.0.1', '--aws-sigv4', params,
                     '-u', 'KEY:SECRET', '-H', f'{date_key}: 20250101T010203Z',
                     url.replace('127.0.0.1', host))
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    names = 'host;' + date_key
    assert_signature(requests[0], names, f'host:{host}:{port}\n{date_key}:20250101T010203Z\n',
                     '20250101T010203Z', '20250101', service)


@pytest.mark.parametrize('provider', ['x' * 65, ':', ''])
def test_sigv4_provider_limit_and_default(run_cli, provider):
    with server([], expect=False) as (url, requests):
        result = cli(run_cli, '--aws-sigv4', provider, '-u', 'KEY:SECRET',
                     url.replace('127.0.0.1', 'localhost'))
    assert requests == []
    assert result.stdout == ''
    if provider:
        assert result.exit_code == 43
        assert 'first aws-sigv4 provider cannot be empty' in result.stderr
    else:
        assert result.exit_code == 3
        assert 'aws-sigv4: service missing in parameters and hostname' in result.stderr


def test_sigv4_whitespace_date_canonicalization(run_cli):
    with server([response()]) as (url, requests):
        result = cli(run_cli, '--aws-sigv4', 'aws:amz:r:execute-api', '-u', 'KEY:SECRET',
                     '-H', 'Host: custom.test', '-H', 'X-Amz-Date:\t', url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert_signature(requests[0], 'host', 'host:custom.test\n', '', '')
    assert 'x-amz-date' not in requests[0]['headers']


@pytest.mark.parametrize('suffix', [';', ';ignored'])
def test_sigv4_date_header_without_colon(run_cli, suffix):
    with server([], expect=False) as (url, requests):
        result = cli(run_cli, '--aws-sigv4', 'aws:amz:r:execute-api', '-u', 'KEY:SECRET',
                     '-H', 'X-Amz-Date' + suffix, url)
    assert requests == []
    assert (result.exit_code, result.stdout) == (27, '')
    assert 'Out of memory' in result.stderr


def test_digest_flushes_on_origin_change_during_trusted_redirect(run_cli):
    challenge = 'WWW-Authenticate: Digest realm="testrealm", nonce="fixednonce", opaque="opaque-value", algorithm=MD5, qop="auth"'
    with server([response(b'', '401 Unauthorized', [challenge]),
                 lambda req: response(b'', '302 Found', ['Location: http://second.test/end']),
                 response(b'', '401 Unauthorized', [challenge]), response(b'authenticated')]) as (proxy, requests):
        result = cli(run_cli, '-v', '--trace-config', 'all', '--noproxy', '', '-x', proxy,
                     '--digest', '-u', 'alice:secret', '--location-trusted', 'http://first.test/start')
    assert (result.exit_code, result.stdout) == (0, 'authenticated'), result.stderr
    assert 'authorization' not in requests[0]['headers']
    assert 'authorization' not in requests[2]['headers']
    verify_digest(requests[1], 'MD5', 'auth')
    verify_digest(requests[3], 'MD5', 'auth')
    assert 'http_digest, reset on peer change to second.test:80' in result.stderr


@pytest.mark.parametrize('proxy', [False, True])
@pytest.mark.parametrize('oversized', ['path', 'username'])
def test_digest_output_exceeds_4096_byte_limit(run_cli, proxy, oversized):
    path = '/' + ('x' * 4500 if oversized == 'path' else 'start')
    nonce = 'nonce'
    username = 'x' * 4500 if oversized == 'username' else 'alice'
    challenge = f'Digest realm="realm", nonce="{nonce}", algorithm=MD5, qop="auth"'
    status = '407 Proxy Authentication Required' if proxy else '401 Unauthorized'
    key = 'Proxy-Authenticate' if proxy else 'WWW-Authenticate'
    with server([response(b'', status, [key + ': ' + challenge])]) as (url, requests):
        options = (['--noproxy', '', '-x', url, '--proxy-digest', '--proxy-user', username + ':secret']
                   if proxy else ['--digest', '-u', username + ':secret'])
        result = cli(run_cli, *options, ('http://example.test' if proxy else url) + path)
    assert (result.exit_code, result.stdout) == (27, '')
    assert 'Out of memory' in result.stderr
    assert ('proxy-authorization' if proxy else 'authorization') not in requests[0]['headers']


@pytest.mark.parametrize('sha_header,payload_hash,canonical_hash,request_values', [
    ('X-Amz-Content-Sha256: UNSIGNED-PAYLOAD \t', 'UNSIGNED-PAYLOAD', 'UNSIGNED-PAYLOAD', ['UNSIGNED-PAYLOAD']),
    ('X-Amz-Content-Sha256:', '', None, []),
    ('X-Amz-Content-Sha256: \t ', '', None, []),
    ('X-Amz-Content-Sha256;', None, 'generated', ['generated', '']),
])
def test_sigv4_payload_hash_header_empty_and_trailing_blanks(run_cli, sha_header, payload_hash, canonical_hash, request_values):
    empty_hash = hashlib.sha256(b'').hexdigest()
    with server([response()]) as (url, requests):
        result = cli(run_cli, '--aws-sigv4', 'aws:amz:r:s3', '-u', 'KEY:SECRET',
                     '-H', 'Host: fixed.test', '-H', 'X-Amz-Date: 20250101T010203Z', '-H', sha_header, url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    headers = {'host': 'fixed.test', 'x-amz-date': '20250101T010203Z'}
    if canonical_hash is not None:
        headers['x-amz-content-sha256'] = empty_hash + ',' if canonical_hash == 'generated' else canonical_hash
    names = ';'.join(sorted(headers))
    canonical = ''.join(f'{key}:{headers[key]}\n' for key in sorted(headers))
    assert_signature(requests[0], names, canonical, '20250101T010203Z', '20250101', 's3',
                     empty_hash if payload_hash is None else payload_hash)
    assert requests[0]['headers'].get('x-amz-content-sha256', []) == [
        empty_hash if value == 'generated' else value for value in request_values]

