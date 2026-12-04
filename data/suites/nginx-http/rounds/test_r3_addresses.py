import http.client
import socket

import pytest

from test_r1_http import Nginx


class AddressNginx(Nginx):
    def __init__(self, path, family, servers):
        super().__init__(path, servers)
        old_port = self.port
        self.listener.close()
        self.listener = socket.socket(family, socket.SOCK_STREAM)
        if family == socket.AF_INET6:
            self.listener.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            self.listener.bind(('::', 0))
            self.address = '::1'
        else:
            self.listener.bind(('0.0.0.0', 0))
            self.address = '127.0.0.1'
        self.port = self.listener.getsockname()[1]
        self.conf.write_text(self.conf.read_text().replace(':' + str(old_port), ':' + str(self.port)))

    def connect(self):
        s = socket.create_connection((self.address, self.port), timeout=3)
        s.settimeout(5)
        return s

    def get(self, address, host='local.test'):
        c = http.client.HTTPConnection(address, self.port, timeout=5)
        try:
            c.request('GET', '/', headers={'Host': host})
            r = c.getresponse()
            return r.status, r.read()
        finally:
            c.close()


def test_wildcard_listener_selects_ipv4_local_address(tmp_path):
    with AddressNginx(tmp_path, socket.AF_INET, '''
      server { listen 127.0.0.1:@PORT@; server_name one.test; return 200 "one:$server_addr"; }
      server { listen 127.0.0.2:@PORT@; server_name two.test; return 200 "two:$server_addr"; }
      server { listen 0.0.0.0:@PORT@; return 200 "wild:$server_addr"; }
    ''') as n:
        assert n.get('127.0.0.1') == (200, b'one:127.0.0.1')
        assert n.get('127.0.0.2') == (200, b'two:127.0.0.2')
        assert n.get('127.0.0.3') == (200, b'wild:127.0.0.3')


@pytest.mark.parametrize('multiple', [False, True])
def test_ipv6_listener_variables_names_and_redirect(tmp_path, multiple):
    servers = '''server { listen [::]:@PORT@ ipv6only=on; server_name default.test;
      location = /redirect { return 302 /next; }
      location / { return 200 "$remote_addr|$server_addr|$server_port|$host"; }
    }
    server { listen [::]:@PORT@; server_name *.wild.test; return 200 wildcard; }
    server { listen [::]:@PORT@; server_name ~^rx[0-9]+\\.test$; return 200 regex; }
    '''
    if multiple:
        servers += '''server { listen [::1]:@PORT@;
          server_name v6.test; return 200 "specific:$server_addr"; }
        server { listen [::1]:@PORT@; server_name *.wild.test; return 200 specific-wildcard; }
        server { listen [::1]:@PORT@; server_name ~^rx[0-9]+\\.test$; return 200 specific-regex; }
        '''
    with AddressNginx(tmp_path, socket.AF_INET6, servers) as n:
        if multiple:
            assert n.get('::1') == (200, b'specific:::1')
            assert n.get('::1', 'a.wild.test') == (200, b'specific-wildcard')
            assert n.get('::1', 'rx12.test') == (200, b'specific-regex')
        else:
            assert n.get('::1', '[::1]') == (200, f'::1|::1|{n.port}|[::1]'.encode())
            assert n.get('::1', 'a.wild.test') == (200, b'wildcard')
            assert n.get('::1', 'rx12.test') == (200, b'regex')
            c = http.client.HTTPConnection('::1', n.port, timeout=5)
            try:
                c.request('GET', '/redirect', headers={'Host': '[::1]'})
                r = c.getresponse()
                assert (r.status, r.getheader('Location')) == (302, f'http://[::1]:{n.port}/next')
                assert b'<title>302 Found</title>' in r.read()
            finally:
                c.close()
