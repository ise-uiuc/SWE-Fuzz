import base64
import gzip
import http.client
import json
import os
import re
import socket
import struct
import subprocess

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('authorization,user', [
    ('', ''), ('Bearer abc', ''), ('Basic ', ''), ('Basic !!!', ''),
    ('Basic ' + base64.b64encode(b'no-colon').decode(), ''),
    ('Basic ' + base64.b64encode(b':password').decode(), ''),
    ('Basic ' + base64.b64encode(b'alice:password').decode(), 'alice'),
    ('Basic    ' + base64.b64encode(b'bob:').decode(), 'bob'),
])
def test_remote_user_basic_auth_parser(tmp_path, authorization, user):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; return 200 "$remote_user"; }') as n:
        assert n.request('/', headers={'Authorization': authorization})[::2] == (200, user.encode())


def test_access_authentication_and_satisfy(tmp_path):
    (tmp_path / 'passwords').write_text('alice:{PLAIN}password\n')
    (tmp_path / 'file.txt').write_text('secret')
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; root @ROOT@;
      auth_basic "restricted"; auth_basic_user_file @ROOT@/passwords;
      location /any/ { satisfy any; allow 127.0.0.1; deny all; alias @ROOT@/; }
      location /denied/ { satisfy any; deny all; alias @ROOT@/; }
    }''') as n:
        good = {'Authorization': 'Basic ' + base64.b64encode(b'alice:password').decode()}
        bad = {'Authorization': 'Basic ' + base64.b64encode(b'alice:wrong').decode()}
        status, h, body = n.request('/file.txt')
        assert status == 401 and h['www-authenticate'] == 'Basic realm="restricted"'
        assert b'<title>401 Authorization Required</title>' in body
        assert n.request('/file.txt', headers=bad)[0] == 401
        assert n.request('/file.txt', headers=good)[::2] == (200, b'secret')
        assert n.request('/any/file.txt')[::2] == (200, b'secret')
        assert n.request('/denied/file.txt')[0] == 401
        assert n.request('/denied/file.txt', headers=good)[::2] == (200, b'secret')


def test_variables_roots_network_and_response_logging(tmp_path):
    (tmp_path / 'dynamic').mkdir()
    (tmp_path / 'dynamic' / 'asset.txt').write_text('asset')
    fields = ['status', 'request_method', 'uri', 'args', 'request_uri', 'request', 'request_length',
              'body_bytes_sent', 'bytes_sent', 'request_completion', 'pipe', 'connection_requests',
              'sent_http_content_type', 'sent_http_content_length', 'sent_http_connection',
              'sent_http_keep_alive', 'sent_http_transfer_encoding', 'sent_http_x_custom',
              'sent_http_last_modified', 'sent_http_etag', 'sent_http_location',
              'document_root', 'realpath_root', 'request_filename', 'scheme', 'https',
              'remote_addr', 'remote_port', 'server_addr', 'server_port', 'request_port', 'is_request_port',
              'request_id', 'request_time', 'connection_time', 'msec', 'time_iso8601', 'time_local',
              'nginx_version', 'hostname', 'pid', 'tcpinfo_rtt', 'tcpinfo_rttvar', 'tcpinfo_snd_cwnd', 'tcpinfo_rcv_space']
    format_string = '{' + ','.join('"' + f + '":"$' + f + '"' for f in fields) + '}'
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; server_name vars.test;
      root @ROOT@/$arg_root;
      access_log @ROOT@/access.json vars;
      keepalive_timeout 10s 7s; keepalive_requests 3;
      location = /vars { add_header X-Custom custom; return 200 "$binary_remote_addr"; }
      location / { }
    }''', http="log_format vars escape=json '" + format_string + "';") as n:
        with n.connect() as s:
            remote_port = s.getsockname()[1]
            wire = b'GET /vars?root=dynamic HTTP/1.1\r\nHost: vars.test:8080\r\n\r\n'
            s.sendall(wire)
            r = http.client.HTTPResponse(s)
            r.begin()
            h = dict((k.lower(), v) for k, v in r.getheaders())
            assert r.read() == socket.inet_aton('127.0.0.1')
            assert h['keep-alive'] == 'timeout=7'
            s.sendall(b'GET /asset.txt?root=dynamic HTTP/1.1\r\nHost: vars.test\r\nConnection: close\r\n\r\n')
            r = http.client.HTTPResponse(s)
            r.begin()
            assert r.status == 200 and r.read() == b'asset'
    rows = [json.loads(line) for line in (tmp_path / 'access.json').read_text().splitlines()]
    first, second = rows
    expected = {'status': '200', 'request_method': 'GET', 'uri': '/vars', 'args': 'root=dynamic',
                'request_uri': '/vars?root=dynamic', 'request': 'GET /vars?root=dynamic HTTP/1.1',
                'request_length': str(len(wire)), 'body_bytes_sent': '4', 'request_completion': 'OK',
                'pipe': '.', 'connection_requests': '1', 'sent_http_content_type': 'text/plain',
                'sent_http_content_length': '4', 'sent_http_connection': 'close',
                'sent_http_keep_alive': '', 'sent_http_transfer_encoding': '',
                'sent_http_x_custom': 'custom', 'sent_http_last_modified': '', 'sent_http_etag': '',
                'sent_http_location': '', 'scheme': 'http', 'https': '', 'remote_addr': '127.0.0.1',
                'remote_port': str(remote_port), 'server_addr': '127.0.0.1', 'server_port': str(n.port),
                'request_port': '8080', 'is_request_port': ':',
                'document_root': str(tmp_path / 'dynamic'), 'realpath_root': str(tmp_path / 'dynamic'),
                'request_filename': str(tmp_path / 'dynamic' / 'vars')}
    assert {k: first[k] for k in expected} == expected
    assert second['connection_requests'] == '2' and second['sent_http_connection'] == 'close'
    assert second['request_port'] == '' and second['is_request_port'] == ''
    assert second['sent_http_content_length'] == '5' and second['body_bytes_sent'] == '5'
    for row in rows:
        assert re.fullmatch('[0-9a-f]{32}', row['request_id'])
        for field in ['request_time', 'connection_time', 'msec']:
            assert re.fullmatch(r'[0-9]+\.[0-9]{3}', row[field])
        assert re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}', row['time_iso8601'])


