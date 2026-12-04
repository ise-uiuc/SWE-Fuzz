import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r13_memory import limited


@pytest.mark.parametrize('payload', [b'', b'body' * 1024], ids=['empty', 'filled'])
def test_body_temp_directory_obstruction_reports_internal_server_error(tmp_path, payload):
    with origin(lambda *a: response(b'unexpected')) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          client_body_in_file_only clean; client_body_buffer_size 1k;
          location / {{ proxy_pass http://127.0.0.1:{up}; }}
          location = /health {{ return 200 healthy; }}
        }}''') as n:
            directory = tmp_path / 'body'
            directory.rmdir()
            directory.write_bytes(b'obstruction')
            code, _, body = n.request('/upload', method='POST', body=payload)
            assert code == 500
            assert b'<title>500 Internal Server Error</title>' in body
            assert n.request('/health')[::2] == (200, b'healthy')
        assert records == []
    assert directory.read_bytes() == b'obstruction'
    assert 'failed (20: Not a directory)' in (tmp_path / 'error.log').read_text()


def test_request_body_variable_allocation_failure_for_multiple_chunks(tmp_path):
    size = 15 * 1024 * 1024
    part = b'x' * (1024 * 1024)
    chunks = (b'100000\r\n' + part + b'\r\n') * 15 + b'0\r\n\r\n'
    with limited(Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_body_early_read 1; client_max_body_size 0;
      client_body_buffer_size 16m;
      location / { return 200 "[$request_body]"; }
      location = /health { return 200 healthy; }
    }'''), megabytes=32) as n:
        assert n.raw(b'POST /upload HTTP/1.1\r\nHost: x\r\n'
                     b'Connection: close\r\nTransfer-Encoding: chunked\r\n\r\n' + chunks)[::2] == (
                         200, b'[]')
        assert n.request('/health')[::2] == (200, b'healthy')
    assert f'malloc({size}) failed (12: Cannot allocate memory)' in (
        tmp_path / 'error.log').read_text()
    assert list((tmp_path / 'body').iterdir()) == []
