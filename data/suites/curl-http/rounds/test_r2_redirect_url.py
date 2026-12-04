import pytest

from test_r1_http import cli, response, server


@pytest.mark.parametrize('initial,destination,target', [
    ('http://example.test/start', 'http://example.test:80/end', 'http://example.test/end'),
    ('http://example.test:80/start', 'http://example.test/end', 'http://example.test/end'),
    ('http://example.test:8080/start', 'http://example.test/end', 'http://example.test/end'),
    ('http://example.test/start', 'http://example.test:8080/end', 'http://example.test:8080/end'),
    ('http://[fe80::1%25eth0]/start', 'http://[fe80::1%25eth1]/end', 'http://[fe80::1%25eth1]/end'),
    ('http://[fe80::1%25eth0]/start', 'http://[fe80::1]/end', 'http://[fe80::1]/end'),
])
def test_redirect_authority_comparisons_through_proxy(run_cli, initial, destination, target):
    with server([response(b'', '302 Found', ['Location: ' + destination]), response()]) as (proxy, requests):
        result = cli(run_cli, '-g', '--noproxy', '', '-x', proxy, '-L', initial)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[1]['line'] == f'GET {target} HTTP/1.1'


@pytest.mark.parametrize('location,expected', [
    ('http://[bad]/', 'http://[bad]/'),
    ('http://host:bad/path', 'http://host:bad/path'),
    ('other+scheme://user:password@example.test/path?#', 'other+scheme://example.test/path'),
    ('https://user:password@example.test/path?query=1#fragment', 'https://example.test/path?query=1#fragment'),
    ('http://user:password@example.test/path?#', 'http://example.test/path'),
])
def test_unfollowed_redirect_reports_target_without_credentials(run_cli, location, expected):
    with server([response(b'body', '302 Found', ['Location: ' + location])]) as (url, _):
        result = cli(run_cli, '-w', '|%{redirect_url}', url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'body|' + expected, '')


@pytest.mark.parametrize('query,target', [
    ('+', '/path?old=1&'),
    ('+&', '/path?old=1&&'),
    ('+=', '/path?old=1&='),
])
def test_raw_query_append_empty_and_separator_cases(run_cli, query, target):
    with server([response()]) as (url, requests):
        result = cli(run_cli, '--url-query', query, url + '/path?old=1')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[0]['line'] == f'GET {target} HTTP/1.1'


def test_raw_query_space_rejected_before_network(run_cli):
    with server([], expect=False) as (url, requests):
        result = cli(run_cli, '--url-query', '+space=one two', url)
    assert result.exit_code == 3
    assert result.stdout == ''
    assert result.stderr == 'curl: (3) URL rejected: Bad query\n'
    assert requests == []
