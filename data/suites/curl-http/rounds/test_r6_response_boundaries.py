import pytest

from test_r1_http import cli, response, server


@pytest.mark.parametrize('version,status', [
    ('1.1', '/99'), ('1.1', '9/9'), ('1.1', '99/'),
    ('1.1', ':99'), ('1.1', '9:9'), ('1.1', '99:'),
    ('1x1', '200'), ('1.1\t', '200'),
])
def test_http1_status_digit_and_version_boundaries(run_cli, version, status):
    raw = f'HTTP/{version} {status} OK\r\nContent-Length: 0\r\n\r\n'.encode()
    with server([raw]) as (url, _):
        result = cli(run_cli, url)
    assert (result.exit_code, result.stdout, result.stderr) == (
        1, '', 'curl: (1) Unsupported HTTP/1 subversion in response\n')


@pytest.mark.parametrize('version,status', [
    ('2', '/99'), ('2', '9/9'), ('2', '99/'),
    ('3', ':99'), ('3', '9:9'), ('3', '99:'),
])
def test_newer_text_status_invalid_digits_use_http10_fallback(run_cli, version, status):
    raw = f'HTTP/{version} {status} OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok'.encode()
    with server([raw]) as (url, _):
        result = cli(run_cli, '-w', '|%{response_code}|%{http_version}', url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok|200|1', '')


@pytest.mark.parametrize('status', ['HTTP/1.1\t200 OK', 'HTTP/1.0\t200 OK'])
def test_tab_is_accepted_between_http1_version_and_status(run_cli, status):
    with server([(status + '\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok').encode()]) as (url, _):
        result = cli(run_cli, url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')


@pytest.mark.parametrize('status', ['HTTP/2\t200 OK', 'HTTP/2 200\tOK', 'HTTP/3\t200\tOK'])
def test_newer_text_status_tab_separators_reach_version_rejection(run_cli, status):
    with server([(status + '\r\nContent-Length: 0\r\n\r\n').encode()]) as (url, _):
        result = cli(run_cli, url)
    version = status[5]
    assert (result.exit_code, result.stdout, result.stderr) == (
        1, '', f'curl: (1) Unsupported HTTP version ({version}.0) in response\n')


@pytest.mark.parametrize('header', ['Content-Length;', 'Content-Encoding;', 'Content-Range;',
                                  'Content-Type;', 'Proxy-Connection;'])
def test_response_header_keyword_requires_colon_at_exact_position(run_cli, header):
    with server([response(headers=[header + ': ignored'])]) as (url, _):
        result = cli(run_cli, '--compressed', '-w', '|%header{' + header + '}', url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok|ignored', '')


@pytest.mark.parametrize('value', ['custom', 'keep-alive, extra', 'keep-aliv', 'clos'])
@pytest.mark.parametrize('version', ['1.0', '1.1'])
def test_proxy_connection_nonmatching_keepalive_and_close_tokens(run_cli, value, version):
    raw = response(headers=['Proxy-Connection: ' + value]).replace(b'HTTP/1.1', ('HTTP/' + version).encode())
    with server([raw]) as (proxy, requests):
        result = cli(run_cli, '--noproxy', '', '-x', proxy, '-w', '|%header{proxy-connection}',
                     'http://example.test/')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok|' + value, '')
    assert requests[0]['line'] == 'GET http://example.test/ HTTP/1.1'


@pytest.mark.parametrize('char', ['/', ':', '@', 'G', '`', 'g'])
def test_chunk_size_character_class_boundaries(run_cli, char):
    raw = b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n' + char.encode() + b'\r\n'
    with server([raw]) as (url, _):
        result = cli(run_cli, url)
    assert (result.exit_code, result.stdout, result.stderr) == (
        56, '', f'curl: (56) chunk hex-length char not a hex digit: 0x{ord(char):x}\n')
