import socket

import pytest

from test_r1_http import cli, response, server
from test_r1_state import peer, read_request
from test_r2_auth_headers import verify_md5


def test_digest_credentials_change_inside_redirect(run_cli):
    challenge = 'WWW-Authenticate: Digest realm="realm", nonce="nonce", algorithm=MD5, qop="auth"'
    with server([response(b'', '401 Unauthorized', [challenge]),
                 lambda request: response(b'', '302 Found', ['Location: http://bob:other@' + request['headers']['host'][0] + '/end']),
                 response(b'', '401 Unauthorized', [challenge]), response()]) as (url, requests):
        result = cli(run_cli, '-v', '--trace-config', 'all', '-L', '--digest',
                     url.replace('http://', 'http://alice:secret@') + '/start')
    assert (result.exit_code, result.stdout) == (0, 'ok'), result.stderr
    verify_md5(requests[1], 'alice', 'secret')
    assert 'authorization' not in requests[2]['headers']
    verify_md5(requests[3], 'bob', 'other')
    assert 'http_digest, reset on creds change to bob' in result.stderr


@pytest.mark.parametrize('auth', ['--oauth2-bearer', '--anyauth'])
def test_bearer_challenge_rejected_after_sending_token(run_cli, auth):
    denied = response(b'denied', '401 Unauthorized', ['WWW-Authenticate: Bearer realm="test"'])
    options = ['--oauth2-bearer', 'invalid', '-u', 'alice:']
    if auth == '--anyauth':
        options.append(auth)
    with server([denied] * (2 if auth == '--anyauth' else 1)) as (url, requests):
        result = cli(run_cli, '-v', '-f', *options, url)
    assert (result.exit_code, result.stdout) == (22, '')
    assert 'The requested URL returned error: 401' in result.stderr
    assert 'Bearer authentication problem, ignoring.' in result.stderr
    assert requests[-1]['headers']['authorization'] == ['Bearer invalid']
    if auth == '--anyauth':
        assert 'authorization' not in requests[0]['headers']


@pytest.mark.parametrize('challenge', ['Basic0', 'BasicZ', 'Basicz', 'Digest0', 'DigestZ', 'Digestz', 'Bearer0', 'BearerZ', 'Bearerz'])
def test_auth_scheme_requires_token_boundary(run_cli, challenge):
    with server([response(b'denied', '401 Unauthorized', ['WWW-Authenticate: ' + challenge])]) as (url, requests):
        result = cli(run_cli, '--anyauth', '-u', 'alice:secret', '-f', url)
    assert (result.exit_code, result.stdout) == (22, '')
    assert result.stderr == 'curl: (22) The requested URL returned error: 401\n'
    assert 'authorization' not in requests[0]['headers']


@pytest.mark.parametrize('kind', ['download', 'unknown_size', 'upload', 'stream_upload'])
def test_ftp_data_transfer_uses_common_shutdown(run_cli, tmp_path, kind):
    source = tmp_path / 'upload'
    source.write_text('payload')
    commands, transferred = [], []

    def handler(conn, _):
        with socket.socket() as data_listener, conn.makefile('rb') as stream:
            data_listener.bind(('127.0.0.1', 0))
            data_listener.listen(1)
            data_listener.settimeout(5)
            data_port = data_listener.getsockname()[1]
            conn.sendall(b'220 Local FTP ready\r\n')
            while True:
                line = stream.readline().decode().rstrip('\r\n')
                if not line:
                    break
                commands.append(line)
                verb = line.split()[0]
                if verb == 'USER':
                    reply = b'331 Password required\r\n'
                elif verb == 'PASS':
                    reply = b'230 Logged in\r\n'
                elif verb == 'PWD':
                    reply = b'257 "/" is current directory\r\n'
                elif verb == 'EPSV':
                    reply = f'229 Entering Extended Passive Mode (|||{data_port}|)\r\n'.encode()
                elif verb in ('TYPE', 'CWD'):
                    reply = b'200 Command accepted\r\n'
                elif verb == 'SIZE':
                    reply = b'213 7\r\n'
                elif verb in ('RETR', 'STOR'):
                    conn.sendall(b'150 Opening data connection\r\n')
                    data, _ = data_listener.accept()
                    data.settimeout(5)
                    with data:
                        if verb == 'RETR':
                            data.sendall(b'payload')
                            transferred.append(b'payload')
                        else:
                            body = bytearray()
                            while True:
                                chunk = data.recv(4096)
                                if not chunk:
                                    break
                                body.extend(chunk)
                            transferred.append(bytes(body))
                    reply = b'226 Transfer complete\r\n'
                elif verb == 'QUIT':
                    conn.sendall(b'221 Bye\r\n')
                    break
                else:
                    reply = b'500 Unsupported command\r\n'
                conn.sendall(reply)

    options = {'download': [], 'unknown_size': ['--ignore-content-length'],
               'upload': ['-T', str(source)], 'stream_upload': ['-T', '-']}[kind]
    with peer(handler) as (url, _):
        result = cli(run_cli, '-u', 'alice:secret', *options, url.replace('http:', 'ftp:') + '/file', stdin='payload')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'payload' if kind in ('download', 'unknown_size') else '', '')
    assert transferred == [b'payload']
    assert commands[:3] == ['USER alice', 'PASS secret', 'PWD']
    assert ('RETR file' if kind in ('download', 'unknown_size') else 'STOR file') in commands


def test_successful_early_reply_with_connection_close_aborts_upload(run_cli, tmp_path):
    source = tmp_path / 'upload'
    source.write_bytes(b'x' * (512 * 1024))
    with server([(response(b'early'),)]) as (url, requests):
        result = cli(run_cli, '-v', '-H', 'Expect: 100-continue',
                     '-T', str(source), url)
    assert (result.exit_code, result.stdout) == (0, 'early'), result.stderr
    assert requests[0]['body'] == b''
    assert requests[0]['headers']['content-length'] == [str(512 * 1024)]
    assert 'we are done reading and this is set to close, stop send' in result.stderr


def test_http10_response_changes_version_on_reused_connection(run_cli):
    first = b'HTTP/1.0 200 OK\r\nConnection: keep-alive\r\nContent-Length: 3\r\n\r\none'
    def handler(conn, requests):
        with conn.makefile('rb') as stream:
            requests.append(read_request(stream))
            conn.sendall(first)
            requests.append(read_request(stream))
            conn.sendall(response(b'two'))
    with peer(handler) as (url, requests):
        result = cli(run_cli, url + '/one', url + '/two')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'onetwo', '')
    assert [request['line'] for request in requests] == ['GET /one HTTP/1.1', 'GET /two HTTP/1.0']


def test_http10_redirect_changes_version_on_fresh_connection(run_cli):
    first = b'HTTP/1.0 302 Found\r\nConnection: close\r\nLocation: /end\r\nContent-Length: 0\r\n\r\n'
    with server([first, response()]) as (url, requests):
        result = cli(run_cli, '-L', url + '/start')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert [request['line'] for request in requests] == ['GET /start HTTP/1.1', 'GET /end HTTP/1.0']

