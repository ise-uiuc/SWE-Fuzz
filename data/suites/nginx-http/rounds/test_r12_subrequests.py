import threading

import pytest

from test_r1_http import Nginx
from test_r1_h2 import H2, frame, literal
from test_r1_upstream import origin, response
from test_r4_disconnects import wait_log


@pytest.mark.parametrize('h2', [False, True])
def test_mirror_retries_post_body_stored_in_a_temp_file(tmp_path, h2):
    done = threading.Event()
    payload = bytes(range(256)) * 32
    def healthy(method, uri, headers, body):
        if uri == '/copy':
            done.set()
        return response(b'accepted')

    with origin(lambda *a: response(b'retry', 503)) as (failed, first), origin(healthy) as (backup, second):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; http2 on;
          client_body_buffer_size 1k; client_body_in_file_only clean;
          sendfile off; log_subrequest on; access_log @ROOT@/requests.log outcome;
          location = /main {{ mirror /copy; proxy_pass http://127.0.0.1:{backup}; }}
          location = /copy {{ internal; proxy_pass http://peers;
            proxy_next_upstream http_503 non_idempotent; }} }}''',
          http=f'''upstream peers {{ server 127.0.0.1:{failed}; server 127.0.0.1:{backup} backup; }}
            log_format outcome '$uri|$status|$upstream_status';''') as n:
            if h2:
                client = H2(n)
                try:
                    headers, body = client.request(path='/main', body=payload)
                    assert (headers[':status'], body) == ('200', b'accepted')
                    assert done.wait(5)
                    wait_log(tmp_path / 'requests.log', '/copy|200|503, 200\n')
                finally:
                    client.close()
            else:
                assert n.request('/main', method='POST', body=payload)[::2] == (200, b'accepted')
            assert done.wait(5)
            wait_log(tmp_path / 'requests.log', '/copy|200|503, 200\n')
        assert [(r[0], r[1], r[3]) for r in first] == [('POST', '/copy', payload)]
        assert sorted((r[0], r[1], r[3]) for r in second) == [
            ('POST', '/copy', payload), ('POST', '/main', payload)]
    assert sorted((tmp_path / 'requests.log').read_text().splitlines()) == [
        '/copy|200|503, 200', '/main|200|200']
    assert list((tmp_path / 'body').iterdir()) == []


@pytest.mark.parametrize('abort', [False, True])
def test_http2_auth_delay_runs_stream_read_handler(tmp_path, abort):
    (tmp_path / 'users').write_text('alice:{PLAIN}secret\n')
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@; http2 on;
      auth_basic realm; auth_basic_user_file @ROOT@/users;
      auth_delay {'5s' if abort else '20ms'}; root @ROOT@;
      access_log @ROOT@/status.log outcome;
    }}''', http="log_format outcome '$uri|$status';") as n:
        client = H2(n)
        try:
            if abort:
                client.send(frame(1, 5, 1, b'\x82\x86' + literal(':authority', 'x') + literal(':path', '/held')))
                wait_log(tmp_path / 'error.log', 'delaying unauthorized request')
                client.s.shutdown(1)
                # Drain connection setup frames until nginx closes the socket.
                client.f.read()
            else:
                headers, body = client.request(path='/held')
                assert (headers[':status'], headers['www-authenticate']) == ('401', 'Basic realm="realm"')
                assert b'<title>401 Authorization Required</title>' in body
        finally:
            client.close()
        wait_log(tmp_path / 'status.log', f'/held|{499 if abort else 401}\n')
    assert (tmp_path / 'status.log').read_text() == f'/held|{499 if abort else 401}\n'
