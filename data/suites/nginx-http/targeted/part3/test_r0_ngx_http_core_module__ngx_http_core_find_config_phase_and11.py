"""HTTP requests exercising the core phase engine through the nginx CLI."""

import gzip
import http.client
import time

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r13_memory import limited


def test_auto_redirect_replaces_location_from_error_page(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      location = /start { error_page 302 = /folder; return 302 /obsolete; }
      location /folder/ { proxy_pass http://127.0.0.1:1; }
    }''') as n:
        code, fields, body = n.request('/start')
        assert code == 301
        assert fields['location'] == f'http://127.0.0.1:{n.port}/folder/'
        assert b'<title>301 Moved Permanently</title>' in body
        code, fields, _ = n.request('/folder?a=one%20two')
        assert (code, fields['location']) == (
            301, f'http://127.0.0.1:{n.port}/folder/?a=one%20two')


def test_nested_location_propagates_variable_lookup_error(tmp_path):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      root @ROOT@/absent;
      location / { location $realpath_root { return 200 unexpected; } }
    }''') as n:
        code, _, body = n.request('/file')
        assert code == 500
        assert b'<title>500 Internal Server Error</title>' in body
    assert f'realpath() "{tmp_path}/absent" failed' in (tmp_path / 'error.log').read_text()


def test_uppercase_response_content_type_matches_gzip_types(tmp_path):
    payload = b'compressible text ' * 256
    (tmp_path / 'file').write_bytes(payload)
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; root @ROOT@;
      default_type TEXT/PLAIN; gzip on; gzip_types text/plain; gzip_min_length 1;
    }''') as n:
        code, fields, body = n.request('/file', headers={'Accept-Encoding': 'gzip'})
        assert (code, fields['content-encoding']) == (200, 'gzip')
        assert fields['content-type'] == 'TEXT/PLAIN'
        assert gzip.decompress(body) == payload


def test_auth_subrequest_then_delayed_denial(tmp_path):
    (tmp_path / 'users').write_text('alice:{PLAIN}secret\n')
    (tmp_path / 'file').write_bytes(b'protected')
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; root @ROOT@;
      location = /file { auth_request /check; auth_delay 30ms; }
      location = /check { internal; return 401; }
      location = /basic { auth_basic guarded;
        auth_basic_user_file @ROOT@/users; auth_delay 30ms; }
    }''') as n:
        start = time.monotonic()
        code, fields, body = n.request('/file')
        assert code == 401
        assert b'<title>401 Authorization Required</title>' in body
        assert time.monotonic() - start >= 0.02
        code, fields, body = n.request('/basic')
        assert (code, fields['www-authenticate']) == (401, 'Basic realm="guarded"')
        assert b'<title>401 Authorization Required</title>' in body


def test_directory_without_index_is_forbidden(tmp_path):
    (tmp_path / 'empty').mkdir()
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@; root @ROOT@;
      autoindex off; index absent.html;
    }''') as n:
        code, _, body = n.request('/empty/')
        assert code == 403
        assert b'<title>403 Forbidden</title>' in body
    assert 'directory index of' in (tmp_path / 'error.log').read_text()


def test_redirect_argument_copy_fails_under_process_memory_limit(tmp_path):
    # A user-configured rewrite can expand a small request's arguments.  The
    # first 64 MiB result fits; copying it for the slash redirect exceeds this
    # nginx process's address-space limit, without exhausting system memory.
    maps = ('map $arg_key $small { default "' + 'x' * 2048 + '"; } '
            'map $arg_key $medium { default "' + '$small' * 128 + '"; } '
            'map $arg_key $large { default "' + '$medium' * 128 + '"; }')
    with limited(Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      location = /start { rewrite ^ /folder?$large$large last; }
      location /folder/ { proxy_pass http://127.0.0.1:1; }
    }''', http=maps), megabytes=160) as n:
        code, fields, body = n.request('/start')
        assert code == 500
        assert 'location' not in fields
        assert b'<title>500 Internal Server Error</title>' in body
    assert 'malloc(67108873) failed (12: Cannot allocate memory)' in (tmp_path / 'error.log').read_text()


def test_content_type_normalization_allocation_failure(tmp_path):
    # The header buffer and the parsed Content-Type fit, but a second copy
    # for case folding does not.  Only the nginx child receives the limit.
    content_type = 'TEXT/' + 'X' * (32 * 1024 * 1024)
    with origin(lambda *a: response(b'body', headers=[('Content-Type', content_type)])) as (up, records):
        with limited(Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          gzip on; gzip_min_length 1; gzip_types text/plain;
          location / {{ proxy_pass http://127.0.0.1:{up}; proxy_buffer_size 128m;
            proxy_buffers 2 128m; proxy_busy_buffers_size 128m; }}
        }}'''), megabytes=192) as n:
            with pytest.raises(http.client.RemoteDisconnected, match='without response'):
                n.request('/', method='HEAD', headers={'Accept-Encoding': 'gzip'})
        assert len(records) == 1
    assert 'malloc(33554437) failed (12: Cannot allocate memory)' in (tmp_path / 'error.log').read_text()
