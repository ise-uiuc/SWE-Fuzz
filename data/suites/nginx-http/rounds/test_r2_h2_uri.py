import pytest

from test_r1_http import Nginx
from test_r1_h2 import H2


@pytest.mark.parametrize('path,expected', [
    ('/a/b.txt', b'/a/b.txt|'), ('/a.b/c.d', b'/a.b/c.d|'),
    ('/a+b/+c', b'/a+b/+c|'), ('/+/abc', b'/+/abc|'),
    ('/a;b/c:d', b'/a;b/c:d|'), ('/a/\xc3\xa9', b'/a/\xc3\xa9|'),
    ('/.hidden', b'/.hidden|'), ('//a', b'/a|'), ('/%41', b'/A|'),
    ('/?a=b', b'/|a=b'), ('/#frag', b'/|'), ('/+?q=1', b'/+|q=1'),
    ('/a%2fb', b'/a/b|'), ('/a?x=1', b'/a|x=1'), ('/a#frag', b'/a|'),
    ('/a+b?q=1', b'/a+b|q=1'), ('/a/..', b'/|'),
    ('/%41#frag', b'/A|'), ('/a/?q=one#two', b'/a/|q=one'),
])
def test_http2_uri_parser_states(tmp_path, path, expected):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; http2 on; return 200 "$uri|$args"; }') as n:
        c = H2(n)
        try:
            # latin1 preserves the byte-level request target for this parser.
            h, body = c.request(path=path.encode('latin1'))
            assert (h[':status'], body) == ('200', expected)
        finally:
            c.close()


@pytest.mark.parametrize('path', [b'abc', b'/\x01', b'/\x7f', b'/a\x01', b'/a\x7f',
                                b'/%41\x01', b'/a?x=\x7f', b'/a/\x01', b'/%zz'])
def test_http2_invalid_uri(tmp_path, path):
    with Nginx(tmp_path, 'server { listen 127.0.0.1:@PORT@; http2 on; return 200 ok; }') as n:
        c = H2(n)
        try:
            h, body = c.request(path=path)
            assert h[':status'] == '400'
            assert b'<title>400 Bad Request</title>' in body
        finally:
            c.close()
