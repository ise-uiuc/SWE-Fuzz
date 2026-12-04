import pytest

from test_r1_http import Nginx


@pytest.mark.parametrize('target', [b'/\x01', b'/\x7f', b'/a\x01', b'/a\x7f'])
def test_control_characters_in_distinct_uri_parser_states(tmp_path, target):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      lingering_close off; return 200 accepted; }''') as n:
        code, _, body = n.raw(b'GET ' + target + b' HTTP/1.1\r\nHost: x\r\n\r\n')
        assert code == 400
        assert b'<title>400 Bad Request</title>' in body


@pytest.mark.parametrize('version,status', [(b'10.0', 505), (b'1a.0', 400)])
def test_major_version_continuation(tmp_path, version, status):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      lingering_close off; return 200 accepted; }''') as n:
        code, _, body = n.raw(b'GET / HTTP/' + version + b'\r\nHost: x\r\n\r\n')
        assert code == status
        assert f'<title>{status} '.encode() in body


@pytest.mark.parametrize('target,expected', [
    (b'/.+/?q=1', b'/.+/|q=1'), (b'/a/..+/?q=1', b'/a/..+/|q=1'),
    (b'/a/..#fragment', b'/|'), (b'/a/../b', b'/b|'),
    (b'/a/./%2b', b'/a/+|'), (b'/a/.%2b', b'/a/.+|'),
    (b'/a/..%2b', b'/a/..+|'), (b'/a//%23', b'/a/#|'),
])
def test_complex_uri_dot_and_escaped_state_transitions(tmp_path, target, expected):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      return 200 "$uri|$args"; }''') as n:
        assert n.raw(b'GET ' + target + b' HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')[::2] == (200, expected)
