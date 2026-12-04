from urllib.parse import quote

import pytest

from test_r1_http import cli, response, server


@pytest.mark.parametrize("prefix", ["file:", "file://", "file://localhost", "file://LOCALHOST", "file://127.0.0.1", "file:///"])
@pytest.mark.parametrize("suffix", ["", "?query=yes#fragment", "#fragment"])
def test_file_url_parsing(run_cli, tmp_path, prefix, suffix):
    data = tmp_path / "space name.txt"
    data.write_text("local contents")
    url = prefix + quote(str(data)) + suffix
    r = cli(run_cli, "-g", url, "-w", "|%{url.scheme}|%{url.path}|%{url.query}|%{url.fragment}")
    assert r.exit_code == 0, r.stderr
    q = "query=yes" if suffix.startswith("?") else ""
    frag = "fragment" if suffix else ""
    path = quote(str(data))
    if prefix == "file:///":
        path = "/" + path
    assert r.stdout == f"local contents|file|{path}|{q}|{frag}"
    assert r.stderr == ""


@pytest.mark.parametrize("url", ["file:/", "file://", "file:relative", "file://remote.test/path", "file:/c:/path",
                                  "file://c:/path", "file:/C|/path", "file://localhost", "file://127.0.0.2/path"])
def test_invalid_file_urls(run_cli, url):
    r = cli(run_cli, "-g", url)
    assert r.exit_code == 3
    assert r.stdout == ""
    assert ("Port number was not a decimal number between 0 and 65535" if url == "file:relative" else "URL rejected: Bad file:// URL") in r.stderr


@pytest.mark.parametrize("host", ["127.1", "2130706433", "0x7f000001", "0177.0.0.1", "0x7f.1", "127.0.1", "%31%32%37.0.0.1"])
def test_ipv4_normalization(run_cli, host):
    with server([response()]) as (url, req):
        port = url.rsplit(":", 1)[1]
        r = cli(run_cli, "-g", f"http://{host}:{port}/", "-w", "|%{url.host}|%{urle.host}")
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok|127.0.0.1|127.0.0.1", "")
    assert req[0]["headers"]["host"] == [f"127.0.0.1:{port}"]


@pytest.mark.parametrize("host", ["127.0.0.1", "LOCALHOST", "localhost."])
@pytest.mark.parametrize("scheme", ["http://", "HTTP://", "http:/", "http:///", ""])
def test_url_scheme_and_credentials(run_cli, host, scheme):
    with server([response()]) as (url, req):
        port = url.rsplit(":", 1)[1]
        target = f"{scheme}alice:p%40ss@{host}:0{port}/a/../b?x=%aa#f%bb"
        r = cli(run_cli, "-g", target, "-w", "|%{url.scheme}|%{url.user}|%{url.password}|%{url.host}|%{url.port}|%{url.path}|%{url.query}|%{url.fragment}|%{url.options}|%{url.zoneid}")
    assert r.exit_code == 0, r.stderr
    assert r.stdout == f"ok|http|alice|p%40ss|{host}|{port}|/b|x=%aa|f%bb||"
    assert req[0]["headers"]["authorization"] == ["Basic YWxpY2U6cEBzcw=="]


@pytest.mark.parametrize("path,target", [
    ("/a/%2e/b/%2e%2e/c", "/a/c"),
    ("/a/.%2e/c", "/c"),
    ("/a/%2e./c", "/c"),
    ("/a/..", "/"), ("/a/.", "/a/"),
    ("//a///b/../c", "//a///c"),
    ("/a%zz/%/%%2f", "/a%zz/%/%%2F"),
    ("/é?value=ÿ#frägment", "/%C3%A9?value=Ã¿"),
    ("/?", "/?"), ("/#", "/"),
])
def test_url_path_edge_cases(run_cli, path, target):
    with server([response()]) as (url, req):
        r = cli(run_cli, "-g", url + path)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    assert req[0]["line"] == f"GET {target} HTTP/1.1"


@pytest.mark.parametrize("location,target", [
    ("?new=yes", "/dir/start?new=yes"),
    ("#new", "/dir/start?old=yes"),
    ("next", "/dir/next"),
    ("./next/../end", "/dir/end"),
    ("../../end", "/end"),
    ("/absolute%aa?q=%bb", "/absolute%AA?q=%BB"),
    ("/a b?x=c d", "/a%20b?x=c+d"),
    ("/latin\xe9?x=\xff", "/latin%E9?x=%FF"),
])
def test_relative_redirect_urls(run_cli, location, target):
    # Raw header bytes exercise redirect URL encoding independently of argv.
    first = ("HTTP/1.1 302 Found\r\nContent-Length: 0\r\nConnection: close\r\nLocation: " + location + "\r\n\r\n").encode("latin1")
    with server([first, response()]) as (url, req):
        r = cli(run_cli, "-L", url + "/dir/start?old=yes#old")
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    assert req[1]["line"] == f"GET {target} HTTP/1.1"


