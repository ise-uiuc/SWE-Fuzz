import json
import re

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('protocol,target,status,message', [
    ('proxy', 'missing.invalid:80', 502, 'no resolver defined to resolve missing.invalid'),
    ('scgi', '127.0.0.1', 500, 'no port in upstream "127.0.0.1"'),
])
def test_upstream_statistics_end_with_separator_when_redirect_cannot_connect(
        tmp_path, protocol, target, status, message):
    wire = response(b'ignored', headers=[('X-Accel-Redirect', '@next')])
    fields = ['upstream_addr', 'upstream_status', 'upstream_response_time',
              'upstream_header_time', 'upstream_connect_time',
              'upstream_response_length', 'upstream_bytes_received']
    log = '{' + ','.join(f'"{name}":"${name}"' for name in fields) + '}'
    destination = 'http://$arg_target' if protocol == 'proxy' else '$arg_target'
    with origin(lambda *args: wire) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          access_log @ROOT@/stats.json states;
          location / {{ proxy_pass http://127.0.0.1:{up}; }}
          location @next {{ {protocol}_pass {destination}; }}
        }}''', http="log_format states escape=json '" + log + "';") as n:
            code, _, body = n.request('/?target=' + target)
            assert code == status
            title = '502 Bad Gateway' if status == 502 else '500 Internal Server Error'
            assert ('<title>' + title + '</title>').encode() in body
        assert len(records) == 1
    stats = json.loads((tmp_path / 'stats.json').read_text())
    assert stats['upstream_addr'] == f'127.0.0.1:{up} : '
    assert stats['upstream_status'] == '200 : '
    assert stats['upstream_response_length'] == '0 : '
    assert stats['upstream_bytes_received'] == f'{len(wire)} : '
    for name in ['upstream_response_time', 'upstream_header_time', 'upstream_connect_time']:
        assert re.fullmatch(r'\d+\.\d{3} : ', stats[name])
    assert message in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('chunked', [False, True])
def test_sent_framing_variables_are_evaluated_after_output_filters(tmp_path, chunked):
    wire = (b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n'
            b'Connection: close\r\n\r\n5\r\nhello\r\n0\r\n\r\n') if chunked else response(b'hello')
    with origin(lambda *args: wire) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          access_log @ROOT@/framing.log framing;
          location / {{ proxy_pass http://127.0.0.1:{up}; }}
        }}''', http="log_format framing '$sent_http_content_length|$sent_http_transfer_encoding';") as n:
            code, headers, body = n.request('/')
            assert (code, body) == (200, b'hello')
            assert headers.get('transfer-encoding') == ('chunked' if chunked else None)
            assert headers.get('content-length') == (None if chunked else '5')
        assert len(records) == 1
    assert (tmp_path / 'framing.log').read_text() == ('-|chunked\n' if chunked else '5|-\n')


def test_leading_dot_server_name_uses_canonical_name_for_variables_and_redirects(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      server_name .example.test; server_name_in_redirect on; port_in_redirect off;
      location = /name { return 200 "$server_name|$host"; }
      location / { return 301 /destination; }
    }''') as n:
        for host in ['example.test', 'child.example.test']:
            assert n.request('/name', headers={'Host': host})[::2] == (
                200, ('example.test|' + host).encode())
            code, headers, body = n.request('/', headers={'Host': host})
            assert (code, headers['location']) == (301, 'http://example.test/destination')
            assert b'<title>301 Moved Permanently</title>' in body
