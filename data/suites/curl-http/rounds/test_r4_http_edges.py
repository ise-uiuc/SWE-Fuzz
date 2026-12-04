import hashlib
import hmac

import pytest

from test_r1_http import cli, response, server


@pytest.mark.parametrize('version', ['2', '3'])
def test_newer_http_text_status_is_rejected_by_this_build(run_cli, version):
    with server([f'HTTP/{version} 200 OK\r\nContent-Length: 0\r\n\r\n'.encode()]) as (url, _):
        result = cli(run_cli, url)
    assert (result.exit_code, result.stdout, result.stderr) == (
        1, '', f'curl: (1) Unsupported HTTP version ({version}.0) in response\n')


@pytest.mark.parametrize('length,code', [(4092, 0), (4093, 0), (4094, 100), (4095, 100)])
def test_chunk_trailer_limit_includes_added_crlf_and_nul(run_cli, tmp_path, length, code):
    headers = b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n'
    trailer = b'X: ' + b'v' * (length - 3)
    dump = tmp_path / 'headers'
    with server([headers + b'0\r\n' + trailer + b'\r\n\r\n']) as (url, _):
        result = cli(run_cli, '-D', str(dump), url)
    assert (result.exit_code, result.stdout) == (code, '')
    assert dump.read_bytes() == headers + (trailer + b'\r\n' if not code else b'')
    assert result.stderr == ('' if not code else 'curl: (100) Out of memory in chunked-encoding\n')


