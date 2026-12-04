import pytest

from test_r1_http import cli, response, server


@pytest.mark.parametrize('location', ['file://a:', 'file://a|', 'file://Z:', 'file://Z|',
                                      'file://a:/', 'file://a|/', 'file://Z:\\', 'file://Z|\\'])
def test_file_authority_drive_prefix_without_unix_path(run_cli, location):
    with server([response(b'', '302 Found', ['Location: ' + location])]) as (url, requests):
        result = cli(run_cli, '-L', '--proto-redir', '=http,file', url)
    assert requests[0]['line'] == 'GET / HTTP/1.1'
    assert (result.exit_code, result.stdout, result.stderr) == (
        3, '', 'curl: (3) The redirect target URL could not be parsed: Bad file:// URL\n')


@pytest.mark.parametrize('drive', ['a:', 'a|', 'Z:', 'Z|'])
def test_drive_like_unix_path_is_retained_in_unfollowed_redirect(run_cli, tmp_path, drive):
    # A colon/pipe followed by a regular character is a Unix path, not a
    # Windows drive prefix. Limit redirects to inspect it without opening it.
    target = 'file:/' + drive + 'directory' + str(tmp_path) + '/file'
    with server([response(b'', '302 Found', ['Location: ' + target])]) as (url, requests):
        result = cli(run_cli, '-L', '--max-redirs', '0', '-w', '|%{redirect_url}', url)
    assert requests[0]['line'] == 'GET / HTTP/1.1'
    assert (result.exit_code, result.stdout, result.stderr) == (
        47, '|file:///' + target.removeprefix('file:/'), 'curl: (47) Maximum (0) redirects followed\n')