def test_proxy_protocol_variables(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@ proxy_protocol;
      return 200 "$proxy_protocol_addr|$proxy_protocol_port|$proxy_protocol_server_addr|$proxy_protocol_server_port|$proxy_protocol_tlv_alpn|$proxy_protocol_tlv_authority";
    }''') as n:
        wire = b'GET / HTTP/1.0\r\n\r\n'
        assert n.raw(b'PROXY TCP4 192.0.2.1 192.0.2.2 1234 80\r\n' + wire)[::2] == (200, b'192.0.2.1|1234|192.0.2.2|80||')
        tlv = b'\x01\x00\x02h2\x02\x00\x0cexample.test'
        payload = socket.inet_aton('192.0.2.3') + socket.inet_aton('192.0.2.4') + struct.pack('!HH', 4321, 81) + tlv
        proxy = b'\r\n\r\n\x00\r\nQUIT\n' + b'\x21\x11' + struct.pack('!H', len(payload)) + payload
        assert n.raw(proxy + wire)[::2] == (200, b'192.0.2.3|4321|192.0.2.4|81|h2|example.test')
        assert n.raw(b'PROXY UNKNOWN\r\n' + wire)[::2] == (200, b'|||||')


@pytest.mark.parametrize('uri,status,body', [
    ('?x=1', 404, None), ('..', 404, None), ('../file', 404, None),
    ('/a/../b', 404, None), ('/a/..', 404, None), ('/%00', 404, None),
    ('/%2e%2e/file', 404, None), ('%2e%2e/file', 404, None),
    ('/a/%2e%2e/b', 404, None), ('/target%2fchild?q=1', 200, b'/target/child|q=1'),
    ('/target/+x?q=2', 200, b'/target/+x|q=2'),
])
def test_accel_redirect_unsafe_uris(tmp_path, uri, status, body):
    with origin(lambda *a: response(b'ignored', headers=[('X-Accel-Redirect', uri)])) as (up, _):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; }}
          location /target/ {{ return 200 "$uri|$args"; }} }}''') as n:
            actual, _, result = n.request('/')
            assert actual == status
            assert result == body if body is not None else b'<title>404 Not Found</title>' in result


