import concurrent.futures
import http.client
import subprocess
import threading

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r6_diagnostics import quiet


@pytest.mark.parametrize('name', ['x' * 80 + '.test', '*.' + 'x' * 80 + '.test', 'x' * 80 + '.*'])
def test_server_name_hash_construction_rejects_oversized_keys(tmp_path, name):
    n = Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; server_name ''' + name + '''; }
      server { listen 127.0.0.1:@PORT@; server_name other.test; }''',
      http='server_names_hash_bucket_size 1;')
    r = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert r.returncode == 1
    assert b'could not build server_names_hash, you should increase server_names_hash_bucket_size: 64' in r.stderr


@pytest.mark.parametrize('nested', [False, True])
def test_failed_predicate_variable_terminates_location_lookup(tmp_path, nested):
    predicate = 'location $realpath_root { return 200 inaccessible; }'
    if nested:
        predicate = 'location ~ ^/ { ' + predicate + ' }'
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; root @ROOT@/missing; '
                + predicate + ' }') as n:
        code, _, body = n.request('/file')
        assert code == 500
        assert b'<title>500 Internal Server Error</title>' in body
    assert f'realpath() "{tmp_path}/missing" failed (2: No such file or directory)' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('absolute', [False, True])
def test_regex_server_name_runtime_error_is_fatal(tmp_path, absolute):
    host = 'a' * 32 + 'b'
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
        access_log @ROOT@/status.log outcome; return 200 default; }
      server { listen 127.0.0.1:@PORT@; server_name ~(*LIMIT_MATCH=1)^(a+)+$;
        return 200 matched; }''', http="log_format outcome '$status';") as n:
        target = 'http://' + host + '/file' if absolute else '/file'
        with n.connect() as sock:
            sock.sendall(f'GET {target} HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n'.encode())
            assert sock.recv(1) == b''
    assert (tmp_path / 'status.log').read_text() == '500\n'
    assert 'pcre2_match() failed: -47' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('quiet_log', [False, True])
def test_named_error_page_rejects_empty_uri_from_invalid_request(tmp_path, quiet_log):
    n = Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      error_page 400 = @error; lingering_close off;
      location @error { return 200 unexpected; } }''')
    if quiet_log:
        quiet(n)
    with n:
        code, _, body = n.raw(b'G3T / HTTP/1.1\r\nHost: x\r\n\r\n')
        assert code == 500
        assert b'<title>500 Internal Server Error</title>' in body
    if not quiet_log:
        assert 'empty URI in redirect to named location "@error"' in (tmp_path / 'error.log').read_text()
    else:
        assert (tmp_path / 'error.log').read_bytes() == b''


def test_named_post_action_records_original_uri(tmp_path):
    completed = threading.Event()

    def reply(*args):
        completed.set()
        return response(b'ignored')

    with origin(reply) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location = /main {{ post_action @audit; return 200 original; }}
          location @audit {{ proxy_pass http://127.0.0.1:{up};
            proxy_set_header X-Original $uri; }} }}''') as n:
            assert n.raw(b'GET /main HTTP/1.0\r\n\r\n')[::2] == (200, b'original')
            assert completed.wait(5)
        assert [(r[1], r[2]['x-original']) for r in records] == [('/main', '/main')]


@pytest.mark.parametrize('named', [False, True])
def test_post_action_cycle_finishes_original_response(tmp_path, named):
    target = '@again' if named else '/again'
    block = 'location @again' if named else 'location = /again'
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      post_action {target}; location = /main {{ return 200 original; }}
      {block} {{ return 200 ignored; }} }}''') as n:
        assert n.raw(b'GET /main HTTP/1.0\r\n\r\n')[::2] == (200, b'original')
    log = (tmp_path / 'error.log').read_text()
    assert ('while redirect to named location "@again"' if named else
            'rewrite or internal redirection cycle while internally redirecting to "/again"') in log


@pytest.mark.parametrize('shared', [False, True])
def test_simultaneous_failures_clamp_round_robin_effective_weight(tmp_path, shared):
    both_entered = threading.Barrier(2)

    def failing(*args):
        both_entered.wait(timeout=5)
        return response(b'failed', 503)

    with origin(failing) as (up, failed), origin(lambda *a: response(b'backup')) as (backup, succeeded):
        with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
          location / { proxy_pass http://peers; proxy_next_upstream http_503;
            add_header X-Statuses $upstream_status; } }''',
          http=f'''upstream peers {{ {'zone peers 64k;' if shared else ''}
            server 127.0.0.1:{up} weight=1 max_fails=1 fail_timeout=1h;
            server 127.0.0.1:{backup} backup; }}''') as n:
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                futures = [pool.submit(n.request, '/failure') for _ in range(2)]
                for future in futures:
                    code, h, body = future.result(timeout=8)
                    assert (code, h['x-statuses'], body) == (200, '503, 200', b'backup')
            assert n.request('/after')[::2] == (200, b'backup')
        assert len(failed) == 2
        assert len(succeeded) == 3
    assert (tmp_path / 'error.log').read_text().count('upstream server temporarily disabled') == 2


def test_proxy_store_after_rewrite_cannot_use_invalid_alias(tmp_path):
    with origin(lambda *a: response(b'visible response')) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location /alias/ {{ alias @ROOT@/saved/; rewrite ^ /changed break;
            proxy_pass http://127.0.0.1:{up}; proxy_store on; }} }}''') as n:
            assert n.request('/alias/file')[::2] == (200, b'visible response')
        assert [r[1] for r in records] == ['/changed']
    assert not (tmp_path / 'saved').exists()
    assert '"alias" cannot be used in location "/alias/" where URI was rewritten' in (tmp_path / 'error.log').read_text()
