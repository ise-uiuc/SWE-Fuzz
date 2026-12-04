import pytest

from test_r1_http import cli, response, server, tls_context
from test_r1_state import peer, read_request


@pytest.mark.parametrize('alpn', [True, False])
def test_http11_explicit_tls_alpn_negotiation(run_cli, tls_context, alpn):
    context, cert = tls_context
    context.set_alpn_protocols(['http/1.1'])
    with server([response()], tls=context) as (url, requests):
        result = cli(run_cli, '-v', '--http1.1', *([] if alpn else ['--no-alpn']),
                     '--cacert', str(cert), '-w', '|%{http_version}', url.replace('127.0.0.1', 'localhost'))
    assert (result.exit_code, result.stdout) == (0, 'ok|1.1')
    assert ('ALPN: server accepted http/1.1' in result.stderr) == alpn
    assert requests[0]['line'] == 'GET / HTTP/1.1'


def test_http10_keepalive_without_length_reads_until_eof(run_cli):
    raw = b'HTTP/1.0 200 OK\r\nConnection: keep-alive\r\n\r\nbody'
    with server([raw]) as (url, requests):
        result = cli(run_cli, '-w', '|%{http_version}', url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'body|1', '')
    assert requests[0]['line'] == 'GET / HTTP/1.1'


def test_head_rtsp_does_not_deliver_announced_body(run_cli):
    raw = b'RTSP/1.0 200 OK\r\nCSeq: 1\r\nContent-Length: 4\r\n\r\ndata'
    with server([raw]) as (url, requests):
        result = cli(run_cli, '-I', url.replace('http:', 'rtsp:') + '/media')
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, raw.decode().split('\r\n\r\n')[0].replace('\r\n', '\n') + '\n\n', '')
    assert requests[0]['line'] == 'OPTIONS * RTSP/1.0'


def test_actual_304_marks_time_condition_met(run_cli):
    raw = response(b'', '304 Not Modified', ['Transfer-Encoding: chunked'])
    with server([raw]) as (url, requests):
        result = cli(run_cli, '-z', 'Wed, 21 Oct 2015 07:28:00 GMT',
                     '-w', '%{response_code}|%{size_download}', url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, '304|0', '')
    assert requests[0]['headers']['if-modified-since'] == ['Wed, 21 Oct 2015 07:28:00 GMT']


def test_ignored_redirect_body_can_exceed_max_filesize(run_cli):
    first = b'HTTP/1.1 302 Found\r\nLocation: /end\r\nContent-Length: 6\r\n\r\n123456'
    def handler(conn, requests):
        with conn.makefile('rb') as stream:
            requests.append(read_request(stream))
            conn.sendall(first)
            requests.append(read_request(stream))
            conn.sendall(response())
    with peer(handler) as (url, requests):
        result = cli(run_cli, '-L', '--max-filesize', '2', url + '/start')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert [r['line'] for r in requests] == ['GET /start HTTP/1.1', 'GET /end HTTP/1.1']


def test_verbose_resume_at_entire_document_size(run_cli):
    with server([response(b'abc')]) as (url, requests):
        result = cli(run_cli, '-v', '-C', '3', '-w', '|%{size_download}', url)
    assert (result.exit_code, result.stdout) == (0, '|0')
    assert 'The entire document is already downloaded' in result.stderr
    assert requests[0]['headers']['range'] == ['bytes=3-']


@pytest.mark.parametrize('follow,method,message', [
    ('--location', 'PATCH', 'Stick to PATCH instead of GET'),
    ('--follow', 'GET', 'Switch to GET because of 303 response'),
])
def test_verbose_custom_request_redirect_policy(run_cli, follow, method, message):
    with server([response(b'', '303 See Other', ['Location: /end']), response()]) as (url, requests):
        result = cli(run_cli, '-v', follow, '-X', 'PATCH', '-d', 'payload', url + '/start')
    assert (result.exit_code, result.stdout) == (0, 'ok')
    assert message in result.stderr
    assert [r['line'] for r in requests] == ['PATCH /start HTTP/1.1', method + ' /end HTTP/1.1']
    assert [r['body'] for r in requests] == [b'payload', b'']


def test_verbose_duplicate_digest_challenge_uses_first_nonce(run_cli):
    from test_r1_auth_redirect import digest_fields, verify_digest

    challenges = ['WWW-Authenticate: Digest realm="testrealm", nonce="fixednonce", opaque="opaque-value", algorithm=MD5, qop="auth"',
                  'WWW-Authenticate: Digest realm="other", nonce="discarded", qop="auth"']
    with server([response(b'', '401 Unauthorized', challenges), response()]) as (url, requests):
        result = cli(run_cli, '-v', '--digest', '-u', 'alice:secret', url)
    assert (result.exit_code, result.stdout) == (0, 'ok')
    assert 'Ignoring duplicate digest auth header.' in result.stderr
    assert digest_fields(requests[1]['headers']['authorization'][0])['nonce'] == 'fixednonce'
    verify_digest(requests[1], 'MD5', 'auth')


def test_verbose_rejected_basic_credentials(run_cli):
    with server([response(b'denied', '401 Unauthorized', ['WWW-Authenticate: Basic realm="test"'])]) as (url, requests):
        result = cli(run_cli, '-v', '--basic', '-u', 'alice:wrong', url)
    assert (result.exit_code, result.stdout) == (0, 'denied')
    assert 'Basic authentication problem, ignoring.' in result.stderr
    assert requests[0]['headers']['authorization'] == ['Basic YWxpY2U6d3Jvbmc=']