@pytest.mark.parametrize('wire,status', [
    (b'HTXP/1.1 200 OK\r\n\r\nbody', 200),
    (b'HTTPX1.1 200 OK\r\n\r\nbody', 200),
    (b'HTTP/0.1 200 OK\r\n\r\nbody', 200),
    (b'HTTP/a.1 200 OK\r\n\r\nbody', 200),
    (b'HTTP/1x1 200 OK\r\n\r\nbody', 200),
    (b'HTTP/1.a 200 OK\r\n\r\nbody', 200),
    (b'HTTP/1.1x200 OK\r\n\r\nbody', 200),
    (b'HTTP/1.1 xyz Bad\r\n\r\nbody', 200),
    (b'HTTP/1.1 20x Bad\r\n\r\nbody', 200),
    (b'HTTP/1.1 200x Bad\r\n\r\nbody', 200),
    (b'HTTP/1.1 200.1 IIS\r\nContent-Length: 4\r\n\r\nbody', 200),
    (b'HTTP/12.34  200 OK\nContent-Length: 4\n\nbody', 200),
    (b'HTTP/1.1 200\r\nContent-Length: 4\r\n\r\nbody', 200),
    (b'HTTP/1.1 200 OK\rX\n\r\nbody', 200),
    (b'HTTP/1.1 200 OK\r\nContent-Length: bad\r\n\r\nbody', 502),
    (b'HTTP/1.1 200 OK\r\nContent-Length: 4\r\nContent-Length: 4\r\n\r\nbody', 502),
    (b'HTTP/1.1 200 OK\r\nTransfer-Encoding: gzip\r\n\r\nbody', 502),
    (b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nContent-Length: 4\r\n\r\n0\r\n\r\n', 502),
    (b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n', 502),
    (b'HTTP/1.1 200 OK\r\nBad Header: value\r\n\r\nbody', 502),
    (b'HTTP/1.1 200 OK\r\nX: '+b'x'*3000+b'\r\n\r\nbody', 502),
    (b'HTTP/1.1 200 OK\r\nHTTP/1.1 duplicate\r\nContent-Length: 4\r\n\r\nbody', 200),
    (b'', 502),
])
def test_upstream_status_and_header_errors(tmp_path, wire, status):
    with origin(lambda *a: wire) as (up, _):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffer_size 1k;
            proxy_buffers 4 1k; proxy_busy_buffers_size 2k; }} }}''') as n:
            dot_status = wire.startswith(b'HTTP/1.1 200.1')
            fallback = status == 200 and not wire.startswith((b'HTTP/12', b'HTTP/1.1 200\r', b'HTTP/1.1 200 OK\r\nHTTP/'))
            if fallback:
                with n.connect() as s:
                    s.sendall(b'GET / HTTP/1.0\r\n\r\n')
                    body = b''
                    while True:
                        data = s.recv(8192)
                        if not data:
                            break
                        body += data
                    if dot_status:
                        assert body.startswith(b'HTTP/1.1 200.1 IIS\r\n')
                        assert b'Content-Length: 4\r\n' in body and body.endswith(b'\r\n\r\nbody')
                    else:
                        assert body == wire
                return
            actual, _, body = n.request('/')
            assert actual == status
            if status == 502:
                assert b'<title>502 Bad Gateway</title>' in body
            elif wire.startswith((b'HTTP/1.1 200.', b'HTTP/12', b'HTTP/1.1 200\r', b'HTTP/1.1 200 OK\r\nHTTP/')):
                assert body == b'body'
            else:
                assert body == wire


@pytest.mark.parametrize('mode,origin_headers,request_headers,compressed', [
    ('off', [], {}, False), ('any', [], {}, True), ('auth', [], {'Authorization': 'Basic xxx'}, True),
    ('expired', [('Expires', 'Thu, 01 Jan 1970 00:00:01 GMT')], {}, True),
    ('expired', [('Expires', 'Thu, 31 Dec 2037 23:55:55 GMT')], {}, False),
    ('expired', [('Expires', 'bad')], {}, False),
    ('no-cache', [('Expires', 'Thu, 01 Jan 1970 00:00:01 GMT')], {}, False),
    ('expired', [('Expires', 'Thu, 01 Jan 1970 00:00:01 GMT'), ('Date', 'invalid')], {}, False),
    ('expired', [('Expires', 'Thu, 01 Jan 1970 00:00:01 GMT'), ('Date', 'Wed, 21 Oct 2015 07:28:00 GMT')], {}, True),
    ('no-cache', [('Cache-Control', 'no-cache')], {}, True),
    ('no-store', [('Cache-Control', 'public, no-store')], {}, True),
    ('private', [('Cache-Control', 'private')], {}, True),
    ('no-cache', [('Cache-Control', 'public')], {}, False),
    ('no_last_modified', [('Last-Modified', 'Wed, 21 Oct 2015 07:28:00 GMT')], {}, False),
    ('no_etag', [('ETag', '"x"')], {}, False),
    ('no_etag', [], {}, True),
])
def test_gzip_proxied_policy(tmp_path, mode, origin_headers, request_headers, compressed):
    payload = b'compressible' * 200
    if not any(k == 'Date' for k, _ in origin_headers):
        origin_headers = origin_headers + [('Date', 'Wed, 21 Oct 2015 07:28:00 GMT')]
    with origin(lambda *a: response(payload, headers=[('Content-Type', 'text/plain')] + origin_headers)) as (up, _):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          gzip on; gzip_min_length 1; gzip_types text/plain; gzip_proxied {mode};
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_pass_header Date; }} }}''') as n:
            status, h, body = n.request('/', headers={'Accept-Encoding': 'gzip', 'Via': '1.1 proxy', **request_headers})
            assert status == 200
            assert h.get('content-encoding') == ('gzip' if compressed else None)
            assert (gzip.decompress(body) if compressed else body) == payload


