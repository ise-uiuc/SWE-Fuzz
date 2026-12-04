import http.client
import socket

import pytest

from test_r1_http import Nginx


@pytest.mark.parametrize('sendfile,aio', [('on', 'off'), ('off', 'off'),
                                       ('on', 'threads'), ('off', 'threads'), ('off', 'on')])
def test_file_truncated_during_response_closes_without_fabricating_data(tmp_path, sendfile, aio):
    size = 64 * 1024 * 1024
    file = tmp_path / 'blob'
    with file.open('wb') as stream:
        stream.truncate(size)
    n = Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@ sndbuf=4k;
      root @ROOT@; sendfile {sendfile}; aio {aio};
      {'directio 512;' if aio == 'on' else ''}
      output_buffers 1 4k; sendfile_max_chunk 4k; postpone_output 0;
      access_log @ROOT@/status.log result;
      location = /health {{ return 200 healthy; }}
    }}''', http="log_format result '$uri|$status';")
    n.listener.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
    with n:
        with n.connect() as client:
            client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            client.sendall(b'GET /blob HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
            reply = http.client.HTTPResponse(client)
            reply.begin()
            assert (reply.status, reply.getheader('Content-Length')) == (200, str(size))
            # Reading the header proves the old length was observed. The
            # bounded socket buffers prevent the full file from being queued.
            with file.open('wb'):
                pass
            with pytest.raises(http.client.IncompleteRead) as error:
                reply.read()
            assert len(error.value.partial) < size
            assert error.value.partial == b'\0' * len(error.value.partial)
        assert n.request('/health')[::2] == (200, b'healthy')
    assert file.read_bytes() == b''
    assert (tmp_path / 'status.log').read_text() == '/blob|200\n/health|200\n'
    log = (tmp_path / 'error.log').read_text()
    assert ('was truncated at' in log if sendfile == 'on' else 'read only 0 of' in log)
