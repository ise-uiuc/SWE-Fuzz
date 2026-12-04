from urllib.parse import quote

import pytest

from test_r1_http import cli, response, server, tls_context
from test_r1_auth_redirect import verify_digest


@pytest.mark.parametrize('fail', [False, True])
@pytest.mark.parametrize('challenge', ['Unknown realm="local"', 'Bearer realm="local"', ''])
def test_proxy_anyauth_with_no_usable_challenge(run_cli, challenge, fail):
    headers = ['Proxy-Authenticate: ' + challenge] if challenge else []
    with server([response(b'denied', '407 Proxy Authentication Required', headers)]) as (proxy, requests):
        result = cli(run_cli, '--noproxy', '', '-x', proxy, '--proxy-anyauth', '--proxy-user', 'alice:secret',
                     *(['-f'] if fail else []), 'http://example.test/')
    assert (result.exit_code, result.stdout, result.stderr) == (
        (22, '', 'curl: (22) The requested URL returned error: 407\n') if fail else (0, 'denied', ''))
    assert 'proxy-authorization' not in requests[0]['headers']


@pytest.mark.parametrize('mode', ['header', 'empty'])
def test_digest_custom_headers_during_bodyless_auth_probe(run_cli, mode):
    challenge = 'WWW-Authenticate: Digest realm="testrealm", nonce="fixednonce", opaque="opaque-value", algorithm=MD5, qop="auth"'
    options = ['-H', 'X-Extra: value', '-H', 'Content-Length: 7'] if mode == 'header' else ['-H', 'X-Extra;']
    with server([response(b'', '401 Unauthorized', [challenge]), response()]) as (url, requests):
        result = cli(run_cli, '--digest', '-u', 'alice:secret', '-d', 'payload', *options, url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[0]['headers']['content-length'] == ['0']
    assert requests[0]['body'] == b''
    assert requests[1]['headers']['content-length'] == ['7']
    assert requests[1]['body'] == b'payload'
    assert [r['headers']['x-extra'] for r in requests] == ([['value'], ['value']] if mode == 'header' else [[''], ['']])
    verify_digest(requests[1], 'MD5', 'auth')


def test_ftp_proxy_encodes_reserved_credential_characters(run_cli):
    username = 'Az09-._~!$&()*+,;=?[]{}<>^`|'
    password = 'pass ?=+%/@é'
    with server([response()]) as (proxy, requests):
        result = cli(run_cli, '--noproxy', '', '-x', proxy, '-u', username + ':' + password,
                     'ftp://example.test/path')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[0]['line'] == 'GET ftp://' + quote(username, safe='-._~') + ':' + quote(password, safe='-._~') + '@example.test/path HTTP/1.1'


@pytest.mark.parametrize('condition,last_modified,output,message', [
    ('Thu, 01 Jan 1970 00:00:00 GMT', 'Wed, 21 Oct 2020 07:28:00 GMT', 'body|200', None),
    ('Wed, 21 Oct 2020 07:28:00 GMT', 'Wed, 21 Oct 2015 07:28:00 GMT', '|304', 'The requested document is not new enough'),
    ('-Wed, 21 Oct 2015 07:28:00 GMT', 'Wed, 21 Oct 2020 07:28:00 GMT', '|304', 'The requested document is not old enough'),
])
def test_verbose_time_conditions_and_epoch_zero(run_cli, condition, last_modified, output, message):
    with server([response(b'body', headers=['Last-Modified: ' + last_modified])]) as (url, _):
        result = cli(run_cli, '-v', '-z', condition, '-w', '|%{response_code}', url)
    assert (result.exit_code, result.stdout) == (0, output)
    if message:
        assert message in result.stderr
    else:
        assert '> If-Modified-Since: Thu, 01 Jan 1970 00:00:00 GMT' in result.stderr


def test_head_resume_does_not_require_content_range(run_cli):
    raw = response(b'', headers=['Content-Range: nonsense'])
    with server([raw]) as (url, requests):
        result = cli(run_cli, '-I', '-C', '3', url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, raw.decode().replace('\r\n', '\n'), '')
    assert requests[0]['line'] == 'HEAD / HTTP/1.1'
    assert requests[0]['headers']['range'] == ['bytes=3-']


def test_altsvc_expiration_outside_calendar_range_aborts_save(run_cli, tmp_path, tls_context):
    ctx, cert = tls_context
    cache = tmp_path / 'altsvc'
    cache.write_text('h1 old.test 443 h1 dest.test 8443 "20990101 00:00:00" 0 0\n')
    with server([response(headers=['Alt-Svc: h1="dest.test:8443"; ma=9223372036854775807'])], tls=ctx) as (url, _):
        result = cli(run_cli, '--cacert', str(cert), '--alt-svc', str(cache),
                     url.replace('127.0.0.1', 'localhost'))
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    # The bounded calendar conversion fails, and save unlinks its temporary
    # file instead of committing a partially written cache.
    assert cache.read_bytes() == b''
    assert sorted(p.name for p in tmp_path.iterdir()) == ['altsvc', 'cert.pem', 'key.pem']


@pytest.mark.parametrize('header', ['Connection:', 'Connection: x'])
def test_http10_empty_connection_value_and_token_mismatch(run_cli, header):
    raw = f'HTTP/1.0 200 OK\r\n{header}\r\nContent-Length: 2\r\n\r\nok'.encode()
    with server([raw]) as (url, _):
        result = cli(run_cli, url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')


@pytest.mark.parametrize('zone,expected', [('25eth0', 'eth0'), ('250', '0')])
def test_ipv6_zone_percent_escape_prefixes(run_cli, zone, expected):
    with server([response()]) as (proxy, requests):
        result = cli(run_cli, '-g', '--noproxy', '', '-x', proxy,
                     'http://[fe80::1%' + zone + ']:8080/path', '-w', '|%{url.zoneid}')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok|' + expected, '')
    assert requests[0]['line'] == 'GET http://[fe80::1%25' + expected + ']:8080/path HTTP/1.1'


@pytest.mark.parametrize('zone', ['a' * 16, '25' + 'a' * 16, 'a!b', 'a/b', '25'])
def test_ipv6_zone_invalid_chars_and_size(run_cli, zone):
    result = cli(run_cli, '-g', 'http://[fe80::1%' + zone + ']:8080/path')
    assert (result.exit_code, result.stdout, result.stderr) == (3, '', 'curl: (3) URL rejected: Bad IPv6 address\n')
