import pytest

from test_r1_http import cli, response, server, tls_context
from test_r1_caches import cache_rows


@pytest.mark.parametrize('suffix,recognized', [(c, True) for c in '[{/;:@`~\x7f'] +
                         [(c, False) for c in 'aZ09'])
def test_basic_scheme_token_alphanumeric_boundary(run_cli, suffix, recognized):
    challenge = response(b'denied', '401 Unauthorized',
                         ['WWW-Authenticate: Basic' + suffix + ' realm="local"'])
    with server([challenge] + ([response()] if recognized else [])) as (url, requests):
        result = cli(run_cli, '--anyauth', '-u', 'alice:secret', url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok' if recognized else 'denied', '')
    assert 'authorization' not in requests[0]['headers']
    if recognized:
        assert requests[1]['headers']['authorization'] == ['Basic YWxpY2U6c2VjcmV0']


@pytest.mark.parametrize('destination', ['x' * 2049 + ':8443', '[abcd:8443', ':65536'])
def test_invalid_altsvc_destination_without_verbose_logging(run_cli, tmp_path, tls_context, destination):
    context, cert = tls_context
    cache = tmp_path / 'altsvc'
    with server([response(headers=['Alt-Svc: h1="' + destination + '"'])], tls=context) as (url, requests):
        result = cli(run_cli, '-k', '--alt-svc', str(cache), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert cache_rows(cache) == []
    assert requests[0]['line'] == 'GET / HTTP/1.1'
