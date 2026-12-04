import json

import pytest

from test_r1_http import cli, response, server


@pytest.mark.parametrize('whitespace', [b' ', b'\t', b' \t '])
def test_chunk_trailer_whitespace_only_header_rejected(run_cli, whitespace):
    payload = (b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n'
               b'2\r\nok\r\n0\r\n' + whitespace + b'\r\n\r\n')
    with server([payload]) as (url, _):
        result = cli(run_cli, url)
    assert (result.exit_code, result.stdout) == (8, 'ok')
    assert result.stderr == 'curl: (8) Header without colon\n'


def test_header_json_sorting_prefixes_and_empty_header_name(run_cli):
    headers = ['BB: b', 'B: shorter', 'AB: later', 'A: short', 'AA: middle',
               'AB: again', ': nameless', 'X-Tab:\ttrimmed\t']
    with server([response(b'', headers=headers)]) as (url, _):
        result = cli(run_cli, '-w', '%header{}|%header{ab:all:,}|%{header_json}', url)
    assert (result.exit_code, result.stderr) == (0, '')
    nameless, repeated, encoded = result.stdout.split('|', 2)
    assert nameless == 'nameless'
    assert repeated == 'later,again'
    assert json.loads(encoded) == {
        'content-length': ['0'], 'connection': ['close'], 'bb': ['b'], 'b': ['shorter'],
        'ab': ['later', 'again'], 'a': ['short'], 'aa': ['middle'], '': ['nameless'], 'x-tab': ['trimmed']}


@pytest.mark.parametrize('status', ['204 No Content', '304 Not Modified'])
@pytest.mark.parametrize('header', ['Content-Length: invalid', 'Content-Range: bytes 5-6/7',
                                  'Content-Encoding: nonsense', 'Transfer-Encoding: nonsense'])
def test_bodyless_response_ignores_body_metadata(run_cli, status, header):
    raw = ('HTTP/1.1 ' + status + '\r\nConnection: close\r\n' + header + '\r\n\r\n').encode()
    with server([raw]) as (url, _):
        result = cli(run_cli, '--compressed', '-w', '%{http_code}|%header{' + header.split(':')[0] + '}', url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, status[:3] + '|' + header.split(': ', 1)[1], '')


def test_range_prevents_time_condition_simulated_304(run_cli):
    with server([response(b'full', headers=['Last-Modified: Wed, 21 Oct 2015 07:28:00 GMT'])]) as (url, requests):
        result = cli(run_cli, '-r', '1-2', '-z', 'Wed, 21 Oct 2020 07:28:00 GMT',
                     '-w', '|%{http_code}', url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'full|200', '')
    assert requests[0]['headers']['range'] == ['bytes=1-2']
    assert requests[0]['headers']['if-modified-since'] == ['Wed, 21 Oct 2020 07:28:00 GMT']


@pytest.mark.parametrize('suffix,message', [
    ('/?q=one two', 'Bad query'), ('/#one two', 'Bad fragment'),
    ('/?q=one\ttwo', 'Bad query'), ('/#one\ttwo', 'Bad fragment'),
    ('/?q=one\x7ftwo', 'Bad query'), ('/#one\x7ftwo', 'Bad fragment'),
])
def test_query_and_fragment_invalid_octets(run_cli, suffix, message):
    with server([], expect=False) as (url, requests):
        result = cli(run_cli, '-g', url + suffix)
    assert requests == []
    assert (result.exit_code, result.stdout, result.stderr) == (3, '', f'curl: (3) URL rejected: {message}\n')


@pytest.mark.parametrize('base,location,target,effective_suffix', [
    ('/base#', '#new', '/base', '/base#new'),
    ('/base?', '#new', '/base', '/base#new'),
    ('/base?#', '?new=1', '/base?new=1', '/base?new=1'),
    ('/base?#', 'other', '/other', '/other'),
    ('/base#old', '?', '/base', '/base'),
    ('/base', '#', '/base', '/base'),
    ('/base', '/x?y=%1a%a1%1A%A1%g1%1g%aa%aA%Aa%AA#frag%1a',
     '/x?y=%1A%A1%1A%A1%g1%1g%AA%AA%AA%AA', '/x?y=%1A%A1%1A%A1%g1%1g%AA%AA%AA%AA#frag%1A'),
])
def test_redirect_empty_components_and_hex_case(run_cli, base, location, target, effective_suffix):
    with server([response(b'', '302 Found', ['Location: ' + location]), response()]) as (url, requests):
        result = cli(run_cli, '-g', '-L', '-w', '|%{url_effective}', url + base)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok|' + url + effective_suffix, '')
    assert requests[1]['line'] == f'GET {target} HTTP/1.1'

