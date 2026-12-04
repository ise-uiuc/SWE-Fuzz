from test_r1_http import Nginx


def test_header_buffer_limit_at_a_complete_header_boundary(tmp_path):
    prefix = b'GET /'
    suffix = b' HTTP/1.1\r\n'
    line = prefix + b'a' * (1024 - len(prefix) - len(suffix)) + suffix
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      client_header_buffer_size 128; large_client_header_buffers 1 1k;
      lingering_close off; return 200 accepted; }''') as n:
        code, _, body = n.raw(line + b'Host: x\r\nConnection: close\r\n\r\n')
        assert code == 400
        assert b'<title>400 Request Header Or Cookie Too Large</title>' in body
    assert 'client sent too large request while reading client request headers' in (
        tmp_path / 'error.log').read_text()