def test_error_pages_redirects_browser_padding_and_refresh(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; server_name public.test;
      server_name_in_redirect on; port_in_redirect off;
      location /external { error_page 404 =307 http://other.test/error; return 404; }
      location /dynamic { error_page 403 = /target?original=$uri; return 403; }
      location /target { return 200 "$request_method:$args"; }
      location /unknown { error_page 404 = @does_not_exist; return 404; }
      location /refresh { msie_refresh on; return 302 "http://other.test/a b"; }
      location /relative { absolute_redirect off; return 301 /target; }
      location /absolute { return 308 /target; }
      location /padding { return 403; }
      location /close { return 444; }
    }''') as n:
        status, h, _ = n.request('/external')
        assert status == 307 and h['location'] == 'http://other.test/error'
        assert n.request('/dynamic', method='POST', body='body')[::2] == (200, b'GET:original=/dynamic')
        assert n.request('/unknown')[0] == 500
        status, h, _ = n.request('/relative')
        assert status == 301 and h['location'] == '/target'
        status, h, _ = n.request('/absolute')
        assert status == 308 and h['location'] == 'http://public.test/target'
        status, h, body = n.request('/refresh', headers={'User-Agent': 'MSIE 6.0'})
        assert status == 200 and 'location' not in h
        assert b'<meta http-equiv="Refresh" content="0; URL=http://other.test/a%20b">' in body
        for ua in ['MSIE 6.0', 'Mozilla/5.0 Chrome/100.0']:
            assert n.request('/padding', headers={'User-Agent': ua})[2].count(b'<!-- a padding to disable MSIE and Chrome friendly error page -->') == 6
        with n.connect() as s:
            s.sendall(b'GET /close HTTP/1.0\r\n\r\n')
            assert s.recv(1024) == b''
