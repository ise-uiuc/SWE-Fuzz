import functools
import subprocess

import pytest

from test_r1_http import Nginx
from test_r13_memory import cap_address_space


@pytest.mark.parametrize('count', range(6740, 6841, 4))
def test_http_configuration_oom_with_inherited_environment(tmp_path, count):
    # Environment directives occupy the configuration pool before http is
    # parsed. A process-local limit also bounds the final cache-zone mapping,
    # so every input must report ENOMEM, wherever it exhausts its allowance.
    padding = tmp_path / 'environment.conf'
    padding.write_text(('env TEST_PADDING=' + 'x' * 3980 + ';\n') * count)
    for tail in range(0, 4096, 64):
        n = Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
          server_name pressure.test;
          location / { return 200 ordinary; }
        }''', main=f'include {padding};\nenv TEST_TAIL=' + 'y' * tail + ';',
            http=f'proxy_cache_path {tmp_path}/cache keys_zone=pressure:256m;')
        n.listener.close()
        result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=30,
                                preexec_fn=functools.partial(cap_address_space, 32))
        assert result.returncode == 1, (count, tail, result.stderr)
        assert b'failed (12: Cannot allocate memory)' in result.stderr
        assert b'configuration file ' in result.stderr
        assert b'test failed' in result.stderr


def test_second_http_block_is_rejected(tmp_path):
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; }', main='http {}')
    result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert result.returncode == 1
    assert b'"http" directive is duplicate' in result.stderr
    assert b'test failed' in result.stderr
