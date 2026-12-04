import pytest

from test_r1_http import cli, response, server
from test_r1_state import peer, read_request


@pytest.mark.parametrize('status,code', [('301 Moved', 65), ('302 Found', 65),
                                       ('303 See Other', 0), ('307 Temporary Redirect', 65),
                                       ('308 Permanent Redirect', 65)])
def test_redirect_after_reading_stdin_upload_requires_seek(run_cli, status, code):
    first = response(b'', status, ['Location: /end'])
    with server([first] + ([response()] if code == 0 else [])) as (url, requests):
        result = cli(run_cli, '-v', '-L', '-T', '-', '-H', 'Expect:', url + '/start', stdin='payload')
    assert (result.exit_code, result.stdout) == (code, 'ok' if code == 0 else '')
    assert requests[0]['line'] == 'PUT /start HTTP/1.1'
    assert requests[0]['body'] == b'payload'
    if code:
        assert "rewind of client reader 'cr-in' failed: 65" in result.stderr
    else:
        assert requests[1]['line'] == 'GET /end HTTP/1.1'
        assert requests[1]['body'] == b''


def test_anyauth_stdin_upload_consumed_before_digest_challenge(run_cli):
    challenge = 'WWW-Authenticate: Digest realm="local", nonce="fixed", qop="auth"'
    with server([response(b'', '401 Unauthorized', [challenge])]) as (url, requests):
        result = cli(run_cli, '-v', '--anyauth', '-u', 'alice:secret', '-T', '-',
                     '-H', 'Expect:', url, stdin='payload')
    assert (result.exit_code, result.stdout) == (65, '')
    assert "rewind of client reader 'cr-in' failed: 65" in result.stderr
    assert requests[0]['line'] == 'PUT / HTTP/1.1'
    assert requests[0]['body'] == b'payload'
    assert requests[0]['headers'].get('authorization', []) == []


@pytest.mark.parametrize('protocol', ['imap', 'pop3', 'smtp'])
@pytest.mark.parametrize('options', ['AUTH=%00', 'AUTH=%01', 'AUTH=%7F'])
def test_mail_login_options_reject_decoded_control_bytes(run_cli, protocol, options):
    with server([], expect=False) as (url, requests):
        target = url.replace('http:', protocol + ':').replace('127.0.0.1', 'alice:secret;' + options + '@127.0.0.1')
        result = cli(run_cli, target)
    assert (result.exit_code, result.stdout, result.stderr) == (3, '', 'curl: (3) URL using bad/illegal format or missing URL\n')
    assert requests == []


@pytest.mark.parametrize('known_size', [False, True])
def test_transfer_timeout_after_response_headers(run_cli, tmp_path, known_size):
    output = tmp_path / 'download'
    def handler(conn, requests):
        with conn.makefile('rb') as stream:
            requests.append(read_request(stream))
            headers = b'Content-Length: 5\r\n' if known_size else b''
            conn.sendall(b'HTTP/1.1 200 OK\r\n' + headers + b'\r\na')
            # The socket read provides synchronization: curl closes its side
            # when the transfer deadline expires. No scheduling sleep is used.
            assert stream.read() == b''
    with peer(handler) as (url, requests):
        result = cli(run_cli, '--max-time', '1', '-o', str(output), url)
    assert (result.exit_code, result.stdout) == (28, '')
    assert 'Operation timed out after ' in result.stderr
    assert ('with 1 out of 5 bytes received' if known_size else 'with 1 bytes received') in result.stderr
    assert output.read_bytes() == b'a'
    assert requests[0]['line'] == 'GET / HTTP/1.1'
