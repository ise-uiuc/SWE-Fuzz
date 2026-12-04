import json

import pytest

from test_r1_http import cli, response, server
from test_r1_state import peer, read_request


@pytest.mark.parametrize('scheme', ['ftp', 'dict', 'ldap', 'imap', 'smtp', 'pop3'])
def test_guessed_scheme_is_checked_against_allowed_protocols(run_cli, scheme):
    result = cli(run_cli, '--proto', '=http', '-w', '%{url.scheme}|%{url.host}',
                 scheme + '.example.test/resource')
    assert (result.exit_code, result.stdout) == (1, scheme + '|' + scheme + '.example.test')
    assert result.stderr == f'curl: (1) Protocol "{scheme}" is disabled\n'


@pytest.mark.parametrize('scheme,port', [('imap', 143), ('smtp', 25), ('pop3', 110)])
def test_mail_url_login_options_writeout(run_cli, scheme, port):
    result = cli(run_cli, '--proto', '=http', '-w',
                 '%{url.user}|%{url.password}|%{url.options}|%{url.port}|%{url.query}|%{url.fragment}',
                 f'{scheme}://alice:secret;AUTH=PLAIN@example.test/mail?x=1#part')
    assert (result.exit_code, result.stdout) == (1, f'alice|secret|AUTH=PLAIN|{port}|x=1|part')
    assert result.stderr == f'curl: (1) Protocol "{scheme}" is disabled\n'


@pytest.mark.parametrize('url,message', [
    ('http:example.test/path', 'Port number was not a decimal number between 0 and 65535'),
    ('http://example.test:\\path', 'Found a backslash where a forward slash was expected'),
    ('http://example.test:80\\path', 'Found a backslash where a forward slash was expected'),
    ('http://example.test:80xyz/path', 'Port number was not a decimal number between 0 and 65535'),
    ('http://example.test:80.0/path', 'Port number was not a decimal number between 0 and 65535'),
    ('http://example.test:/path', 'Protocol "http" is disabled'),
    ('example.test:/path', 'Protocol "example.test" not supported'),
    ('imap://u:p;AUTH=BAD OPTION@example.test/', 'Malformed input to a URL function'),
    ('imap://u:p;AUTH=BAD\x01@example.test/', 'Malformed input to a URL function'),
    ('http://u:\x01@example.test/', 'URL rejected: Bad password'),
])
def test_url_port_scheme_and_login_option_rejections(run_cli, url, message):
    result = cli(run_cli, '-g', '--proto', '=file', url)
    assert (result.exit_code, result.stdout) == (1 if 'Protocol' in message else 3, '')
    assert message in result.stderr


@pytest.mark.parametrize('value,expected', [
    ('%', '%'), ('%a', '%a'), ('%0a', '%0A'), ('%a0', '%A0'),
    ('%Af', '%AF'), ('%fA', '%FA'), ('%FF', '%FF'), ('%00', '%00'),
    ('%/0', '%/0'), ('%:0', '%:0'), ('%@0', '%@0'), ('%G0', '%G0'),
    ('%`0', '%`0'), ('%g0', '%g0'), ('%{0', '%{0'),
    ('%0/', '%0/'), ('%0:', '%0:'), ('%0@', '%0@'), ('%0G', '%0G'),
    ('%0`', '%0`'), ('%0g', '%0g'), ('%0{', '%0{'),
    ('%A?', '%A?'), ('?second?third', '?second?third'),
])
def test_redirect_percent_encoding_character_boundaries(run_cli, value, expected):
    with server([response(b'', '302 Found', ['Location: /target?value=' + value]),
                 response()]) as (url, requests):
        result = cli(run_cli, '-g', '-L', url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[1]['line'] == 'GET /target?value=' + expected + ' HTTP/1.1'


@pytest.mark.parametrize('method,version', [('GET', '1.1'), ('HEAD', '1.1'), ('GET', '1.0')])
def test_response_without_size_or_connection_header(run_cli, method, version):
    raw = f'HTTP/{version} 200 OK\r\nX-Mode: eof\r\n\r\n'.encode()
    with server([raw + (b'body' if method == 'GET' else b'')]) as (url, requests):
        result = cli(run_cli, '-v', *(['-I'] if method == 'HEAD' else []), url)
    assert (result.exit_code, result.stdout) == (0, 'body' if method == 'GET' else raw.decode().replace('\r\n', '\n'))
    assert requests[0]['line'] == method + ' / HTTP/1.1'
    assert ('no chunk, no close, no size. Assume close to signal end' in result.stderr) == (method == 'GET' and version == '1.1')


@pytest.mark.parametrize('with_newline', [False, True])
def test_http09_is_rejected_on_a_reused_connection(run_cli, with_newline):
    def handler(conn, requests):
        with conn.makefile('rb') as stream:
            requests.append(read_request(stream))
            conn.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\none')
            requests.append(read_request(stream))
            conn.sendall(b'plain' + (b'\n' if with_newline else b''))

    with peer(handler) as (url, requests):
        result = cli(run_cli, '--http0.9', url + '/one', url + '/two')
    assert (result.exit_code, result.stdout) == (8, 'one')
    assert result.stderr == 'curl: (8) Invalid status line\n'
    assert [r['line'] for r in requests] == ['GET /one HTTP/1.1', 'GET /two HTTP/1.1']


def test_duplicate_header_lookup_skips_interim_origin(run_cli):
    raw = (b'HTTP/1.1 103 Early Hints\r\nX: interim\r\n\r\n'
           b'HTTP/1.1 200 OK\r\nContent-Length: 0\r\nX: first\r\nX: second\r\nX: third\r\n\r\n')
    with server([raw]) as (url, _):
        result = cli(run_cli, '-w', '%header{x:all:,}|%{header_json}', url)
    assert (result.exit_code, result.stderr) == (0, '')
    values, encoded = result.stdout.split('|', 1)
    assert values == 'first,second,third'
    assert json.loads(encoded) == {'content-length': ['0'], 'x': ['first', 'second', 'third']}


@pytest.mark.parametrize('range_value,status,code,output,message', [
    ('bytes: 3-6/7', '206 Partial Content', 0, 'load', ''),
    ('3-6/7', '206 Partial Content', 0, 'load', ''),
    ('bytes */7', '200 OK', 0, 'load', ''),
    ('nonsense', '200 OK', 0, 'load', ''),
    ('bytes 9223372036854775808-9/10', '206 Partial Content', 33, '', 'Cannot resume'),
    ('bytes 2-5/7', '206 Partial Content', 33, '', 'Cannot resume'),
])
def test_content_range_legacy_forms_and_overflow(run_cli, range_value, status, code, output, message):
    with server([response(b'load', status, ['Content-Range: ' + range_value])]) as (url, _):
        result = cli(run_cli, '-C', '3', url)
    assert (result.exit_code, result.stdout) == (code, output)
    if message:
        assert message in result.stderr
    else:
        assert result.stderr == ''
