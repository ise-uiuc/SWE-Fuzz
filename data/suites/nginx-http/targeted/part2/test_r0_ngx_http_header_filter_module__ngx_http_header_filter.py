from test_r1_http import Nginx


def test_configured_informational_status_is_preserved(tmp_path):
    with Nginx(tmp_path, '''server {
        listen 127.0.0.1:@PORT@;
        location = /informational { return 199 ""; }
        location = /health { return 200 healthy; }
    }''') as nginx:
        status, headers, body = nginx.request(
            '/informational', headers={'Connection': 'close'})
        assert status == 199
        assert body == b''
        assert headers['content-length'] == '0'
        assert headers['connection'] == 'close'
        assert nginx.request('/health')[::2] == (200, b'healthy')
