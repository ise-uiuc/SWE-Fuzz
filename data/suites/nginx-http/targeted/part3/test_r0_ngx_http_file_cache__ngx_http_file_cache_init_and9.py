"""Cache integration checks using real nginx processes and loopback HTTP."""

from concurrent.futures import ThreadPoolExecutor
import os
import signal
import subprocess
import threading
import time

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r2_master import master


def cache_server(path, upstream, *, settings='', main='', cache_options=''):
    return Nginx(path, f'''server {{
        listen 127.0.0.1:@PORT@;
        location = /generation {{ return 200 old; }}
        location / {{
            proxy_pass http://127.0.0.1:{upstream};
            proxy_cache cache;
            proxy_cache_key $uri;
            proxy_cache_valid 200 10m;
            add_header X-Cache $upstream_cache_status always;
            {settings}
        }}
    }}''', http=f'''proxy_cache_path {path}/cache keys_zone=cache:1m
        inactive=10m {cache_options};''', main=main)


def check(result, status, state, body):
    code, headers, actual = result
    assert (code, headers.get('x-cache'), actual) == (status, state, body)


def wait_until(predicate, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    assert predicate(), 'nginx did not reach the expected observable state'


def test_minimum_uses_requires_three_origin_fetches(tmp_path):
    with origin(lambda *a: response(b'admitted')) as (up, records):
        with cache_server(tmp_path, up, settings='proxy_cache_min_uses 3;') as n:
            for state in ['MISS', 'MISS', 'MISS', 'HIT', 'HIT']:
                check(n.request('/object'), 200, state, b'admitted')
        assert [r[1] for r in records] == ['/object'] * 3


def test_bypass_can_store_a_response_for_a_later_cache_hit(tmp_path):
    with origin(lambda *a: response(b'bypassed but stored')) as (up, records):
        with cache_server(tmp_path, up,
                          settings='proxy_cache_bypass $http_x_bypass;') as n:
            check(n.request('/bypass', headers={'X-Bypass': 'yes'}),
                  200, 'BYPASS', b'bypassed but stored')
            check(n.request('/bypass'), 200, 'HIT', b'bypassed but stored')
        assert len(records) == 1


def test_smallest_keys_zone_reports_insufficient_metadata_space(tmp_path):
    size = os.sysconf('SC_PAGE_SIZE') * 2
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; return 200 ready; }',
              http=f'proxy_cache_path {tmp_path}/cache keys_zone=tiny:{size};')
    result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert result.returncode == 1, result.stderr
    assert b'syntax is ok' in result.stderr
    assert b'ngx_slab_alloc() failed: no memory' in result.stderr
    assert b'test failed' in result.stderr


def test_expired_cached_gateway_error_is_retried(tmp_path):
    # Closing the origin connection without a response produces a cacheable
    # gateway error in the shared cache index rather than a response file.
    with origin(lambda *a: b'') as (up, records):
        with cache_server(tmp_path, up, settings='proxy_cache_valid 502 1s;') as n:
            code, headers, body = n.request('/retry')
            assert (code, headers['x-cache']) == (502, 'MISS')
            assert b'502 Bad Gateway' in body
            code, headers, body = n.request('/retry')
            assert (code, headers['x-cache']) == (502, 'HIT')
            assert len(records) == 1
            time.sleep(2.1)
            code, headers, body = n.request('/retry')
            assert (code, headers['x-cache']) == (502, 'MISS')
            assert b'502 Bad Gateway' in body
            assert len(records) == 2


def test_lock_age_allows_waiter_to_fetch_without_waiting_for_owner(tmp_path):
    entered = threading.Event()
    release = threading.Event()
    count = [0]
    guard = threading.Lock()

    def respond(*args):
        with guard:
            count[0] += 1
            first = count[0] == 1
        if first:
            entered.set()
            assert release.wait(5), 'test did not release the original fetch'
            return response(b'original owner')
        return response(b'new owner')

    with origin(respond) as (up, records):
        with cache_server(tmp_path, up, settings='''proxy_cache_lock on;
                proxy_cache_lock_age 100ms;
                proxy_cache_lock_timeout 3s;''') as n:
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(n.request, '/locked')
                try:
                    assert entered.wait(3)
                    check(n.request('/locked'), 200, 'MISS', b'new owner')
                    check(n.request('/locked'), 200, 'HIT', b'new owner')
                finally:
                    release.set()
                check(first.result(timeout=5), 200, 'MISS', b'original owner')
            # Both admitted owners may publish; the last completed fetch wins.
            check(n.request('/locked'), 200, 'HIT', b'original owner')
        assert len(records) == 2


