import pytest
import http.client

from test_r1_http import Nginx


@pytest.mark.parametrize('proxy', [False, True])
def test_client_header_timeout_before_any_http_request(tmp_path, proxy):
    option = 'proxy_protocol' if proxy else ''
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@ {option};
      client_header_timeout 50ms; access_log @ROOT@/access.log;
      return 200 ok; }}''') as n:
        with n.connect() as s:
            if proxy:
                s.sendall(b'PROXY TCP4 192.0.2.1 127.0.0.1 12345 80\r\n')
            assert s.recv(1) == b''
    assert (tmp_path / 'access.log').read_bytes() == b''
    assert 'client timed out (110: Connection timed out) while waiting for request' in (tmp_path / 'error.log').read_text()


def test_invalid_proxy_protocol_prefix_closes_without_http_response(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@ proxy_protocol;
      return 200 ok; }''') as n:
        with n.connect() as s:
            s.sendall(b'BROKEN\r\n')
            assert s.recv(1) == b''
    assert 'broken header: "BROKEN' in (tmp_path / 'error.log').read_text()


def test_proxy_protocol_header_and_http_request_arrive_separately(tmp_path):
    (tmp_path / 'passwords').write_text('alice:{PLAIN}password\n')
    (tmp_path / 'barrier').write_text('protected')
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@ proxy_protocol;
      client_header_timeout 5s; root @ROOT@;
      location = /barrier { auth_basic clock; auth_basic_user_file @ROOT@/passwords;
        auth_delay 60ms; }
      location / { return 200 "$proxy_protocol_addr|$uri"; }
    }''') as n:
        with n.connect() as s:
            s.sendall(b'PROXY TCP4 192.0.2.20 127.0.0.1 12345 80\r\n')
            # The auth timer lets nginx process the standalone PROXY header,
            # wait for HTTP bytes, and release its idle header buffer.
            code, h, body = n.raw(b'PROXY UNKNOWN\r\nGET /barrier HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
            assert (code, h['www-authenticate']) == (401, 'Basic realm="clock"')
            assert b'<title>401 Authorization Required</title>' in body
            s.sendall(b'GET /separate HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
            r = http.client.HTTPResponse(s)
            r.begin()
            assert (r.status, r.read()) == (200, b'192.0.2.20|/separate')


def test_server_build_token_in_header_and_special_response(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      server_tokens build; return 400; }''') as n:
        code, h, body = n.request('/')
        assert (code, h['server']) == (400, 'nginx/1.31.8')
        assert b'<title>400 Bad Request</title>' in body
        assert body.endswith(b'<hr><center>nginx/1.31.8</center>\r\n</body>\r\n</html>\r\n')
