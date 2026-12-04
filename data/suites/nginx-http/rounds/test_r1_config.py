import subprocess

import pytest

from test_r1_http import Nginx


@pytest.mark.parametrize('snippet,message', [
    ('location = /a { location /a/b {} }', 'cannot be inside the exact location'),
    ('location @a { location /a {} }', 'cannot be inside the named location'),
    ('location /a { location @b {} }', 'can be on the server level only'),
    ('location /a { location /b {} }', 'is outside location'),
    ('location /a {} location /a {}', 'duplicate location "/a"'),
    ('location = /a {} location = /a {}', 'duplicate location "/a"'),
    ('location xx /a {}', 'invalid location modifier "xx"'),
    ('location ~ "[" {}', 'pcre2_compile() failed'),
    ('server_name .;', 'server name "." is invalid'),
    ('server_name *;', 'server name "*" is invalid'),
    ('server_name ~;', 'empty regex in server name'),
    ('root $document_root;', 'the $document_root variable cannot be used'),
    ('root $realpath_root;', 'the $realpath_root variable cannot be used'),
    ('root /a; root /b;', '"root" directive is duplicate'),
    ('location / { root /a; alias /b; }', '"alias" directive is duplicate'),
    ('location @a { alias /a; }', 'the "alias" directive cannot be used inside the named location'),
    ('location / { limit_except INVALID {} }', 'invalid method "INVALID"'),
    ('location / { limit_except GET {} limit_except POST {} }', '"limit_except" directive is duplicate'),
    ('aio magic;', '"aio" directive invalid value'),
    ('aio off; aio on;', '"aio" directive is duplicate'),
    ('directio rubbish;', '"directio" directive invalid value'),
    ('directio off; directio 512;', '"directio" directive is duplicate'),
    ('error_page 200 /a;', 'must be between 300 and 599'),
    ('error_page 499 /a;', 'invalid value "499"'),
    ('error_page xyz /a;', 'invalid value "xyz"'),
    ('error_page 404 =xyz /a;', 'invalid value "=xyz"'),
    ('open_file_cache inactive=10s;', 'must have the "max" parameter'),
    ('open_file_cache max=0;', 'invalid "open_file_cache" parameter "max=0"'),
    ('open_file_cache max=1 inactive=bad;', 'invalid "open_file_cache" parameter "inactive=bad"'),
    ('open_file_cache surprise;', 'invalid "open_file_cache" parameter "surprise"'),
    ('open_file_cache off; open_file_cache off;', '"open_file_cache" directive is duplicate'),
    ('keepalive_timeout bad;', '"keepalive_timeout" directive invalid value'),
    ('keepalive_timeout 1s bad;', '"keepalive_timeout" directive invalid value'),
    ('keepalive_timeout 1s; keepalive_timeout 2s;', '"keepalive_timeout" directive is duplicate'),
    ('location / { internal; internal; }', '"internal" directive is duplicate'),
    ('resolver 127.0.0.1; resolver 127.0.0.1;', '"resolver" directive is duplicate'),
    ('disable_symlinks from=/a;', 'must have "off", "on" or "if_not_owner" parameter'),
    ('disable_symlinks bad;', 'invalid parameter "bad"'),
    ('disable_symlinks off from=/a;', '"from=" cannot be used with "off" parameter'),
    ('disable_symlinks on off;', 'duplicate parameters "on off"'),
    ('request_pool_size 1;', 'the pool size must be no less than'),
    ('request_pool_size 4097;', 'the pool size must be a multiple of'),
    ('connection_pool_size 1;', 'the pool size must be no less than'),
    ('return 200 "$unknown_variable";', 'unknown "unknown_variable" variable'),
    ('return 200 "${bad";', 'the closing bracket in "bad" variable is missing'),
    ('return 200 "$";', 'invalid variable name'),
    ('large_client_header_buffers 2 1k; connection_pool_size 4k;', 'must be equal to or greater than "connection_pool_size"'),
])
def test_invalid_http_config(tmp_path, snippet, message):
    n = Nginx(tmp_path, f'server {{ listen 127.0.0.1:@PORT@; {snippet} }}')
    r = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert r.returncode == 1
    assert message.encode() in r.stderr
    assert b'configuration file ' in r.stderr and b'test failed' in r.stderr


@pytest.mark.parametrize('option,message', [
    ('backlog=0', 'invalid backlog'), ('backlog=bad', 'invalid backlog'),
    ('rcvbuf=bad', 'invalid rcvbuf'), ('sndbuf=bad', 'invalid sndbuf'),
    ('fastopen=bad', 'invalid fastopen'), ('ipv6only=bad', 'invalid parameter "ipv6only=bad"'),
    ('so_keepalive=bad', 'invalid so_keepalive value'),
    ('so_keepalive=0:0:0', 'invalid so_keepalive value'),
    ('so_keepalive=bad:1:1', 'invalid so_keepalive value'),
    ('ssl', 'requires ngx_http_ssl_module'), ('quic', 'requires ngx_http_v3_module'),
    ('unknown', 'invalid parameter "unknown"'),
])
def test_invalid_listen_options(tmp_path, option, message):
    n = Nginx(tmp_path, f'server {{ listen 127.0.0.1:@PORT@ {option}; }}')
    r = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert r.returncode == 1
    assert message.encode() in r.stderr


def test_dump_complex_configuration(tmp_path):
    (tmp_path / 'mime.conf').write_text('text/custom abc ABC;')
    n = Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@ default_server bind backlog=32 rcvbuf=8k sndbuf=8k deferred so_keepalive=30s:10s:3;
      server_name localhost .example.test $hostname;
      types { include @ROOT@/mime.conf; text/changed abc; }
      root @ROOT@/$host; aio threads=$arg_pool; aio_write on;
      directio off; keepalive_timeout 2s 1s; open_file_cache max=8 inactive=2s;
      disable_symlinks if_not_owner from=$document_root;
      gzip_disable "MSIE [1-6]\\."; gzip_proxied expired no-cache no-store private auth;
      location =/short { return 200 "$uri"; }
      location ^~/long { return 201; }
      location ~* \\.TXT$ { return 202; }
      location /nested { location /nested/a { return 203; } }
      location @named { return 204; }
    }''', http='map $http_x_key $mapped { default no; ~^(?<cap>.+)$ $cap; }')
    r = subprocess.run(n.args + ['-T', '-g', 'worker_rlimit_nofile 256;'], capture_output=True, timeout=10)
    assert r.returncode == 0
    assert b'syntax is ok' in r.stderr and b'test is successful' in r.stderr
    assert b'duplicate extension "abc"' in r.stderr
    assert n.conf.read_bytes() in r.stdout
    assert b'# configuration file ' + str(tmp_path / 'mime.conf').encode() + b':\ntext/custom abc ABC;' in r.stdout
