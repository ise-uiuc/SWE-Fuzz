import subprocess

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r2_backends import service


@pytest.mark.parametrize('line,status', [
    (b'GET /\x7f HTTP/1.1', 400),
    (b'GET /a\x7f HTTP/1.1', 400),
    (b'GET / HTTP/10.0', 505),
    (b'GET http://a1-2.test:/ HTTP/1.1', 200),
    (b'GET http://a1-2.test:80/ HTTP/1.1', 200),
    (b'GET http://a%20b/ HTTP/1.1', 400),
    (b'GET http://[vF.a!$&\'()*+,;=]/ HTTP/1.1', 200),
])
def test_request_line_uncommon_host_and_version_states(tmp_path, line, status):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      lingering_close off; return 200 "$uri"; }''') as n:
        code, _, body = n.raw(line + b'\r\nHost: x\r\nConnection: close\r\n\r\n')
        assert code == status
        if status == 200:
            assert body == b'/'
        else:
            assert (b'<title>400 Bad Request</title>' if status == 400
                    else b'<title>505 HTTP Version Not Supported</title>') in body


@pytest.mark.parametrize('inherited', [False, True])
def test_core_mime_hash_failure_is_reported_at_merge(tmp_path, inherited):
    types = 'types_hash_bucket_size 1; types { text/plain ' + 'x' * 100 + '; }'
    n = Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; '
              + ('' if inherited else types) + ' }', http=types if inherited else '')
    result = subprocess.run(n.args + ['-t'], capture_output=True, timeout=10)
    assert result.returncode == 1
    assert b'could not build types_hash, you should increase types_hash_bucket_size: 64' in result.stderr
    assert b'test failed' in result.stderr


@pytest.mark.parametrize('fields,payload,expected', [
    (b'', b'eof body', b'eof body'),
    (b'Content-Length: 4\r\n', b'data', b'data'),
    (b'Content-Length: 4\r\n', b'dataEXCESS', b'data'),
    (b'Content-Length: 0\r\n', b'EXCESS', b''),
])
def test_scgi_unbuffered_core_input_filter(tmp_path, fields, payload, expected):
    records = []

    def handle(conn):
        with conn.makefile('rb') as reader:
            digits = b''
            while True:
                ch = reader.read(1)
                assert ch
                if ch == b':':
                    break
                digits += ch
            parts = reader.read(int(digits)).split(b'\0')
            assert parts[-1] == b''
            assert reader.read(1) == b','
            params = dict(zip(parts[:-1:2], parts[1:-1:2]))
            records.append(params)
            conn.sendall(b'Status: 200 OK\r\nContent-Type: text/plain\r\n'
                         + fields + b'\r\n' + payload)

    with service(handle) as up:
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ scgi_pass 127.0.0.1:{up}; scgi_buffering off;
            scgi_param CONTENT_LENGTH 0; scgi_param SCGI 1;
            scgi_param REQUEST_METHOD $request_method; }} }}''') as n:
            assert n.request('/')[::2] == (200, expected)
        assert len(records) == 1
        assert records[0][b'REQUEST_METHOD'] == b'GET'
    if payload != expected:
        assert 'upstream sent more data than specified in "Content-Length" header' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('value', ['No', 'NO', 'nX', 'Xo', 'Yes', 'YeX', 'yXs', 'Xes', '', 'other'])
@pytest.mark.parametrize('ignore', [False, True])
def test_accel_buffering_value_validation_and_ignore_policy(tmp_path, value, ignore):
    with origin(lambda *a: response(b'body', headers=[('X-Accel-Buffering', value)])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up};
            {'proxy_ignore_headers X-Accel-Buffering;' if ignore else ''}
          }} }}''') as n:
            assert n.request('/')[::2] == (200, b'body')
        assert len(records) == 1


def test_last_modified_variable_reads_explicit_response_header(tmp_path):
    date = 'Wed, 21 Oct 2015 07:28:00 GMT'
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      add_header Last-Modified "Wed, 21 Oct 2015 07:28:00 GMT";
      add_header X-Value $sent_http_last_modified;
      return 200 content;
    }''') as n:
        code, headers, body = n.request('/')
        assert (code, headers['last-modified'], headers['x-value'], body) == (200, date, date, b'content')
