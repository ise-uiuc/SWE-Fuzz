import subprocess

import pytest

from test_r1_http import Nginx


@pytest.mark.parametrize('upstream,message', [
    ('server 127.0.0.1 weight=0;', 'invalid parameter "weight=0"'),
    ('server 127.0.0.1 weight=bad;', 'invalid parameter "weight=bad"'),
    ('server 127.0.0.1 max_conns=bad;', 'invalid parameter "max_conns=bad"'),
    ('server 127.0.0.1 max_fails=bad;', 'invalid parameter "max_fails=bad"'),
    ('server 127.0.0.1 fail_timeout=bad;', 'invalid parameter "fail_timeout=bad"'),
    ('server 127.0.0.1 surprise;', 'invalid parameter "surprise"'),
    ('server 127.0.0.1 route=;', 'route is empty'),
    ('server 127.0.0.1 route=' + 'a' * 257 + ';', 'route is longer than'),
    ('server 127.0.0.1 service=;', 'service is empty'),
    ('server localhost service=http;', 'requires "resolve" parameter'),
    ('server localhost:80 service=http resolve;', 'may not have port'),
    ('server 127.0.0.1 service=http resolve;', 'requires domain name'),
    ('server example.invalid:80 resolve;', 'to be in shared memory'),
    ('zone peers 64k; server example.invalid:80 resolve;', 'no resolver defined'),
    ('server 127.0.0.1 backup;', 'no servers in upstream'),
    ('ip_hash; server 127.0.0.1 backup;', 'balancing method does not support parameter "backup"'),
    ('hash $request_uri; server 127.0.0.1 backup;', 'balancing method does not support parameter "backup"'),
    ('resolver 127.0.0.1; resolver 127.0.0.1; server 127.0.0.1;', '"resolver" directive is duplicate'),
    ('server 127.0.0.1:99999;', 'invalid port'),
])
def test_upstream_config_errors(tmp_path, upstream, message):
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; }', http=f'upstream peers {{ {upstream} }}')
    r = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert r.returncode == 1
    assert message.encode() in r.stderr


@pytest.mark.parametrize('servers,message', [
    ('server { listen 127.0.0.1:@PORT@ default_server; } server { listen 127.0.0.1:@PORT@ default_server; }', 'a duplicate default server'),
    ('server { listen 127.0.0.1:@PORT@; listen 127.0.0.1:@PORT@; }', 'a duplicate listen'),
    ('server { listen 127.0.0.1:@PORT@ backlog=32; } server { listen 127.0.0.1:@PORT@ backlog=64; }', 'duplicate listen options'),
    ('server { listen 127.0.0.1:99999; }', 'invalid port'),
    ('server { listen 127.0.0.1:@PORT@ ipv6only=oops; }', 'invalid ipv6only flags'),
    ('server { listen 127.0.0.1:@PORT@ so_keepalive=1:bad:1; }', 'invalid so_keepalive value'),
    ('server { listen 127.0.0.1:@PORT@ so_keepalive=1:1:bad; }', 'invalid so_keepalive value'),
    ('server { listen 127.0.0.1:@PORT@; server_name foo..test; } server { listen 127.0.0.1:@PORT@; }', 'invalid server name or wildcard'),
])
def test_listen_address_and_name_errors(tmp_path, servers, message):
    n = Nginx(tmp_path, servers)
    r = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert r.returncode == 1
    assert message.encode() in r.stderr


def test_shared_dynamic_round_robin_and_inherited_options(tmp_path):
    n = Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@; listen 127.0.0.2:@PORT@ bind;
      server_name same.test other.test; location /child { internal; return 200 child; }
    }
    server { listen 127.0.0.1:@PORT@ http2; server_name same.test; return 200 second; }
    server { listen [::1]:@PORT@ ipv6only=on; return 200 v6; }
    server { listen unix:@ROOT@/listen.sock; return 200 unix; }
    ''', http='''
      resolver 127.0.0.1:54321 ipv6=off; resolver_timeout 500ms;
      upstream dynamic { zone dynamic 128k;
        server origin.invalid:80 resolve weight=2 max_conns=5 max_fails=2 fail_timeout=3s route=origin;
        server backup.invalid:80 resolve backup;
        server 127.0.0.1:54322 down;
        server 127.0.0.1:54323 backup down;
      }
      upstream service { zone service 128k; server origin.invalid resolve service=http; }
      upstream static { server localhost:54324; }
      types { text/custom abc; } types_hash_max_size 1024;
      default_type application/octet-stream; gzip_types *;
      root @ROOT@; post_action /finish;
      client_max_body_size 64k; client_body_buffer_size 2k; client_body_timeout 2s;
      keepalive_disable none; satisfy any; auth_delay 1ms;
      if_modified_since before; max_ranges 5; client_body_in_file_only clean;
      client_body_in_single_buffer on;
      sendfile on; sendfile_max_chunk 8k; subrequest_output_buffer_size 8k;
      aio on; aio_write on; read_ahead 16k; directio 4k; directio_alignment 512;
      tcp_nopush on; tcp_nodelay off; send_timeout 2s; send_lowat 1; postpone_output 256;
      limit_rate 1m; limit_rate_after 4k; keepalive_time 5s;
      keepalive_timeout 1s 1s; keepalive_min_timeout 1ms; keepalive_requests 4;
      lingering_close always; lingering_time 1s; lingering_timeout 100ms;
      reset_timedout_connection on; absolute_redirect off; server_name_in_redirect on;
      port_in_redirect off; msie_padding off; msie_refresh on; log_not_found off;
      log_subrequest on; recursive_error_pages on; chunked_transfer_encoding off;
      etag off; server_tokens build; early_hints $http_x_hints;
      open_file_cache max=4 inactive=1s; open_file_cache_valid 1s;
      open_file_cache_min_uses 2; open_file_cache_errors on; open_file_cache_events on;
      disable_symlinks on from=$document_root;
    '''.replace('@ROOT@', str(tmp_path)))
    r = subprocess.run(n.args + ['-T'], capture_output=True, timeout=10)
    assert r.returncode == 0
    assert b'test is successful' in r.stderr
    assert b'conflicting server name "same.test"' in r.stderr
    assert b'"send_lowat" is not supported, ignored' in r.stderr
    assert n.conf.read_bytes() in r.stdout


@pytest.mark.parametrize('http,message', [
    ('upstream empty {}', 'no servers are inside upstream'),
    ('upstream a { server 127.0.0.1; } upstream a { server 127.0.0.1; }', 'duplicate upstream "a"'),
    ('proxy_cache_path @ROOT@/one keys_zone=z:1m; proxy_cache_path @ROOT@/two keys_zone=z:1m;', 'duplicate zone "z"'),
    ('gzip_disable "[";', 'pcre2_compile() failed'),
])
def test_main_http_errors(tmp_path, http, message):
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; }', http=http.replace('@ROOT@', str(tmp_path)))
    r = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert r.returncode == 1
    assert message.encode() in r.stderr
