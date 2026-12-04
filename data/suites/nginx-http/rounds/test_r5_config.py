import subprocess

import pytest

from test_r1_http import Nginx


@pytest.mark.parametrize('directive', ['fastcgi', 'uwsgi', 'scgi'])
def test_invalid_upstream_parameter_optional_flag(tmp_path, directive):
    n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      {directive}_param first one; {directive}_param second two if_not_empty;
      {directive}_param third three invalid; }}''')
    r = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert r.returncode == 1
    assert b'invalid parameter "invalid"' in r.stderr


@pytest.mark.parametrize('prefix,upstream,message', [
    ('', 'server 127.0.0.1:80;', 'upstream "127.0.0.1" may not have port 81'),
    ('server { listen 127.0.0.1:@PORT@; location / { proxy_pass http://127.0.0.1:81; } }',
     'server 127.0.0.1:80;', 'upstream "127.0.0.1" may not have port 81'),
])
def test_upstream_declaration_conflicts_with_explicit_port(tmp_path, prefix, upstream, message):
    http = prefix + 'upstream 127.0.0.1 { ' + upstream + ' }'
    servers = '' if prefix else '''server { listen 127.0.0.1:@PORT@;
      location / { proxy_pass http://127.0.0.1:81; } }'''
    n = Nginx(tmp_path, servers, http=http)
    # The helper substitutes placeholders in server blocks, including those
    # deliberately placed before the upstream declaration.
    n.conf.write_text(n.conf.read_text().replace('@PORT@', str(n.port)))
    r = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert r.returncode == 1
    assert message.encode() in r.stderr


@pytest.mark.parametrize('snippet,message', [
    ('location ^x /a {}', 'invalid location modifier "^x"'),
    ('location ~x /a {}', 'invalid location modifier "~x"'),
    ('location ~* "[" {}', 'pcre2_compile() failed'),
    ('location ^x {}', None),
    ('location / { root /a; alias /b; }', '"alias" directive is duplicate'),
    ('location / { alias /a; root /b; }', '"root" directive is duplicate'),
    ('root ${document_root};', 'the $document_root variable cannot be used'),
    ('root ${realpath_root};', 'the $realpath_root variable cannot be used'),
])
def test_core_configuration_character_boundaries(tmp_path, snippet, message):
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; ' + snippet + ' }')
    r = subprocess.run(n.args + ['-T'], capture_output=True, timeout=10)
    assert r.returncode == (1 if message else 0)
    assert (message or 'test is successful').encode() in r.stderr
    if message is None:
        assert n.conf.read_bytes() in r.stdout


def test_inherit_server_parse_options_and_regex_server_name(tmp_path):
    n = Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      server_name ~^only[0-9]+\\.test$; return 200 configured; }''', http='''
      connection_pool_size 512; request_pool_size 8192;
      client_header_timeout 2s; client_header_buffer_size 128;
      large_client_header_buffers 3 4k; max_headers 20;
      ignore_invalid_headers off; merge_slashes off; underscores_in_headers on;
      client_body_early_read $http_x_read;
      gzip_vary on; gzip_http_version 1.0; gzip_proxied any;
      gzip_disable msie6; gzip on;
    ''')
    r = subprocess.run(n.args + ['-T'], capture_output=True, timeout=10)
    assert r.returncode == 0 and b'test is successful' in r.stderr
    assert n.conf.read_bytes() in r.stdout


@pytest.mark.parametrize('value,message', [
    ('${', 'invalid variable name'),
    ('${}', 'invalid variable name'),
    ('$<', 'invalid variable name'),
    ('${a<}', 'the closing bracket in "a" variable is missing'),
])
def test_script_variable_name_boundaries(tmp_path, value, message):
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; return 200 "' + value + '"; }')
    r = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert r.returncode == 1
    assert message.encode() in r.stderr


@pytest.mark.parametrize('levels,valid', [
    ('', True), ('1:', False), ('2:2:2:1', False), ('1;2', False),
    ('0', False), ('3', False), ('2:2:2', True),
])
def test_cache_directory_level_boundaries(tmp_path, levels, valid):
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; }',
              http=f'proxy_cache_path {tmp_path}/cache/ keys_zone=z:1m "levels={levels}";')
    r = subprocess.run(n.args + ['-T'], capture_output=True, timeout=10)
    assert r.returncode == (0 if valid else 1)
    assert (b'test is successful' if valid else b'invalid "levels"') in r.stderr


@pytest.mark.parametrize('codes', ['494', '495', '496', '497', '494 495 496 497'])
def test_error_page_reserved_statuses_use_bad_request_default(tmp_path, codes):
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      error_page {codes} /error;
      location / {{ return {codes.split()[0]}; }}
      location = /error {{ return 200 error; }} }}''') as n:
        assert n.request('/')[::2] == (400, b'error')
