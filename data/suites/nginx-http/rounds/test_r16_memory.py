import pytest

from test_r1_http import Nginx
from test_r13_memory import limited


@pytest.mark.parametrize('pool_size', [2048, 3072, 8192, 16384, 32768]
                         + list(range(4096, 6144, 16)))
@pytest.mark.parametrize('kind', ['mirror', 'ssi', 'ssi_body', 'ssi_error'])
def test_subrequest_allocation_failure_recovers_for_next_request(tmp_path, pool_size, kind):
    mirrors = 'mirror /copy;\n' * 30000
    (tmp_path / 'main.shtml').write_text('A' + '<!--# include virtual="/copy" -->' * 30000 + 'B')
    main = (f'location = /main {{ mirror_request_body off; {mirrors} }}'
            if kind == 'mirror' else
            'location = /main { root @ROOT@; ssi on; default_type text/html; '
            'rewrite ^ /main.shtml break; }')
    reply = {'ssi_body': 'return 200 fragment;', 'ssi_error': 'return 500;'}.get(kind, 'return 204;')
    with limited(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      request_pool_size {pool_size};
      {main}
      location = /copy {{ internal; {reply} }}
      location = /health {{ return 200 healthy; }}
    }}'''), megabytes=32) as n:
        with n.connect() as client:
            client.settimeout(30)
            client.sendall(b'GET /main HTTP/1.0\r\n'
                           b'User-Agent: Mozilla/4.0 (compatible; MSIE 6.0; Windows NT 5.1)\r\n\r\n')
            while True:
                part = client.recv(65536)
                if not part:
                    break
            # The response header itself may need another pool allocation.
        assert n.request('/health')[::2] == (200, b'healthy')
    assert f'posix_memalign(16, {pool_size}) failed (12: Cannot allocate memory)' in (tmp_path / 'error.log').read_text()
