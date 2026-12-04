import http.client

import pytest

from test_r1_http import Nginx


@pytest.mark.parametrize('policy,ua,method,connection', [
    ('msie6', 'MSIE 6.0', 'POST', 'close'),
    ('none', 'MSIE 6.0', 'POST', 'keep-alive'),
    ('msie6', 'MSIE 6.0', 'GET', 'keep-alive'),
    ('safari', 'Mozilla Safari/123 Mac OS X', 'GET', 'close'),
    ('none', 'Mozilla Safari/123 Mac OS X', 'GET', 'keep-alive'),
])
def test_browser_keepalive_policy(tmp_path, policy, ua, method, connection):
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      keepalive_disable {policy}; location / {{ return 200 accepted; }} }}''') as n:
        with n.connect() as s:
            s.sendall(f'{method} / HTTP/1.1\r\nHost: x\r\nUser-Agent: {ua}\r\nContent-Length: 0\r\n\r\n'.encode())
            r = http.client.HTTPResponse(s)
            r.begin()
            assert (r.status, r.getheader('Connection'), r.read()) == (200, connection, b'accepted')
            if connection == 'close':
                assert s.recv(1) == b''
            else:
                s.sendall(b'GET /again HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
                r = http.client.HTTPResponse(s)
                r.begin()
                assert (r.status, r.getheader('Connection'), r.read()) == (200, 'close', b'accepted')


@pytest.mark.parametrize('value', [None, '10', '0', 'invalid'])
def test_explicit_client_keepalive_header(tmp_path, value):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      keepalive_requests 2; location / { return 200 $connection_requests; } }''') as n:
        with n.connect() as s:
            field = '' if value is None else f'Keep-Alive: {value}\r\n'
            s.sendall(('GET / HTTP/1.0\r\nConnection: keep-alive\r\n' + field + '\r\n').encode())
            r = http.client.HTTPResponse(s)
            r.begin()
            assert (r.status, r.getheader('Connection'), r.read()) == (200, 'keep-alive', b'1')
            s.sendall(b'GET / HTTP/1.0\r\nConnection: keep-alive\r\n\r\n')
            r = http.client.HTTPResponse(s)
            r.begin()
            assert (r.status, r.getheader('Connection'), r.read()) == (200, 'close', b'2')
            assert s.recv(1) == b''


def test_keepalive_time_expires_between_requests(tmp_path):
    (tmp_path / 'passwords').write_text('alice:{PLAIN}password\n')
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      location = /first { return 200 first; }
      location = /clock { auth_basic clock; auth_basic_user_file @ROOT@/passwords;
        auth_delay 40ms; }
      location = /expired { keepalive_time 0; return 200 expired; }
    }''') as n:
        with n.connect() as s:
            s.sendall(b'GET /first HTTP/1.1\r\nHost: x\r\n\r\n')
            r = http.client.HTTPResponse(s)
            r.begin()
            assert (r.status, r.getheader('Connection'), r.read()) == (200, 'keep-alive', b'first')
            code, h, body = n.request('/clock')
            assert code == 401 and h['www-authenticate'] == 'Basic realm="clock"'
            assert b'<title>401 Authorization Required</title>' in body
            s.sendall(b'GET /expired HTTP/1.1\r\nHost: x\r\n\r\n')
            r = http.client.HTTPResponse(s)
            r.begin()
            assert (r.status, r.getheader('Connection'), r.read()) == (200, 'close', b'expired')
            assert s.recv(1) == b''


@pytest.mark.parametrize('extension,content_type', [
    ('GIF', 'image/gif'), ('jPG', 'image/jpeg'), ('hTmL', 'text/html'),
    ('unknownZ', 'text/plain'),
])
def test_static_extension_case_folding(tmp_path, extension, content_type):
    (tmp_path / ('file.' + extension)).write_bytes(b'case-sensitive filename')
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; root @ROOT@; }') as n:
        code, h, body = n.request('/file.' + extension)
        assert (code, h['content-type'], body) == (200, content_type, b'case-sensitive filename')


@pytest.mark.parametrize('dynamic', [False, True])
def test_predicate_alias_maps_to_a_complete_filename(tmp_path, dynamic):
    (tmp_path / 'leaf').write_bytes(b'predicate alias')
    alias = '@ROOT@/$arg_file' if dynamic else '@ROOT@/leaf'
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      location $http_x_alias {{ alias {alias}; }}
      location / {{ return 200 ordinary; }} }}''') as n:
        assert n.request('/unrelated?file=leaf', headers={'X-Alias': '1'})[::2] == (200, b'predicate alias')
        assert n.request('/unrelated?file=leaf')[::2] == (200, b'ordinary')
