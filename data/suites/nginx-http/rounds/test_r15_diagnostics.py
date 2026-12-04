import http.client
import threading

import pytest

from test_r1_http import Nginx
from test_r1_h2 import H2
from test_r1_upstream import origin, response
from test_r2_backends import service, read_http
from test_r4_disconnects import wait_log


def quiet(n):
    n.conf.write_text(n.conf.read_text().replace('error.log info;', 'error.log emerg;'))
    return n


def test_core_phase_errors_and_rewrite_notices_can_be_suppressed(tmp_path):
    (tmp_path / 'directory').mkdir()
    with quiet(Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      root @ROOT@; rewrite_log on; absolute_redirect off;
      location = /denied { satisfy any; deny all; }
      location = /named { try_files /absent @loop; }
      location @loop { try_files /absent @loop; }
      location = /cycle { return 200 "[$loop]"; }
      location = /rate { set $limit_rate invalid; return 200 "[$limit_rate]"; }
      location = /matched { rewrite ^/matched$ /done last; }
      location = /unmatched { rewrite ^/other$ /done last; return 200 ordinary; }
      location = /redirect { rewrite ^ /destination redirect; }
      location = /done { return 200 done; }
      location = /map { return 200 $mapped; }
    }''', http='map $loop $loop { default $loop; } '
               'map $arg_value $mapped { default fallback; ~(*LIMIT_MATCH=1)^(a+)+$ matched; }')) as n:
        for path, code, title in [('/denied', 403, 'Forbidden'),
                                  ('/named', 500, 'Internal Server Error'),
                                  ('/directory/', 403, 'Forbidden')]:
            actual, _, body = n.request(path)
            assert actual == code
            assert f'<title>{code} {title}</title>'.encode() in body
        for path, body in [('/cycle', b'[]'), ('/rate', b'[0]'),
                           ('/matched', b'done'), ('/unmatched', b'ordinary'),
                           ('/map?value=' + 'a' * 32 + 'b', b'fallback')]:
            assert n.request(path)[::2] == (200, body)
        code, fields, body = n.request('/redirect')
        assert (code, fields['location']) == (302, '/destination')
        assert b'<title>302 Found</title>' in body
    assert (tmp_path / 'error.log').read_bytes() == b''


@pytest.mark.parametrize('mode', ['nested', 'cycle', 'length', 'unknown', 'upgrade'])
def test_ssi_failure_diagnostics_obey_emergency_log_threshold(tmp_path, mode):
    marker = b'[an error occurred while processing the directive]'
    (tmp_path / 'outer.shtml').write_text('A<!--# include virtual="/fragment" set="x" -->'
                                         '<!--# echo var="x" encoding="none" -->B')
    (tmp_path / 'cycle.shtml').write_text('<!--# include virtual="/cycle.shtml" -->')
    (tmp_path / 'fragment').write_text('C<!--# include virtual="/leaf" set="y" -->'
                                      '<!--# echo var="y" encoding="none" -->D')
    wire = {
        'length': response(b'x' * 65),
        'unknown': b'HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n' + b'x' * 65,
        'upgrade': b'HTTP/1.1 101 Switching Protocols\r\nUpgrade: demo\r\nConnection: upgrade\r\n\r\n',
    }.get(mode, response(b'piece'))
    with origin(lambda *a: wire) as (up, records):
        fragment = ('ssi on; default_type text/html;' if mode == 'nested' else
                    f'proxy_pass http://127.0.0.1:{up}; subrequest_output_buffer_size 64;')
        with quiet(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; root @ROOT@;
          location = /outer.shtml {{ ssi on; default_type text/html; }}
          location = /cycle.shtml {{ ssi on; default_type text/html; }}
          location = /fragment {{ {fragment} }}
          location = /leaf {{ return 200 leaf; }} }}''')) as n:
            if mode == 'nested':
                assert n.request('/outer.shtml')[::2] == (200, b'AC' + marker + b'DB')
            elif mode == 'cycle':
                assert n.request('/cycle.shtml')[::2] == (200, marker)
            else:
                with pytest.raises(http.client.RemoteDisconnected,
                                   match='Remote end closed connection without response'):
                    n.request('/outer.shtml', headers={'Upgrade': 'demo'})
        assert len(records) == int(mode not in ('nested', 'cycle'))
    assert (tmp_path / 'error.log').read_bytes() == b''


