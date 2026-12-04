import hashlib
import hmac

import pytest

from test_r1_caches import cache_rows, cookie_rows
from test_r1_http import cli, response, server, tls_context
from test_r3_auth import assert_signature


@pytest.mark.parametrize('query,canonical_query', [
    ('&', ''), ('&&&', ''), ('a=1', 'a=1'), ('&a=1', 'a=1'),
    ('a=1&', 'a=1'), ('a=1&&b=2&&', 'a=1&b=2'),
    ('&&flag&&a=&&', 'a=&flag='),
])
def test_sigv4_discards_empty_query_components(run_cli, query, canonical_query):
    names = 'host;x-amz-date'
    headers = 'host:fixed.test\nx-amz-date:20250101T010203Z\n'
    scope = '20250101/r/execute-api/aws4_request'
    canonical = f'GET\n/\n{canonical_query}\n{headers}\n{names}\n' + hashlib.sha256(b'').hexdigest()
    to_sign = 'AWS4-HMAC-SHA256\n20250101T010203Z\n' + scope + '\n' + hashlib.sha256(canonical.encode()).hexdigest()
    key = b'AWS4SECRET'
    for part in ['20250101', 'r', 'execute-api', 'aws4_request']:
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
    with server([response()]) as (url, requests):
        result = cli(run_cli, '--aws-sigv4', 'aws:amz:r:execute-api', '-u', 'KEY:SECRET',
                     '-H', 'Host: fixed.test', '-H', 'X-Amz-Date: 20250101T010203Z', url + '/?' + query)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[0]['line'] == 'GET /?' + query + ' HTTP/1.1'
    assert requests[0]['headers']['authorization'] == [
        f'AWS4-HMAC-SHA256 Credential=KEY/{scope}, SignedHeaders={names}, Signature={signature}']


def test_sigv4_with_all_canonical_headers_suppressed(run_cli):
    with server([response()]) as (url, requests):
        result = cli(run_cli, '--aws-sigv4', 'aws:amz:r:execute-api', '-u', 'KEY:SECRET',
                     '-H', 'Host:', '-H', 'X-Amz-Date: \t', url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert_signature(requests[0], '(nil)', '(nil)', '', '')
    assert 'host' not in requests[0]['headers']
    assert 'x-amz-date' not in requests[0]['headers']


@pytest.mark.parametrize('zone,normalized', [
    ('%2525eth0', '%25eth0'), ('%2525', '%2525'),
    ('%252', '%252'), ('%25lo', '%25lo'),
])
def test_forward_proxy_normalizes_ipv6_zone_identifier(run_cli, zone, normalized):
    target = 'http://[::1' + zone + ']:8080/path'
    with server([response()]) as (proxy, requests):
        result = cli(run_cli, '-g', '--noproxy', '', '-x', proxy, target)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[0]['line'] == 'GET http://[::1' + normalized + ']:8080/path HTTP/1.1'
    assert requests[0]['headers']['host'] == ['[::1]:8080']


@pytest.mark.parametrize('target', ['ordinary.test:', '[::1]:'])
def test_schemeless_url_with_empty_port_is_rejected(run_cli, target):
    result = cli(run_cli, '-g', target)
    assert (result.exit_code, result.stdout, result.stderr) == (
        3, '', 'curl: (3) URL rejected: Port number was not a decimal number between 0 and 65535\n')


@pytest.mark.parametrize('headers,expected', [
    (['Cookie: override=one'], ['override=one']),
    (['Cookie:'], []),
    (['Cookie;'], ['']),
])
def test_custom_cookie_header_suppresses_manual_cookie_string(run_cli, headers, expected):
    with server([response()]) as (url, requests):
        result = cli(run_cli, '-b', 'manual=two', *[x for h in headers for x in ['-H', h]], url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[0]['headers'].get('cookie', []) == expected


def test_tailmatching_cookie_on_different_subdomain_is_filtered(run_cli, tmp_path):
    source, jar = tmp_path / 'source', tmp_path / 'jar'
    source.write_text('other.example.test\tTRUE\t/\tFALSE\t0\ta\tv\n')
    with server([response()]) as (url, requests):
        port = url.rsplit(':', 1)[1]
        result = cli(run_cli, '--resolve', f'origin.example.test:{port}:127.0.0.1',
                     '-b', str(source), '-c', str(jar), url.replace('127.0.0.1', 'origin.example.test'))
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[0]['headers'].get('cookie', []) == []
    assert cookie_rows(jar) == ['.other.example.test\tTRUE\t/\tFALSE\t0\ta\tv']


def test_hsts_longest_subdomain_match_precedes_shorter_match(run_cli, tmp_path, tls_context):
    context, _ = tls_context
    cache = tmp_path / 'hsts'
    rows = ['.deep.example.test "unlimited"', '.example.test "unlimited"']
    cache.write_text('\n'.join(rows) + '\n')
    host = 'leaf.deep.example.test'
    with server([response()], tls=context) as (url, requests):
        port = url.rsplit(':', 1)[1]
        target = url.replace('https:', 'http:').replace('127.0.0.1', host)
        result = cli(run_cli, '-k', '--hsts', str(cache), '--resolve', f'{host}:{port}:127.0.0.1',
                     '-w', '|%{url_effective}', target)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok|' + target.replace('http:', 'https:') + '/', '')
    assert requests[0]['headers']['host'] == [host + ':' + port]
    assert cache_rows(cache) == rows


@pytest.mark.parametrize('scheme', ['http', 'ftp'])
def test_range_header_formatting_limit(run_cli, tmp_path, scheme):
    config = tmp_path / 'curl.conf'
    config.write_text('range = "' + '1' * 8000000 + '"\n')
    with server([], expect=False) as (proxy, requests):
        result = cli(run_cli, '--noproxy', '', '-x', proxy, '-K', str(config), scheme + '://origin.test/')
    assert requests == []
    assert (result.exit_code, result.stdout, result.stderr) == (27, '', 'curl: (27) Out of memory\n')


def test_put_content_range_header_formatting_limit(run_cli, tmp_path):
    config, upload = tmp_path / 'curl.conf', tmp_path / 'upload'
    config.write_text('range = "' + '1' * 8000000 + '"\n')
    upload.write_text('payload')
    with server([], expect=False) as (url, requests):
        result = cli(run_cli, '-K', str(config), '-T', str(upload), url)
    assert requests == []
    assert (result.exit_code, result.stdout, result.stderr) == (27, '', 'curl: (27) Out of memory\n')
