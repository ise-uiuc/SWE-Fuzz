import concurrent.futures
import threading

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r4_disconnects import wait_log


def test_preaccess_connection_limit_rejects_second_active_request(tmp_path):
    entered = threading.Event()
    release = threading.Event()

    def reply(*args):
        entered.set()
        assert release.wait(5)
        return response(b'accepted')

    with origin(reply) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ limit_conn slots 1; proxy_pass http://127.0.0.1:{up};
            add_header X-Limit $limit_conn_status always; }} }}''',
          http='limit_conn_zone $binary_remote_addr zone=slots:1m;') as n:
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                first = pool.submit(n.request, '/held')
                try:
                    assert entered.wait(5)
                    code, headers, body = n.request('/rejected')
                    assert (code, headers['x-limit']) == (503, 'REJECTED')
                    assert b'<title>503 Service Temporarily Unavailable</title>' in body
                finally:
                    release.set()
                code, headers, body = first.result(timeout=5)
                assert (code, headers['x-limit'], body) == (200, 'PASSED', b'accepted')
        assert [r[1] for r in records] == ['/held']
    assert 'limiting connections by zone "slots"' in (tmp_path / 'error.log').read_text()


def test_preaccess_rate_delay_can_be_cancelled_by_client_eof(tmp_path):
    (tmp_path / 'file').write_bytes(b'allowed')
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; root @ROOT@;
      limit_req zone=slow burst=2;
      access_log @ROOT@/status.log outcome;
    }''', http="limit_req_zone $binary_remote_addr zone=slow:1m rate=1r/m; "
               "log_format outcome '$status|$limit_req_status';") as n:
        assert n.request('/file')[::2] == (200, b'allowed')
        with n.connect() as client:
            client.sendall(b'GET /file HTTP/1.1\r\nHost: x\r\n\r\n')
            wait_log(tmp_path / 'error.log', 'delaying request')
            client.shutdown(1)
            assert client.recv(1) == b''
        wait_log(tmp_path / 'status.log', '499|DELAYED\n')
    assert (tmp_path / 'status.log').read_text() == '200|PASSED\n499|DELAYED\n'
