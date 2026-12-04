"""Public-interface parser regressions using ordinary HTTP traffic."""

import pytest

from test_r1_h2 import H2
from test_r1_http import Nginx
from test_r1_upstream import origin


@pytest.mark.parametrize("query,expected", [
    ("q=one", b"one"),
    ("Q=two&other=three", b"two"),
    ("other=one&q=two", b"two"),
    ("other=one", b""),
    ("extraq=one&quiet=two", b""),
    ("q", b""),
])
def test_query_argument_lookup(tmp_path, query, expected):
    with Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@;
      return 200 "value=[$arg_q]";
    }''') as nginx:
        assert nginx.request("/?" + query)[::2] == (
            200, b"value=[" + expected + b"]")


@pytest.mark.parametrize("protocol", ["http1", "http2"])
@pytest.mark.parametrize("target,expected", [
    ("/docs/guide.txt?lang=en", b"/docs/guide.txt|lang=en"),
    ("/docs/%67uide.txt?lang=en", b"/docs/guide.txt|lang=en"),
    ("/docs/./guide.txt?lang=en", b"/docs/guide.txt|lang=en"),
])
def test_normal_paths_across_http_versions(tmp_path, protocol, target, expected):
    with Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@;
      http2 on;
      return 200 "$uri|$args";
    }''') as nginx:
        if protocol == "http1":
            assert nginx.request(target)[::2] == (200, expected)
        else:
            client = H2(nginx)
            try:
                headers, body = client.request(path=target)
                assert (headers[":status"], body) == ("200", expected)
            finally:
                client.close()


def test_ssi_include_with_percent_encoded_filename(tmp_path):
    (tmp_path / "page.shtml").write_text(
        'before[<!--# include virtual="/%70iece.txt?caption=hello" -->]after')
    (tmp_path / "piece.txt").write_text("included")
    with Nginx(tmp_path, '''server {
      listen 127.0.0.1:@PORT@;
      root @ROOT@;
      location = /page.shtml { ssi on; default_type text/html; }
    }''') as nginx:
        status, headers, body = nginx.request("/page.shtml")
        assert (status, body) == (200, b"before[included]after")
        assert headers["content-type"].startswith("text/html")


def test_chunked_request_and_upstream_response(tmp_path):
    reply = (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n"
             b"Content-Type: text/plain\r\nConnection: close\r\n\r\n"
             b"5\r\nhello\r\n6\r\n world\r\n0\r\n\r\n")
    with origin(lambda *args: reply) as (upstream_port, records):
        with Nginx(tmp_path, f'''server {{
          listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{upstream_port}; }}
        }}''') as nginx:
            status, headers, body = nginx.raw(
                b"POST /echo HTTP/1.1\r\nHost: localhost\r\n"
                b"Connection: close\r\nTransfer-Encoding: chunked\r\n\r\n"
                b"3\r\none\r\n3\r\ntwo\r\n0\r\n\r\n")
            assert (status, body) == (200, b"hello world")
            assert headers["content-type"] == "text/plain"
        assert len(records) == 1
        assert records[0][0:2] == ("POST", "/echo")
        assert records[0][3] == b"onetwo"


def test_empty_upstream_internal_redirect_returns_not_found(tmp_path):
    reply = (b"HTTP/1.1 200 OK\r\nX-Accel-Redirect:\r\n"
             b"Content-Length: 6\r\nConnection: close\r\n\r\norigin")
    with origin(lambda *args: reply) as (upstream_port, records):
        with Nginx(tmp_path, f'''server {{
          listen 127.0.0.1:@PORT@;
          location / {{ proxy_pass http://127.0.0.1:{upstream_port}; }}
        }}''') as nginx:
            status, _, body = nginx.request("/document")
            assert status == 404
            assert b"<title>404 Not Found</title>" in body
        assert len(records) == 1
    assert 'unsafe URI "" was detected' in (tmp_path / "error.log").read_text()
