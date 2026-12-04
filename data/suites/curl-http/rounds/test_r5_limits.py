import pytest

from test_r1_http import cli, response, server
from test_r1_caches import cookie_rows
from test_r1_state import peer
from test_r3_auth import assert_signature


@pytest.mark.parametrize('kind', ['single', 'newline', 'duplicate', 'duplicate_comma', 'duplicate_value'])
def test_sigv4_canonical_header_limits(run_cli, tmp_path, kind):
    # Canonical and merged headers have a 100 * 1024 byte limit, including
    # the terminating NUL. Fix Host and date so each boundary is exact.
    limit = 100 * 1024
    prefix = 'host:fixed.test\nx-amz-date:20250101T010203Z\n'
    if kind == 'single':
        headers = ['Z: ' + 'a' * limit]
    elif kind == 'newline':
        headers = ['Z: ' + 'a' * (limit - 1 - len(prefix) - 2)]
    elif kind == 'duplicate':
        headers = ['Z: ' + 'a' * limit, 'Z: b']
    elif kind == 'duplicate_comma':
        headers = ['Z: ' + 'a' * (limit - 3), 'Z: b']
    else:
        headers = ['Z: ' + 'a' * (limit - 4), 'Z: bb']
    failed = kind.startswith('duplicate')
    with server([] if failed else [response()]) as (url, requests):
        result = cli(run_cli, '--aws-sigv4', 'aws:amz:r:execute-api', '-u', 'KEY:SECRET',
                     '-H', 'Host: fixed.test', '-H', 'X-Amz-Date: 20250101T010203Z',
                     *[a for h in headers for a in ['-H', h]], url)
    if failed:
        assert requests == []
        assert (result.exit_code, result.stdout, result.stderr) == (
            100, '', 'curl: (100) HTTP request too large\n')
    else:
        # make_headers returns its previous successful merge result after
        # overflowing the canonical-header buffer; maprintf renders NULL.
        assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
        assert_signature(requests[0], 'host;x-amz-date', '(nil)',
                         '20250101T010203Z', '20250101')
        assert requests[0]['headers']['z'] == [headers[0][3:]]


@pytest.mark.parametrize('blank', [False, True])
def test_custom_request_header_exceeds_request_buffer(run_cli, tmp_path, blank):
    source = tmp_path / 'headers'
    # The request buffer is capped at one MiB. Header files avoid argv limits.
    # Each input line must also fit the tool's 100 KiB header-file reader.
    source.write_text(('X-' + 'a' * 65000 + (';\n' if blank else ': value\n')) * 17)
    with server([], expect=False) as (url, requests):
        result = cli(run_cli, '-H', '@' + str(source), url)
    assert requests == []
    assert (result.exit_code, result.stdout, result.stderr) == (
        100, '', 'curl: (100) HTTP request too large\n')


@pytest.mark.parametrize('size,sent', [(8181, True), (8182, False), (9000, False)])
def test_cookie_too_large_to_be_first_outgoing_cookie(run_cli, tmp_path, size, sent):
    source, jar = tmp_path / 'source', tmp_path / 'jar'
    value = 'x' * (size - 2)  # a= plus value
    source.write_text(f'127.0.0.1\tFALSE\t/\tFALSE\t0\ta\t{value}\n')
    def handler(conn, requests):
        with conn.makefile('rb') as stream:
            lines = []
            while True:
                line = stream.readline()
                assert line
                lines.append(line)
                if (sent and line == b'\r\n') or (not sent and line == b'Cookie: \r\n'):
                    break
            requests.append(b''.join(lines))
            conn.sendall(response())
    with peer(handler) as (url, requests):
        result = cli(run_cli, '-v', '-b', str(source), '-b', 'manual=ignored',
                     '-c', str(jar), url)
    assert (result.exit_code, result.stdout) == (0, 'ok'), result.stderr
    assert cookie_rows(jar) == [f'127.0.0.1\tFALSE\t/\tFALSE\t0\ta\t{value}']
    # http_cookies starts the header before checking the first cookie size.
    assert requests[0].endswith((f'Cookie: a={value}; manual=ignored\r\n\r\n'.encode()
                                if sent else b'Cookie: \r\n'))
    assert ('Restricted outgoing cookies due to header size' in result.stderr) == (not sent)


@pytest.mark.parametrize('age', [0, 1])
def test_netscape_cookie_record_larger_than_serialization_buffer(run_cli, tmp_path, age):
    source, jar = tmp_path / 'source', tmp_path / 'jar'
    # A legal input line can exceed curl_maprintf's 8,000,000 byte cap when
    # output formatting adds a leading dot to a tailmatching domain.
    expiration = '4070908800' if age else '0'
    prefix = f'127.0.0.1\tTRUE\t/other\tFALSE\t{expiration}\ta\t'
    source.write_text(prefix + 'x' * (7999999 - len(prefix)) + '\n')
    with server([response()]) as (url, requests):
        result = cli(run_cli, '-b', str(source), '-c', str(jar), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert 'cookie' not in requests[0]['headers']
    assert cookie_rows(jar) == []
