import functools
import subprocess

import pytest

from test_r1_http import Nginx
from test_r13_memory import cap_address_space


@pytest.mark.parametrize('kind', ['servers', 'locations', 'regex', 'predicate', 'variables', 'mime', 'peers', 'headers'])
@pytest.mark.parametrize('limit', range(16, 33))
def test_large_configuration_reports_memory_exhaustion(tmp_path, kind, limit):
    http = ''
    if kind == 'servers':
        servers = ''.join(f'server {{ listen 127.0.0.1:@PORT@; server_name s{i}.test; }}\n'
                          for i in range(12000))
    else:
        if kind in ('locations', 'regex', 'predicate'):
            if kind == 'locations':
                location = lambda i: f'location /p{i} {{ return 200 value; }}\n'
            elif kind == 'regex':
                location = lambda i: f'location ~ ^/p{i}$ {{ return 200 value; }}\n'
            else:
                location = lambda i: f'location $v{i} {{ return 200 value; }}\n'
                http = ''.join(f'map $arg_x $v{i} {{ default 0; }}\n' for i in range(12000))
            content = ''.join(location(i) for i in range(12000))
        elif kind == 'variables':
            content = ''.join(f'set $v{i} "${{arg_x}}-suffix";\n' for i in range(180000))
        elif kind == 'mime':
            content = 'types { text/plain ' + ' '.join(f'ext{i}' for i in range(450000)) + '; }'
        elif kind == 'peers':
            content = ''
            http = 'upstream peers { ' + ''.join(
                f'server 127.0.0.1:80 route=p{i};\n' for i in range(180000)) + ' }'
        else:
            content = ''.join(f'add_header X-{i} "${{arg_x}}-suffix";\n' for i in range(180000))
        servers = 'server { listen 127.0.0.1:@PORT@; ' + content + ' }'
    n = Nginx(tmp_path, servers, http=http)
    result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=30,
                            preexec_fn=functools.partial(cap_address_space, limit))
    assert result.returncode == 1
    assert b'failed (12: Cannot allocate memory)' in result.stderr
    assert b'test failed' in result.stderr