@pytest.mark.parametrize('where', ['idle', 'header', 'body', 'auth'])
def test_request_event_failures_obey_emergency_log_threshold(tmp_path, where):
    (tmp_path / 'users').write_text('alice:{PLAIN}secret\n')
    with quiet(Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_header_timeout 40ms; client_body_timeout 5s; lingering_close off;
      client_body_early_read 1;
      access_log @ROOT@/status.log result;
      location = /auth { auth_basic realm; auth_basic_user_file @ROOT@/users;
        auth_delay 5s; }
      location = /body { return 200 $request_body; }
      location / { return 200 accepted; }
    }''', http="log_format result '$status';")) as n:
        with n.connect() as client:
            if where == 'header':
                client.sendall(b'GET / HTTP/1.1\r\nHost: x\r\nX-Part: ')
            elif where == 'body':
                client.sendall(b'POST /body HTTP/1.1\r\nHost: x\r\nContent-Length: 8\r\n\r\nabc')
                client.shutdown(1)
            elif where == 'auth':
                client.sendall(b'GET /auth HTTP/1.1\r\nHost: x\r\n\r\n')
                client.shutdown(1)
            assert client.recv(1) == b''
        if where != 'idle':
            wait_log(tmp_path / 'status.log', {'header': '408\n', 'body': '400\n', 'auth': '499\n'}[where])
    assert (tmp_path / 'status.log').read_text() == {
        'idle': '', 'header': '408\n', 'body': '400\n', 'auth': '499\n'}[where]
    assert (tmp_path / 'error.log').read_bytes() == b''


@pytest.mark.parametrize('kind', ['invalid', 'many', 'connect', 'discard', 'large'])
@pytest.mark.parametrize('level', ['info', 'emerg'])
def test_header_and_discard_diagnostics_respect_location_log_level(tmp_path, kind, level):
    wire, status, expected, message = {
        'invalid': (b'GET / HTTP/1.0\r\nX_Test: ignored\r\n\r\n', 200,
                    b'[]', 'client sent invalid header line'),
        'many': (b'GET / HTTP/1.0\r\n' + b'X: x\r\n' * 8 + b'\r\n', 400,
                 b'<title>400 Request Header Or Cookie Too Large</title>', 'client sent too many header lines'),
        'connect': (b'CONNECT localhost:80 HTTP/1.1\r\nHost: x\r\nContent-Length: 1\r\n\r\nx', 400,
                    b'<title>400 Bad Request</title>', 'client sent CONNECT request with body'),
        'discard': (b'POST / HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\nZ\r\n', 400,
                    b'<title>400 Bad Request</title>', 'client sent invalid chunked body'),
        'large': (b'POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 17\r\n\r\n' + b'x' * 17, 413,
                  b'<title>413 Request Entity Too Large</title>', 'client intended to send too large body'),
    }[kind]
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      error_log @ROOT@/request.log {level}; max_headers 5;
      client_max_body_size 16; lingering_close off;
      location / {{ return 200 "[$http_x_test]"; }}
      location $is_request_port {{ tunnel_pass 127.0.0.1:1; }}
    }}''') as n:
        code, _, body = n.raw(wire)
        assert code == status
        if status == 200:
            assert body == expected
        else:
            assert expected in body
    log = (tmp_path / 'request.log').read_text()
    assert message in log if level == 'info' else log == ''


@pytest.mark.parametrize('level', ['info', 'emerg'])
def test_http2_proxy_connection_rejection_respects_log_level(tmp_path, level):
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; http2 on;
      error_log @ROOT@/request.log {level}; return 200 unexpected; }}''') as n:
        client = H2(n)
        try:
            fields, body = client.request(fields=[('proxy-connection', 'keep-alive')])
            assert fields[':status'] == '400'
            assert b'<title>400 Bad Request</title>' in body
        finally:
            client.close()
    log = (tmp_path / 'request.log').read_text()
    assert 'client sent "Proxy-Connection" header' in log if level == 'info' else log == ''


@pytest.mark.parametrize('mode', ['empty', 'short', 'bind', 'dead', 'zone', 'key'])
def test_upstream_failure_diagnostics_can_be_suppressed(tmp_path, mode):
    wire = b'' if mode == 'empty' else (b'HTTP/1.1 200 OK\r\nContent-Length: 10\r\n\r\nshort'
                                      if mode == 'short' else response(b'payload'))
    with origin(lambda *a: wire) as (up, records):
        directive = {
            'bind': 'proxy_bind $arg_address;',
            'zone': 'proxy_cache $arg_zone;',
            'key': 'proxy_cache z; proxy_cache_key "' + 'k' * 2048 + '";',
        }.get(mode, '')
        dest = 'peers' if mode == 'dead' else f'127.0.0.1:{up}'
        with quiet(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://{dest}; {directive}
            proxy_buffer_size 1k; proxy_buffers 4 1k; proxy_busy_buffers_size 2k; }} }}''',
          http=f'upstream peers {{ server 127.0.0.1:{up} down; }} '
               f'proxy_cache_path {tmp_path}/cache keys_zone=z:1m;')) as n:
            target = '/?address=invalid&zone=missing'
            if mode == 'short':
                with pytest.raises(http.client.IncompleteRead) as error:
                    n.request(target)
                assert error.value.partial == b'short'
            else:
                code, _, body = n.request(target)
                if mode in ('bind', 'key'):
                    assert (code, body) == (200, b'payload')
                else:
                    status = 500 if mode == 'zone' else 502
                    assert code == status
                    assert (b'<title>500 Internal Server Error</title>' if status == 500
                            else b'<title>502 Bad Gateway</title>') in body
        assert len(records) == int(mode not in ('zone', 'dead'))
    assert (tmp_path / 'error.log').read_bytes() == b''