def test_protocol_relative_redirect_and_empty_location(run_cli):
    with server([response()]) as (dest, req2):
        with server([response(b"", "302 Found", ["Location: " + dest[5:] + "/end"])]) as (url, _):
            r = cli(run_cli, "-L", url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    assert req2[0]["line"] == "GET /end HTTP/1.1"
    with server([response(b"stop", "302 Found", ["Location:"])]) as (url, _):
        r = cli(run_cli, "-L", url, "-w", "|%{num_redirects}")
    assert (r.exit_code, r.stdout, r.stderr) == (0, "stop|0", "")


@pytest.mark.parametrize("length,extra,options,code,out,message", [
    ("2, 2", [], [], 0, "ab", ""),
    ("2", ["Content-Length: 2"], [], 0, "ab", ""),
    ("2, 3", [], [], 8, "", "Invalid Content-Length: value"),
    ("2", ["Content-Length: 3"], [], 8, "", "Invalid Content-Length: value"),
    ("2x", [], [], 8, "", "Invalid Content-Length: value"),
    ("2,", [], [], 8, "", "Invalid Content-Length: value"),
    ("999999999999999999999999999999", [], [], 0, "ab", ""),
    ("999999999999999999999999999999", [], ["--max-filesize", "100"], 63, "", "Maximum file size exceeded"),
    ("1", [], ["--ignore-content-length"], 0, "ab", ""),
    ("0", ["Content-Type:", "Content-Type: text/plain", "Content-Type: text/html"],
     ["-w", "%{content_type}"], 0, "text/html", ""),
])
def test_content_length_and_type(run_cli, length, extra, options, code, out, message):
    raw = ("HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: " + length + "\r\n" +
           "".join(h + "\r\n" for h in extra) + "\r\n").encode() + b"ab"
    with server([raw]) as (url, _):
        r = cli(run_cli, *options, url)
    assert r.exit_code == code, r.stderr
    assert r.stdout == out
    if message:
        assert message in r.stderr
    else:
        assert r.stderr == ""


@pytest.mark.parametrize("status,range_header,body,offset,code,out,message", [
    ("206 Partial Content", "bytes 2-4/5", b"cde", 2, 0, "cde", ""),
    ("206 Partial Content", "bytes: 2-4/5", b"cde", 2, 0, "cde", ""),
    ("206 Partial Content", "2-4/5", b"cde", 2, 0, "cde", ""),
    ("200 OK", None, b"ab", 2, 0, "", ""),
    ("200 OK", None, b"abcde", 2, 33, "", "HTTP server does not seem to support byte ranges. Cannot resume."),
    ("200 OK", "bytes */5", b"abcde", 2, 0, "abcde", ""),
    ("206 Partial Content", "bytes 3-4/5", b"de", 1, 33, "", "HTTP server does not seem to support byte ranges. Cannot resume."),
    ("416 Range Not Satisfiable", "bytes */2", b"", 2, 0, "", ""),
])
def test_resume_download(run_cli, status, range_header, body, offset, code, out, message):
    headers = ["Content-Range: " + range_header] if range_header else []
    with server([response(body, status, headers)]) as (url, req):
        r = cli(run_cli, "-C", str(offset), url)
    assert r.exit_code == code, r.stderr
    assert r.stdout == out
    assert req[0]["headers"]["range"] == [f"bytes={offset}-"]
    if message:
        assert message in r.stderr
    else:
        assert r.stderr == ""


def test_resume_local_output(run_cli, tmp_path):
    output = tmp_path / "download"
    output.write_text("ab")
    with server([response(b"cde", "206 Partial Content", ["Content-Range: bytes 2-4/5"])]) as (url, req):
        r = cli(run_cli, "-C", "-", "-o", str(output), url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "", "")
    assert req[0]["headers"]["range"] == ["bytes=2-"]
    assert output.read_text() == "abcde"


def test_chunked_upload_http10_rejected(run_cli):
    with server([], expect=False) as (url, _):
        r = cli(run_cli, "--http1.0", "-T", "-", url, stdin="abc")
    assert r.exit_code == 25
    assert r.stdout == ""
    assert "Chunky upload is not supported by HTTP 1.0" in r.stderr


def test_post_resume_rejected(run_cli):
    with server([], expect=False) as (url, _):
        r = cli(run_cli, "-d", "abc", "-C", "1", url)
    assert r.exit_code == 43
    assert r.stdout == ""
    assert "HTTP upload cannot be resumed" in r.stderr


@pytest.mark.parametrize("line,options,code,message", [
    ("HTTP/1.1 099 Invalid", [], 1, "Unsupported response code in HTTP response"),
    ("HTTP/1.1 600 Invalid", [], 0, ""),
    ("HTTP/2 200 OK", [], 1, "Unsupported HTTP version (2.0) in response"),
    ("HTTP/3 200 OK", [], 1, "Unsupported HTTP version (3.0) in response"),
    ("HTTP/1.1 20 OK", [], 1, "Unsupported HTTP/1 subversion in response"),
    ("HTTP/1.0 101 Switching Protocols", ["--http1.0"], 8, "server sent 101 response while not talking HTTP/1.1"),
])
def test_response_status_errors(run_cli, line, options, code, message):
    with server([(line + "\r\nConnection: close\r\n\r\n").encode()]) as (url, _):
        r = cli(run_cli, *options, url)
    assert r.exit_code == code, r.stderr
    assert r.stdout == ""
    assert message in r.stderr


def test_expect417_retries_with_custom_expect(run_cli):
    early = b"HTTP/1.1 417 Expectation Failed\r\nContent-Length: 0\r\n\r\n"
    with server([(early,), response()]) as (url, req):
        r = cli(run_cli, "-H", "Expect: 100-continue", "-d", "payload", url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    assert req[0]["headers"]["expect"] == ["100-continue"]
    assert req[0]["body"] == b""
    assert req[1]["headers"]["expect"] == ["100-continue"]
    assert req[1]["body"] == b"payload"


def test_early_error_aborts_upload(run_cli):
    early = b"HTTP/1.1 403 Forbidden\r\nContent-Length: 6\r\n\r\ndenied"
    with server([(early,)]) as (url, req):
        r = cli(run_cli, "-H", "Expect: 100-continue", "-T", "-", url, stdin="upload")
    assert (r.exit_code, r.stdout, r.stderr) == (0, "denied", "")
    assert req[0]["body"] == b""
