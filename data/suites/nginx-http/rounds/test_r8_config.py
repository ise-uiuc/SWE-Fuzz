import subprocess

import pytest

from test_r1_http import Nginx


def test_core_output_and_connection_options_inherit_from_http(tmp_path):
    n = Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      location / { return 200 inherited; } }''', http='''
      sendfile on; sendfile_max_chunk 2k; output_buffers 3 1k;
      subrequest_output_buffer_size 8k; aio threads; aio_write on;
      read_ahead 4k; directio 512; directio_alignment 512;
      tcp_nopush on; tcp_nodelay off; send_timeout 3s; send_lowat 0;
      postpone_output 0; keepalive_time 5s; keepalive_timeout 1s 1;
      keepalive_min_timeout 100ms; keepalive_requests 2;
      lingering_close always; lingering_time 2s; lingering_timeout 1s;
      reset_timedout_connection on; absolute_redirect off;
      server_name_in_redirect on; port_in_redirect off;
      msie_padding off; msie_refresh on; log_not_found off;
      log_subrequest on; recursive_error_pages on;
      chunked_transfer_encoding off; etag off; server_tokens off;
      early_hints $http_x_hints;
      open_file_cache max=10; open_file_cache_valid 1s;
      open_file_cache_min_uses 2; open_file_cache_errors on;
      open_file_cache_events on;
    ''')
    result = subprocess.run(n.args + ['-T'], capture_output=True, timeout=10)
    assert result.returncode == 0
    assert b'test is successful' in result.stderr
    assert n.conf.read_bytes() in result.stdout
    with n:
        code, headers, body = n.request('/')
        assert (code, headers['server'], body) == (200, 'nginx', b'inherited')


@pytest.mark.parametrize('directive', ['root "${}";', 'aio "threads=${}";',
    'disable_symlinks on "from=${}";', 'location "$" { return 200 unexpected; }'])
def test_invalid_variables_in_core_directive_compilers(tmp_path, directive):
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; ' + directive + ' }')
    result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert result.returncode == 1
    assert b'invalid variable name' in result.stderr


@pytest.mark.parametrize('inherited', [False, True])
def test_filter_type_hash_rejects_oversized_mime_type(tmp_path, inherited):
    directive = 'gzip_types ' + 'x' * 100 + ';'
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; '
              + ('' if inherited else directive) + ' }', http=directive if inherited else '')
    result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert result.returncode == 1
    assert b'could not build test_types_hash, you should increase test_types_hash_bucket_size: 64' in result.stderr


@pytest.mark.parametrize('protocol', ['fastcgi', 'scgi', 'uwsgi', 'memcached'])
@pytest.mark.parametrize('endpoint,message', [('127.0.0.1:bad', 'invalid port in upstream'),
    ('localhost', 'no port in upstream')])
def test_cgi_and_memcached_implicit_upstream_url_errors(tmp_path, protocol, endpoint, message):
    n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      location / {{ {protocol}_pass {endpoint}; }} }}''')
    result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert result.returncode == 1
    assert message.encode() in result.stderr


@pytest.mark.parametrize('protocol', ['proxy', 'scgi', 'uwsgi', 'fastcgi'])
def test_upstream_hidden_header_hash_rejects_oversized_name(tmp_path, protocol):
    directive = f'{protocol}_hide_header X-' + 'a' * 600 + ';'
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; ' + directive + ' }')
    result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert result.returncode == 1
    name = protocol + ('_headers_hash' if protocol == 'proxy' else '_hide_headers_hash')
    assert f'could not build {name}, you should increase {name}_bucket_size: 64'.encode() in result.stderr