def test_vary_waiter_can_wait_again_for_its_language_variant(tmp_path):
    english_entered = threading.Event()
    french_entered = threading.Event()
    release_english = threading.Event()
    release_french = threading.Event()

    def respond(method, uri, headers, body):
        language = headers['accept-language']
        entered, release = ((english_entered, release_english) if language == 'en'
                            else (french_entered, release_french))
        entered.set()
        assert release.wait(5), 'test did not release the language fetch'
        return response(language.encode(), headers=[('Vary', 'Accept-Language')])

    with origin(respond) as (up, records):
        with cache_server(tmp_path, up, settings='''proxy_cache_lock on;
                proxy_cache_lock_age 5s; proxy_cache_lock_timeout 4s;''') as n:
            with ThreadPoolExecutor(max_workers=3) as pool:
                first = pool.submit(n.request, '/vary', headers={'Accept-Language': 'en'})
                try:
                    assert english_entered.wait(3)
                    french = pool.submit(n.request, '/vary', headers={'Accept-Language': 'fr'})
                    time.sleep(0.2)
                    waiter = pool.submit(n.request, '/vary', headers={'Accept-Language': 'fr'})
                    time.sleep(0.1)
                    release_english.set()
                    check(first.result(timeout=3), 200, 'MISS', b'en')
                    assert french_entered.wait(3)
                    # Both French requests first waited for the main key.
                    # The later waiter must now wait for the variant key.
                    time.sleep(0.4)
                    assert not waiter.done()
                finally:
                    release_english.set()
                    release_french.set()
                check(french.result(timeout=4), 200, 'MISS', b'fr')
                check(waiter.result(timeout=4), 200, 'HIT', b'fr')
            check(n.request('/vary', headers={'Accept-Language': 'fr'}), 200, 'HIT', b'fr')
        assert sorted(r[2]['accept-language'] for r in records) == ['en', 'fr']


@pytest.mark.parametrize('aio', ['off', 'on', 'threads=cache_readers'])
def test_cache_hit_with_configured_read_mode(tmp_path, aio):
    payload = b'cached bytes\n' * 4096
    with origin(lambda *a: response(payload)) as (up, records):
        with cache_server(tmp_path, up, settings=f'aio {aio};',
                          main='thread_pool cache_readers threads=1;') as n:
            check(n.request('/read'), 200, 'MISS', payload)
            check(n.request('/read'), 200, 'HIT', payload)
            check(n.request('/read'), 200, 'HIT', payload)
        assert len(records) == 1


@pytest.mark.parametrize('change,diagnostic', [
    ('path', 'uses the'),
    ('levels', 'had previously different levels'),
])
def test_reload_rejects_incompatible_existing_cache_zone(tmp_path, change, diagnostic):
    with origin(lambda *a: response(b'preserved')) as (up, records):
        n = master(cache_server(tmp_path, up, cache_options='levels=1:2'))
        with n:
            check(n.request('/preserved'), 200, 'MISS', b'preserved')
            config = n.conf.read_text().replace('return 200 old;', 'return 200 new;')
            if change == 'path':
                config = config.replace(f'{tmp_path}/cache keys_zone',
                                        f'{tmp_path}/other keys_zone')
            else:
                config = config.replace('levels=1:2', 'levels=2:1')
            n.conf.write_text(config)
            cli = subprocess.run(n.args + ['-s', 'reload'], capture_output=True, timeout=10)
            assert (cli.returncode, cli.stdout, cli.stderr) == (0, b'', b'')
            wait_until(lambda: diagnostic in (tmp_path / 'error.log').read_text())
            assert n.request('/generation')[::2] == (200, b'old')
            check(n.request('/preserved'), 200, 'HIT', b'preserved')
        assert len(records) == 1


def test_reload_during_loader_and_warm_minimum_uses(tmp_path):
    with origin(lambda m, uri, h, b: response(uri.encode())) as (up, records):
        options = 'loader_files=1 loader_sleep=200ms loader_threshold=1s'
        with cache_server(tmp_path, up, cache_options=options) as seed:
            for index in range(40):
                uri = f'/seed/{index}'
                check(seed.request(uri), 200, 'MISS', uri.encode())

        n = master(cache_server(tmp_path, up, cache_options=options,
                                settings='proxy_cache_min_uses 3;'))
        with n:
            started = time.monotonic()
            # The public cache loader has a fixed 60-second startup delay.
            # Forty real files and one file per batch keep it active long
            # enough for an ordinary reload to overlap its scan.
            while time.monotonic() - started < 61:
                time.sleep(0.2)
            n.conf.write_text(n.conf.read_text().replace('return 200 old;',
                                                       'return 200 new;'))
            n.proc.send_signal(signal.SIGHUP)
            wait_until(lambda: n.request('/generation')[2] == b'new')
            wait_until(lambda: 'http file cache: ' in (tmp_path / 'error.log').read_text(), 20)
            check(n.request('/seed/0'), 200, 'HIT', b'/seed/0')
            for state in ['MISS', 'MISS', 'MISS', 'HIT']:
                check(n.request('/fresh'), 200, state, b'/fresh')
        assert len([r for r in records if r[1] == '/fresh']) == 3
        assert len([r for r in records if r[1].startswith('/seed/')]) == 40
