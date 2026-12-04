import contextlib
import http.client
import resource
import signal
import subprocess
from unittest.mock import patch

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@contextlib.contextmanager
def file_limit(n):
    original = subprocess.Popen

    def ignore_file_size_signal():
        signal.signal(signal.SIGXFSZ, signal.SIG_IGN)

    def start(*args, **kwargs):
        return original(*args, preexec_fn=ignore_file_size_signal, **kwargs)

    with patch('test_r1_http.subprocess.Popen', start):
        n.__enter__()
    old = resource.prlimit(n.proc.pid, resource.RLIMIT_FSIZE)
    try:
        resource.prlimit(n.proc.pid, resource.RLIMIT_FSIZE, (4096, old[1]))
        yield n
    finally:
        # Restore the limit before normal shutdown and coverage-file writes.
        resource.prlimit(n.proc.pid, resource.RLIMIT_FSIZE, old)
        n.__exit__(None, None, None)


@pytest.mark.parametrize('chunked', [False, True])
def test_body_spooling_write_failure_returns_500_and_removes_temp_file(tmp_path, chunked):
    payload = b'upload!' * 4096
    wire_body = ((f'{len(payload):x}\r\n'.encode() + payload + b'\r\n0\r\n\r\n')
                 if chunked else payload)
    field = (b'Transfer-Encoding: chunked' if chunked else
             f'Content-Length: {len(payload)}'.encode())
    with origin(lambda *a: response(b'unexpected')) as (up, records):
        with file_limit(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          client_body_buffer_size 1k; client_body_in_file_only clean;
          location / {{ proxy_pass http://127.0.0.1:{up}; }}
          location = /health {{ return 200 healthy; }}
        }}''')) as n:
            code, _, body = n.raw(b'POST /upload HTTP/1.1\r\nHost: x\r\n'
                                 b'Connection: close\r\n' + field + b'\r\n\r\n' + wire_body)
            assert code == 500
            assert b'<title>500 Internal Server Error</title>' in body
            assert n.request('/health')[::2] == (200, b'healthy')
        assert records == []
    assert list((tmp_path / 'body').iterdir()) == []
    assert 'failed (27: File too large)' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('mode', ['cache', 'store'])
@pytest.mark.parametrize('threads', [False, True])
def test_upstream_temp_write_failure_aborts_response_and_does_not_publish_file(tmp_path, mode, threads):
    payload = bytes(range(256)) * 256
    settings = ('proxy_cache z; proxy_cache_key $uri; proxy_cache_valid 10m;'
                if mode == 'cache' else 'proxy_store @ROOT@/saved;')
    with origin(lambda *a: response(payload)) as (up, records):
        with file_limit(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          postpone_output 0;
          {'aio threads; aio_write on;' if threads else ''}
          location / {{ proxy_pass http://127.0.0.1:{up}; {settings}
            proxy_buffer_size 1k; proxy_buffers 4 1k;
            proxy_busy_buffers_size 2k; proxy_temp_file_write_size 2k; }}
          location = /health {{ return 200 healthy; }}
        }}''', http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')) as n:
            with n.connect() as client:
                client.sendall(b'GET /object HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
                reply = http.client.HTTPResponse(client)
                reply.begin()
                assert (reply.status, reply.getheader('Content-Length')) == (200, str(len(payload)))
                with pytest.raises(http.client.IncompleteRead) as error:
                    reply.read()
                assert error.value.partial == payload[:len(error.value.partial)]
            assert n.request('/health')[::2] == (200, b'healthy')
        assert [r[1] for r in records] == ['/object']
    assert not (tmp_path / 'saved').exists()
    assert list((tmp_path / 'cache').iterdir()) == []
    assert list((tmp_path / 'proxy').iterdir()) == []
    log = (tmp_path / 'error.log').read_text()
    if threads:
        assert f'pwritev() "{tmp_path}/proxy/0000000001" failed while' in log
    else:
        assert ('failed (27: File too large)' in log
                or 'has written only 4096 of ' in log)
