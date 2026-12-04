import pytest

from test_r1_caches import cache_rows, cookie_rows
from test_r1_http import cli, response, server, tls_context


def test_secure_cookie_rejection_is_reported(run_cli, tmp_path):
    jar = tmp_path / 'jar'
    with server([response(headers=['Set-Cookie: a=v; Secure; Path=/']), response()]) as (url, requests):
        port = url.rsplit(':', 1)[1]
        result = cli(run_cli, '-v', '--resolve', f'ordinary.test:{port}:127.0.0.1',
                     '-c', str(jar), url.replace('127.0.0.1', 'ordinary.test'),
                     url.replace('127.0.0.1', 'ordinary.test'))
    assert (result.exit_code, result.stdout) == (0, 'okok')
    assert "skipped cookie because not 'secure'" in result.stderr
    assert requests[1]['headers'].get('cookie', []) == []
    assert cookie_rows(jar) == []


def test_insecure_cookie_overlay_is_reported(run_cli, tmp_path):
    source, jar = tmp_path / 'source', tmp_path / 'jar'
    source.write_text('ordinary.test\tFALSE\t/login\tTRUE\t0\ta\tsecure\n')
    with server([response(headers=['Set-Cookie: a=insecure; Path=/login/en']), response()]) as (url, requests):
        port = url.rsplit(':', 1)[1]
        target = url.replace('127.0.0.1', 'ordinary.test') + '/login/en'
        result = cli(run_cli, '-v', '--resolve', f'ordinary.test:{port}:127.0.0.1',
                     '-b', str(source), '-c', str(jar), target, target)
    assert (result.exit_code, result.stdout) == (0, 'okok')
    assert "cookie 'a' for domain 'ordinary.test' dropped, would overlay an existing cookie" in result.stderr
    assert [r['headers'].get('cookie', []) for r in requests] == [[], []]
    assert cookie_rows(jar) == ['ordinary.test\tFALSE\t/login\tTRUE\t0\ta\tsecure']


def test_cookie_send_count_limit_is_reported(run_cli, tmp_path):
    source = tmp_path / 'source'
    source.write_text(''.join(f'127.0.0.1\tFALSE\t/\tFALSE\t0\tc{i:03d}\tv\n' for i in range(151)))
    with server([response()]) as (url, requests):
        result = cli(run_cli, '-v', '-b', str(source), url)
    assert (result.exit_code, result.stdout) == (0, 'ok')
    assert 'Included max number of cookies (150) in request!' in result.stderr
    assert requests[0]['headers']['cookie'] == ['; '.join(f'c{i:03d}=v' for i in reversed(range(150)))]


@pytest.mark.parametrize('destination,message', [
    ('x' * 2049 + ':8443', 'Bad alt-svc hostname, ignoring.'),
    ('[abcd:8443', 'Bad alt-svc IPv6 hostname, ignoring.'),
    (':65536', 'Unknown alt-svc port number, ignoring.'),
])
def test_invalid_alternative_service_is_reported(run_cli, tmp_path, tls_context, destination, message):
    context, _ = tls_context
    cache = tmp_path / 'altsvc'
    row = 'h1 untouched.test 443 h1 dest.test 8443 "20990101 00:00:00" 0 0'
    cache.write_text(row + '\n')
    with server([response(headers=['Alt-Svc: h1="' + destination + '"'])], tls=context) as (url, requests):
        result = cli(run_cli, '-v', '-k', '--alt-svc', str(cache), url)
    assert (result.exit_code, result.stdout) == (0, 'ok')
    assert message in result.stderr
    assert cache_rows(cache) == [row]
    assert requests[0]['headers'].get('alt-used', []) == []


@pytest.mark.parametrize('header', ['includeSubDomains', 'max-age=invalid', 'max-age=1; max-age=2'])
def test_invalid_hsts_header_is_reported(run_cli, tmp_path, tls_context, header):
    context, cert = tls_context
    cache = tmp_path / 'hsts'
    cache.write_text('untouched.test "unlimited"\n')
    with server([response(headers=['Strict-Transport-Security: ' + header])], tls=context) as (url, _):
        result = cli(run_cli, '-v', '--cacert', str(cert), '--hsts', str(cache),
                     url.replace('127.0.0.1', 'localhost'))
    assert (result.exit_code, result.stdout) == (0, 'ok')
    assert 'Illegal STS header skipped' in result.stderr
    assert cache_rows(cache) == ['untouched.test "unlimited"']


def test_expectation_failure_reports_retry_before_upload(run_cli):
    from test_r1_state import peer, read_body, read_request

    early = response(b'', '417 Expectation Failed').replace(b'Connection: close\r\n', b'')
    def handler(conn, requests):
        with conn.makefile('rb') as stream:
            requests.append(read_request(stream))
            conn.sendall(early)
            request = read_request(stream)
            requests.append(request)
            read_body(stream, request)
            conn.sendall(response())
    with peer(handler) as (url, requests):
        result = cli(run_cli, '-v', '--expect100-timeout', '5',
                     '-T', '-', url, stdin='payload')
    assert (result.exit_code, result.stdout) == (0, 'ok')
    assert 'Got HTTP failure 417 while waiting for a 100' in result.stderr
    assert [r['body'] for r in requests] == [b'', b'payload']
    assert [r['headers'].get('expect', []) for r in requests] == [['100-continue'], []]


@pytest.mark.parametrize('method', ['post', 'put'])
def test_error_before_continue_reports_stopped_upload(run_cli, tmp_path, method):
    source = tmp_path / 'upload'
    source.write_text('payload')
    options = ['-d', 'payload'] if method == 'post' else ['-T', str(source)]
    early = response(b'denied', '403 Forbidden').replace(b'Connection: close\r\n', b'')
    with server([(early,)]) as (url, requests):
        result = cli(run_cli, '-v', '-H', 'Expect: 100-continue', *options, url)
    assert (result.exit_code, result.stdout) == (0, 'denied')
    assert 'HTTP error before end of send, stop sending' in result.stderr
    assert requests[0]['body'] == b''
    assert requests[0]['headers']['expect'] == ['100-continue']


@pytest.mark.parametrize('version,value,message', [
    ('1.0', 'keep-alive', 'HTTP/1.0 proxy connection set to keep alive'),
    ('1.1', 'close', 'HTTP/1.1 proxy connection set close'),
])
def test_proxy_connection_policy_is_reported(run_cli, version, value, message):
    raw = response(headers=['Proxy-Connection: ' + value]).replace(b'HTTP/1.1', ('HTTP/' + version).encode())
    with server([raw]) as (proxy, requests):
        result = cli(run_cli, '-v', '--noproxy', '', '-x', proxy, 'http://origin.test/path')
    assert (result.exit_code, result.stdout) == (0, 'ok')
    assert message in result.stderr
    assert requests[0]['line'] == 'GET http://origin.test/path HTTP/1.1'


def test_invalid_final_chunk_delimiter_has_read_trace(run_cli):
    raw = b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\rX'
    with server([raw]) as (url, _):
        result = cli(run_cli, '-v', '--trace-config', 'all', url)
    assert (result.exit_code, result.stdout) == (56, '')
    assert 'Malformed encoding found in chunked-encoding' in result.stderr
    # The trace's %ux formatter prints the decimal octet between 0x and x.
    assert 'http_chunk error, expected 0x0a, seeing 0x88x' in result.stderr


