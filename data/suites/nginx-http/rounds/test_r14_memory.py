import http.client

import pytest

from test_r1_http import Nginx
from test_r13_memory import limited


@pytest.mark.parametrize('operation', ['return', 'set', 'rewrite', 'root', 'filename', 'variable'])
def test_large_script_result_allocation_failure(tmp_path, operation):
    # Each token stays below nginx's 4096-byte configuration token limit.
    # Cached maps expand 2 KiB to 256 KiB and then 32 MiB before the operation
    # asks for one 256 MiB allocation under a 128 MiB address-space limit.
    expansion = '$large' * 8
    directive = {
        'return': f'return 200 "{expansion}";',
        'set': f'set $result "{expansion}"; return 200 $result;',
        'rewrite': f'rewrite ^ "/{expansion}" last;',
        'root': f'root "{expansion}";',
        'filename': f'root "{expansion}"; return 200 $request_filename;',
        'variable': f'root "{expansion}"; return 200 $document_root;',
    }[operation]
    with limited(Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; '
                       + directive + ' }',
                       http='map $arg_key $small { default "' + 'x' * 2048 + '"; } '
                            'map $arg_key $medium { default "' + '$small' * 128 + '"; } '
                            'map $arg_key $large { default "' + '$medium' * 128 + '"; }')) as n:
        code, _, body = n.request('/object')
        if operation in ('filename', 'variable'):
            assert (code, body) == (200, b'')
        else:
            assert code == 500
            assert b'<title>500 Internal Server Error</title>' in body
    log = (tmp_path / 'error.log').read_text()
    assert 'failed (12: Cannot allocate memory)' in log
    size = 256 * 1024 * 1024 + {
        'return': 0, 'set': 0, 'rewrite': 1,
        'root': len('/object') + 1, 'filename': len('/object') + 1,
        'variable': 0,
    }[operation]
    assert f'malloc({size})' in log
