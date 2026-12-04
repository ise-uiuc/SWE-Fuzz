import pytest

from test_r1_http import cli, response, server, tls_context
from test_r1_caches import cookie_rows, cache_rows


@pytest.mark.parametrize('lines,expected,rows', [
    ('Set-Cookie: a=old\nSet-Cookie: a=new\n', 'a=new', []),
    ('Set-Cookie: a=old; Path=/\nSet-Cookie: a=new\n', 'a=old; a=new', []),
    ('Set-Cookie: a=old\nSet-Cookie: a=new; Path=/\n', 'a=new; a=old', []),
    ('Set-Cookie: a=old; Domain=127.0.0.1\nSet-Cookie: a=new\n', 'a=old; a=new',
     ['.127.0.0.1\tTRUE\t/\tFALSE\t0\ta\told']),
    ('Set-Cookie: a=old\nSet-Cookie: a=new; Domain=127.0.0.1\n', 'a=new; a=old',
     ['.127.0.0.1\tTRUE\t/\tFALSE\t0\ta\tnew']),
])
def test_cookies_imported_without_domain_and_path(run_cli, tmp_path, lines, expected, rows):
    source, jar = tmp_path / 'source', tmp_path / 'jar'
    source.write_text(lines)
    with server([response()]) as (url, requests):
        result = cli(run_cli, '-b', str(source), '-c', str(jar), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[0]['headers']['cookie'] == [expected]
    assert cookie_rows(jar) == rows


@pytest.mark.parametrize('attributes,accepted,path,httponly', [
    ('Domain=; Path=; Max-Age=; Expires=', True, '/dir', False),
    ('Path=""; Domain=', True, '/', False),
    ('Path="/dir', True, '/dir', False),
    ('Path="/dir/"', True, '/dir', False),
    (';; HttpOnly; Secure=ignored; Unknown', True, '/dir', True),
    ('Max-Age="0"; Expires=Wed, 01 Jan 2099 00:00:00 GMT', False, None, False),
    ('Expires=Thu, 01 Jan 1970 00:00:00 GMT', False, None, False),
    ('Expires=' + 'x' * 81, True, '/dir', False),
    ('Domain=localhost.', False, None, False),
    ('Domain=.', False, None, False),
    ('Unknown=x\x7f', False, None, False),
    ('Bad\x7f=x', False, None, False),
])
def test_cookie_attribute_boundaries(run_cli, tmp_path, attributes, accepted, path, httponly):
    jar = tmp_path / 'jar'
    with server([response(headers=['Set-Cookie: a=v; ' + attributes]), response()]) as (url, requests):
        result = cli(run_cli, '-c', str(jar), url + '/dir/start', url + '/dir/end')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'okok', '')
    assert requests[1]['headers'].get('cookie', []) == (['a=v'] if accepted else [])
    secure = 'TRUE' if 'Secure=ignored' in attributes else 'FALSE'
    row = ('#HttpOnly_' if httponly else '') + f'127.0.0.1\tFALSE\t{path}\t{secure}\t0\ta\tv'
    assert cookie_rows(jar) == ([row] if accepted else [])


@pytest.mark.parametrize('old_domain,new_domain', [
    ('sub.example.test', 'example.test'),
    ('example.test', 'sub.example.test'),
    ('other.example.test', 'sub.example.test'),
])
def test_secure_cookie_overlay_between_domains(run_cli, tmp_path, old_domain, new_domain):
    source, jar = tmp_path / 'source', tmp_path / 'jar'
    source.write_text(f'{old_domain}\tFALSE\t/\tTRUE\t0\ta\tsecure\n')
    with server([response(headers=['Set-Cookie: a=plain; Path=/']), response()]) as (url, requests):
        port = url.rsplit(':', 1)[1]
        result = cli(run_cli, '-b', str(source), '-c', str(jar),
                     '--resolve', f'{new_domain}:{port}:127.0.0.1',
                     url.replace('127.0.0.1', new_domain), url.replace('127.0.0.1', new_domain))
    allowed = old_domain == 'other.example.test'
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'okok', '')
    assert requests[1]['headers'].get('cookie', []) == (['a=plain'] if allowed else [])
    expected = {f'{old_domain}\tFALSE\t/\tTRUE\t0\ta\tsecure'}
    if allowed:
        expected.add(f'{new_domain}\tFALSE\t/\tFALSE\t0\ta\tplain')
    assert set(cookie_rows(jar)) == expected


@pytest.mark.parametrize('record', [
    'h1', 'h1 host', 'h1 host 443', 'h1 host 443 h1', 'h1 host 443 h1 dest',
    'h1 host 443 h1 dest 443', 'h1 host 443 h1 dest 443 "20990101 00:00:00"',
    'h1 host 443 h1 dest 443 "20990101 00:00:00" 1',
    'h1 host x h1 dest 443 "20990101 00:00:00" 1 0',
    'h1 host 443 h1 dest -1 "20990101 00:00:00" 1 0',
    'h1 host 443 h1 dest 65536 "20990101 00:00:00" 1 0',
    'h1 host 443 h1 dest 443 "20990101 00:00:00" -1 0',
    'h1 host 443 h1 dest 443 "20990101 00:00:00" 1 -1',
    'h1 host 443 h1 dest 443 "20990101 00:00:00" 1 0 junk',
    'h1 host 443 h1 dest 443 20990101 1 0',
    'h1 host 443 h1 dest 443 "' + 'x' * 70 + '" 1 0',
    'h111111111111111111111 host 443 h1 dest 443 "20990101 00:00:00" 1 0',
    'h1 ' + 'x' * 2049 + ' 443 h1 dest 443 "20990101 00:00:00" 1 0',
    'h1 host 443 h1 ' + 'x' * 2049 + ' 443 "20990101 00:00:00" 1 0',
])
def test_altsvc_truncated_and_invalid_fields(run_cli, tmp_path, record):
    cache = tmp_path / 'altsvc'
    valid = 'h1 valid.test 443 h1 other.test 8443 "20990101 00:00:00" 1 0'
    cache.write_text(record + '\n' + valid + '\n')
    with server([response()]) as (url, _):
        result = cli(run_cli, '--alt-svc', str(cache), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert cache_rows(cache) == [valid]


def test_hsts_uses_last_specified_file(run_cli, tmp_path):
    first, second = tmp_path / 'first', tmp_path / 'second'
    original = 'example.test "20990101 00:00:00"\nfirst.test "unlimited"\n'
    first.write_text(original)
    second.write_text('.example.test "unlimited"\nsecond.test "20990101 00:00:00"\n')
    with server([response()]) as (url, _):
        result = cli(run_cli, '--hsts', str(first), '--hsts', str(second), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert first.read_text() == original
    assert cache_rows(second) == ['.example.test "unlimited"',
                                  'second.test "20990101 00:00:00"']


@pytest.mark.parametrize('header', ['h1="' + 'x' * 2049 + ':443"', 'h1="[1234567890' * 8 + ']:443"'])
def test_altsvc_overlong_destinations(run_cli, tmp_path, tls_context, header):
    ctx, cert = tls_context
    cache = tmp_path / 'altsvc'
    with server([response(headers=['Alt-Svc: ' + header])], tls=ctx) as (url, _):
        result = cli(run_cli, '--cacert', str(cert), '--alt-svc', str(cache),
                     url.replace('127.0.0.1', 'localhost'))
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert cache_rows(cache) == []
