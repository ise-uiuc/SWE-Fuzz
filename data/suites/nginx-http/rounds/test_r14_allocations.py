import base64
import http.client
import re

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r13_memory import limited


def large_maps(factor=128):
    return ('map $arg_key $small { default "' + 'x' * 2048 + '"; } '
            'map $arg_key $medium { default "' + '$small' * 128 + '"; } '
            'map $arg_key $large { default "' + '$medium' * factor + '"; }')


@pytest.mark.parametrize('upstream', [False, True])
def test_response_header_buffer_allocation_failure(tmp_path, upstream):
    # Map storage plus ten separately evaluated eight-MiB header values fit
    # under the limit; the extra contiguous header output buffer does not.
    headers = ' '.join(f'add_header X-{i} $large always;' for i in range(10))
    with origin(lambda *args: response(b'ok')) as (up, records):
        handler = f'proxy_pass http://127.0.0.1:{up};' if upstream else 'return 200 ok;'
        with limited(Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; '
                           + headers + ' location / { ' + handler + ' } }',
                           http=large_maps(32))) as n:
            with pytest.raises(http.client.RemoteDisconnected,
                               match='Remote end closed connection without response'):
                n.request('/object', headers={'Connection': 'close'})
        assert len(records) == int(upstream)
    log = (tmp_path / 'error.log').read_text()
    allocations = re.findall(r'malloc\((\d+)\) failed \(12: Cannot allocate memory\)', log)
    assert len(allocations) == 1
    # Each custom field is "X-N: " plus eight MiB and CRLF. The fixed headers
    # use nginx's version, the 29-byte HTTP date and the two-byte body length.
    standard = (len('HTTP/1.1 200 OK\r\n') + len('Server: nginx/1.31.8\r\n')
                + len('Date: ') + 29 + 2 + len('Content-Length: ') + 20 + 2
                + len('Connection: close\r\n') + 2)
    if not upstream:
        standard += len('Content-Type: text/plain\r\n')
    assert int(allocations[0]) == standard + 10 * (8 * 1024 * 1024 + len('X-0: \r\n'))


@pytest.mark.parametrize('operation', ['root', 'auth_file'])
def test_relative_path_prefix_allocation_failure(tmp_path, operation):
    directive = ('root $large;' if operation == 'root' else
                 'auth_basic realm; auth_basic_user_file $large;')
    with limited(Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; '
                       'set $padding "${large}-"; ' + directive + ' }',
                       http=large_maps())) as n:
        if operation == 'auth_file':
            authorization = 'Basic ' + base64.b64encode(b'user:password').decode()
            with pytest.raises(http.client.RemoteDisconnected,
                               match='Remote end closed connection without response'):
                n.request('/object', headers={'Authorization': authorization})
        else:
            code, _, body = n.request('/object')
            assert code == 500
            assert b'<title>500 Internal Server Error</title>' in body
    log = (tmp_path / 'error.log').read_text()
    size = 32 * 1024 * 1024 + len(str(tmp_path)) + 2
    if operation == 'root':
        size += len('/object') + 1
        assert f'malloc({size}) failed (12: Cannot allocate memory)' in log
    else:
        assert 'failed (12: Cannot allocate memory)' in log


@pytest.mark.parametrize('known_length', [False, True])
def test_ssi_subrequest_capture_buffer_allocation_failure(tmp_path, known_length):
    (tmp_path / 'page.shtml').write_text(
        'A<!--# include virtual="/piece" set="x" -->'
        '<!--# echo var="x" encoding="none" -->B')
    wire = (b'HTTP/1.1 200 OK\r\nConnection: close\r\n'
            + (b'Content-Length: 268435456\r\n' if known_length else b'')
            + b'\r\nfragment')
    with origin(lambda *args: wire) as (up, records):
        with limited(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          root @ROOT@; location = /page.shtml {{ ssi on; default_type text/html; }}
          location = /piece {{ proxy_pass http://127.0.0.1:{up};
            proxy_buffering off; subrequest_output_buffer_size 256m; }} }}''')) as n:
            with pytest.raises(http.client.RemoteDisconnected,
                               match='Remote end closed connection without response'):
                n.request('/page.shtml')
        assert len(records) == 1
    assert 'malloc(268435456) failed (12: Cannot allocate memory)' in (tmp_path / 'error.log').read_text()
