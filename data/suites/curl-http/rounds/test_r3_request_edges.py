import pytest

from test_r1_http import cli, response, server
from test_r1_state import peer, read_request


@pytest.mark.parametrize('value,selected', [
    ('x', False), ('', False), ('100-continueX', False),
    ('100-continue,extra', True), ('100-continue\tignored', True),
    ('other,100-continue', True), ('other, , ,\t100-continue', True),
    ('other,', False), ('other, \t ', False), ('100-continueX,100-continue', True),
    ('other,100-contin', False), ('100-continueX,', False),
])
def test_expect_header_token_matching_and_timeout(run_cli, value, selected):
    # The peer deliberately waits for the body. A short Expect timeout lets
    # curl send without a 100 response, with no scheduling sleeps in the test.
    with server([response()]) as (url, requests):
        result = cli(run_cli, '-v', '--trace-config', 'all', '--expect100-timeout', '0.001',
                     '-H', 'Expect: ' + value, '-d', 'payload', url)
    assert (result.exit_code, result.stdout) == (0, 'ok'), result.stderr
    assert requests[0]['body'] == b'payload'
    assert requests[0]['headers'].get('expect', []) == ([value.strip()] if value.strip() else [])
    assert ('Done waiting for 100-continue' in result.stderr) == selected


@pytest.mark.parametrize('status', ['301 Redirect', '302 Redirect', '303 Redirect'])
@pytest.mark.parametrize('preserve', [False, True])
def test_multipart_redirect_post_flags(run_cli, status, preserve):
    code = status[:3]
    with server([response(b'', status, ['Location: /end']), response()]) as (url, requests):
        result = cli(run_cli, '-L', '--max-redirs', '-1', '-F', 'field=value',
                     *(['--post' + code] if preserve else []), url + '/start')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[1]['line'] == ('POST' if preserve else 'GET') + ' /end HTTP/1.1'
    assert requests[1]['body'] == (requests[0]['body'] if preserve else b'')
    boundary = requests[0]['headers']['content-type'][0].split('boundary=')[1].encode()
    assert requests[0]['body'] == (b'--' + boundary + b'\r\nContent-Disposition: form-data; name="field"\r\n\r\nvalue\r\n--'
                                   + boundary + b'--\r\n')


@pytest.mark.parametrize('content_type', ['multipart/mixed', '', '  text/custom'])
def test_multipart_custom_content_type(run_cli, content_type):
    header = 'Content-Type: ' + content_type if content_type else 'Content-Type;'
    with server([response()]) as (url, requests):
        result = cli(run_cli, '-F', 'field=value', '-H', header, url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    actual = requests[0]['headers']['content-type'][0]
    expected_type = content_type.strip()
    assert actual.split(';')[0] == expected_type
    boundary = actual.split('boundary=')[1].encode()
    assert requests[0]['body'] == (b'--' + boundary + b'\r\nContent-Disposition: attachment; name="field"\r\n\r\nvalue\r\n--'
                                   + boundary + b'--\r\n')


@pytest.mark.parametrize('kind', ['request-target', 'headers', 'cookie', 'referer', 'user-agent'])
def test_request_size_limit_from_config_file(run_cli, tmp_path, kind):
    config = tmp_path / 'curl.conf'
    value = 'x' * (1024 * 1024)
    line = {'request-target': 'request-target = "/' + value + '"',
            'headers': 'header = "X-Large: ' + value + '"',
            'cookie': 'cookie = "a=' + value + '"',
            'referer': 'referer = "http://example.test/' + value + '"',
            'user-agent': 'user-agent = "' + value + '"'}[kind]
    config.write_text(line + '\n')
    with server([], expect=False) as (url, requests):
        result = cli(run_cli, '-K', str(config), url)
    assert requests == []
    assert (result.exit_code, result.stdout) == (100, '')
    assert ('A value or data field grew larger than allowed' if kind == 'cookie' else 'HTTP request too large') in result.stderr


@pytest.mark.parametrize('kind', ['path', 'query', 'headers', 'duplicate_headers'])
def test_sigv4_canonical_size_limit(run_cli, tmp_path, kind):
    config = tmp_path / 'curl.conf'
    large = 'x' * 40000
    suffix = ''
    if kind == 'path':
        # Path encoding triples reserved chars and exceeds the 100 KiB limit.
        suffix = '/' + '%' * 40000
        config.write_text('')
    elif kind == 'query':
        suffix = '/?q=' + '%' * 40000
        config.write_text('')
    elif kind == 'headers':
        config.write_text(''.join(f'header = "X-{i}: {large}"\n' for i in range(30)))
    else:
        config.write_text(''.join(f'header = "X-Same: {large}"\n' for _ in range(3)))
    with server([], expect=False) as (url, requests):
        result = cli(run_cli, '-K', str(config), '--aws-sigv4', 'aws:amz:r:execute-api',
                     '-u', 'KEY:SECRET', '-H', 'X-Amz-Date: 20250101T010203Z', url + suffix)
    assert requests == []
    assert (result.exit_code, result.stdout) == (100, '')
    assert 'HTTP request too large' in result.stderr


def test_partial_response_then_tcp_reset(run_cli):
    import socket
    import struct

    def handler(conn, requests):
        with conn.makefile('rb') as stream:
            requests.append(read_request(stream))
            conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\n')
            # SO_LINGER makes closing this connection send a TCP reset.
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
    with peer(handler) as (url, _):
        result = cli(run_cli, url)
    assert (result.exit_code, result.stdout) == (56, '')
    assert 'Recv failure: Connection reset by peer' in result.stderr