@pytest.mark.parametrize('field,first,second', [
    ('Expires', 'Thu, 31 Dec 2037 23:55:55 GMT', 'Thu, 01 Jan 1970 00:00:01 GMT'),
    ('X-Accel-Expires', '600', '0'), ('X-Accel-Limit-Rate', '0', '1000'),
])
def test_duplicate_upstream_control_fields_keep_first_without_diagnostics(tmp_path, field, first, second):
    with origin(lambda *a: response(b'payload', headers=[(field, first), (field, second)])) as (up, records):
        with quiet(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_pass_header {field}; }} }}''')) as n:
            code, fields, body = n.request('/')
            assert (code, fields[field.lower()], body) == (200, first, b'payload')
        assert len(records) == 1
    assert (tmp_path / 'error.log').read_bytes() == b''


def test_upstream_read_timeout_and_peer_failure_warning_can_be_suppressed(tmp_path):
    requests = []
    def hold(conn):
        reader, line, fields, body = read_http(conn)
        requests.append(line)
        assert reader.read(1) == b''
        reader.close()
    with service(hold) as up:
        with quiet(Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
          location / { proxy_pass http://peers; proxy_read_timeout 40ms;
            proxy_next_upstream off; } }''',
          http=f'upstream peers {{ server 127.0.0.1:{up}; server 127.0.0.1:1 down; }}')) as n:
            code, _, body = n.request('/')
            assert code == 504
            assert b'<title>504 Gateway Time-out</title>' in body
    assert requests == [b'GET / HTTP/1.1\r\n']
    assert (tmp_path / 'error.log').read_bytes() == b''


def test_client_abort_of_waiting_upstream_can_be_silent(tmp_path):
    entered = threading.Event()
    cancelled = threading.Event()
    requests = []
    def hold(conn):
        reader, line, fields, body = read_http(conn)
        requests.append(line)
        entered.set()
        assert reader.read(1) == b''
        reader.close()
        cancelled.set()
    with service(hold) as up:
        with quiet(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          access_log @ROOT@/status.log result;
          location / {{ proxy_pass http://127.0.0.1:{up}; }} }}''',
          http="log_format result '$uri|$status';")) as n:
            with n.connect() as client:
                client.sendall(b'GET /held HTTP/1.1\r\nHost: x\r\n\r\n')
                assert entered.wait(5)
                client.shutdown(1)
                assert client.recv(1) == b''
            assert cancelled.wait(5)
            wait_log(tmp_path / 'status.log', '/held|499\n')
    assert requests == [b'GET /held HTTP/1.1\r\n']
    assert (tmp_path / 'status.log').read_text() == '/held|499\n'
    assert (tmp_path / 'error.log').read_bytes() == b''


@pytest.mark.parametrize('sendfile', ['on', 'off'])
def test_missing_copy_thread_pool_closes_body_without_diagnostics(tmp_path, sendfile):
    payload = b'threaded-output' * 1024
    (tmp_path / 'data').write_bytes(payload)
    with quiet(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; root @ROOT@;
      aio threads=$arg_pool; sendfile {sendfile}; output_buffers 1 512; postpone_output 0; }}''')) as n:
        with n.connect() as client:
            client.sendall(b'GET /data?pool=unknown HTTP/1.0\r\n\r\n')
            reply = http.client.HTTPResponse(client)
            reply.begin()
            assert (reply.status, reply.getheader('Content-Length')) == (200, str(len(payload)))
            with pytest.raises(http.client.IncompleteRead) as error:
                reply.read()
            assert error.value.partial == b''
    assert (tmp_path / 'error.log').read_bytes() == b''
