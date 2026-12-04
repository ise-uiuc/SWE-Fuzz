import http.client
import socket
import subprocess

import pytest

from test_r1_http import Nginx


@pytest.mark.parametrize('replacement', ['/$1$mapped?', '/$1$mapped?x=1?', 'https://example.test/$1$mapped?'])
@pytest.mark.parametrize('target', ['/x', '/%78'])
def test_rewrite_detects_capture_growth_during_complex_value_evaluation(tmp_path, replacement, target):
    # The map regex replaces the rewrite's one-byte capture while the length
    # script is running. The copy script must reject the now larger capture.
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      rewrite ^/(x)$ "''' + replacement + '''" break;
      return 200 unexpected; }''',
      http='map $arg_value $mapped { ~^(.*)$ ""; }') as n:
        code, _, body = n.request(target + '?value=' + 'a' * 80)
        assert code == 500
        assert b'<title>500 Internal Server Error</title>' in body
    assert 'no buffer space in script copy' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('target', ['/x', '/%78', '/x+'])
def test_rewrite_repeated_capture_lengths_escape_redirect_arguments(tmp_path, target):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      rewrite ^/(.*)$ https://example.test/$1/$1?new=$1 redirect;
    }''') as n:
        code, h, body = n.request(target + '?old=one')
        escaped = 'x%2B' if target == '/x+' else 'x'
        path = 'x+' if target == '/x+' else 'x'
        assert (code, h['location']) == (302, f'https://example.test/{path}/{path}?new={escaped}&old=one')
        assert b'<title>302 Found</title>' in body


@pytest.mark.parametrize('method', ['GET', 'HEAD', 'POST'])
def test_literal_error_page_query_replaces_original_arguments(tmp_path, method):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      location = /entry { error_page 404 = /final?fixed=yes; return 404; }
      location = /final { return 200 "$uri|$args|$request_method"; }
    }''') as n:
        assert n.request('/entry?original=no', method=method, body=b'' if method == 'POST' else None)[::2] == (
            200, b'' if method == 'HEAD' else b'/final|fixed=yes|GET')


def test_variable_hash_rejects_oversized_registered_variable(tmp_path):
    name = 'v' * 100
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; return 200 $' + name + '; }',
              http='variables_hash_bucket_size 1; map $uri $' + name + ' { default value; }')
    result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert result.returncode == 1
    assert b'could not build variables_hash, you should increase variables_hash_bucket_size: 64' in result.stderr


def test_binary_remote_address_of_realip_ipv6(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      set_real_ip_from 127.0.0.1; real_ip_header X-Real-IP;
      return 200 "$binary_remote_addr"; }''') as n:
        assert n.request('/', headers={'X-Real-IP': '2001:db8::1234'})[::2] == (
            200, socket.inet_pton(socket.AF_INET6, '2001:db8::1234'))


def test_binary_remote_address_of_unix_client(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; return 200 ready; }
      server { listen unix:@ROOT@/http.sock; return 200 "$binary_remote_addr"; }
    '''):
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(5)
            sock.connect(str(tmp_path / 'http.sock'))
            sock.sendall(b'GET / HTTP/1.0\r\n\r\n')
            reply = http.client.HTTPResponse(sock)
            reply.begin()
            assert (reply.status, reply.read()) == (200, b'unix:')
