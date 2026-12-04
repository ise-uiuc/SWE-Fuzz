import json

import pytest

from test_r1_http import cli, response, server
from test_r1_state import peer, read_request
from test_r1_auth_redirect import verify_digest
from test_r1_caches import cookie_rows


@pytest.mark.parametrize('raw', [False, True])
def test_chunked_digest_challenge_inside_connect_tunnel(run_cli, raw):
    challenge = ('HTTP/1.1 407 Proxy Authentication Required\r\n'
                 'Proxy-Authenticate: Digest realm="testrealm", nonce="fixednonce", '
                 'opaque="opaque-value", algorithm=MD5, qop="auth"\r\n'
                 'Transfer-Encoding: chunked\r\n\r\n').encode()
    def handler(conn, requests):
        with conn.makefile('rb') as stream:
            requests.append(read_request(stream))
            conn.sendall(challenge + b'3;extension=yes\r\nbad\r\n0\r\nX-Proxy-Trailer: done\r\n\r\n')
            requests.append(read_request(stream))
            conn.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
            requests.append(read_request(stream))
            conn.sendall(response(b'tunneled', headers=['X-Origin: final']))
    with peer(handler) as (proxy, requests):
        result = cli(run_cli, '-v', '--trace-config', 'all', '--noproxy', '', '--proxy', proxy,
                     '--proxytunnel', '--proxy-digest', '--proxy-user', 'alice:secret',
                     *(['--raw'] if raw else []), '-w', '|%header{x-origin}|%header{x-proxy-trailer}',
                     'http://example.test/path')
    assert (result.exit_code, result.stdout) == (0, 'tunneled|final|'), result.stderr
    assert [r['line'] for r in requests] == ['CONNECT example.test:80 HTTP/1.1',
                                          'CONNECT example.test:80 HTTP/1.1', 'GET /path HTTP/1.1']
    fields = verify_digest(requests[1], 'MD5', 'auth', proxy=True)
    assert fields['uri'] == 'example.test:80'
    assert 'proxy-authorization' not in requests[2]['headers']
    assert 'Ignore chunked response-body' in result.stderr
    assert 'chunk reading DONE' in result.stderr


def test_traced_chunked_redirect_and_cookie_flow(run_cli, tmp_path):
    jar = tmp_path / 'jar'
    challenge = 'WWW-Authenticate: Digest realm="testrealm", nonce="fixednonce", opaque="opaque-value", algorithm=MD5, qop="auth"'
    redirect = (b'HTTP/1.1 302 Found\r\nLocation: /end\r\nTransfer-Encoding: chunked\r\n'
                b'Connection: close\r\n\r\n7\r\nignored\r\n0\r\nX-Trailer: redirect\r\n\r\n')
    final = (b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n'
             b'X-Multi: one\r\nX-Multi: two\r\n\r\n2\r\nok\r\n0\r\nX-Trailer: final\r\n\r\n')
    with server([response(b'', '401 Unauthorized', [challenge, 'Set-Cookie: a=v; Path=/']), redirect, final]) as (url, requests):
        result = cli(run_cli, '-v', '--trace-config', 'all', '--digest', '-u', 'alice:secret', '-c', str(jar),
                     '-L', '-w', '|%header{x-multi}|%header{x-multi:all:,}|%{header_json}', url + '/start')
    assert result.exit_code == 0, result.stderr
    body, first, all_values, encoded = result.stdout.split('|', 3)
    assert (body, first, all_values) == ('ok', 'one', '')
    assert json.loads(encoded) == {'transfer-encoding': ['chunked'], 'connection': ['close'], 'x-multi': ['one', 'two']}
    assert requests[1]['headers']['cookie'] == requests[2]['headers']['cookie'] == ['a=v']
    verify_digest(requests[1], 'MD5', 'auth')
    assert cookie_rows(jar) == ['127.0.0.1\tFALSE\t/\tFALSE\t0\ta\tv']
    assert "wrote trailer 'X-Trailer: final" in result.stderr


def test_raw_chunked_write_failure(run_cli, tmp_path):
    payload = b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n0\r\n\r\n'
    with server([payload]) as (url, _):
        result = cli(run_cli, '--raw', '-o', str(tmp_path), url)
    assert result.exit_code == 23
    assert result.stdout == ''
    assert 'client returned ERROR on write of' in result.stderr
