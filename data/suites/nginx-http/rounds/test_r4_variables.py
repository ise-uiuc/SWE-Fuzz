import http.client
import socket

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r1_h2 import H2, frame, literal


def test_ssi_fetches_unindexed_and_prefix_variables(tmp_path):
    names = ['request_method', 'request', 'http_x_token', 'cookie_id', 'arg_value',
             'missing', 'a', 'arg_', 'upstream_status', 'sent_http_content_type',
             'sent_http_unknown', 'realpath_root', 'request_body']
    (tmp_path / 'vars.shtml').write_text('|'.join(
        '<!--# echo var="' + name + '" default="absent" encoding="none" -->' for name in names))
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; root @ROOT@;
      ssi on; default_type text/html; }''') as n:
        code, _, body = n.request('/vars.shtml?value=42', headers={'X-Token': 'token', 'Cookie': 'id=session'})
        assert (code, body) == (200, ('GET|GET /vars.shtml?value=42 HTTP/1.1|token|session|42|'
            'absent|absent|absent|absent|text/html|absent|' + str(tmp_path) + '|absent').encode())


def test_unindexed_realpath_failure_in_ssi_variable(tmp_path):
    payload = b'before[<!--# echo var="realpath_root" -->]after'
    with origin(lambda *a: response(payload, headers=[('Content-Type', 'text/html')])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          root @ROOT@/missing;
          location / {{ proxy_pass http://127.0.0.1:{up}; ssi on; }} }}''') as n:
            assert n.request('/page.shtml')[::2] == (200, b'before[[an error occurred while processing the directive]]after')
        assert len(records) == 1
        assert f'realpath() "{tmp_path}/missing" failed (2: No such file or directory)' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('wire,mode,expected', [
    (b'GET /incomplete', 'eof', '[GET /incomplete]|400\n'),
    (b'GET / HTTP/1.', 'timeout', '[GET / HTTP/1.]|408\n'),
    (b'\r\n\r\n', 'eof', '[]|400\n'),
])
def test_request_variable_handler_reconstructs_incomplete_line(tmp_path, wire, mode, expected):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_header_timeout 50ms; lingering_close off;
      access_log @ROOT@/records.log reconstructed; return 200 ok; }''',
      http="map $request $mapped { default '[$request]'; } log_format reconstructed '$mapped|$status';") as n:
        with n.connect() as s:
            s.sendall(wire)
            if mode == 'eof':
                s.shutdown(socket.SHUT_WR)
            assert s.recv(1) == b''
    assert (tmp_path / 'records.log').read_text() == expected


@pytest.mark.parametrize('missing,block,method', [
    ('method', b'\x86\x84', '-'), ('scheme', b'\x82\x84', 'GET'),
    ('path', b'\x82\x86', 'GET'),
])
def test_http2_incomplete_pseudo_headers_have_no_request_line(tmp_path, missing, block, method):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; http2 on;
      access_log @ROOT@/records.log incomplete; return 200 ok; }''',
      http="map $request $mapped { default '[$request]'; } log_format incomplete '$mapped|[$request_method]|$status';") as n:
        c = H2(n)
        try:
            c.send(frame(1, 5, 1, block + literal(':authority', 'x')))
            headers, body = {}, b''
            while True:
                kind, flags, sid, payload = c.read()
                if kind == 4 and not flags & 1:
                    c.send(frame(4, 1, 0))
                if sid != 1:
                    continue
                assert kind != 3
                if kind == 1:
                    headers.update(c.headers(payload))
                elif kind == 0:
                    body += payload
                if kind in (0, 1) and flags & 1:
                    break
            assert headers[':status'] == '400'
            assert b'<title>400 Bad Request</title>' in body
        finally:
            c.close()
    assert (tmp_path / 'records.log').read_text() == f'[]|[{method}]|400\n'
    assert f'client sent no :{missing} header' in (tmp_path / 'error.log').read_text()
