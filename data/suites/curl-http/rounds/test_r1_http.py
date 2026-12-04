import contextlib
import gzip
import json
import socket
import ssl
import subprocess
import threading

import pytest


def response(body=b"ok", status="200 OK", headers=()):
    return (f"HTTP/1.1 {status}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n".encode()
            + b"".join((h + "\r\n").encode() for h in headers) + b"\r\n" + body)


@contextlib.contextmanager
def server(replies, tls=None, expect=True):
    """A real loopback HTTP peer, including raw malformed response support."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(16)
    listener.settimeout(0.2)
    port = listener.getsockname()[1]
    requests, errors = [], []
    stopped = threading.Event()

    def serve():
        index = 0
        while not stopped.is_set() and index < len(replies):
            try:
                conn, _ = listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                conn.settimeout(5)
                if tls:
                    conn = tls.wrap_socket(conn, server_side=True)
                with conn:
                    f = conn.makefile("rb")
                    line = f.readline().decode("latin1").rstrip("\r\n")
                    if not line:
                        continue
                    headers = []
                    while True:
                        h = f.readline()
                        if h in (b"\r\n", b"\n", b""):
                            break
                        headers.append(h.decode("latin1").rstrip("\r\n"))
                    hd = {}
                    for h in headers:
                        k, v = h.split(":", 1)
                        hd.setdefault(k.lower(), []).append(v.strip())
                    reply = replies[index]
                    early = isinstance(reply, tuple)
                    if hd.get("expect") == ["100-continue"] and not early:
                        conn.sendall(b"HTTP/1.1 100 Continue\r\nX-Interim: yes\r\n\r\n")
                    body = b""
                    trailers = []
                    if not early:
                        if "chunked" in ",".join(hd.get("transfer-encoding", [])):
                            while True:
                                n = int(f.readline().split(b";", 1)[0], 16)
                                if not n:
                                    while True:
                                        t = f.readline()
                                        if t in (b"\r\n", b"\n", b""):
                                            break
                                        trailers.append(t)
                                    break
                                body += f.read(n)
                                assert f.read(2) == b"\r\n"
                        elif "content-length" in hd:
                            body = f.read(int(hd["content-length"][0]))
                    req = {"line": line, "headers": hd, "raw_headers": headers,
                           "body": body, "trailers": trailers}
                    requests.append(req)
                    index += 1
                    if early:
                        reply = reply[0]
                    if callable(reply):
                        reply = reply(req)
                    conn.sendall(reply)
                    f.close()
            except (BrokenPipeError, ConnectionResetError, ssl.SSLError):
                pass
            except Exception as exc:
                errors.append(exc)
        
    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield f"{'https' if tls else 'http'}://127.0.0.1:{port}", requests
    finally:
        stopped.set()
        listener.close()
        thread.join(6)
        assert not thread.is_alive()
        assert not errors, errors
        if expect:
            assert len(requests) == len(replies), requests


def cli(run_cli, *args, **kwargs):
    return run_cli("-q", "--noproxy", "*", "--connect-timeout", "3", "--max-time", "8",
                   "-sS", *args, **kwargs)


@pytest.fixture
def tls_context(tmp_path):
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-keyout", str(key), "-out", str(cert), "-days", "2",
                    "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost"],
                   check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    return ctx, cert


@pytest.mark.parametrize("path,options,target", [
    ("/a/./b/../c?x=1#frag", [], "/a/c?x=1"),
    ("/a/./b/../c", ["--path-as-is"], "/a/./b/../c"),
    ("", [], "/"),
    ("?q=hello%20world", [], "/?q=hello%20world"),
    ("/a%2fb/%7e", [], "/a%2Fb/%7E"),
    ("/../..//x", [], "//x"),
    ("/a;b?x#ignored", [], "/a;b?x"),
    ("/literal[1]{x}", ["-g"], "/literal[1]{x}"),
    ("/base?old=yes", ["--url-query", "name=hello world", "--url-query", "+raw=a/b"],
     "/base?old=yes&name=hello+world&raw=a/b"),
    ("/", ["--request-target", "*", "-X", "OPTIONS"], "*"),
    ("/", ["--request-target", "/alternate?x=2"], "/alternate?x=2"),
])
def test_url_targets(run_cli, path, options, target):
    with server([response()]) as (url, req):
        r = cli(run_cli, *options, url + path)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    method = "OPTIONS" if "OPTIONS" in options else "GET"
    assert req[0]["line"] == f"{method} {target} HTTP/1.1"


@pytest.mark.parametrize("url,message", [
    ("http://", "No host present"),
    ("http://host:65536/", "Port number was not a decimal number between 0 and 65535"),
    ("http://host:abc/", "Port number was not a decimal number between 0 and 65535"),
    ("http://[xyz]/", "Bad IPv6 address"),
    ("http://[::1", "Bad IPv6 address"),
    ("http://a b/", "Bad hostname"),
    ("http://host/a\nb", "Bad path"),
    ("http://user%00:pass@localhost/", "error extracting credentials from URL"),
])
def test_invalid_urls(run_cli, url, message):
    r = cli(run_cli, "-g", url)
    assert r.exit_code == 3
    assert message in r.stderr
    assert r.stdout == ""


@pytest.mark.parametrize("options,method,body,headers", [
    (["-d", "a=1", "-d", "b=2"], "POST", b"a=1&b=2", {"content-type": ["application/x-www-form-urlencoded"]}),
    (["--data-raw", "@literal"], "POST", b"@literal", {}),
    (["--data-urlencode", "q=space here"], "POST", b"q=space+here", {}),
    (["-G", "-d", "a=1"], "GET", b"", {}),
    (["-X", "PATCH", "-d", "abc"], "PATCH", b"abc", {}),
    (["-T", "-"], "PUT", b"streamed\ndata", {"transfer-encoding": ["chunked"]}),
    (["-T", "-", "-H", "Content-Length: 13"], "PUT", b"streamed\ndata", {"content-length": ["13"]}),
    (["-H", "Accept:", "-H", "X-Empty;", "-H", "X-Test: one", "-H", "X-Test: two"],
     "GET", b"", {"x-empty": [""], "x-test": ["one", "two"]}),
    (["--http1.0", "-H", "Connection: keep-alive"], "GET", b"", {"connection": ["keep-alive"]}),
    (["--compressed"], "GET", b"", {"accept-encoding": ["deflate, gzip"]}),
    (["--tr-encoding"], "GET", b"", {"te": ["gzip"], "connection": ["TE"]}),
    (["-r", "2-5"], "GET", b"", {"range": ["bytes=2-5"]}),
    (["-z", "Wed, 21 Oct 2015 07:28:00 GMT"], "GET", b"", {"if-modified-since": ["Wed, 21 Oct 2015 07:28:00 GMT"]}),
    (["-z", "-Wed, 21 Oct 2015 07:28:00 GMT"], "GET", b"", {"if-unmodified-since": ["Wed, 21 Oct 2015 07:28:00 GMT"]}),
    (["--expect100-timeout", "1", "-H", "Expect: 100-continue", "-d", "abc"], "POST", b"abc", {}),
])
def test_request_building(run_cli, options, method, body, headers):
    with server([response()]) as (url, req):
        r = cli(run_cli, *options, url + "/submit", stdin="streamed\ndata")
    assert r.exit_code == 0, r.stderr
    assert r.stdout == "ok"
    version = "1.0" if "--http1.0" in options else "1.1"
    target = "/submit?a=1" if "-G" in options else "/submit"
    assert req[0]["line"] == f"{method} {target} HTTP/{version}"
    assert req[0]["body"] == body
    for name, value in headers.items():
        assert req[0]["headers"][name] == value
    if "Accept:" in options:
        assert "accept" not in req[0]["headers"]


def test_files_and_multipart(run_cli, tmp_path):
    data = tmp_path / "data.txt"
    data.write_bytes(b"one\r\ntwo\x00end")
    with server([response()] * 4) as (url, req):
        a = cli(run_cli, "-d", "@" + str(data), url)
        b = cli(run_cli, "--data-binary", "@" + str(data), url)
        c = cli(run_cli, "-T", str(data), url + "/uploaded")
        d = cli(run_cli, "-F", "field=value", "-F", f"file=@{data};type=text/plain;filename=custom.txt", url)
    assert [a.exit_code, b.exit_code, c.exit_code, d.exit_code] == [0, 0, 0, 0]
    assert [a.stdout, b.stdout, c.stdout, d.stdout] == ["ok"] * 4
    assert req[0]["body"] == b"onetwoend"
    assert req[1]["body"] == req[2]["body"] == data.read_bytes()
    assert req[2]["line"] == "PUT /uploaded HTTP/1.1"
    boundary = req[3]["headers"]["content-type"][0].split("boundary=")[1].encode()
    assert req[3]["body"] == (b"--" + boundary + b'\r\nContent-Disposition: form-data; name="field"\r\n\r\nvalue\r\n--'
                                + boundary + b'\r\nContent-Disposition: form-data; name="file"; filename="custom.txt"\r\nContent-Type: text/plain\r\n\r\n'
                                + data.read_bytes() + b"\r\n--" + boundary + b"--\r\n")


@pytest.mark.parametrize("payload,options,code,out,message", [
    (b"HTTP/1.0 200 OK\r\n\r\nold", [], 0, "old", ""),
    (b"plain body", ["--http0.9"], 0, "plain body", ""),
    (b"plain body", [], 1, "", "Received HTTP/0.9 when not allowed"),
    (b"", [], 52, "", "Empty reply from server"),
    (b"HTTP/1.2 200 OK\r\n\r\n", [], 1, "", "Unsupported HTTP/1 subversion in response"),
    (b"HTTP/4.0 200 OK\r\n\r\n", [], 1, "", "Unsupported HTTP version in response"),
    (b"HTTP/1.1 200 OK\r\nBad header\r\n\r\n", [], 8, "", "Header without colon"),
    (b"HTTP/1.1 200 OK\r\nX-Nul: a\x00b\r\n\r\n", [], 8, "", "NUL byte in header"),
    (b"HTTP/1.1 200 OK\r\nX-Cr: a\rb\r\n\r\n", [], 8, "", "Carriage return found in header"),
    (b"HTTP/1.1 200 OK\r\nContent-Length: nope\r\n\r\n", [], 8, "", "Invalid Content-Length: value"),
    (b"HTTP/1.1 200 OK\r\nContent-Length: -1\r\n\r\n", [], 8, "", "Invalid Content-Length: value"),
    (b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nab", [], 18, "ab", "end of response with 3 bytes missing"),
    (response(b"large"), ["--max-filesize", "3"], 63, "", "Maximum file size exceeded"),
    (response(b"error", "404 Not Found"), ["-f"], 22, "", "The requested URL returned error: 404"),
    (response(b"error", "404 Not Found"), ["--fail-with-body"], 22, "error", "The requested URL returned error: 404"),
    (response(b"", "204 No Content"), [], 0, "", ""),
    (response(b"", "304 Not Modified"), [], 0, "", ""),
    (b"HTTP/1.1 103 Early Hints\r\nLink: </a>\r\n\r\n" + response(), [], 0, "ok", ""),
    (b"HTTP/1.1 100 Continue\r\n\r\n" + response(), [], 0, "ok", ""),
    (response(b"body", headers=["Content-Type: text/plain", "Last-Modified: Wed, 21 Oct 2015 07:28:00 GMT"]),
     ["-z", "Wed, 21 Oct 2020 07:28:00 GMT"], 0, "", ""),
    (response(b"body", headers=["Last-Modified: Wed, 21 Oct 2020 07:28:00 GMT"]),
     ["-z", "-Wed, 21 Oct 2015 07:28:00 GMT"], 0, "", ""),
])
def test_response_parser(run_cli, payload, options, code, out, message):
    with server([payload]) as (url, _):
        r = cli(run_cli, *options, url)
    assert r.exit_code == code, r.stderr
    assert r.stdout == out
    if message:
        assert message in r.stderr
    else:
        assert r.stderr == ""


@pytest.mark.parametrize("chunk,options,out,code,message", [
    (b"3\r\nabc\r\n2;ext=yes\r\nde\r\n0\r\nX-Trail: done\r\nOther: two\r\n\r\n", [], "abcde", 0, ""),
    (b"3\nabc\n0\nX-Trail: done\n\n", [], "abc", 0, ""),
    (b"0\r\n\r\nextra", [], "", 0, ""),
    (b"3\r\nabc\r\n0\r\n\r\n", ["--raw"], "3\nabc\n0\n\n", 0, ""),
    (b"Z\r\n", [], "", 56, "chunk hex-length char not a hex digit: 0x5a"),
    (b"1" * 18 + b"\r\n", [], "", 56, "chunk hex-length longer than 17"),
    (b"ffffffffffffffff\r\n", [], "", 56, "invalid chunk size: 'ffffffffffffffff'"),
    (b"1\r\naX", [], "a", 56, "Malformed encoding found"),
    (b"0\r\nX-Trail: yes\rX", [], "", 56, "Malformed encoding found"),
    (b"0\r\n\rX", [], "", 56, "Malformed encoding found"),
    (b"0\r\nBadTrailer\r\n\r\n", [], "", 8, "Header without colon"),
    (b"5\r\nab", [], "ab", 18, "transfer closed with outstanding read data remaining"),
])
def test_chunked(run_cli, chunk, options, out, code, message):
    payload = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n" + chunk
    with server([payload]) as (url, _):
        r = cli(run_cli, *options, url)
    assert r.exit_code == code, r.stderr
    assert r.stdout == out
    if message:
        assert message in r.stderr
    else:
        assert r.stderr == ""


def test_header_api(run_cli):
    raw = (b"HTTP/1.1 103 Early Hints\r\nX-Early: ignored\r\n\r\n"
           b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n"
           b"X-Multi: first\r\nx-multi: second\r\nX-Fold: one\r\n\t two \r\nX-Empty:\r\n"
           b"X-Quote: a\"b\\c\r\n\r\n0\r\nX-Trailer: end\r\n\r\n")
    with server([raw]) as (url, _):
        r = cli(run_cli, "-w", "%header{x-multi}|%header{missing}|%header{x-fold}|%header{x-trailer}\n%{header_json}", url)
    assert r.exit_code == 0, r.stderr
    first, encoded = r.stdout.split("\n", 1)
    assert first == "first||one two|"
    assert json.loads(encoded) == {"transfer-encoding": ["chunked"], "connection": ["close"],
                                  "x-multi": ["first", "second"], "x-fold": ["one two"],
                                  "x-empty": [""], "x-quote": ['a"b\\c']}


def test_compressed_and_head(run_cli):
    raw = response(gzip.compress(b"decoded", mtime=0), headers=["Content-Encoding: gzip"])
    with server([raw, response(b"", headers=["X-Head: yes"])]) as (url, req):
        a = cli(run_cli, "--compressed", url)
        b = cli(run_cli, "-I", url)
    assert (a.exit_code, a.stdout, a.stderr) == (0, "decoded", "")
    assert (b.exit_code, b.stdout, b.stderr) == (0, response(b"", headers=["X-Head: yes"]).decode().replace("\r\n", "\n"), "")
    assert req[1]["line"] == "HEAD / HTTP/1.1"
