import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


def test_predicate_location_propagates_nested_auto_redirect(tmp_path):
    with origin(lambda *a: response(b'upstream')) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location $arg_selected {{
            location /folder/ {{ proxy_pass http://127.0.0.1:{up}; }}
          }}
          location / {{ return 200 fallback; }}
        }}''') as n:
            code, fields, body = n.request('/folder?selected=1')
            assert code == 301
            assert fields['location'] == f'http://127.0.0.1:{n.port}/folder/?selected=1'
            assert b'<title>301 Moved Permanently</title>' in body
            assert n.request('/folder/?selected=1')[::2] == (200, b'upstream')
            assert n.request('/folder?selected=0')[::2] == (200, b'fallback')
        assert [r[1] for r in records] == ['/folder/?selected=1']


@pytest.mark.parametrize('parent', ['predicate', 'regex'])
def test_nested_location_regex_error_propagates_to_parent(tmp_path, parent):
    outer = '$arg_selected' if parent == 'predicate' else '~ ^/a'
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      location {outer} {{
        location ~ "(*LIMIT_MATCH=1)^/(a+)+$" {{ return 200 matched; }}
      }}
      location / {{ return 200 fallback; }}
    }}''') as n:
        code, _, body = n.request('/' + 'a' * 32 + 'b?selected=1')
        assert code == 500
        assert b'<title>500 Internal Server Error</title>' in body
    assert 'pcre2_match() failed: -47' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('args,expected', [
    ('q', b'[]'), ('aq=x&q', b'[]'), ('qX=x&q', b'[]'),
    ('qX=x&q=chosen', b'[chosen]'), ('aq=x&q=chosen&last=1', b'[chosen]'),
])
def test_argument_lookup_skips_partial_names_and_missing_equals(tmp_path, args, expected):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      return 200 "[$arg_q]"; }''') as n:
        assert n.request('/?' + args)[::2] == (200, expected)
