import hashlib
import hmac
from urllib.parse import quote_from_bytes, unquote_to_bytes

import pytest

from test_r1_http import cli, response, server


@pytest.mark.parametrize('method', ['post', 'put', 'form'])
@pytest.mark.parametrize('encoding,chunked', [
    ('chunked', True), ('identity', False), ('gzip, chunked', True),
    ('chunkedX', False), ('chunked, identity', True),
])
def test_custom_request_transfer_encoding(run_cli, tmp_path, method, encoding, chunked):
    data = tmp_path / 'payload'
    data.write_text('payload')
    options = {'post': ['-d', 'payload'], 'put': ['-T', str(data)],
               'form': ['-F', 'field=payload']}[method]
    # Select the peer's framing explicitly so chunkedX is not interpreted
    # as a chunked token just because it contains that substring.
    from test_r1_state import peer, read_request

    def handler(conn, requests):
        with conn.makefile('rb') as stream:
            req = read_request(stream)
            requests.append(req)
            if chunked:
                body = b''
                while True:
                    n = int(stream.readline(), 16)
                    if not n:
                        assert stream.readline() == b'\r\n'
                        break
                    body += stream.read(n)
                    assert stream.read(2) == b'\r\n'
            else:
                body = stream.read(int(req['headers']['content-length'][0]))
            req['body'] = body
            conn.sendall(response())

    with peer(handler) as (url, requests):
        result = cli(run_cli, *options, '-H', 'Transfer-Encoding: ' + encoding,
                     '-H', 'Expect:', url + '/submit')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    req = requests[0]
    assert req['line'] == ('PUT' if method == 'put' else 'POST') + ' /submit HTTP/1.1'
    assert req['headers']['transfer-encoding'] == [encoding]
    assert ('content-length' not in req['headers']) == chunked
    if method == 'form':
        boundary = req['headers']['content-type'][0].split('boundary=')[1].encode()
        assert req['body'] == (b'--' + boundary + b'\r\nContent-Disposition: form-data; name="field"\r\n\r\npayload\r\n--'
                               + boundary + b'--\r\n')
    else:
        assert req['body'] == b'payload'


@pytest.mark.parametrize('options,chunked', [
    (['-d', ''], False), (['--data-binary', '@-'], False),
    (['-d', '', '-H', 'Transfer-Encoding: chunked'], True),
])
def test_empty_post_has_explicit_framing(run_cli, options, chunked):
    with server([response()]) as (url, requests):
        result = cli(run_cli, *options, url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[0]['line'] == 'POST / HTTP/1.1'
    assert requests[0]['body'] == b''
    assert requests[0]['headers'].get('content-length', []) == ([] if chunked else ['0'])
    assert requests[0]['headers'].get('transfer-encoding', []) == (['chunked'] if chunked else [])


@pytest.mark.parametrize('query,canonical', [
    ('a=&a=', 'a=&a='), ('a=&a=z', 'a=&a=z'),
    ('a=z&a=', 'a=&a=z'), ('a&a=z&a=&a=aa', 'a=&a=&a=aa&a=z'),
])
@pytest.mark.parametrize('host_header', ['Host: fixed.test', 'Host:'])
def test_sigv4_duplicate_query_empty_values_and_suppressed_host(run_cli, query, canonical, host_header):
    with server([response()]) as (url, requests):
        result = cli(run_cli, '--aws-sigv4', 'aws:amz:r:execute-api', '-u', 'KEY:SECRET',
                     '-H', host_header, '-H', 'X-Amz-Date: 20250101T010203Z', url + '/?' + query)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    has_host = host_header != 'Host:'
    names = ('host;' if has_host else '') + 'x-amz-date'
    headers = ('host:fixed.test\n' if has_host else '') + 'x-amz-date:20250101T010203Z\n'
    scope = '20250101/r/execute-api/aws4_request'
    canonical_request = f'GET\n/\n{canonical}\n{headers}\n{names}\n' + hashlib.sha256(b'').hexdigest()
    to_sign = 'AWS4-HMAC-SHA256\n20250101T010203Z\n' + scope + '\n' + hashlib.sha256(canonical_request.encode()).hexdigest()
    key = b'AWS4SECRET'
    for part in ['20250101', 'r', 'execute-api', 'aws4_request']:
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
    assert requests[0]['headers']['authorization'] == [
        f'AWS4-HMAC-SHA256 Credential=KEY/{scope}, SignedHeaders={names}, Signature={signature}']
    assert requests[0]['headers'].get('host', []) == (['fixed.test'] if has_host else [])
    assert requests[0]['line'] == 'GET /?' + query + ' HTTP/1.1'


@pytest.mark.parametrize('value', [
    'Az09-._~', '%', '%0', '%/0', '%:0', '%@0', '%G0', '%`0', '%g0',
    '%0/', '%0:', '%0@', '%0G', '%0`', '%0g', '%a0', '%0a', '%aA', '%Aa',
    '%AA', '%2B', 'one+two', '%00%7F%80%FF',
])
def test_sigv4_percent_and_unreserved_character_classes(run_cli, value):
    path = '/Az09-._~!$()*+,;=@[]{}<>^`|'
    # RFC 3986 unreserved characters remain literal; SigV4 query values
    # decode percent escapes, treat literal '+' as a space, and re-escape.
    canonical_query = 'v=' + quote_from_bytes(unquote_to_bytes(value.replace('+', ' ')), safe='-._~')
    canonical_path = quote_from_bytes(path.encode(), safe='/-._~')
    names = 'host;x-amz-date'
    headers = 'host:fixed.test\nx-amz-date:20250101T010203Z\n'
    scope = '20250101/r/execute-api/aws4_request'
    canonical = (f'GET\n{canonical_path}\n{canonical_query}\n{headers}\n{names}\n'
                 + hashlib.sha256(b'').hexdigest())
    signing_input = 'AWS4-HMAC-SHA256\n20250101T010203Z\n' + scope + '\n' + hashlib.sha256(canonical.encode()).hexdigest()
    key = b'AWS4SECRET'
    for part in ['20250101', 'r', 'execute-api', 'aws4_request']:
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, signing_input.encode(), hashlib.sha256).hexdigest()
    with server([response()]) as (url, requests):
        result = cli(run_cli, '-g', '--aws-sigv4', 'aws:amz:r:execute-api', '-u', 'KEY:SECRET',
                     '-H', 'Host: fixed.test', '-H', 'X-Amz-Date: 20250101T010203Z', url + path + '?v=' + value)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[0]['line'] == 'GET ' + path + '?v=' + value + ' HTTP/1.1'
    assert requests[0]['headers']['authorization'] == [
        f'AWS4-HMAC-SHA256 Credential=KEY/{scope}, SignedHeaders={names}, Signature={signature}']
