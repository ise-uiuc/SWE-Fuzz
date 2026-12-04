import socket
import struct
import time

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('backup', [False, True])
@pytest.mark.parametrize('route', [False, True])
def test_shared_round_robin_dns_peers_copy_explicit_route(tmp_path, backup, route):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as dns, origin(lambda *a: response(b'resolved peer')) as (up, records):
        dns.bind(('127.0.0.1', 0))
        dns.settimeout(5)
        with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
          location = /entry { proxy_pass http://peers; add_header X-Peer $upstream_addr; }
        }''', http=f'''resolver 127.0.0.1:{dns.getsockname()[1]} ipv6=off;
          upstream peers {{ zone peers 128k;
            {'sticky route $cookie_peer;' if route else ''}
            {'server 127.0.0.1:1 down;' if backup else ''}
            server origin.test:{up} resolve {'backup' if backup else ''}
              {'route=chosen' if route else ''}; }}''') as n:
            query, address = dns.recvfrom(4096)
            assert query[12:] == b'\x06origin\x04test\0\0\x01\0\x01'
            answer = b'\xc0\x0c' + struct.pack('!HHIH', 1, 1, 600, 4) + socket.inet_aton('127.0.0.1')
            dns.sendto(query[:2] + struct.pack('!HHHHH', 0x8180, 1, 2, 0, 0) + query[12:] + answer * 2, address)
            # Synchronize on nginx applying the DNS answer, without a sleep.
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                code, h, body = n.request('/entry', headers={'Cookie': 'peer=chosen'})
                if code == 200:
                    assert (h['x-peer'], body) == (f'127.0.0.1:{up}', b'resolved peer')
                    break
                assert code == 502
                assert b'<title>502 Bad Gateway</title>' in body
            else:
                pytest.fail('nginx did not apply the local DNS answer')
        assert [(record[0], record[1]) for record in records] == [('GET', '/entry')]
