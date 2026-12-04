import pytest

from test_r1_http import cli, response, server, tls_context
from test_r1_caches import cache_rows
from test_r1_fragments import test_fragmented_responses as fragmented_response


@pytest.mark.parametrize('raw', [False, True])
def test_complete_http09_first_line(run_cli, raw):
    with server([b'plain\nbody']) as (url, _):
        result = cli(run_cli, *(['--http0.9'] if raw else []), url)
    assert (result.exit_code, result.stdout, result.stderr) == (
        (0, 'plain\nbody', '') if raw else
        (1, '', 'curl: (1) Received HTTP/0.9 when not allowed\n'))


@pytest.mark.parametrize('parts', [
    [b'HTTP/1.1 200 OK\r\nBad\r\n', b'\r\n'],
    [b'HTTP/1.1 200 OK\r\nX: a\x00b\r\n', b'\r\n'],
])
def test_invalid_header_deferred_to_next_receive(run_cli, tmp_path, parts):
    message = 'NUL byte in header' if b'\x00' in parts[0] else 'Header without colon'
    fragmented_response(run_cli, tmp_path, parts, [], 8, b'', message)


@pytest.mark.parametrize('end', [b'', b'\n'])
def test_fragmented_header_buffer_limit(run_cli, tmp_path, end):
    parts = [b'HTTP/1.1 200 OK\r\nX: ' + b'a' * (102399 - 3), b'b' + end]
    fragmented_response(run_cli, tmp_path, parts, ['--show-error'], 100, b'',
                        'A value or data field grew larger than allowed')


@pytest.mark.parametrize('header,message', [
    ('h1="' + 'x' * 2049 + ':443"', 'Bad alt-svc hostname, ignoring.'),
    ('h1="[]:443"', 'Bad alt-svc IPv6 hostname, ignoring.'),
    ('h1=":65536"', 'Unknown alt-svc port number, ignoring.'),
])
def test_verbose_altsvc_destination_rejection(run_cli, tmp_path, tls_context, header, message):
    context, cert = tls_context
    cache = tmp_path / 'altsvc'
    with server([response(headers=['Alt-Svc: ' + header])], tls=context) as (url, _):
        result = cli(run_cli, '-v', '--cacert', str(cert), '--alt-svc', str(cache),
                     url.replace('127.0.0.1', 'localhost'))
    assert (result.exit_code, result.stdout) == (0, 'ok'), result.stderr
    assert message in result.stderr
    assert cache_rows(cache) == []


@pytest.mark.parametrize('text,expected', [
    ('%','%'), ('%0', '%0'), ('%g0', '%g0'), ('%0g', '%0g'),
    ('%/0', '%/0'), ('%:0', '%:0'), ('%@0', '%@0'), ('%G0', '%G0'),
    ('%`0', '%`0'), ('%{0', '%{0'), ('%0/', '%0/'), ('%0:', '%0:'),
    ('%0@', '%0@'), ('%0G', '%0G'), ('%0`', '%0`'), ('%0{', '%0{'),
    ('%a0', '%A0'), ('%0a', '%0A'), ('%Aa', '%AA'), ('%AA', '%AA'),
])
def test_redirect_escape_character_class_boundaries(run_cli, text, expected):
    with server([response(b'', '302 Found', ['Location: /' + text]), response()]) as (url, requests):
        result = cli(run_cli, '-g', '-L', url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[1]['line'] == f'GET /{expected} HTTP/1.1'
