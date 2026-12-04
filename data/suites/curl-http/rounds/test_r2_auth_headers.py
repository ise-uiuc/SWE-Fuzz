import hashlib
import hmac
from urllib.parse import quote, parse_qsl

import pytest

from test_r1_http import cli, response, server
from test_r1_auth_redirect import digest_fields


def verify_md5(request, username, password):
    fields = digest_fields(request['headers']['authorization'][0])
    assert fields['username'] == username
    assert fields['realm'] == 'realm'
    assert fields['nonce'] == 'nonce'
    assert fields['qop'] == 'auth'
    assert fields['nc'] == '00000001'
    md5 = lambda text: hashlib.md5(text.encode()).hexdigest()
    ha1 = md5(f'{username}:realm:{password}')
    ha2 = md5(f"{request['line'].split()[0]}:{fields['uri']}")
    assert fields['response'] == md5(f"{ha1}:nonce:{fields['nc']}:{fields['cnonce']}:auth:{ha2}")


@pytest.mark.parametrize('next_operation', [False, True])
def test_digest_credentials_change_on_same_origin(run_cli, next_operation):
    challenge = 'WWW-Authenticate: Digest realm="realm", nonce="nonce", algorithm=MD5, qop="auth"'
    with server([response(b'', '401 Unauthorized', [challenge]), response(b'one'),
                 response(b'', '401 Unauthorized', [challenge]), response(b'two')]) as (url, requests):
        if next_operation:
            result = cli(run_cli, '-v', '--trace-config', 'all', '--digest', '-u', 'alice:secret', url + '/one',
                         '--next', '-sS', '--noproxy', '*', '--digest', '-u', 'bob:other', url + '/two')
        else:
            result = cli(run_cli, '-v', '--trace-config', 'all', '--digest',
                         url.replace('http://', 'http://alice:secret@') + '/one',
                         url.replace('http://', 'http://bob:other@') + '/two')
    assert (result.exit_code, result.stdout) == (0, 'onetwo'), result.stderr
    assert 'authorization' not in requests[0]['headers']
    assert 'authorization' not in requests[2]['headers']
    verify_md5(requests[1], 'alice', 'secret')
    verify_md5(requests[3], 'bob', 'other')
    assert 'Server auth using Digest' in result.stderr


@pytest.mark.parametrize('headers,expected', [
    (['Connection: first', 'Connection: second'], ['first', 'second']),
    (['Connection:', 'Connection: second'], ['second']),
    (['Connection;', 'Connection: second'], ['second']),
    (['Connection : first', 'Connection: second'], ['second']),
    (['ConnectionX: ignore', 'Connection: first', 'Connection: second'], ['first', 'second']),
    (['Connection:   ', 'Connection: second'], ['second']),
])
def test_connection_header_order_and_empty_values(run_cli, headers, expected):
    options = [option for header in headers for option in ['-H', header]]
    with server([response()]) as (url, requests):
        result = cli(run_cli, '--tr-encoding', *options, url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    expected = list(expected)
    expected[0] += ', TE'
    assert requests[0]['headers']['connection'] == expected
    assert requests[0]['headers']['te'] == ['gzip']


@pytest.mark.parametrize('service', ['s3express', 's3-outposts', 's3-object-lambda', 'execute-api'])
def test_sigv4_service_path_rules_and_verbose_signing(run_cli, service):
    path = '/a%2Fb/$x~'
    query = 'z=2&a=2&a=1&=blank&=blank&flag&short=%&half=%a&nul=%00&plus=%2b'
    host = 'service.region.example.test'
    with server([response()]) as (url, requests):
        port = url.rsplit(':', 1)[1]
        result = cli(run_cli, '-v', '--trace-config', 'all', '--resolve', f'{host}:{port}:127.0.0.1',
                     '--aws-sigv4', f'aws:amz:region:{service}', '-u', 'KEY:SECRET',
                     '-H', 'X-Amz-Date: 20250101T010203Z',
                     url.replace('127.0.0.1', host) + path + '?' + query)
    assert (result.exit_code, result.stdout) == (0, 'ok'), result.stderr
    scope = f'20250101/region/{service}/aws4_request'
    canonical_path = quote(path, safe='/-_.~') if service == 'execute-api' else path
    canonical_query = '&'.join((k or '(nil)') + '=' + v for k, v in sorted(
        (quote(k, safe='-_.~'), quote(v, safe='-_.~')) for k, v in parse_qsl(query, keep_blank_values=True)))
    names = 'host;x-amz-date'
    canonical = (f'GET\n{canonical_path}\n{canonical_query}\nhost:{host}:{port}\n'
                 f'x-amz-date:20250101T010203Z\n\n{names}\n' + hashlib.sha256(b'').hexdigest())
    to_sign = f'AWS4-HMAC-SHA256\n20250101T010203Z\n{scope}\n{hashlib.sha256(canonical.encode()).hexdigest()}'
    key = b'AWS4SECRET'
    for component in ['20250101', 'region', service, 'aws4_request']:
        key = hmac.new(key, component.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
    assert requests[0]['headers']['authorization'] == [
        f'AWS4-HMAC-SHA256 Credential=KEY/{scope}, SignedHeaders={names}, Signature={signature}']
    assert 'aws_sigv4: Signature - ' + signature in result.stderr


@pytest.mark.parametrize('auth_options,expected', [
    (['-u', ':'], None),
    (['-u', ':password'], 'Basic OnBhc3N3b3Jk'),
    (['--oauth2-bearer', 'token', '-H', 'Authorization: custom'], 'custom'),
])
def test_empty_credentials_and_explicit_bearer_header(run_cli, auth_options, expected):
    with server([response()]) as (url, requests):
        result = cli(run_cli, '-v', '--trace-config', 'all', *auth_options, url)
    assert (result.exit_code, result.stdout) == (0, 'ok'), result.stderr
    assert requests[0]['headers'].get('authorization', []) == ([] if expected is None else [expected])
