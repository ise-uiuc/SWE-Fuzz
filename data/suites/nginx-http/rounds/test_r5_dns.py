import concurrent.futures
import socket
import struct

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('count', [2, 65])
@pytest.mark.parametrize('tries', [0, 1])
def test_dns_answer_creates_multiple_round_robin_peers(tmp_path, count, tries):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as dns, origin(lambda *a: response(b'resolved')) as (up, records):
        dns.bind(('127.0.0.1', 0))
        dns.settimeout(5)
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          resolver 127.0.0.1:{dns.getsockname()[1]} ipv6=off;
          location / {{ proxy_pass http://$arg_dest;
            proxy_next_upstream_tries {tries}; add_header X-Address $upstream_addr; }} }}''') as n:
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                pending = pool.submit(n.request, f'/?dest=origin.test:{up}')
                packet, addr = dns.recvfrom(4096)
                assert packet[12:] == b'\x06origin\x04test\0\0\x01\0\x01'
                # Repeated records are legal DNS answers; every peer connects
                # to the same local server, independent of resolver shuffling.
                answer = b'\xc0\x0c' + struct.pack('!HHIH', 1, 1, 60, 4) + socket.inet_aton('127.0.0.1')
                dns.sendto(packet[:2] + struct.pack('!HHHHH', 0x8180, 1, count, 0, 0) + packet[12:] + answer * count, addr)
                code, h, body = pending.result(timeout=5)
                assert (code, h['x-address'], body) == (200, f'127.0.0.1:{up}', b'resolved')
        assert len(records) == 1
