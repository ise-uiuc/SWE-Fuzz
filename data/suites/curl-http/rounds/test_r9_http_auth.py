import pytest

from test_r1_http import cli, response, server


def test_unsolicited_http11_upgrade_delivers_raw_body(run_cli):
    raw = (b'HTTP/1.1 101 Switching Protocols\r\nUpgrade: custom\r\n'
           b'Connection: close\r\n\r\nupgraded bytes')
    with server([raw]) as (url, requests):
        result = cli(run_cli, '-w', '|%{response_code}|%header{upgrade}', url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'upgraded bytes|101|', '')
    assert requests[0]['line'] == 'GET / HTTP/1.1'


def test_raw_chunk_passthrough_reports_output_failure(run_cli, tmp_path):
    raw = (b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n'
           b'3\r\nabc\r\n0\r\n\r\n')
    with server([raw]) as (url, requests):
        result = cli(run_cli, '--raw', '-o', str(tmp_path), url)
    assert (result.exit_code, result.stdout) == (23, '')
    assert 'curl: (23) client returned ERROR on write of 13 bytes\n' in result.stderr
    assert requests[0]['line'] == 'GET / HTTP/1.1'


@pytest.mark.parametrize('credentials,header', [
    (':', []), (':secret', ['Basic OnNlY3JldA==']), ('alice:', ['Basic YWxpY2U6']),
])
@pytest.mark.parametrize('custom', [False, True])
def test_proxy_basic_empty_credential_parts_and_override(run_cli, credentials, header, custom):
    with server([response()]) as (proxy, requests):
        result = cli(run_cli, '-v', '--noproxy', '', '-x', proxy,
                     '--proxy-basic', '--proxy-user', credentials,
                     *(['--proxy-header', 'Proxy-Authorization: custom'] if custom else []),
                     'http://origin.test/path')
    assert (result.exit_code, result.stdout) == (0, 'ok')
    assert requests[0]['line'] == 'GET http://origin.test/path HTTP/1.1'
    assert requests[0]['headers'].get('proxy-authorization', []) == (['custom'] if custom else header)
    assert ('Proxy auth using Basic' in result.stderr) == (bool(header) and not custom)


@pytest.mark.parametrize('method', ['post', 'put', 'form'])
def test_proxy_digest_probe_without_challenge_keeps_body_unsent(run_cli, tmp_path, method):
    source = tmp_path / 'payload'
    source.write_text('payload')
    options = {'post': ['-d', 'payload'], 'put': ['-T', str(source)],
               'form': ['-F', 'field=payload']}[method]
    with server([response(b'probe')]) as (proxy, requests):
        result = cli(run_cli, '-v', '--noproxy', '', '-x', proxy,
                     '--proxy-digest', '--proxy-user', 'alice:secret', *options,
                     'http://origin.test/submit')
    assert (result.exit_code, result.stdout) == (0, 'probe')
    assert [r['headers'].get('proxy-authorization', []) for r in requests] == [[]]
    assert requests[0]['body'] == b''
    assert requests[0]['headers']['content-length'] == ['0']
    assert [r['line'] for r in requests] == [('PUT' if method == 'put' else 'POST') +
                                            ' http://origin.test/submit HTTP/1.1']


@pytest.mark.parametrize('part', ['user', 'password'])
def test_ftp_proxy_credential_url_encoding_limit(run_cli, tmp_path, part):
    config = tmp_path / 'curl.conf'
    large = '%' * 2666667
    credentials = large + ':secret' if part == 'user' else 'alice:' + large
    config.write_text('user = "' + credentials + '"\n')
    with server([], expect=False) as (proxy, requests):
        result = cli(run_cli, '-K', str(config), '--noproxy', '', '-x', proxy,
                     'ftp://origin.test/path')
    assert requests == []
    assert (result.exit_code, result.stdout, result.stderr) == (27, '', 'curl: (27) Out of memory\n')
