import email.utils
import os

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


def test_static_response_variables_synthesize_unmaterialized_headers(tmp_path):
    (tmp_path / 'file').write_bytes(b'content')
    modified = 1445412480
    os.utime(tmp_path / 'file', (modified, modified))
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; root @ROOT@;
      add_header X-Values "$sent_http_content_length|$sent_http_last_modified";
    }''') as n:
        code, h, body = n.request('/file')
        date = email.utils.formatdate(modified, usegmt=True)
        assert (code, h['x-values'], h['last-modified'], body) == (200, '7|' + date, date, b'content')


@pytest.mark.parametrize('rewritten', [False, True])
def test_standalone_break_exits_rewrite_program_with_or_without_uri_change(tmp_path, rewritten):
    (tmp_path / 'file').write_bytes(b'static after break')
    rewrite = 'rewrite ^ /file;' if rewritten else ''
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; root @ROOT@;
      location / { ''' + rewrite + ''' break; return 200 wrong; }
    }''') as n:
        assert n.request('/entry' if rewritten else '/file')[::2] == (200, b'static after break')


def test_pipe_variable_distinguishes_first_and_pipelined_requests(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      return 200 "$pipe|$connection_requests";
    }''') as n:
        with n.connect() as sock:
            sock.sendall(b'GET /first HTTP/1.1\r\nHost: x\r\n\r\n'
                         b'GET /second HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
            with sock.makefile('rb') as reader:
                for expected in (b'.|1', b'p|2'):
                    assert reader.readline() == b'HTTP/1.1 200 OK\r\n'
                    headers = {}
                    while True:
                        line = reader.readline()
                        assert line
                        if line == b'\r\n':
                            break
                        key, value = line.split(b':', 1)
                        headers[key.lower()] = value.strip()
                    assert reader.read(int(headers[b'content-length'])) == expected


def test_upstream_header_and_trailer_variables_with_and_without_an_upstream(tmp_path):
    wire = (b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n'
            b'X-Value: first\r\nX-Value: second\r\nTrailer: X-End\r\n\r\n'
            b'3\r\nabc\r\n0\r\nX-End: one\r\nX-End: two\r\n\r\n')
    with origin(lambda *a: wire) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location = /local {{ return 200 "[$upstream_http_x_value][$upstream_trailer_x_end]"; }}
          location = /proxy {{ proxy_pass http://127.0.0.1:{up};
            proxy_pass_trailers on; proxy_hide_header X-Value;
            add_header X-Values "[$upstream_http_x_value]";
            add_trailer X-Result "[$upstream_trailer_x_end]";
          }}
        }}''') as n:
            assert n.request('/local')[::2] == (200, b'[][]')
            with n.connect() as sock:
                sock.sendall(b'GET /proxy HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
                with sock.makefile('rb') as reader:
                    assert reader.readline() == b'HTTP/1.1 200 OK\r\n'
                    headers = {}
                    while True:
                        line = reader.readline()
                        assert line
                        if line == b'\r\n':
                            break
                        key, value = line.split(b':', 1)
                        headers[key.lower()] = value.rstrip(b'\r\n').strip()
                    assert headers[b'x-values'] == b'[first, second]'
                    assert b'x-value' not in headers
                    assert headers[b'transfer-encoding'] == b'chunked'
                    assert reader.read() == b'3\r\nabc\r\n0\r\nX-End: one\r\nX-End: two\r\nX-Result: [one, two]\r\n\r\n'
        assert len(records) == 1
