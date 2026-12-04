import http.client

import pytest

from test_r1_http import Nginx
from test_r4_disconnects import wait_log
from test_r13_memory import limited
from test_r14_allocations import large_maps


def test_mirror_subrequests_cannot_overflow_request_reference_counter(tmp_path):
    # One reference belongs to the main request. The final mirror exceeds the
    # core's limit of 65535 - 1000 outstanding references.
    mirrors = 'mirror /copy;\n' * 64533 + 'mirror /last; mirror /overflow;'
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      location = /main { mirror_request_body off; ''' + mirrors + ''' }
      location = /copy { internal; return 204; }
      location = /last { internal; log_subrequest on;
        access_log @ROOT@/last.log result; return 204; }
    }''', http="log_format result '$uri|$status';") as n:
        with n.connect() as client:
            client.settimeout(120)
            client.sendall(b'GET /main HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
            reply = http.client.HTTPResponse(client)
            reply.begin()
            assert reply.status == 500
            assert b'<title>500 Internal Server Error</title>' in reply.read()
        wait_log(tmp_path / 'last.log', '/last|204\n')
    assert (tmp_path / 'last.log').read_text() == '/last|204\n'
    assert 'request reference counter overflow while processing "/overflow"' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('variable', ['document_root', 'request_filename'])
def test_rewrite_if_treats_failed_variable_handler_as_empty(tmp_path, variable):
    expansion = '$large' * 8
    with limited(Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      root "''' + expansion + '''";
      if ($''' + variable + ''') { return 200 unexpected; }
      return 200 fallback;
    }''', http=large_maps())) as n:
        assert n.request('/object')[::2] == (200, b'fallback')
    assert 'failed (12: Cannot allocate memory)' in (tmp_path / 'error.log').read_text()
