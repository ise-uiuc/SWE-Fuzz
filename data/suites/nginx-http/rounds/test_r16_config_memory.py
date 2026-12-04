import functools
import subprocess

import pytest

from test_r1_http import Nginx
from test_r13_memory import cap_address_space


@pytest.mark.parametrize('backup', [False, True])
@pytest.mark.parametrize('limit', [64, 72])
def test_large_round_robin_peer_tables_report_allocation_failure(tmp_path, backup, limit):
    peers = ('server 127.0.0.1:80;' if backup else '') + (
        'server 127.0.0.1:80' + (' backup;' if backup else ';')) * 100000
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; }',
              http='upstream peers { ' + peers + ' }')
    result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=30,
                            preexec_fn=functools.partial(cap_address_space, limit))
    assert result.returncode == 1
    assert b'failed (12: Cannot allocate memory)' in result.stderr
    assert b'test failed' in result.stderr


@pytest.mark.parametrize('backup', [False, True])
@pytest.mark.parametrize('limit', range(64, 129, 4))
def test_large_resolving_peer_tables_report_memory_exhaustion(tmp_path, backup, limit):
    peers = ('server 127.0.0.1:80;' if backup else '') + (
        'server peer.test:80 resolve' + (' backup;' if backup else ';')) * 100000
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; }',
              http='upstream peers { zone peers 256m; resolver 127.0.0.1:1; ' + peers + ' }')
    result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=30,
                            preexec_fn=functools.partial(cap_address_space, limit))
    assert result.returncode == 1
    assert b'failed (12: Cannot allocate memory)' in result.stderr
    assert b'test failed' in result.stderr
