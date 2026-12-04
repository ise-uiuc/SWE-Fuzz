import pytest

from test_r1_http import cli, response, server


@pytest.mark.parametrize('kind', ['basic_credentials', 'basic_header', 'bearer_header',
                                  'sigv4_secret', 'sigv4_credential'])
def test_authentication_serialization_limits(run_cli, tmp_path, kind):
    config = tmp_path / 'curl.conf'
    if kind == 'basic_credentials':
        # The option accepts eight million bytes; curl_maprintf must also
        # reserve a byte for the terminating NUL when joining user/password.
        config.write_text('user = ":' + 's' * 7999999 + '"\n')
        options = ['--basic']
    elif kind == 'basic_header':
        # Base64 expansion fits malloc but makes the formatted header exceed
        # curl_maprintf's separate eight-million-byte output limit.
        config.write_text('user = "u:' + 's' * 6000000 + '"\n')
        options = ['--basic']
    elif kind == 'bearer_header':
        config.write_text('oauth2-bearer = "' + 't' * 8000000 + '"\n')
        options = []
    elif kind == 'sigv4_secret':
        config.write_text('user = ":' + 's' * 7999999 + '"\n')
        options = ['--aws-sigv4', 'aws:amz:r:execute-api']
    else:
        # The credential name is percent-escaped before it is included in
        # Authorization, so its encoded size exceeds the formatting limit.
        config.write_text('user = "' + '/' * 2666700 + ':secret"\n')
        options = ['--aws-sigv4', 'aws:amz:r:execute-api']
    with server([response()] if kind == 'sigv4_credential' else [], expect=False) as (url, requests):
        result = cli(run_cli, '-K', str(config), '-H', 'X-Amz-Date: 20250101T010203Z', *options, url)
    if kind == 'sigv4_credential':
        # The formatting failure leaves result set to the successful HMAC
        # result, so the transfer proceeds without an Authorization header.
        assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
        assert requests[0]['line'] == 'GET / HTTP/1.1'
        assert 'authorization' not in requests[0]['headers']
        assert requests[0]['headers']['x-amz-date'] == ['20250101T010203Z']
    else:
        assert requests == []
        assert (result.exit_code, result.stdout, result.stderr) == (27, '', 'curl: (27) Out of memory\n')
