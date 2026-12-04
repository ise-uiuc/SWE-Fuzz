import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('buffering', ['on', 'off'])
def test_access_log_reads_sent_trailers_after_body_completion(tmp_path, buffering):
    wire = (b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n'
            b'3\r\nabc\r\n0\r\nX-End: first\r\nX-End: second\r\nX-Hidden: secret\r\n\r\n')
    with origin(lambda *a: wire) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          access_log @ROOT@/trailers.log result;
          location = /local {{ return 200 local; }}
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_buffering {buffering}; proxy_pass_trailers on;
            proxy_hide_header X-Hidden; add_trailer X-Added added;
          }} }}''', http="log_format result '$uri|$sent_trailer_x_end|$sent_trailer_x_hidden|$sent_trailer_x_added';") as n:
            assert n.request('/local')[::2] == (200, b'local')
            with n.connect() as sock:
                sock.sendall(b'GET /proxy HTTP/1.1\r\nHost: x\r\nTE: trailers\r\nConnection: close\r\n\r\n')
                with sock.makefile('rb') as reader:
                    assert reader.readline() == b'HTTP/1.1 200 OK\r\n'
                    fields = {}
                    while True:
                        line = reader.readline()
                        assert line
                        if line == b'\r\n':
                            break
                        key, value = line.split(b':', 1)
                        fields[key.lower()] = value.strip()
                    assert fields[b'transfer-encoding'] == b'chunked'
                    assert reader.read() == b'3\r\nabc\r\n0\r\nX-End: first\r\nX-End: second\r\nX-Added: added\r\n\r\n'
        assert len(records) == 1
    assert (tmp_path / 'trailers.log').read_text() == '/local|-|-|-\n/proxy|first, second|-|added\n'


@pytest.mark.parametrize('directive', ['limit_rate', 'limit_rate_after', 'proxy_limit_rate'])
def test_invalid_dynamic_size_uses_default_with_silent_error_log(tmp_path, directive):
    with origin(lambda *a: response(b'payload')) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          error_log @ROOT@/silent.log emerg;
          location / {{ proxy_pass http://127.0.0.1:{up}; {directive} $arg_size; }} }}''') as n:
            assert n.request('/?size=invalid')[::2] == (200, b'payload')
        assert len(records) == 1
    assert (tmp_path / 'silent.log').read_bytes() == b''


def test_early_hints_preserve_duplicate_fields_before_final_response(tmp_path):
    hints = (b'HTTP/1.1 103 Early Hints\r\nDate: first\r\nDate: second\r\n'
             b'ETag: "first"\r\nETag: "second"\r\nLink: </style>; rel=preload\r\n\r\n')
    with origin(lambda *a: hints + response(b'final')) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; early_hints 1;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_pass_header Date; }} }}''') as n:
            with n.connect() as sock:
                sock.sendall(b'GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
                with sock.makefile('rb') as reader:
                    assert reader.readline() == b'HTTP/1.1 103 Early Hints\r\n'
                    assert reader.readline() == b'Date: first\r\n'
                    assert reader.readline() == b'Date: second\r\n'
                    assert reader.readline() == b'ETag: "first"\r\n'
                    assert reader.readline() == b'ETag: "second"\r\n'
                    assert reader.readline() == b'Link: </style>; rel=preload\r\n'
                    assert reader.readline() == b'\r\n'
                    remaining = reader.read()
                    assert remaining.startswith(b'HTTP/1.1 200 OK\r\n')
                    assert remaining.endswith(b'\r\n\r\nfinal')
        assert len(records) == 1
    log = (tmp_path / 'error.log').read_text()
    assert 'upstream sent duplicate header line' not in log


def test_cumulative_early_hints_limit_still_allows_final_response(tmp_path):
    value = b'x' * 600
    hint = b'HTTP/1.1 103 Early Hints\r\nX-Hint: ' + value + b'\r\n\r\n'
    with origin(lambda *a: hint * 3 + response(b'final')) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; early_hints 1;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffer_size 1k;
            proxy_buffers 4 1k; proxy_busy_buffers_size 2k; }} }}''') as n:
            with n.connect() as sock:
                sock.sendall(b'GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
                with sock.makefile('rb') as reader:
                    assert reader.readline() == b'HTTP/1.1 103 Early Hints\r\n'
                    assert reader.readline() == b'X-Hint: ' + value + b'\r\n'
                    assert reader.readline() == b'\r\n'
                    final = reader.read()
                    assert final.startswith(b'HTTP/1.1 200 OK\r\n')
                    assert final.endswith(b'\r\n\r\nfinal')
                    assert b'X-Hint:' not in final
        assert len(records) == 1
    assert (tmp_path / 'error.log').read_text().count('upstream sent too big early hints') == 2
