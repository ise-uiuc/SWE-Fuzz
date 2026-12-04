import json

import pytest

from test_r1_auth_redirect import verify_digest
from test_r1_http import cli, response, server
from test_r1_state import peer, read_body, read_request
from test_r2_upload_retry import connections


@pytest.mark.parametrize('newline', [b'\r\n', b'\n'])
@pytest.mark.parametrize('suffix', [b' ', b'\t', b' \t '])
def test_folded_header_strips_trailing_blanks(run_cli, newline, suffix):
    raw = newline.join([b'HTTP/1.1 200 OK', b'Content-Length: 0',
                        b'Connection: close', b'X-Fold: one' + suffix,
                        b' \t two', b'', b''])
    with server([raw]) as (url, _):
        result = cli(run_cli, '-w', '%header{x-fold}|%{header_json}', url)
    assert (result.exit_code, result.stderr) == (0, '')
    value, headers = result.stdout.split('|', 1)
    assert value == 'one two'
    assert json.loads(headers) == {'content-length': ['0'], 'connection': ['close'],
                                 'x-fold': ['one two']}


@pytest.mark.parametrize('segment,target', [
    ('..x', '..x'), ('...x', '...x'), ('.x', '.x'),
    ('%2e%2ex', '%2E%2Ex'), ('%2e.x', '%2E.x'), ('.%2ex', '.%2Ex'),
    ('%2e%2e%2ex', '%2E%2E%2Ex'),
])
def test_dot_like_segments_survive_normalization(run_cli, segment, target):
    with server([response()]) as (url, requests):
        result = cli(run_cli, url + '/./a/' + segment)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[0]['line'] == f'GET /a/{target} HTTP/1.1'


@pytest.mark.parametrize('options,method', [(['-d', 'payload'], 'POST'),
                                          (['-T', '-'], 'PUT')])
def test_error_response_after_upload_completed(run_cli, options, method):
    def handler(conn, requests):
        with conn.makefile('rb') as stream:
            request = read_request(stream)
            requests.append(request)
            read_body(stream, request)
            conn.sendall(b'HTTP/1.1 400 Bad Request\r\nContent-Length: 6\r\n\r\ndenied')
    with peer(handler) as (url, requests):
        result = cli(run_cli, *options, '-w', '|%{response_code}', url, stdin='payload')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'denied|400', '')
    assert requests[0]['line'] == f'{method} / HTTP/1.1'
    assert requests[0]['body'] == b'payload'


def test_response_header_size_limit_accumulates_across_redirects(run_cli):
    prefix = (b'HTTP/1.1 302 Found\r\nContent-Length: 0\r\nConnection: close\r\n'
              b'Location: /again\r\n')
    lines = [b'X-A: ' + b'a' * (100000 - 7) + b'\r\n',
             b'X-B: ' + b'b' * (100000 - 7) + b'\r\n']
    final_length = 300000 - len(prefix) - sum(map(len, lines)) - 2
    lines.append(b'X-C: ' + b'c' * (final_length - 7) + b'\r\n')
    raw = prefix + b''.join(lines) + b'\r\n'
    with server([raw] * 21) as (url, requests):
        result = cli(run_cli, '-L', '--max-redirs', '40', url)
    bad_size = 20 * 300000 + len(prefix) + len(lines[0]) + len(lines[1])
    assert (result.exit_code, result.stdout, result.stderr) == (
        56, '', f'curl: (56) Too large response headers: {bad_size} > {20 * 300 * 1024}\n')
    assert [request['line'] for request in requests] == (
        ['GET / HTTP/1.1'] + ['GET /again HTTP/1.1'] * 20)


def test_anyauth_probes_basic_then_digest_on_reused_post_connection(run_cli):
    challenge = ('WWW-Authenticate: Digest realm="testrealm", nonce="fixednonce", '
                 'opaque="opaque-value", algorithm=MD5, qop="auth"')
    def handler(listener, requests):
        conn, _ = listener.accept()
        conn.settimeout(5)
        with conn, conn.makefile('rb') as stream:
            request = read_request(stream)
            requests.append(request)
            read_body(stream, request)
            conn.sendall(response(b'', '401 Unauthorized', ['WWW-Authenticate: Basic realm="testrealm"']))
        conn, _ = listener.accept()
        conn.settimeout(5)
        with conn, conn.makefile('rb') as stream:
            for reply in [b'HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\none',
                          ('HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\n' + challenge + '\r\n\r\n').encode(),
                          response(b'two')]:
                request = read_request(stream)
                requests.append(request)
                read_body(stream, request)
                conn.sendall(reply)
    with connections(handler) as (url, requests):
        result = cli(run_cli, '--anyauth', '-u', 'alice:secret', '-d', 'payload',
                     url + '/first', url + '/second')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'onetwo', '')
    assert [request['line'] for request in requests] == [
        'POST /first HTTP/1.1', 'POST /first HTTP/1.1',
        'POST /second HTTP/1.1', 'POST /second HTTP/1.1']
    assert [request['body'] for request in requests] == [b'payload'] * 4
    assert 'authorization' not in requests[0]['headers']
    assert requests[1]['headers']['authorization'] == ['Basic YWxpY2U6c2VjcmV0']
    assert 'authorization' not in requests[2]['headers']
    assert verify_digest(requests[3], 'MD5', 'auth')['uri'] == '/second'


def test_digest_retry_finishes_small_remaining_upload_before_rewind(run_cli):
    challenge = ('WWW-Authenticate: Digest realm="testrealm", nonce="fixednonce", '
                 'opaque="opaque-value", algorithm=MD5, qop="auth"')
    payload = 'x' * 3000
    def handler(conn, requests):
        conn.settimeout(8)
        with conn.makefile('rb') as stream:
            first = read_request(stream)
            requests.append(first)
            first['body'] = stream.read(1024)
            conn.sendall(('HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\n' + challenge + '\r\n\r\n').encode())
            first['body'] += stream.read(3000 - 1024)
            retry = read_request(stream)
            requests.append(retry)
            read_body(stream, retry)
            conn.sendall(response())
    with peer(handler) as (url, requests):
        result = cli(run_cli, '-v', '--anyauth', '-u', 'alice:secret',
                     '--limit-rate', '1024', '--max-time', '20', '-d', payload, url)
    assert (result.exit_code, result.stdout) == (0, 'ok'), result.stderr
    assert 'Keep sending data to get tossed away' in result.stderr
    assert [request['line'] for request in requests] == ['POST / HTTP/1.1'] * 2
    assert [request['body'] for request in requests] == [payload.encode()] * 2
    assert 'authorization' not in requests[0]['headers']
    assert verify_digest(requests[1], 'MD5', 'auth')['uri'] == '/'
