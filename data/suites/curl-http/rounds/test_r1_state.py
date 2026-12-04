import contextlib
import hashlib
import json
import socket
import threading

import pytest

from test_r1_http import cli, response, server, tls_context
from test_r1_caches import cookie_rows


def read_request(stream):
    line = stream.readline().decode("latin1").rstrip("\r\n")
    assert line
    headers = {}
    while True:
        h = stream.readline()
        if h in (b"\r\n", b"\n"):
            break
        assert h
        key, value = h.decode("latin1").split(":", 1)
        headers.setdefault(key.lower(), []).append(value.strip())
    return {"line": line, "headers": headers, "body": b""}


def read_body(stream, req):
    if "transfer-encoding" in req["headers"]:
        body = b""
        while True:
            line = stream.readline()
            assert line
            length = int(line, 16)
            if length == 0:
                assert stream.readline() == b"\r\n"
                break
            body += stream.read(length)
            assert stream.read(2) == b"\r\n"
        req["body"] = body
    else:
        req["body"] = stream.read(int(req["headers"].get("content-length", ["0"])[0]))


@contextlib.contextmanager
def peer(handler, tls=None):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(4)
    listener.settimeout(8)
    reqs, errors = [], []
    def serve():
        try:
            conn, _ = listener.accept()
            conn.settimeout(5)
            if tls:
                conn = tls.wrap_socket(conn, server_side=True)
            with conn:
                handler(conn, reqs)
        except Exception as exc:
            errors.append(exc)
    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{listener.getsockname()[1]}", reqs
    finally:
        listener.close()
        thread.join(9)
        assert not thread.is_alive()
        assert not errors, errors


@pytest.mark.parametrize("suppress", [False, True])
def test_https_proxy_tunnel_headers(run_cli, tmp_path, tls_context, suppress):
    ctx, cert = tls_context
    dump = tmp_path / "headers"
    connect_response = b"HTTP/1.1 200 Connection established\r\nX-Tunnel: yes\r\n\r\n"
    final = response(b"secure", headers=["X-Origin: final"])
    def handler(conn, reqs):
        stream = conn.makefile("rb")
        reqs.append(read_request(stream))
        conn.sendall(connect_response)
        stream.close()
        with ctx.wrap_socket(conn, server_side=True) as secured:
            with secured.makefile("rb") as stream:
                reqs.append(read_request(stream))
                secured.sendall(final)
    with peer(handler) as (proxy, req):
        opts = ["--suppress-connect-headers"] if suppress else []
        r = cli(run_cli, "--noproxy", "", "--proxy", proxy, "--cacert", str(cert),
                "--proxy-header", "X-Proxy: yes", "-H", "X-Client: sent", "-D", str(dump), *opts,
                "https://localhost/secure", "-w", "|%header{x-origin}|%header{x-tunnel}")
    assert (r.exit_code, r.stdout, r.stderr) == (0, "secure|final|", "")
    assert req[0]["line"] == "CONNECT localhost:443 HTTP/1.1"
    assert req[0]["headers"]["x-proxy"] == ["yes"]
    assert "x-client" not in req[0]["headers"]
    assert req[1]["line"] == "GET /secure HTTP/1.1"
    assert req[1]["headers"]["host"] == ["localhost"]
    assert req[1]["headers"]["x-client"] == ["sent"]
    assert "x-proxy" not in req[1]["headers"]
    assert dump.read_bytes() == (b"" if suppress else connect_response) + final.split(b"\r\n\r\n")[0] + b"\r\n\r\n"


def test_https_forward_proxy(run_cli, tls_context):
    ctx, cert = tls_context
    def handler(conn, reqs):
        with conn.makefile("rb") as stream:
            reqs.append(read_request(stream))
            conn.sendall(response())
    with peer(handler, tls=ctx) as (proxy, req):
        proxy = proxy.replace("http:", "https:").replace("127.0.0.1", "localhost")
        r = cli(run_cli, "--noproxy", "", "--proxy", proxy, "--proxy-cacert", str(cert),
                "--proxy-header", "X-Proxy: yes", "http://example.test/path")
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    assert req[0]["line"] == "GET http://example.test/path HTTP/1.1"
    assert req[0]["headers"]["x-proxy"] == ["yes"]


