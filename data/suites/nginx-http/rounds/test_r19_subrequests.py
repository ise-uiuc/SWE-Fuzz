import concurrent.futures
import threading

import pytest

from test_r1_http import Nginx
from test_r1_upstream import origin, response
from test_r4_disconnects import wait_log


@pytest.mark.parametrize('second_status', [200, 204, 404])
@pytest.mark.parametrize('wait', ['yes', 'no'])
def test_ssi_subrequest_completes_behind_an_active_subrequest(tmp_path, second_status, wait):
    entered = threading.Event()
    release = threading.Event()
    directive = 'return 204;' if second_status == 204 else f'return {second_status} second;'
    (tmp_path / 'page.shtml').write_text(
        'start[<!--# include virtual="/first" -->]['
        f'<!--# include virtual="/second" wait="{wait}" -->]end')

    def held(*args):
        entered.set()
        assert release.wait(10)
        return response(b'first')

    with origin(held) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          root @ROOT@; log_subrequest on; access_log @ROOT@/requests.log outcome;
          location = /page.shtml {{ ssi on; default_type text/html; }}
          location = /first {{ proxy_pass http://127.0.0.1:{up}; }}
          location = /second {{ rewrite_log on; rewrite ^ /second;
            {directive} }}
        }}''', http="log_format outcome '$uri|$status';") as n:
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                page = pool.submit(n.request, '/page.shtml')
                try:
                    assert entered.wait(5)
                    wait_log(tmp_path / 'error.log', 'rewritten data: "/second"')
                finally:
                    release.set()
                assert page.result(timeout=5)[::2] == (
                    200, b'start[first][' + (b'' if second_status == 204 else b'second') + b']end')
        assert [r[1] for r in records] == ['/first']
    assert sorted((tmp_path / 'requests.log').read_text().splitlines()) == [
        '/first|200', '/page.shtml|200', f'/second|{second_status}']


@pytest.mark.parametrize('status', [200, 204, 404])
def test_ssi_captured_response_finishes_before_active_include(tmp_path, status):
    entered = threading.Event()
    release = threading.Event()
    directive = 'return 204;' if status == 204 else f'return {status} second;'
    (tmp_path / 'page.shtml').write_text(
        'start[<!--# include virtual="/first" -->]['
        '<!--# include virtual="/second" set="captured" -->'
        '<!--# echo var="captured" encoding="none" -->]end')

    def held(*args):
        entered.set()
        assert release.wait(10)
        return response(b'first')

    with origin(held) as (up, records):
        with Nginx(tmp_path, f'''server {{ listen 127.0.0.1:@PORT@;
          root @ROOT@; log_subrequest on; access_log @ROOT@/requests.log outcome;
          location = /page.shtml {{ ssi on; default_type text/html; }}
          location = /first {{ proxy_pass http://127.0.0.1:{up}; }}
          location = /second {{ rewrite_log on; rewrite ^ /second;
            {directive} }}
          location = /barrier {{ access_log off; return 200 barrier; }}
        }}''', http="log_format outcome '$uri|$status';") as n:
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                page = pool.submit(n.request, '/page.shtml')
                try:
                    assert entered.wait(5)
                    wait_log(tmp_path / 'error.log', 'rewritten data: "/second"')
                    assert n.request('/barrier')[::2] == (200, b'barrier')
                finally:
                    release.set()
                assert page.result(timeout=5)[::2] == (
                    200, b'start[first][' + (b'second' if status == 200 else b'') + b']end')
        assert [r[1] for r in records] == ['/first']
    assert sorted((tmp_path / 'requests.log').read_text().splitlines()) == [
        '/first|200', '/page.shtml|200', f'/second|{status}']
