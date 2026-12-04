import threading

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r2_backends import service
from test_r4_disconnects import wait_log


def test_mirror_retries_after_upstream_rejects_partially_sent_file_body(tmp_path):
    payload = b'body-to-replay!' * (512 * 1024)
    rejected = []
    done = threading.Event()

    def reject(conn):
        with conn.makefile('rb') as reader:
            line = reader.readline()
            fields = {}
            while True:
                field = reader.readline()
                assert field
                if field == b'\r\n':
                    break
                key, value = field.split(b':', 1)
                fields[key.lower()] = value.strip()
            assert fields[b'content-length'] == str(len(payload)).encode()
            rejected.append(line)
            conn.sendall(response(b'retry', 503))
            # nginx closes this peer as soon as it accepts the retry status.
            reader.read()

    def accept(method, uri, headers, body):
        assert method == 'POST' and body == payload
        assert uri in ('/main', '/copy')
        if uri == '/copy':
            done.set()
        return response(b'main' if uri == '/main' else b'replayed')

    with service(reject) as first, origin(accept) as (backup, records):
        with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
          client_max_body_size 16m; client_body_in_file_only clean;
          client_body_buffer_size 1k; sendfile on;
          log_subrequest on; access_log @ROOT@/status.log outcome;
          location = /main { mirror /copy; proxy_pass http://127.0.0.1:BACKUP; }
          location = /copy { internal; proxy_pass http://peers;
            proxy_socket_sndbuf 4k; proxy_http_version 1.1;
            proxy_next_upstream http_503 non_idempotent; }
        }'''.replace('BACKUP', str(backup)),
          http=f'''upstream peers {{ server 127.0.0.1:{first};
          server 127.0.0.1:{backup} backup; }}
          log_format outcome '$uri|$status|$upstream_status';''') as n:
            assert n.request('/main', method='POST', body=payload)[::2] == (200, b'main')
            assert done.wait(5)
            wait_log(tmp_path / 'status.log', '/copy|200|503, 200\n')
        assert rejected == [b'POST /copy HTTP/1.1\r\n']
        assert sorted((r[0], r[1], r[3]) for r in records) == [
            ('POST', '/copy', payload), ('POST', '/main', payload)]
    assert sorted((tmp_path / 'status.log').read_text().splitlines()) == [
        '/copy|200|503, 200', '/main|200|200']
    assert list((tmp_path / 'body').iterdir()) == []
