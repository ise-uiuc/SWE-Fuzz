import socket
import struct

import pytest

from test_r1_http import Nginx
from test_r4_disconnects import wait_log


@pytest.mark.parametrize('prefix,action,log', [
    (b'', 'waiting for request', ''),
    (b'GET /unfinished', 'reading client request line', '400\n'),
    (b'GET /unfinished HTTP/1.1\r\nHost: x\r\nX-Part: ', 'reading client request headers', '400\n'),
])
def test_connection_reset_during_request_parsing(tmp_path, prefix, action, log):
    (tmp_path / 'users').write_text('alice:{PLAIN}secret\n')
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      access_log @ROOT@/status.log outcome;
      location = /clock { access_log off; auth_basic clock;
        auth_basic_user_file @ROOT@/users; auth_delay 30ms; }
      location / { return 200 accepted; }
    }''', http="log_format outcome '$status';") as n:
        with n.connect() as client:
            if prefix:
                client.sendall(prefix)
            # This nginx timer allows the pending connection to reach its
            # read handler before we reset it, without sleeping in the test.
            code, fields, body = n.request('/clock')
            assert (code, fields['www-authenticate']) == (401, 'Basic realm="clock"')
            assert b'<title>401 Authorization Required</title>' in body
            client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
        message = f'recv() failed (104: Connection reset by peer) while {action}'
        wait_log(tmp_path / 'error.log', message)
        if log:
            wait_log(tmp_path / 'status.log', log)
    assert (tmp_path / 'status.log').read_text() == log
    assert message in (tmp_path / 'error.log').read_text()


def test_static_location_search_skips_longer_exact_only_prefixes(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      location = /aaa { return 200 exact; }
      location = /bbb { return 200 other; }
      location / { return 200 fallback; }
    }''') as n:
        assert n.request('/aaa')[::2] == (200, b'exact')
        assert n.request('/aaa/suffix')[::2] == (200, b'fallback')


@pytest.mark.parametrize('query', ['', '?x=1'])
def test_automatic_slash_redirect_uses_exact_location_when_both_exist(tmp_path, query):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      location /directory/ { proxy_pass http://127.0.0.1:1; }
      location = /directory/ { return 200 exact; }
    }''') as n:
        code, fields, body = n.request('/directory' + query)
        assert (code, fields['location']) == (301, f'http://127.0.0.1:{n.port}/directory/' + query)
        assert b'<title>301 Moved Permanently</title>' in body
        assert n.request('/directory/')[::2] == (200, b'exact')
