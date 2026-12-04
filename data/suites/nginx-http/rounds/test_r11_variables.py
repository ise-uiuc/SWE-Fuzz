import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response


@pytest.mark.parametrize('variable', ['document_root', 'realpath_root'])
def test_root_variable_propagates_script_failure_as_missing_value(tmp_path, variable):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      location ~ ^/(x)$ { root "@ROOT@/$1$mapped";
        return 200 "[$''' + variable + ''']"; }
    }''', http='map $arg_value $mapped { ~^(.*)$ ""; }') as n:
        assert n.request('/x?value=' + 'a' * 100)[::2] == (200, b'[]')
    assert 'no buffer space in script copy' in (tmp_path / 'error.log').read_text()


@pytest.mark.parametrize('host', ['x%20y', 'x!$&\'()*+,;=y'])
def test_host_header_accepts_percent_and_subdelimiter_bytes(tmp_path, host):
    with Nginx(tmp_path, '''server { listen 127.0.0.1:@PORT@;
      return 200 "$host"; }''') as n:
        assert n.request('/', headers={'Host': host})[::2] == (200, host.encode())


@pytest.mark.parametrize('variable', ['document_root', 'realpath_root', 'request_filename'])
def test_ssi_reports_nonindexed_variable_script_failure(tmp_path, variable):
    page = ('A<!--# echo var="' + variable + '" -->B').encode()
    with origin(lambda *a: response(page, headers=[('Content-Type', 'text/html')])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          location ~ ^/(x)$ {{ root "@ROOT@/$1$mapped";
            ssi on; proxy_pass http://127.0.0.1:{up}; }}
        }}''', http='map $arg_value $mapped { ~^(.*)$ ""; }') as n:
            assert n.request('/x?value=' + 'a' * 100)[::2] == (
                200, b'A[an error occurred while processing the directive]B')
        assert len(records) == 1
    assert 'no buffer space in script copy' in (tmp_path / 'error.log').read_text()


def test_nonindexed_realpath_failure_respects_emergency_log_threshold(tmp_path):
    (tmp_path / 'page.shtml').write_text('A<!--# echo var="realpath_root" -->B')
    with origin(lambda *a: response((tmp_path / 'page.shtml').read_bytes(),
                                  headers=[('Content-Type', 'text/html')])) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          root @ROOT@/missing; error_log @ROOT@/silent.log emerg;
          location / {{ ssi on; proxy_pass http://127.0.0.1:{up}; }}
        }}''') as n:
            assert n.request('/')[::2] == (200, b'A[an error occurred while processing the directive]B')
        assert len(records) == 1
    assert (tmp_path / 'silent.log').read_bytes() == b''


@pytest.mark.parametrize('operator,expected', [('-e', b'no'), ('!-e', b'yes')])
def test_file_predicate_failure_respects_emergency_log_threshold(tmp_path, operator, expected):
    (tmp_path / 'loop').symlink_to('loop')
    with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
      root @ROOT@; disable_symlinks on; error_log @ROOT@/silent.log emerg;
      if ({operator} $request_filename) {{ return 200 yes; }}
      return 200 no;
    }}''') as n:
        assert n.request('/loop')[::2] == (200, expected)
    assert (tmp_path / 'silent.log').read_bytes() == b''
