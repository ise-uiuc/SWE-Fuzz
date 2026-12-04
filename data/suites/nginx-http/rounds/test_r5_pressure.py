import http.client

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('sendfile', ['off', 'on'])
@pytest.mark.parametrize('ssi', [False, True])
def test_kernel_aio_reads_directio_file(tmp_path, sendfile, ssi):
    payload = bytes(range(256)) * 4096
    (tmp_path / 'blob').write_bytes(payload)
    (tmp_path / 'page.shtml').write_text('before<!--# include virtual="/blob" -->after')
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; root @ROOT@;
      aio on; directio 512; sendfile {sendfile}; output_buffers 1 64k;
      default_type application/octet-stream;
      location = /page.shtml {{ ssi on; default_type text/html; }} }}''') as n:
        assert n.request('/page.shtml' if ssi else '/blob')[::2] == (
            200, b'before' + payload + b'after' if ssi else payload)


def test_cache_zone_recovers_from_node_exhaustion(tmp_path):
    with origin(lambda m, u, h, b: response(u.encode())) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_cache z;
            proxy_cache_key $uri; proxy_cache_min_uses 2; proxy_cache_valid 10m;
            add_header X-Cache $upstream_cache_status; }} }}''',
          http=f'proxy_cache_path {tmp_path}/cache keys_zone=z:32k;') as n:
            for i in range(256):
                uri = f'/object/{i}'
                code, headers, body = n.request(uri)
                assert (code, headers['x-cache'], body) == (200, 'MISS', uri.encode())
        assert len(records) == 256
        assert list((tmp_path / 'cache').iterdir()) == []


@pytest.mark.parametrize('padding', [40, 600])
def test_chunked_body_followed_by_pipelined_header(tmp_path, padding):
    with origin(lambda m, u, h, b: response(b)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          client_header_buffer_size 256; large_client_header_buffers 2 1k;
          client_body_buffer_size 8k; lingering_close off;
          location = /body {{ proxy_pass http://127.0.0.1:{up}; }}
          location = /next {{ return 200 next; }} }}''') as n:
            with n.connect() as sock:
                sock.sendall(b'POST /body HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\nExpect: 100-continue\r\n\r\n')
                interim = b''
                while not interim.endswith(b'\r\n\r\n'):
                    interim += sock.recv(1)
                assert interim == b'HTTP/1.1 100 Continue\r\n\r\n'
                sock.sendall(b'3\r\nabc\r\n0\r\n\r\nGET /next HTTP/1.1\r\nHost: x\r\nConnection: close\r\nX-Pad: '
                             + b'x' * padding + b'\r\n\r\n')
                reply = http.client.HTTPResponse(sock)
                reply.begin()
                body = reply.read()
                assert (reply.status, body) == (200, b'abc')
                next_reply = http.client.HTTPResponse(sock)
                next_reply.begin()
                assert (next_reply.status, next_reply.read()) == (200, b'next')
        assert len(records) == 1


def test_map_variable_cycle_is_reported_and_expands_empty(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      location / { return 200 "[$loop]"; } }''',
      http='map $loop $loop { default $loop; }') as n:
        assert n.request('/')[::2] == (200, b'[]')
    assert 'cycle while evaluating variable "loop"' in (tmp_path / 'error.log').read_text()


def test_debug_http_log_enables_rewrite_notices(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      error_log @ROOT@/rewrite.log debug_http; rewrite_log off;
      location = /internal { rewrite ^ /final?new=value last; }
      location = /external { rewrite ^ https://example.test/final?new=value redirect; }
      location = /final { return 200 "$uri|$args"; } }''') as n:
        assert n.request('/internal?old=value')[::2] == (200, b'/final|new=value&old=value')
        code, h, body = n.request('/external?old=value')
        assert (code, h['location']) == (302, 'https://example.test/final?new=value&old=value')
        assert b'<title>302 Found</title>' in body
    log = (tmp_path / 'rewrite.log').read_text()
    assert 'rewritten data: "/final", args: "new=value&old=value"' in log
    assert 'rewritten redirect: "https://example.test/final?new=value&old=value"' in log


def test_ssi_subrequest_rejects_protocol_upgrade(tmp_path):
    (tmp_path / 'page.shtml').write_text('before<!--# include virtual="/upgrade" -->after')
    with origin(lambda *a: b'HTTP/1.1 101 Switching Protocols\r\nUpgrade: demo\r\nConnection: upgrade\r\n\r\n') as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; root @ROOT@;
          location = /page.shtml {{ ssi on; default_type text/html; }}
          location = /upgrade {{ proxy_pass http://127.0.0.1:{up};
            proxy_set_header Upgrade $http_upgrade; }} }}''') as n:
            with pytest.raises(http.client.RemoteDisconnected):
                n.request('/page.shtml', headers={'Upgrade': 'demo'})
        assert len(records) == 1
        assert 'connection upgrade in subrequest' in (tmp_path / 'error.log').read_text()
