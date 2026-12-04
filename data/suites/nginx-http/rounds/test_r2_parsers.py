import http.client
import socket

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('target,normalized', [
    (b'/', b'/|'), (b'/a/', b'/a/|'), (b'/+a', b'/+a|'),
    (b'/@a', b'/@a|'), (b'/a@b', b'/a@b|'),
    (b'/a%20b', b'/a b|'), (b'/?q=1', b'/|q=1'),
    (b'/a?x=1', b'/a|x=1'), (b'/.hidden', b'/.hidden|'),
    (b'/a  ', b'/a|'),
])
@pytest.mark.parametrize('ending', [b'\r\n', b'\n'])
def test_http09_request_line_end_states(tmp_path, target, normalized, ending):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; return 200 "$uri|$args"; }') as n:
        with n.connect() as s:
            s.sendall(b'GET ' + target + ending)
            f = s.makefile('rb')
            assert f.read() == normalized
            f.close()


@pytest.mark.parametrize('wire,message', [
    (b'POST /\r\n', 'client sent invalid method in HTTP/0.9 request'),
    (b'GET / HTTP/01.1\r\n\r\n', 'client sent invalid request'),
    (b'GET / HTTP/1.1 x\n\n', 'client sent invalid request'),
    (b'GET /\x01 HTTP/1.1\r\n\r\n', 'client sent invalid request'),
    (b'GET http://bad..host/ HTTP/1.0\r\n\r\n', 'client sent invalid host in request line'),
])
def test_extra_request_line_rejections(tmp_path, wire, message):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; lingering_close off; return 200 ok; }') as n:
        if wire == b'POST /\r\n':
            with n.connect() as s:
                s.sendall(wire)
                f = s.makefile('rb')
                body = f.read()
                f.close()
        else:
            status, _, body = n.raw(wire)
            assert status == 400
        assert b'<title>400 Bad Request</title>' in body
    assert message in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('partial', [
    b'1', b'1;ext', b'1\r', b'1\r\n', b'1\r\nA', b'1\r\nA\r', b'1\r\nA\r\n',
    b'0;ext', b'0\r', b'0\r\n', b'0\r\n\r', b'0\r\nTrailer: value', b'0\r\nTrailer: value\r',
])
def test_chunked_incomplete_parser_states_timeout(tmp_path, partial):
    with origin(lambda *a: response()) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          client_body_timeout 30ms; lingering_close off;
          access_log @ROOT@/status.log outcome;
          location / {{ proxy_pass http://127.0.0.1:{up}; }} }}''',
          http="log_format outcome '$status';") as n:
            with n.connect() as s:
                s.sendall(b'POST / HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n' + partial)
                assert s.recv(1024) == b''
        assert records == []
        assert (tmp_path / 'status.log').read_text() == '408\n'


@pytest.mark.parametrize('chunk', [
    b'1\rX', b'1\r\nA\rX', b'0\rX', b'0;ext\n', b'0\r\n\n',
    b'0\r\n\rX', b'0\r\nT: v\n', b'0\r\nT: v\rX',
    b'1 ext\n', b'7fffffffffffffff', b'7fffffffffffffff\r\n',
])
def test_chunked_invalid_terminal_states(tmp_path, chunk):
    with origin(lambda *a: response()) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          client_max_body_size 0; lingering_close off;
          location / {{ proxy_pass http://127.0.0.1:{up}; }} }}''') as n:
            status, _, body = n.raw(b'POST / HTTP/1.1\r\nHost: x\r\nConnection: close\r\nTransfer-Encoding: chunked\r\n\r\n' + chunk)
            assert status == 400 and b'<title>400 Bad Request</title>' in body
        assert records == []


@pytest.mark.parametrize('file_only,single,chunked,payload', [
    ('off', 'off', False, b''), ('off', 'on', False, b'plain-body'),
    ('off', 'off', True, b'abcdef'), ('off', 'on', True, b'abcdef'),
    ('on', 'off', False, b'file-body'), ('on', 'off', False, b'x' * 32768),
], ids=['empty', 'plain', 'chunked', 'chunked-single', 'small-file-option', 'large-spilled'])
def test_early_body_read_variables(tmp_path, file_only, single, chunked, payload):
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      client_body_early_read 1; client_body_in_file_only {file_only};
      client_body_in_single_buffer {single}; client_body_buffer_size 1k;
      return 200 "$request_body|$request_body_file";
    }}''') as n:
        if chunked:
            result = n.raw(b'POST / HTTP/1.1\r\nHost: x\r\nConnection: close\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n3\r\ndef\r\n0\r\n\r\n')
        else:
            result = n.request('/', method='POST', body=payload)
        assert result[0] == 200
        if len(payload) > 1024:
            text = result[2].decode()
            assert text.startswith('|' + str(tmp_path / 'body') + '/')
            from pathlib import Path
            file = Path(text[1:])
            assert file.parent == tmp_path / 'body'
            # Early reading precedes the phase that sets persistent-file flags.
            assert not file.exists()
        else:
            assert result[2] == payload + b'|'


def test_early_body_predicate_and_size_limit(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_body_early_read $http_x_read; client_max_body_size 4;
      lingering_close off; return 200 "[$request_body]";
    }''') as n:
        assert n.request('/', method='POST', body=b'ab')[::2] == (200, b'[]')
        assert n.request('/', method='POST', body=b'ab', headers={'X-Read': '1'})[::2] == (200, b'[ab]')
        code, _, body = n.request('/', method='POST', body=b'abcde', headers={'X-Read': '1'})
        assert code == 413 and b'<title>413 Request Entity Too Large</title>' in body
