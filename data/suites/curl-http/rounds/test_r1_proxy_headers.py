import gzip
import json

import pytest

from test_r1_http import cli, response, server


@pytest.mark.parametrize("url,options,target", [
    ("http://alice:secret@example.test:80/path?q=1#frag", [], "http://example.test/path?q=1"),
    ("http://example.test:8080/path", ["--request-target", "*", "-X", "OPTIONS"], "*"),
    ("ftp://alice:secret@example.test/file", [], "ftp://alice:secret@example.test/file"),
    ("ftp://example.test/file", ["-u", "a b:p@ss%word"], "ftp://a%20b:p%40ss%25word@example.test/file"),
    ("ftp://example.test/file", ["--proxy-user", "proxy:secret", "--proxy-basic"], "ftp://example.test/file"),
    ("ftp://example.test/file", ["--proxy1.0"], "ftp://example.test/file"),
    ("ftp://example.test/file", ["--proxytunnel"], "unused"),
    ("ftp://example.test/file", ["--proxy-header", "X-Proxy: value"], "ftp://example.test/file"),
    ("ftp://example.test/file", ["--proxy-header", "X-Empty;"], "ftp://example.test/file"),
])
def test_forward_proxy_targets(run_cli, url, options, target):
    # --proxy1.0 takes a URL argument; use the local listener as that argument.
    if "--proxytunnel" in options:
        return test_proxy_connect_failure(run_cli)
    with server([response()]) as (proxy, req):
        opts = list(options)
        if "--proxy1.0" in opts:
            opts = ["--proxy1.0", proxy]
        r = cli(run_cli, "--noproxy", "", "--proxy", proxy, *opts, url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    method = "OPTIONS" if "OPTIONS" in options else "GET"
    assert req[0]["line"] == f"{method} {target} HTTP/1.1"
    if "--proxy-user" in options:
        assert req[0]["headers"]["proxy-authorization"] == ["Basic cHJveHk6c2VjcmV0"]
    if "X-Proxy: value" in options:
        assert "x-proxy" not in req[0]["headers"]
    if "X-Empty;" in options:
        assert "x-empty" not in req[0]["headers"]


def test_proxy_connect_failure(run_cli):
    with server([response(b"", "403 Forbidden")]) as (proxy, req):
        r = cli(run_cli, "--noproxy", "", "--proxy", proxy, "--proxytunnel",
                "--proxy-header", "X-Tunnel: yes", "-H", "X-Origin: yes", "http://example.test/path")
    assert r.exit_code == 7
    assert r.stdout == ""
    assert "CONNECT tunnel failed, response 403" in r.stderr
    assert req[0]["line"] == "CONNECT example.test:80 HTTP/1.1"
    assert req[0]["headers"]["x-tunnel"] == ["yes"]
    assert "x-origin" not in req[0]["headers"]


@pytest.mark.parametrize("version,connection", [("1.0", "keep-alive"), ("1.0", "close"), ("1.1", "keep-alive"), ("1.1", "close")])
@pytest.mark.parametrize("proxy", [False, True])
def test_proxy_connection_response(run_cli, version, connection, proxy):
    raw = (f"HTTP/{version} 200 OK\r\nContent-Length: 2\r\nProxy-Connection: {connection}\r\n"
           "Connection: keep-alive\r\nPersistent-Auth: false\r\n\r\nok").encode()
    with server([raw]) as (url, _):
        opts = ["--noproxy", "", "--proxy", url] if proxy else []
        target = "http://example.test/" if proxy else url
        r = cli(run_cli, *opts, target)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")


@pytest.mark.parametrize("te,body,options,out", [
    ("gzip", gzip.compress(b"decoded", mtime=0), [], "decoded"),
    ("gzip", gzip.compress(b"decoded", mtime=0), ["--tr-encoding"], "decoded"),
    ("identity", b"body", [], "body"),
    ("chunked", b"0\r\n\r\n", ["-I"], None),
])
def test_transfer_encoding_and_trailer_header(run_cli, te, body, options, out):
    raw = f"HTTP/1.1 200 OK\r\nTransfer-Encoding: {te}\r\nContent-Length: 1\r\nTrailer: X-End\r\n\r\n".encode() + body
    with server([raw]) as (url, _):
        r = cli(run_cli, *options, url)
    if te == "gzip" and not options:
        assert (r.exit_code, r.stdout, r.stderr) == (61, "", "curl: (61) Unsolicited Transfer-Encoding (gzip) found\n")
        return
    assert r.exit_code == 0, r.stderr
    if out is None:
        assert r.stdout == raw.split(b"\r\n\r\n")[0].decode().replace("\r\n", "\n") + "\n\n"
    else:
        assert r.stdout == out
    assert r.stderr == ""


@pytest.mark.parametrize("status", [200, 401, 407])
def test_non_auth_headers_and_fail(run_cli, status):
    with server([response(b"", f"{status} Result", ['WWW-Authenticate: Basic realm="a"',
                                                  'Proxy-Authenticate: Basic realm="b"'])]) as (url, _):
        r = cli(run_cli, "-f", url)
    assert r.exit_code == (0 if status == 200 else 22)
    assert r.stdout == ""
    assert r.stderr == ("" if status == 200 else f"curl: (22) The requested URL returned error: {status}\n")


def test_header_api_all_requests_and_values(run_cli):
    first = response(b"", "302 Found", ["Location: /final", "X-Multi: one", "X-Multi: two", "X-Only-First: first"])
    last = response(b"", headers=["X-Multi: three", "X-Multi: four", "A: short", "AA: longer", "AB: other"])
    with server([first, last]) as (url, _):
        r = cli(run_cli, "-L", "-w", "%header{x-multi:all:|}\n%header{x-only-first:all:,}\n%header{missing:all:,}\n%{header_json}", url)
    assert (r.exit_code, r.stderr) == (0, "")
    a, b, c, d = r.stdout.split("\n", 3)
    assert (a, b, c) == ("one|two|three|four", "first", "")
    assert json.loads(d) == {"content-length": ["0"], "connection": ["close"], "x-multi": ["three", "four"],
                            "a": ["short"], "aa": ["longer"], "ab": ["other"]}


def test_no_headers_writeout(run_cli, tmp_path):
    data = tmp_path / "file"
    data.write_text("data")
    r = cli(run_cli, data.as_uri(), "-w", "|%header{missing}|%header{missing:all:,}|%{header_json}")
    assert (r.exit_code, r.stdout, r.stderr) == (0, "data|||{\n}", "")


@pytest.mark.parametrize("chunk,code,message", [
    (b"0\r\nX: " + b"a" * 4096, 100, "Out of memory in chunked-encoding"),
    (b"0\r\nX: a\x00b\r\n\r\n", 8, "NUL byte in header"),
    (b"0\r\nX: a\rb\r\n\r\n", 56, "Malformed encoding found"),
    (b"0\r\nX: v\r\n" * 1 + b"Y: " + b"b" * 4000 + b"\r\n\r\n", 0, ""),
])
def test_trailer_limits_and_invalid_bytes(run_cli, chunk, code, message):
    raw = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n" + chunk
    with server([raw]) as (url, _):
        r = cli(run_cli, url)
    assert r.exit_code == code, r.stderr
    assert r.stdout == ""
    if message:
        assert message in r.stderr
    else:
        assert r.stderr == ""


def test_chunked_write_error(run_cli, tmp_path):
    raw = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n0\r\n\r\n"
    with server([raw]) as (url, _):
        r = cli(run_cli, "-o", str(tmp_path), url)
    assert r.exit_code == 23
    assert r.stdout == ""
    assert "client returned ERROR on write" in r.stderr


def test_total_header_limit(run_cli):
    raw = b"HTTP/1.1 200 OK\r\n" + (b"X: " + b"a" * 1000 + b"\r\n") * 310 + b"\r\n"
    with server([raw]) as (url, _):
        r = cli(run_cli, url)
    assert r.exit_code == 56
    assert r.stdout == ""
    assert "Too large response headers:" in r.stderr


@pytest.mark.parametrize("condition,modified,expected", [
    ("Wed, 21 Oct 2015 07:28:00 GMT", "Wed, 21 Oct 2020 07:28:00 GMT", "body|200"),
    ("-Wed, 21 Oct 2020 07:28:00 GMT", "Wed, 21 Oct 2015 07:28:00 GMT", "body|200"),
    ("Wed, 21 Oct 2020 07:28:00 GMT", "Wed, 21 Oct 2015 07:28:00 GMT", "|304"),
    ("Wed, 21 Oct 2020 07:28:00 GMT", "invalid", "body|200"),
])
def test_time_condition_results(run_cli, condition, modified, expected):
    with server([response(b"body", headers=["Last-Modified: " + modified])]) as (url, _):
        r = cli(run_cli, "-z", condition, "-w", "|%{response_code}", url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, expected, "")