@pytest.mark.parametrize('headers,options,expected', [
    (['User-Agent: custom'], ['-A', 'internal'], {'user-agent': ['custom']}),
    (['User-Agent:'], ['-A', 'internal'], {}),
    (['TE: custom'], ['--tr-encoding'], {'te': ['custom']}),
    (['TE:'], ['--tr-encoding'], {}),
    (['Accept-Encoding: identity'], ['--compressed'], {'accept-encoding': ['identity']}),
    (['Accept-Encoding:'], ['--compressed'], {}),
    (['Referer: custom'], ['-e', 'http://internal.test/'], {'referer': ['custom']}),
    (['Referer:'], ['-e', 'http://internal.test/'], {}),
    ([': ignored', ';', 'X-A: value;', 'X-B;ignored'], [], {'x-a': ['value;']}),
])
def test_generated_header_override_and_unusual_header_separators(run_cli, headers, options, expected):
    names = {'user-agent', 'te', 'accept-encoding', 'referer', '', 'x-a', 'x-b'}
    with server([response()]) as (url, requests):
        result = cli(run_cli, '-A', 'base', *options, *[a for h in headers for a in ['-H', h]], url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    if not any(h.startswith('User-Agent:') for h in headers):
        expected = dict(expected, **{'user-agent': ['base']})
    assert {k: v for k, v in requests[0]['headers'].items() if k in names} == expected


@pytest.mark.parametrize('header,expected', [('Proxy-Connection: custom', ['custom']), ('Proxy-Connection:', [])])
@pytest.mark.parametrize('proxy_header', [False, True])
def test_forward_proxy_connection_header_override(run_cli, header, expected, proxy_header):
    with server([response()]) as (url, requests):
        result = cli(run_cli, '--noproxy', '', '-x', url,
                     '--proxy-header' if proxy_header else '-H', header, 'http://example.test/')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[0]['headers'].get('proxy-connection', []) == expected


@pytest.mark.parametrize('status', ['200 OK', '401 Unauthorized', '407 Proxy Authentication Required'])
def test_short_and_similar_response_header_names(run_cli, status, tmp_path):
    names = ['A', 'C', 'L', 'P', 'R', 'S', 'T', 'W', 'Content-LengthX', 'Content-EncodingX',
             'Content-TypeX', 'Content-RangeX', 'ConnectionX', 'LocationX', 'Last-ModifiedX',
             'Proxy-ConnectionX', 'Proxy-AuthenticateX', 'Retry-AfterX', 'Set-CookieX',
             'Strict-Transport-SecurityX', 'Transfer-EncodingX', 'TrailerX', 'WWW-AuthenticateX']
    with server([response(headers=[name + ': ignored' for name in names], status=status)]) as (url, _):
        result = cli(run_cli, '--compressed', '-b', '', '-z', 'Wed, 21 Oct 2015 07:28:00 GMT',
                     '-w', '|%{response_code}|%header{C}|%header{Set-CookieX}', url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok|' + status[:3] + '|ignored|ignored', '')


def test_large_response_runs_multiple_receive_iterations(run_cli, tmp_path):
    body = b'0123456789abcdef' * (1024 * 1024)
    destination = tmp_path / 'download'
    with server([response(body)]) as (url, _):
        result = cli(run_cli, '-o', str(destination), '-w', '%{size_download}', url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, str(len(body)), '')
    assert destination.read_bytes() == body


@pytest.mark.parametrize('mode', ['head', 'empty_upload', 'multipart', 'stream'])
def test_sigv4_payload_kinds_and_reserved_path_characters(run_cli, tmp_path, mode):
    source = tmp_path / 'empty'
    source.write_bytes(b'')
    options = {'head': ['-I'], 'empty_upload': ['-T', str(source)],
               'multipart': ['-F', 'field=value'], 'stream': ['-T', '-']}[mode]
    path = '/Az09-._~!$&()*+,;:=@[]{}<>^`|'
    with server([response(b'')]) as (url, requests):
        result = cli(run_cli, '-g', '--aws-sigv4', 'aws:amz:r:s3', '-u', 'KEY:SECRET',
                     '-H', 'Host: fixed.test', '-H', 'X-Amz-Date: 20250101T010203Z',
                     *options, url + path, stdin='payload')
    assert (result.exit_code, result.stderr) == (0, '')
    assert result.stdout == (response(b'').decode().replace('\r\n', '\n') if mode == 'head' else '')
    request = requests[0]
    payload_hash = hashlib.sha256(b'').hexdigest() if mode in ('head', 'empty_upload') else 'UNSIGNED-PAYLOAD'
    assert request['headers']['x-amz-content-sha256'] == [payload_hash]
    names = 'host;x-amz-content-sha256;x-amz-date'
    method = {'head': 'HEAD', 'empty_upload': 'PUT', 'multipart': 'POST', 'stream': 'PUT'}[mode]
    assert request['line'] == f'{method} {path} HTTP/1.1'
    canonical = (f'{method}\n{path}\n\nhost:fixed.test\nx-amz-content-sha256:{payload_hash}\n'
                 f'x-amz-date:20250101T010203Z\n\n{names}\n{payload_hash}')
    scope = '20250101/r/s3/aws4_request'
    to_sign = 'AWS4-HMAC-SHA256\n20250101T010203Z\n' + scope + '\n' + hashlib.sha256(canonical.encode()).hexdigest()
    key = b'AWS4SECRET'
    for component in ['20250101', 'r', 's3', 'aws4_request']:
        key = hmac.new(key, component.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
    assert request['headers']['authorization'] == [
        f'AWS4-HMAC-SHA256 Credential=KEY/{scope}, SignedHeaders={names}, Signature={signature}']
    if mode == 'stream':
        assert request['body'] == b'payload'
    elif mode in ('head', 'empty_upload'):
        assert request['body'] == b''


@pytest.mark.parametrize('prefix', ['file://', 'file:/'])
@pytest.mark.parametrize('drive', ['a:/', 'Z:/', 'a|/', 'Z|/', 'a:\\', 'Z|\\', 'a:', 'Z|'])
def test_file_drive_prefix_forms_are_rejected_on_unix(run_cli, prefix, drive):
    result = cli(run_cli, '-g', prefix + drive)
    assert (result.exit_code, result.stdout, result.stderr) == (3, '', 'curl: (3) URL rejected: Bad file:// URL\n')


@pytest.mark.parametrize('authority', ['@:', '[:', '`:', '{:', 'A!', 'Z!', 'a!', 'z!', 'a:x', 'Z|x'])
def test_file_authority_drive_character_boundaries(run_cli, authority):
    result = cli(run_cli, '-g', 'file://' + authority + '/unavailable')
    assert (result.exit_code, result.stdout, result.stderr) == (3, '', 'curl: (3) URL rejected: Bad file:// URL\n')


@pytest.mark.parametrize('host', ['.', 'host..', '..'])
def test_hostname_final_dot_validation(run_cli, host):
    result = cli(run_cli, '--proto', '=file', 'http://' + host + '/')
    assert (result.exit_code, result.stdout, result.stderr) == (3, '', 'curl: (3) URL rejected: Bad hostname\n')
