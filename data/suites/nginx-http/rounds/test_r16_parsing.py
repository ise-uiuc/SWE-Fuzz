import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('line,status', [
    (b'GET /\x7f HTTP/1.1', 400),
    (b'GET /a\x7f HTTP/1.1', 400),
    (b'GET / HTTP/10.0', 505),
    (b'GET / HTTP/19.1', 505),
])
def test_del_in_uri_and_multidigit_major_version(tmp_path, line, status):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      lingering_close off; return 200 unexpected; }''') as n:
        code, _, body = n.raw(line + b'\r\nHost: x\r\nConnection: close\r\n\r\n')
        assert code == status
        assert (b'<title>400 Bad Request</title>' if status == 400 else
                b'<title>505 HTTP Version Not Supported</title>') in body


@pytest.mark.parametrize('target,status', [
    ('..', 404), ('../child', 404), ('..suffix', 200),
    ('%2e%2e', 404), ('%2e%2e/child', 404), ('%2e%2esuffix', 200),
    ('/prefix/%2e%2e', 404), ('/prefix/%2e%2e/child', 404),
])
def test_ssi_rejects_relative_parent_paths_before_and_after_unescaping(tmp_path, target, status):
    (tmp_path / 'page.shtml').write_text('before[<!--# include virtual="' + target + '" -->]after')
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      root @ROOT@;
      location = /page.shtml { ssi on; default_type text/html; }
      location / { return 200 piece; }
    }''') as n:
        assert n.request('/page.shtml')[::2] == (
            200, b'before[piece]after' if status == 200 else
            b'before[[an error occurred while processing the directive]]after')
    log = (tmp_path / 'error.log').read_text()
    if status == 404:
        assert 'unsafe URI' in log
    else:
        assert 'unsafe URI' not in log


@pytest.mark.parametrize('expect', ['100-continuX', '100-continue-other', 'something'])
def test_other_expect_values_do_not_send_interim_response(tmp_path, expect):
    with origin(lambda m, u, h, b: response(b)) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{up}; }} }}''') as n:
            assert n.raw(b'POST / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n'
                         b'Content-Length: 4\r\nExpect: ' + expect.encode() +
                         b'\r\n\r\ndata')[::2] == (200, b'data')
        assert [item[3] for item in records] == [b'data']
