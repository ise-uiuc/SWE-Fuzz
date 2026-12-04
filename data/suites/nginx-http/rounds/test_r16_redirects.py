import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('target,safe', [
    ('.', True), ('..', False), ('../child', False), ('..suffix', True),
    ('%2e', True), ('%2e%2e', False), ('%2e%2e/child', False),
    ('%2e%2esuffix', True),
])
def test_accel_redirect_parent_path_validation(tmp_path, target, safe):
    with origin(lambda *a: response(b'ignored', headers=[('X-Accel-Redirect', target)])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          if ($uri != /entry) {{ return 200 "$uri"; }}
          location = /entry {{ proxy_pass http://127.0.0.1:{up}; }} }}''') as n:
            code, _, body = n.request('/entry')
            if safe:
                assert (code, body) == (200, target.replace('%2e', '.').encode())
            else:
                assert code == 404
                assert b'<title>404 Not Found</title>' in body
        assert len(records) == 1
    if not safe:
        assert f'unsafe URI "{target.replace("%2e", ".")}" was detected' in (tmp_path / 'error.log').read_text()