def test_reuse_connection_and_header_reset(run_cli):
    def handler(conn, reqs):
        with conn.makefile("rb") as stream:
            reqs.append(read_request(stream))
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\nX-First: one\r\n\r\none")
            reqs.append(read_request(stream))
            conn.sendall(response(b"two", headers=["X-Last: two"]))
    with peer(handler) as (url, req):
        r = cli(run_cli, "-w", "|%{num_connects}|%header{x-first}|%header{x-last}\n", url + "/one", url + "/two")
    assert (r.exit_code, r.stdout, r.stderr) == (0, "one|1|one|\ntwo|0||two\n", "")
    assert [x["line"] for x in req] == ["GET /one HTTP/1.1", "GET /two HTTP/1.1"]


@pytest.mark.parametrize("initial,new,allowed", [("/login", "/login", False), ("/login", "/login/en", False),
                                                 ("/login/xyz", "/login/en", False),
                                                 ("/login", "/loginhelper", False), ("/login", "/other", True)])
def test_cookie_secure_overlay_rejected(run_cli, tmp_path, initial, new, allowed):
    source = tmp_path / "source"
    jar = tmp_path / "jar"
    source.write_text(f"www.example.test\tFALSE\t{initial}\tTRUE\t0\ta\tsecure\n")
    with server([response(headers=[f"Set-Cookie: a=insecure; Path={new}"]), response()]) as (url, req):
        port = url.rsplit(":", 1)[1]
        r = cli(run_cli, "--resolve", f"www.example.test:{port}:127.0.0.1", "-b", str(source), "-c", str(jar),
                url.replace("127.0.0.1", "www.example.test") + new, url.replace("127.0.0.1", "www.example.test") + new)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "okok", "")
    assert "cookie" not in req[0]["headers"]
    assert req[1]["headers"].get("cookie", []) == (["a=insecure"] if allowed else [])
    expected = {f"www.example.test\tFALSE\t{initial}\tTRUE\t0\ta\tsecure"}
    if allowed:
        expected.add(f"www.example.test\tFALSE\t{new}\tFALSE\t0\ta\tinsecure")
    assert set(cookie_rows(jar)) == expected


def test_cookie_live_header_preferred_over_later_file(run_cli, tmp_path):
    source = tmp_path / "source"
    source.write_text("127.0.0.1\tFALSE\t/\tFALSE\t0\ta\tfile\n")
    with server([response(headers=["Set-Cookie: a=live; Path=/"]), response()]) as (url, req):
        r = cli(run_cli, "-b", "", url, "--next", "-sS", "--noproxy", "*", "-b", str(source), url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "okok", "")
    assert req[1]["headers"]["cookie"] == ["a=live"]


@pytest.mark.parametrize("header,domain,secure", [("example.test:8080", "example.test", False),
                                                  ("[::1]:8080", "::1", True),
                                                  ("localhost", "localhost", True)])
def test_custom_host_cookie_domain(run_cli, tmp_path, header, domain, secure):
    jar = tmp_path / "jar"
    with server([response(headers=["Set-Cookie: a=1; Path=/"]), response()]) as (url, req):
        r = cli(run_cli, "-c", str(jar), "-H", "Host: " + header, url, url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "okok", "")
    assert req[0]["headers"]["host"] == [header]
    assert req[1]["headers"]["cookie"] == ["a=1"]
    assert cookie_rows(jar) == [f"{domain}\tFALSE\t/\tFALSE\t0\ta\t1"]


