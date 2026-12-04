import pytest

from test_r1_http import cli, response, server
from test_r1_caches import cache_rows


@pytest.mark.parametrize('option,count', [('--alt-svc', 5000), ('--hsts', 10000)])
def test_cache_capacity_evicts_oldest_record(run_cli, tmp_path, option, count):
    cache = tmp_path / 'cache'
    if option == '--hsts':
        records = [f'host{i:05d}.test "unlimited"' for i in range(count + 1)]
    else:
        records = [f'h1 host{i:05d}.test 443 h1 dest.test 8443 "20990101 00:00:00" 0 0' for i in range(count + 1)]
    cache.write_text('\n'.join(records) + '\n')
    with server([response()]) as (url, _):
        result = cli(run_cli, option, str(cache), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert cache_rows(cache) == records[1:]


@pytest.mark.parametrize('option', ['--hsts', '--alt-svc'])
@pytest.mark.parametrize('kind', ['directory', 'empty', 'missing_parent'])
def test_unusable_or_empty_cache_filename(run_cli, tmp_path, option, kind):
    path = str(tmp_path) if kind == 'directory' else ('' if kind == 'empty' else str(tmp_path / 'absent' / 'cache'))
    with server([response()]) as (url, _):
        result = cli(run_cli, option, path, url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert list(tmp_path.iterdir()) == []
