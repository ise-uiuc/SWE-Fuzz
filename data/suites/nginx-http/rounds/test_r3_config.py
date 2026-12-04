import subprocess

import pytest

from test_r1_http import Nginx


@pytest.mark.parametrize('directive', ['proxy', 'fastcgi', 'uwsgi', 'scgi'])
@pytest.mark.parametrize('value,message', [
    ('off', None), ('127.0.0.1', None), ('127.0.0.1:12345', None),
    ('[::1]', None), ('$remote_addr transparent', None),
    ('127.0.0.1 transparent', None),
    ('not-an-address', 'invalid address "not-an-address"'),
    ('127.0.0.1 unknown', 'invalid parameter "unknown"'),
    ('off; @BIND@ off', 'directive is duplicate'),
    ('${broken', 'the closing bracket in "broken" variable is missing'),
])
def test_upstream_bind_configuration(tmp_path, directive, value, message):
    name = directive + '_bind'
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; location / { '
              + name + ' ' + value.replace('@BIND@', name) + '; } }')
    r = subprocess.run(n.args + ['-T'], capture_output=True, timeout=10)
    assert r.returncode == (1 if message else 0)
    assert (message or 'test is successful').encode() in r.stderr
    if not message:
        assert n.conf.read_bytes() in r.stdout


@pytest.mark.parametrize('snippet', [
    'zone peers 64k; ip_hash; server origin.test:80 resolve;',
    'zone peers 64k; hash $uri; server origin.test:80 resolve;',
    'zone peers 64k; hash $uri consistent; server origin.test:80 resolve;',
])
def test_balancing_methods_with_runtime_resolution(tmp_path, snippet):
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; }',
              http='resolver 127.0.0.1; upstream peers { ' + snippet + ' }')
    r = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert r.returncode == 0
    assert b'test is successful' in r.stderr


def test_http_types_hash_failure_during_inheritance(tmp_path):
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; }',
              http='types_hash_bucket_size 1; types { text/plain ' + 'x' * 80 + '; }')
    r = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert r.returncode == 1
    assert b'could not build types_hash, you should increase types_hash_bucket_size: 64' in r.stderr


def test_compact_case_insensitive_regex_and_multipath_config(tmp_path):
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@ multipath; '
              'location ~*^/compact$ { return 200 compact; } }')
    r = subprocess.run(n.args + ['-T'], capture_output=True, timeout=10)
    assert r.returncode == 0
    assert b'test is successful' in r.stderr
    assert n.conf.read_bytes() in r.stdout