@pytest.mark.parametrize("header", ["Host:", "Host;", "Host:   "])
def test_empty_host_header(run_cli, header):
    with server([response()]) as (url, req):
        r = cli(run_cli, "-H", header, url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    assert req[0]["headers"].get("host", []) == ([""] if header != "Host:" else [])


def test_cookie_set_count_limit(run_cli, tmp_path):
    jar = tmp_path / "jar"
    headers = [f"Set-Cookie: c{i:03d}=v; Path=/" for i in range(60)]
    with server([response(headers=headers), response()]) as (url, req):
        r = cli(run_cli, "-c", str(jar), url, url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "okok", "")
    assert set(cookie_rows(jar)) == {f"127.0.0.1\tFALSE\t/\tFALSE\t0\tc{i:03d}\tv" for i in range(50)}
    assert req[1]["headers"]["cookie"] == ["; ".join(f"c{i:03d}=v" for i in reversed(range(50)))]


def test_cookie_send_count_limit(run_cli, tmp_path):
    source = tmp_path / "source"
    source.write_text("".join(f"127.0.0.1\tFALSE\t/\tFALSE\t0\tc{i:03d}\tv\n" for i in range(160)))
    with server([response()]) as (url, req):
        r = cli(run_cli, "-b", str(source), url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    assert req[0]["headers"]["cookie"] == ["; ".join(f"c{i:03d}=v" for i in reversed(range(150)))]


def test_cookie_send_line_limit(run_cli, tmp_path):
    source = tmp_path / "source"
    value = "x" * 2000
    source.write_text("".join(f"127.0.0.1\tFALSE\t/\tFALSE\t0\tc{i:03d}\t{value}\n" for i in range(10)))
    with server([response()]) as (url, req):
        r = cli(run_cli, "-b", str(source), "-b", "manual=omitted", url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    assert req[0]["headers"]["cookie"] == ["; ".join(f"c{i:03d}={value}" for i in (9, 8, 7, 6))]


@pytest.mark.parametrize("fresh", [False, True])
def test_cookie_persistent_session_selection(run_cli, tmp_path, fresh):
    source = tmp_path / "source"
    jar = tmp_path / "jar"
    source.write_text("127.0.0.1\tFALSE\t/\tFALSE\t4070908800\tpersistent\tP\n"
                      "127.0.0.1\tFALSE\t/\tFALSE\t0\tsession\tS\n")
    with server([response()]) as (url, req):
        r = cli(run_cli, "-b", str(source), "-c", str(jar), *(["-j"] if fresh else []), url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    assert req[0]["headers"]["cookie"] == ["persistent=P" + ("" if fresh else "; session=S")]
    rows = {"127.0.0.1\tFALSE\t/\tFALSE\t4070908800\tpersistent\tP"}
    if not fresh:
        rows.add("127.0.0.1\tFALSE\t/\tFALSE\t0\tsession\tS")
    assert set(cookie_rows(jar)) == rows


def test_cookie_file_is_directory(run_cli, tmp_path):
    with server([response()]) as (url, _):
        r = cli(run_cli, "-v", "-b", str(tmp_path), url)
    assert r.exit_code == 0 and r.stdout == "ok"
    assert f'WARNING: cookie filename points to a directory: "{tmp_path}"' in r.stderr


def test_large_chunked_download_and_upload(run_cli, tmp_path):
    body = ("0123456789abcdef" * 16384).encode()
    chunk = f"{len(body):x}\r\n".encode() + body + b"\r\n0\r\n\r\n"
    raw = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n" + chunk
    output = tmp_path / "output"
    with server([raw, response()]) as (url, req):
        a = cli(run_cli, "--limit-rate", "128k", "-o", str(output), url)
        b = cli(run_cli, "--limit-rate", "128k", "-T", "-", url, stdin=body.decode())
    assert (a.exit_code, a.stdout, a.stderr, b.exit_code, b.stdout, b.stderr) == (0, "", "", 0, "ok", "")
    assert output.read_bytes() == body
    assert req[1]["body"] == body
