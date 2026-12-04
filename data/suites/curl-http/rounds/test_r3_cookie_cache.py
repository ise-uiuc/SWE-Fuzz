import time

import pytest

from test_r1_http import cli, response, server, tls_context
from test_r1_caches import cookie_rows, cache_rows


def test_future_cookie_expiration_minimum_and_path_filter(run_cli, tmp_path):
    source, jar = tmp_path / 'source', tmp_path / 'jar'
    rows = [
        '127.0.0.1\tFALSE\t/\tFALSE\t4070908800\tlater\tL',
        '127.0.0.1\tFALSE\t/\tFALSE\t4102444800\tlatest\tZ',
        '127.0.0.1\tFALSE\t/\tFALSE\t4039372800\tearlier\tE',
        '127.0.0.1\tFALSE\t/other\tFALSE\t4102444800\twrongpath\tW',
        '.127.0.0.1\tTRUE\t/\tFALSE\t0\tdotted\tD',
        '127.0.0.1\tFALSE\tTRUE\t0\toldsecure\tS',
        '127.0.0.1\tFALSE\t/\tFALSE\t0\tbad\x01name\tV',
    ]
    source.write_text('\n'.join(rows) + '\n')
    with server([response(), response()]) as (url, requests):
        result = cli(run_cli, '-b', str(source), '-c', str(jar), url + '/wanted', url + '/other')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'okok', '')
    assert requests[0]['headers']['cookie'] == ['oldsecure=S; earlier=E; dotted=D; latest=Z; later=L']
    assert requests[1]['headers']['cookie'] == ['wrongpath=W; oldsecure=S; earlier=E; dotted=D; latest=Z; later=L']
    assert set(cookie_rows(jar)) == set(rows[:5] + ['127.0.0.1\tFALSE\t/\tTRUE\t0\toldsecure\tS'])


@pytest.mark.parametrize('attributes,alive', [
    ('Max-Age=1; Max-Age=0', False),
    ('Expires=Wed, 21 Oct 2015 07:28:00 GMT; Expires=Thu, 01 Jan 1970 00:00:00 GMT', False),
    ('Max-Age=9223372036854775807', True),
    ('Max-Age=9223372036854775808', True),
    ('Max-Age=99999999999999999999999999999', True),
    ('Max-Age=0; Max-Age=9223372036854775807', True),
    ('Max-Age="9223372036854775807"; Expires=garbage', True),
])
def test_cookie_maxage_overflow_and_repeated_expiry(run_cli, tmp_path, attributes, alive):
    jar = tmp_path / 'jar'
    before = int(time.time())
    with server([response(headers=['Set-Cookie: a=v; Path=/; ' + attributes]), response()]) as (url, requests):
        result = cli(run_cli, '-c', str(jar), url, url)
    after = int(time.time())
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'okok', '')
    assert requests[1]['headers'].get('cookie', []) == (['a=v'] if alive else [])
    rows = cookie_rows(jar)
    if alive:
        assert len(rows) == 1
        fields = rows[0].split('\t')
        assert fields[:4] == ['127.0.0.1', 'FALSE', '/', 'FALSE']
        assert fields[5:] == ['a', 'v']
        # cap_expires rounds the 400-day limit to the nearest minute.
        expected_expirations = {(now + 400 * 86400 + 30) // 60 * 60
                                for now in range(before, after + 1)}
        assert int(fields[4]) in expected_expirations
    else:
        assert rows == []


@pytest.mark.parametrize('hostname,expected', [
    ('.host.test', '.host.test'), ('host.test.', 'host.test'),
    ('.', None), ('', None), ('[:]', ':'),
])
def test_altsvc_cache_host_normalization(run_cli, tmp_path, hostname, expected):
    cache = tmp_path / 'altsvc'
    cache.write_text(f'h1 {hostname} 443 h1 dest.test. 8443 "20990101 00:00:00" 1 0\n')
    with server([response()]) as (url, _):
        result = cli(run_cli, '--alt-svc', str(cache), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert cache_rows(cache) == ([] if expected is None else [
        f'h1 {expected} 443 h1 dest.test. 8443 "20990101 00:00:00" 1 0'])


@pytest.mark.parametrize('filename', ['cookie', 'altsvc', 'hsts'])
def test_cache_input_line_size_limit(run_cli, tmp_path, filename):
    source = tmp_path / 'source'
    # Cookie files use an 8,000,002 byte dynamic buffer; HSTS and Alt-Svc
    # use smaller bounded line buffers. No malformed line becomes an entry.
    source.write_text('x' * 8000002 + '\n')
    options = {'cookie': ['-b', str(source)], 'altsvc': ['--alt-svc', str(source)],
               'hsts': ['--hsts', str(source)]}[filename]
    with server([], expect=False) as (url, requests):
        result = cli(run_cli, *options, url)
    assert (result.exit_code, result.stdout) == (100, '')
    assert 'A value or data field grew larger than allowed' in result.stderr
    assert requests == []


@pytest.mark.parametrize('hostname', ['x' * 2049, '.', ''])
def test_hsts_cache_invalid_hostname_lengths(run_cli, tmp_path, hostname):
    cache = tmp_path / 'hsts'
    cache.write_text(hostname + ' "unlimited"\nvalid.test "unlimited"\n')
    with server([response()]) as (url, _):
        result = cli(run_cli, '--hsts', str(cache), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert cache_rows(cache) == ['valid.test "unlimited"']


@pytest.mark.parametrize('header', ['max-age=0', 'max-age=0; includeSubDomains',
                                  'max-age=; ignored', 'max-age=0; ignored='])
def test_hsts_zero_age_on_host_without_entry(run_cli, tmp_path, tls_context, header):
    ctx, cert = tls_context
    cache = tmp_path / 'hsts'
    with server([response(headers=['Strict-Transport-Security: ' + header])], tls=ctx) as (url, _):
        result = cli(run_cli, '--hsts', str(cache), '--cacert', str(cert), url.replace('127.0.0.1', 'localhost'))
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert cache_rows(cache) == []

