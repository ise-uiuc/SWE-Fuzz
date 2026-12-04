import pytest

from test_r1_caches import cookie_rows
from test_r1_http import cli, response, server


def test_cookie_expiry_scan_preserves_and_retracks_future_cookies(run_cli, tmp_path):
    source, jar = tmp_path / 'source', tmp_path / 'jar'
    rows = ['127.0.0.1\tFALSE\t/\tFALSE\t1\texpired\tX',
            '127.0.0.1\tFALSE\t/\tFALSE\t4070908800\tb\tB',
            '127.0.0.1\tFALSE\t/\tFALSE\t4102444800\tc\tC']
    source.write_text('\n'.join(rows) + '\n')
    with server([response()]) as (url, requests):
        result = cli(run_cli, '-b', str(source), '-c', str(jar), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[0]['headers']['cookie'] == ['c=C; b=B']
    assert cookie_rows(jar) == list(reversed(rows[1:]))


@pytest.mark.parametrize('host,domain', [('[missing', 'missingg'), ('[', '[')])
def test_custom_host_without_closing_bracket_sets_cookie_domain(run_cli, tmp_path, host, domain):
    jar = tmp_path / 'jar'
    with server([response(headers=['Set-Cookie: a=v; Path=/']), response()]) as (url, requests):
        result = cli(run_cli, '-H', 'Host: ' + host, '-c', str(jar), url, url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'okok', '')
    assert [r['headers']['host'] for r in requests] == [[host], [host]]
    assert requests[1]['headers']['cookie'] == ['a=v']
    assert cookie_rows(jar) == [domain + '\tFALSE\t/\tFALSE\t0\ta\tv']


def test_nine_character_cookie_domain_without_dot_is_rejected(run_cli, tmp_path):
    jar = tmp_path / 'jar'
    with server([response(headers=['Set-Cookie: a=v; Domain=abcdefghi; Path=/'])]) as (url, requests):
        result = cli(run_cli, '-v', '-H', 'Host: abcdefghi', '-c', str(jar), url)
    assert (result.exit_code, result.stdout) == (0, 'ok')
    assert 'skipped cookie with bad tailmatch domain: abcdefghi' in result.stderr
    assert requests[0]['headers']['host'] == ['abcdefghi']
    assert cookie_rows(jar) == []


def test_origin_hostname_exceeds_host_length_limit(run_cli, tmp_path):
    config = tmp_path / 'curl.conf'
    config.write_text('url = "http://' + 'h' * (1024 * 1024) + '/"\n')
    with server([], expect=False) as (proxy, requests):
        result = cli(run_cli, '-K', str(config), '--noproxy', '', '-x', proxy)
    assert requests == []
    assert (result.exit_code, result.stdout, result.stderr) == (
        3, '', 'curl: (3) Too long hostname (maximum is 65535)\n')


def test_custom_host_exceeds_formatted_header_limit(run_cli, tmp_path):
    config = tmp_path / 'curl.conf'
    config.write_text('header = "Host: ' + 'h' * 7999994 + '"\n')
    with server([], expect=False) as (url, requests):
        result = cli(run_cli, '-K', str(config), url)
    assert requests == []
    assert (result.exit_code, result.stdout, result.stderr) == (27, '', 'curl: (27) Out of memory\n')
