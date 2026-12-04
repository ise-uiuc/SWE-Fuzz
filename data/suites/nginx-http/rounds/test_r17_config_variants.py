import functools
import subprocess

import pytest

from test_r1_http import Nginx
from test_r13_memory import cap_address_space


@pytest.mark.parametrize('count', range(6728, 6841, 16))
@pytest.mark.parametrize('kind', ['empty', 'names', 'locations', 'upstream',
                                  'types', 'script', 'controls'])
def test_memory_exhaustion_during_http_configuration_merging(tmp_path, count, kind):
    padding = tmp_path / 'environment.conf'
    padding.write_text(('env TEST_PADDING=' + 'x' * 3980 + ';\n') * count)
    http = f'proxy_cache_path {tmp_path}/cache keys_zone=pressure:256m;'
    servers = 'server { listen 127.0.0.1:@PORT@; @CONTENT@ }'
    content = ''
    if kind == 'empty':
        servers = ''
    elif kind == 'names':
        servers = '''server { listen 127.0.0.1:@PORT@; server_name first.test; }
          server { listen 127.0.0.1:@PORT@; server_name *.wild.test mail.*; }
          server { listen 127.0.0.1:@PORT@; server_name ~^rx(?<id>[0-9]+)$; }'''
    elif kind == 'locations':
        content = ''.join(f'location /p{i} {{ return 200 p{i}; }} '
                          f'location = /p{i} {{ return 200 exact; }} '
                          for i in range(16))
        content += 'location ~ ^/rx(?<id>[0-9]+)$ { return 200 $id; }'
    elif kind == 'upstream':
        http += '''resolver 127.0.0.1:1;
          upstream peers { zone peers 64k;
            server 127.0.0.1:80 route=primary;
            server primary.test:80 resolve route=resolved;
            server 127.0.0.1:81 backup route=backup;
            server backup.test:81 resolve backup route=resolved-backup;
          }'''
        content = 'location / { proxy_pass http://peers; }'
    elif kind == 'types':
        http += '''types { text/plain txt log; application/json json; }
          gzip_types text/plain application/json;
          ssi_types text/html application/xml;
          sub_filter_types text/plain application/json;'''
    elif kind == 'script':
        http += 'map $arg_value $flag { default 0; ~^(?<word>.*)$ 1; }'
        content = '''set $joined "$flag-$word";
          location $flag { return 200 "$joined:$1"; }
          location ~ ^/regex/(.*)$ { rewrite ^ /target?q=$1 last; }
          location = /target { return 200 $args; }'''
    elif kind == 'controls':
        content = '''root "$arg_root/html";
          disable_symlinks on from=$document_root;
          open_file_cache max=16 inactive=1s;
          resolver 127.0.0.1:1; gzip_disable "test";
          aio "threads=$arg_pool";
          location / { limit_except GET { deny all; }
            error_page 404 = /missing; }
          location = /missing { return 200 missing; }'''
    servers = servers.replace('@CONTENT@', content)
    for tail in range(0, 4096, 128):
        n = Nginx(tmp_path, servers, http=http,
                  main=f'include {padding};\nenv TEST_TAIL=' + 'y' * tail + ';')
        n.listener.close()
        result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=30,
                                preexec_fn=functools.partial(cap_address_space, 32))
        assert result.returncode == 1, result.stderr
        assert b'failed (12: Cannot allocate memory)' in result.stderr
        assert b'configuration file ' in result.stderr
        assert b'test failed' in result.stderr
