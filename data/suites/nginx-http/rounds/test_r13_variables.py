import os

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin


@pytest.mark.parametrize('target,expected', [('/', b'[]'), ('/?', b'[]'), ('/?x=1', b'[?]')])
def test_is_args_distinguishes_empty_query(tmp_path, target, expected):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      return 200 "[$is_args]"; }''') as n:
        assert n.request(target)[::2] == (200, expected)


def test_sent_connection_variable_during_upgrade(tmp_path):
    with origin(lambda *a: b'HTTP/1.1 101 Switching Protocols\r\n'
                          b'Upgrade: echo\r\nConnection: upgrade\r\n\r\n') as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up};
            proxy_set_header Upgrade $http_upgrade;
            proxy_set_header Connection upgrade;
            add_header X-Connection $sent_http_connection always; }} }}''') as n:
            with n.connect() as client:
                client.sendall(b'GET / HTTP/1.1\r\nHost: x\r\nUpgrade: echo\r\nConnection: upgrade\r\n\r\n')
                with client.makefile('rb') as reader:
                    assert reader.readline() == b'HTTP/1.1 101 Switching Protocols\r\n'
                    headers = {}
                    while True:
                        line = reader.readline()
                        assert line
                        if line == b'\r\n':
                            break
                        name, value = line.rstrip(b'\r\n').split(b': ', 1)
                        headers[name.lower()] = value
                    assert headers[b'x-connection'] == headers[b'connection'] == b'upgrade'
                    client.sendall(b'ping')
                    assert reader.read(4) == b'PING'
        assert len(records) == 1


@pytest.mark.parametrize('operator,expected', [
    ('-f', b'no'), ('!-f', b'yes'), ('-d', b'no'), ('!-d', b'yes'),
    ('-e', b'no'), ('!-e', b'yes'), ('-x', b'no'), ('!-x', b'yes'),
])
def test_rewrite_file_predicates_on_fifo(tmp_path, operator, expected):
    os.mkfifo(tmp_path / 'pipe', 0o600)
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      root @ROOT@; if ({operator} $request_filename) {{ return 200 yes; }}
      return 200 no; }}''') as n:
        assert n.request('/pipe')[::2] == (200, expected)


@pytest.mark.parametrize('encoding', ['wrongxx', 'chunkex', 'Chunked'])
def test_seven_byte_transfer_encoding_compares_all_bytes(tmp_path, encoding):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_body_early_read 1; return 200 "$request_body"; }''') as n:
        code, _, body = n.raw(b'POST / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n'
                             b'Transfer-Encoding: ' + encoding.encode() + b'\r\n\r\n0\r\n\r\n')
        if encoding == 'Chunked':
            assert (code, body) == (200, b'')
        else:
            assert code == 501
            assert b'<title>501 Not Implemented</title>' in body


@pytest.mark.parametrize('ports,expected', [('0 0', b'||'), ('65535 65535', b'65535|65535|65535')])
def test_proxy_protocol_port_zero_and_maximum(tmp_path, ports, expected):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@ proxy_protocol;
      set_real_ip_from 127.0.0.1; real_ip_header proxy_protocol;
      return 200 "$proxy_protocol_port|$proxy_protocol_server_port|$remote_port";
    }''') as n:
        wire = (b'PROXY TCP4 192.0.2.10 127.0.0.1 ' + ports.encode() + b'\r\n'
                b'GET / HTTP/1.0\r\n\r\n')
        assert n.raw(wire)[::2] == (200, expected)


@pytest.mark.parametrize('host,expected', [('example.test:0', b''), ('example.test:65535', b'65535')])
def test_request_port_boundary_values(tmp_path, host, expected):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; return 200 "$request_port"; }') as n:
        assert n.request('/', headers={'Host': host})[::2] == (200, expected)
