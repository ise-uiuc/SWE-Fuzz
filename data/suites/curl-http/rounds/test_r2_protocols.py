import base64

import pytest

from test_r1_http import cli, response, server


@pytest.mark.parametrize('path,options,target', [
    ('/object', [], 'ftp://example.test/object'),
    ('/object', ['-B'], 'ftp://example.test/object'),
    ('/object;type=a', [], 'ftp://example.test/object;type=a'),
    ('/object;type=I', [], 'ftp://example.test/object;type=I'),
    ('/object;type=d', [], 'ftp://example.test/object;type=d'),
    ('/object;type=x', [], 'ftp://example.test/object;type=x'),
    ('/object', ['-u', 'a b:p@ss'], 'ftp://a%20b:p%40ss@example.test/object'),
    ('/object', ['-u', ':'], 'ftp://example.test/object'),
    ('/object', ['--request-target', '/override'], '/override'),
])
def test_ftp_through_http_proxy(run_cli, path, options, target):
    with server([response(b'proxied')]) as (proxy, requests):
        result = cli(run_cli, '--noproxy', '', '--proxy', proxy, *options,
                     'ftp://example.test' + path)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'proxied', '')
    assert requests[0]['line'] == f'GET {target} HTTP/1.1'


@pytest.mark.parametrize('payload,code,output,message', [
    (b'RTSP/1.0 200 OK\r\nCSeq: 1\r\nContent-Length: 4\r\n\r\ndata', 0, 'data', ''),
    (b'RTSP/1.0 200 OK\r\nCSeq: 1\r\n\r\n', 0, '', ''),
    (b'RTSP/1.0 404 Missing\r\nCSeq: 1\r\nContent-Length: 0\r\n\r\n', 0, '', ''),
    (b'RTSP/2.0 200 OK\r\nCSeq: 1\r\n\r\n', 8, '', 'Weird server reply'),
    (b'RTSP/1.0 xxx Bad\r\nCSeq: 1\r\n\r\n', 8, '', 'Weird server reply'),
])
def test_rtsp_uses_http_header_parser(run_cli, payload, code, output, message):
    # RTSP shares the response header parser with HTTP/1.
    with server([payload]) as (url, requests):
        result = cli(run_cli, url.replace('http:', 'rtsp:') + '/media')
    assert result.exit_code == code, result.stderr
    assert result.stdout == output
    assert requests[0]['line'] == 'OPTIONS * RTSP/1.0'
    assert requests[0]['headers']['cseq'] == ['1']
    if message:
        assert message in result.stderr
    else:
        assert result.stderr == ''


@pytest.mark.parametrize('scheme', ['http', 'ftp'])
def test_proxy_auth_header_and_custom_header_lists(run_cli, scheme):
    with server([response()]) as (proxy, requests):
        result = cli(run_cli, '--noproxy', '', '-x', proxy, '--proxy-user', 'u:p',
                     '--proxy-basic', '--proxy-header', 'X-Proxy;', '-H', 'X-Client;',
                     '--proxy-header', 'Accept: proxy', '-H', 'Accept: origin',
                     f'{scheme}://example.test/object')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[0]['headers']['proxy-authorization'] == ['Basic ' + base64.b64encode(b'u:p').decode()]
    assert requests[0]['headers'].get('x-proxy', []) == ([''] if scheme == 'http' else [])
    assert requests[0]['headers']['x-client'] == ['']
    assert requests[0]['headers']['accept'] == (['origin', 'proxy'] if scheme == 'http' else ['origin'])
