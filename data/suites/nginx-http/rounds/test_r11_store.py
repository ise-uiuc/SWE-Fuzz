import http.client

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('mode', ['length', 'eof', 'chunked', 'not_found', 'truncated', 'empty_path'])
@pytest.mark.parametrize('method', ['GET', 'HEAD'])
def test_proxy_store_commits_only_complete_successful_responses(tmp_path, mode, method):
    data = {
        'length': response(b'stored'),
        'eof': b'HTTP/1.1 200 OK\r\nConnection: close\r\n\r\nstored',
        'chunked': b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n6\r\nstored\r\n0\r\n\r\n',
        'not_found': response(b'absent', 404),
        'truncated': b'HTTP/1.1 200 OK\r\nContent-Length: 10\r\n\r\nstored',
        'empty_path': response(b'stored'),
    }[mode]
    with origin(lambda *a: data) as (up, records):
        destination = '$arg_path' if mode == 'empty_path' else '@ROOT@/saved'
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_store {destination}; }} }}''') as n:
            if mode == 'truncated' and method == 'GET':
                with pytest.raises(http.client.IncompleteRead) as error:
                    n.request('/object')
                assert error.value.partial == b'stored'
            else:
                code, _, body = n.request('/object', method=method)
                assert (code, body) == (404 if mode == 'not_found' else 200,
                                       b'' if method == 'HEAD' else b'absent' if mode == 'not_found' else b'stored')
        assert [(r[0], r[1]) for r in records] == [(method, '/object')]
    saved = tmp_path / 'saved'
    if method == 'HEAD' and mode in ('eof', 'chunked'):
        assert saved.read_bytes() == b''
    elif method == 'GET' and mode in ('length', 'eof', 'chunked'):
        assert saved.read_bytes() == b'stored'
    else:
        assert not saved.exists()


def test_empty_stored_response_reports_temp_file_creation_failure(tmp_path):
    def reply(*args):
        path = tmp_path / 'proxy'
        path.rmdir()
        path.write_bytes(b'obstructed')
        return response(b'')

    with origin(reply) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_store @ROOT@/saved; }} }}''') as n:
            assert n.request('/object')[::2] == (200, b'')
        assert len(records) == 1
    assert not (tmp_path / 'saved').exists()
    assert (tmp_path / 'proxy').read_bytes() == b'obstructed'
    log = (tmp_path / 'error.log').read_text()
    assert 'open()' in log
    assert 'failed (20: Not a directory)' in log
