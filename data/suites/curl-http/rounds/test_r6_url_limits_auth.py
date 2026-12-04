import pytest

from test_r1_http import cli, response, server


@pytest.mark.parametrize('query_end', ['a', '&'])
def test_appended_query_exceeds_url_buffer_limit(run_cli, tmp_path, query_end):
    config = tmp_path / 'curl.conf'
    with server([], expect=False) as (url, requests):
        # The original complete URL fits, but combining its query with this
        # additional query exceeds the 8,000,000-byte dynbuf (including NUL).
        original = url + '/?' + 'a' * (8000000 - len(url + '/?') - 2) + query_end
        config.write_text('url = "' + original + '"\nurl-query = "+' + 'b' * 100 + '"\n')
        result = cli(run_cli, '-K', str(config))
    assert requests == []
    assert (result.exit_code, result.stdout, result.stderr) == (
        3, '', 'curl: (3) URL using bad/illegal format or missing URL\n')


@pytest.mark.parametrize('scheme', ['http', 'ftp'])
def test_forward_proxy_absolute_target_exceeds_request_limit(run_cli, tmp_path, scheme):
    config = tmp_path / 'curl.conf'
    config.write_text('url = "' + scheme + '://example.test/' + 'a' * (1024 * 1024) + '"\n')
    with server([], expect=False) as (proxy, requests):
        result = cli(run_cli, '--noproxy', '', '-x', proxy, '-K', str(config))
    assert requests == []
    assert (result.exit_code, result.stdout, result.stderr) == (100, '', 'curl: (100) HTTP request too large\n')


@pytest.mark.parametrize('challenge', ['Basic realm="local"', 'Digest realm="local", nonce="fixed", qop="auth"'])
@pytest.mark.parametrize('proxy', [False, True])
def test_anyauth_with_empty_username_and_password_cannot_select_challenge(run_cli, challenge, proxy):
    status = '407 Proxy Authentication Required' if proxy else '401 Unauthorized'
    key = 'Proxy-Authenticate' if proxy else 'WWW-Authenticate'
    with server([response(b'denied', status, [key + ': ' + challenge])]) as (url, requests):
        options = (['--noproxy', '', '-x', url, '--proxy-anyauth', '--proxy-user', ':']
                   if proxy else ['--anyauth', '-u', ':'])
        result = cli(run_cli, *options, '-w', '|%{response_code}', 'http://example.test/' if proxy else url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'denied|' + status[:3], '')
    assert ('proxy-authorization' if proxy else 'authorization') not in requests[0]['headers']


@pytest.mark.parametrize('scheme', ['Basic', 'Digest'])
def test_oauth_only_credentials_do_not_satisfy_password_challenges(run_cli, scheme):
    challenge = ('Basic realm="local"' if scheme == 'Basic' else 'Digest realm="local", nonce="fixed", qop="auth"')
    with server([response(b'denied', '401 Unauthorized', ['WWW-Authenticate: ' + challenge])]) as (url, requests):
        result = cli(run_cli, '--anyauth', '--oauth2-bearer', 'token', '-u', ':', url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'denied', '')
    assert 'authorization' not in requests[0]['headers']


@pytest.mark.parametrize('userinfo', ['alice', 'alice:secret', ':secret', '', 'a%20b:p%40ss'])
def test_disallow_username_rejects_url_userinfo_before_connect(run_cli, userinfo):
    with server([], expect=False) as (url, requests):
        result = cli(run_cli, '--disallow-username-in-url', url.replace('://', '://' + userinfo + '@'))
    assert requests == []
    assert (result.exit_code, result.stdout, result.stderr) == (
        67, '', 'curl: (67) URL rejected: Credentials was passed in the URL when prohibited\n')


@pytest.mark.parametrize('query', ['q=hello world', '+q=%a0%0a%AA%0@%0`%0g%/0'])
def test_query_append_preserves_guessed_http_scheme(run_cli, query):
    expected = 'q=hello+world' if query.startswith('q=') else 'q=%A0%0A%AA%0@%0`%0g%/0'
    with server([response()]) as (url, requests):
        result = cli(run_cli, '--url-query', query, url.removeprefix('http://') + '/path')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[0]['line'] == 'GET /path?' + expected + ' HTTP/1.1'


@pytest.mark.parametrize('location', ['http:opaque', 'http:'])
def test_absolute_redirect_scheme_requires_slashes(run_cli, location):
    with server([response(b'', '302 Found', ['Location: ' + location])]) as (url, _):
        result = cli(run_cli, '-L', url)
    assert (result.exit_code, result.stdout, result.stderr) == (
        3, '', 'curl: (3) The redirect target URL could not be parsed: Unsupported number of slashes following scheme\n')


@pytest.mark.parametrize('location_prefix', ['', '?'])
def test_relative_redirect_exceeds_combined_url_limit(run_cli, tmp_path, location_prefix):
    config = tmp_path / 'curl.conf'
    # An explicit request target lets curl send this valid large URL while
    # staying below the separate one-MiB HTTP request buffer limit.
    with server([response(b'', '302 Found', ['Location: ' + location_prefix + 'b' * 20000])]) as (url, requests):
        config.write_text('url = "' + url + '/' + 'a/' * 3995000 + '"\n')
        result = cli(run_cli, '-L', '--request-target', '/fixed', '-K', str(config))
    assert requests[0]['line'] == 'GET /fixed HTTP/1.1'
    assert (result.exit_code, result.stdout, result.stderr) == (
        27, '', 'curl: (27) The redirect target URL could not be parsed: A memory function failed\n')
