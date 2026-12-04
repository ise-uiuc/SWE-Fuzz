import pytest

from test_r1_caches import cookie_rows
from test_r1_http import cli, response, server


@pytest.mark.parametrize('last_modified,timestamp', [
    ('Wed, 21 Oct 2015 07:28:00 GMT', 1445412480),
    ('Thu, 01 Jan 1970 00:00:00 GMT', 0),
    ('invalid date', 0),
])
def test_remote_time_is_applied_to_output(run_cli, tmp_path, last_modified, timestamp):
    output = tmp_path / 'download'
    with server([response(headers=['Last-Modified: ' + last_modified])]) as (url, requests):
        result = cli(run_cli, '-R', '-o', str(output), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, '', '')
    assert output.read_bytes() == b'ok'
    assert requests[0]['line'] == 'GET / HTTP/1.1'
    assert int(output.stat().st_mtime) == timestamp


@pytest.mark.parametrize('version,value', [('1.0', 'keep-alive'), ('1.1', 'close')])
def test_proxy_connection_header_from_direct_origin(run_cli, version, value):
    raw = response(headers=['Proxy-Connection: ' + value]).replace(b'HTTP/1.1', ('HTTP/' + version).encode())
    with server([raw]) as (url, requests):
        result = cli(run_cli, '-w', '|%header{proxy-connection}|%{http_version}', url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok|' + value + '|' + ('1' if version == '1.0' else '1.1'), '')
    assert requests[0]['line'] == 'GET / HTTP/1.1'


def test_put_resume_is_rejected_inside_http_transfer(run_cli, tmp_path):
    upload = tmp_path / 'upload'
    upload.write_text('payload')
    with server([], expect=False) as (url, requests):
        result = cli(run_cli, '-T', str(upload), '-C', '1', url + '/upload')
    assert requests == []
    assert (result.exit_code, result.stdout, result.stderr) == (43, '', 'curl: (43) HTTP upload cannot be resumed\n')


@pytest.mark.parametrize('status,method,code,message', [
    ('416 Range Not Satisfiable', 'GET', 0, ''),
    ('404 Not Found', 'GET', 22, 'curl: (22) The requested URL returned error: 404\n'),
    ('416 Range Not Satisfiable', 'HEAD', 22, 'curl: (22) The requested URL returned error: 416\n'),
])
def test_fail_resume_distinguishes_unsatisfied_get_range(run_cli, status, method, code, message):
    raw = response(b'', status, ['Content-Range: bytes */3'])
    with server([raw]) as (url, requests):
        result = cli(run_cli, '-f', '-C', '3', *(['-I'] if method == 'HEAD' else []), url)
    assert (result.exit_code, result.stderr) == (code, message)
    assert result.stdout == (raw.decode().replace('\r\n', '\n') if method == 'HEAD' else '')
    assert requests[0]['line'] == method + ' / HTTP/1.1'
    assert requests[0]['headers']['range'] == ['bytes=3-']


@pytest.mark.parametrize('path', ['', '"'])
def test_cookie_file_empty_and_single_quote_path_default(run_cli, tmp_path, path):
    source, jar = tmp_path / 'source', tmp_path / 'jar'
    source.write_text(f'127.0.0.1\tFALSE\t{path}\tFALSE\t0\ta\tv\n')
    with server([response()]) as (url, requests):
        result = cli(run_cli, '-b', str(source), '-c', str(jar), url + '/path')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    # An empty field is recognized as an omitted path by the legacy format,
    # leaving one excess field; a lone quote is sanitized to the root path.
    assert requests[0]['headers'].get('cookie', []) == (['a=v'] if path else [])
    assert cookie_rows(jar) == (['127.0.0.1\tFALSE\t/\tFALSE\t0\ta\tv'] if path else [])


@pytest.mark.parametrize('tailmatch,domain', [(True, '127.0.0.1'), (True, '127.0.0.2'), (False, '127.0.0.2')])
def test_cookie_ip_domain_tailmatch_flags(run_cli, tmp_path, tailmatch, domain):
    source = tmp_path / 'source'
    source.write_text(f'{domain}\t{str(tailmatch).upper()}\t/\tFALSE\t0\ta\tv\n')
    with server([response()]) as (url, requests):
        result = cli(run_cli, '-b', str(source), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[0]['headers'].get('cookie', []) == (['a=v'] if domain == '127.0.0.1' else [])


@pytest.mark.parametrize('host,message', [
    ('s' * 65 + '.r.test', 'service'), ('service.' + 'r' * 65 + '.test', 'region'),
    ('.r.test', 'service'), ('service..test', 'region'),
])
def test_sigv4_hostname_inference_rejects_empty_or_overlong_parts(run_cli, host, message):
    with server([], expect=False) as (proxy, requests):
        result = cli(run_cli, '--noproxy', '', '-x', proxy, '--aws-sigv4', 'aws:amz',
                     '-u', 'KEY:SECRET', 'http://' + host + '/')
    assert requests == []
    assert (result.exit_code, result.stdout, result.stderr) == (
        3, '', 'curl: (3) aws-sigv4: ' + message + ' missing in parameters and hostname\n')


def test_sunday_time_condition_uses_sunday_header_spelling(run_cli):
    date = 'Sun, 04 Jan 2015 00:00:00 GMT'
    with server([response(headers=['Last-Modified: Wed, 21 Oct 2020 07:28:00 GMT'])]) as (url, requests):
        result = cli(run_cli, '-z', date, url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[0]['headers']['if-modified-since'] == [date]
