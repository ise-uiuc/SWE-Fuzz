import pytest

from test_r1_caches import cache_rows
from test_r1_http import cli, response, server, tls_context


@pytest.mark.parametrize('value', [
    '0', '42', '21600', '21601', '9223372036854775807',
    '9223372036854775808', '-1', 'garbage', '42extra',
    'Wed, 21 Oct 2015 07:28:00 GMT', 'Thu, 01 Jan 2099 00:00:00 GMT',
])
def test_retry_after_header_number_and_date_parsing(run_cli, value):
    with server([response(headers=['Retry-After: ' + value])]) as (url, requests):
        result = cli(run_cli, '-w', '|%header{retry-after}|%{response_code}', url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok|' + value + '|200', '')
    assert requests[0]['line'] == 'GET / HTTP/1.1'


@pytest.mark.parametrize('value', ['2', '21601', 'Thu, 01 Jan 2099 00:00:00 GMT'])
def test_retry_after_exceeds_retry_budget_without_waiting(run_cli, value):
    with server([response(b'busy', '503 Unavailable', ['Retry-After: ' + value])]) as (url, requests):
        result = cli(run_cli, '--no-silent', '--no-progress-meter', '--retry', '1', '--retry-max-time', '1',
                     '-w', '|%{num_retries}', url)
    assert (result.exit_code, result.stdout) == (0, 'busy|0'), result.stderr
    assert result.stderr == ('Warning: The Retry-After: time would make this command line exceed the maximum \n'
                             'Warning: allowed time for retries.\n')
    assert requests[0]['line'] == 'GET / HTTP/1.1'


@pytest.mark.parametrize('trailing_dot', [False, True])
def test_altsvc_clear_matches_origin_and_preserves_other_protocols(run_cli, tmp_path, tls_context, trailing_dot):
    context, _ = tls_context
    cache = tmp_path / 'altsvc'
    host = 'localhost.' if trailing_dot else 'localhost'
    with server([response(headers=['Alt-Svc: clear'])], tls=context) as (url, requests):
        port = url.rsplit(':', 1)[1]
        matching = f'h1 localhost {port} h1 localhost {port} "20990101 00:00:00" 0 0'
        preserved = [f'h2 localhost {port} h1 unused.test 8443 "20990101 00:00:00" 0 0',
                     f'h1 localhost 1 h1 unused.test 8443 "20990101 00:00:00" 0 0',
                     f'h1 different.test {port} h1 unused.test 8443 "20990101 00:00:00" 0 0']
        cache.write_text('\n'.join([matching] + preserved) + '\n')
        result = cli(run_cli, '-k', '--alt-svc', str(cache), '--resolve', f'{host}:{port}:127.0.0.1',
                     url.replace('127.0.0.1', host))
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert cache_rows(cache) == preserved
    assert requests[0]['headers']['host'] == [host + ':' + port]


@pytest.mark.parametrize('value', ['', ';'])
def test_empty_altsvc_header_keeps_existing_alternative(run_cli, tmp_path, tls_context, value):
    context, _ = tls_context
    cache = tmp_path / 'altsvc'
    row = 'h1 different.test 443 h1 unused.test 8443 "20990101 00:00:00" 0 0'
    cache.write_text(row + '\n')
    with server([response(headers=['Alt-Svc: ' + value])], tls=context) as (url, _):
        result = cli(run_cli, '-k', '--alt-svc', str(cache), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert cache_rows(cache) == [row]


@pytest.mark.parametrize('header', ['Connection', 'Connection\tinvalid'])
def test_connection_header_without_separator_is_ignored(run_cli, header):
    with server([response()]) as (url, requests):
        result = cli(run_cli, '-H', header, url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert 'connection' not in requests[0]['headers']
