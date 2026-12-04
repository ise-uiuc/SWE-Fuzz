import pytest

from test_r1_http import cli, response, server


@pytest.mark.parametrize("count,code", [(4999, 0), (5000, 100)])
def test_response_header_count_boundary(run_cli, count, code):
    raw = (b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n"
           + b"X: v\r\n" * count + b"\r\n")
    with server([raw]) as (url, _):
        r = cli(run_cli, url)
    assert (r.exit_code, r.stdout) == (code, ""), r.stderr
    if code:
        assert "Too many response headers, 5000 is max" in r.stderr
    else:
        assert r.stderr == ""


@pytest.mark.parametrize("raw_mode", [False, True])
def test_total_trailer_size_limit(run_cli, raw_mode):
    initial = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n"
    trailer = b"X: " + b"a" * 1000 + b"\r\n"
    body = b"0\r\n" + trailer * 310 + b"\r\n"
    with server([initial + body]) as (url, _):
        r = cli(run_cli, *(["--raw"] if raw_mode else []), url)
    if raw_mode:
        assert (r.exit_code, r.stdout, r.stderr) == (0, body.decode().replace("\r\n", "\n"), "")
    else:
        assert (r.exit_code, r.stdout) == (56, "")
        size = len(initial) + 306 * len(trailer)
        assert r.stderr == f"curl: (56) Too large response headers: {size} > 307200\n"


@pytest.mark.parametrize("auth", ["--digest", "--anyauth"])
@pytest.mark.parametrize("upload", [False, True])
def test_auth_without_challenge_sends_body(run_cli, auth, upload):
    options = ["-T", "-"] if upload else ["--data-binary", "@-"]
    probe = auth == "--digest"
    replies = ([response(b"")] if probe else []) + [response(b"accepted")]
    with server(replies) as (url, req):
        r = cli(run_cli, auth, "-u", "alice:secret", *options, url, stdin="payload")
    assert (r.exit_code, r.stdout, r.stderr) == (0, "accepted", "")
    method = "PUT" if upload else "POST"
    assert [q["line"] for q in req] == [f"{method} / HTTP/1.1"] * len(replies)
    assert [q["body"] for q in req] == ([b""] if probe else []) + [b"payload"]
    assert all("authorization" not in q["headers"] for q in req)


@pytest.mark.parametrize("location,target", [
    (b"/high\xff?x=\x80", "/high%FF?x=%80"),
    (b"/tab\tpath?tab=\t", "/tab%09path?tab="),
    (b"/control\x01path", "/control%01path"),
    (b"/del\x7f", "/del%7F"),
])
def test_redirect_percent_encodes_bytes(run_cli, location, target):
    raw = (b"HTTP/1.1 302 Found\r\nContent-Length: 0\r\nConnection: close\r\nLocation: "
           + location + b"\r\n\r\n")
    with server([raw, response()]) as (url, req):
        r = cli(run_cli, "-L", "-g", url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    assert req[1]["line"] == f"GET {target} HTTP/1.1"
