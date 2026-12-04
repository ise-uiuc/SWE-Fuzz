import pytest

from test_r1_http import cli, response, server


@pytest.mark.parametrize('text,expected', [
    ('%', '%'), ('%0', '%0'), ('%/0', '%/0'), ('%:0', '%:0'),
    ('%@0', '%@0'), ('%G0', '%G0'), ('%`0', '%`0'), ('%g0', '%g0'),
    ('%0/', '%0/'), ('%0:', '%0:'), ('%0@', '%0@'), ('%0G', '%0G'),
    ('%0`', '%0`'), ('%0g', '%0g'), ('%a0', '%A0'), ('%0a', '%0A'),
    ('%aA', '%AA'), ('%Aa', '%AA'), ('%AA', '%AA'), ('%09', '%09'),
])
@pytest.mark.parametrize('prefix', ['/path ', '/?q= '])
def test_redirect_encoder_resumes_at_escape_after_space(run_cli, text, expected, prefix):
    encoded_prefix = prefix.replace(' ', '+' if '?' in prefix else '%20')
    with server([response(b'', '302 Found', ['Location: ' + prefix + text]), response()]) as (url, requests):
        result = cli(run_cli, '-g', '-L', url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[1]['line'] == f'GET {encoded_prefix}{expected} HTTP/1.1'


@pytest.mark.parametrize('url', ['file:relative.txt', 'file:abcdef', 'file:a:/file', 'file:z|/file'])
def test_file_urls_require_initial_slash(run_cli, url):
    # Redirect parsing recognizes a scheme even without a following slash;
    # initial CLI URL guessing treats the same text as a host and port.
    with server([response(b'', '302 Found', ['Location: ' + url])]) as (origin, requests):
        result = cli(run_cli, '-L', '--proto-redir', '=http,file', origin)
    assert requests[0]['line'] == 'GET / HTTP/1.1'
    assert (result.exit_code, result.stdout, result.stderr) == (
        3, '', 'curl: (3) The redirect target URL could not be parsed: Bad file:// URL\n')
