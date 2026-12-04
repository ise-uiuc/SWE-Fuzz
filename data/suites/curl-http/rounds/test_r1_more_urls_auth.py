import base64
import hashlib
import hmac
import re
from urllib.parse import quote

import pytest

from test_r1_http import cli, response, server
from test_r1_auth_redirect import verify_digest


@pytest.mark.parametrize("protocol", ["ipfs", "ipns"])
@pytest.mark.parametrize("gateway_path", ["", "/base", "/base/"])
@pytest.mark.parametrize("path,target_path", [("", ""), ("/a%2fb/..%2fc", "/a%2Fb/..%2Fc"),
                                             ("/a/../last", "/last"), ("/é", "/%C3%A9")])
def test_ipfs_gateway_rewrite(run_cli, protocol, gateway_path, path, target_path):
    with server([response()]) as (url, req):
        r = cli(run_cli, "--ipfs-gateway", url + gateway_path,
                f"{protocol}://bafy.test{path}?q=1#fragment")
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    prefix = gateway_path.rstrip("/")
    assert req[0]["line"] == f"GET {prefix}/{protocol}/bafy.test{target_path}?q=1 HTTP/1.1"


@pytest.mark.parametrize("gateway,code,message", [("http://", 43, "--ipfs-gateway was given a malformed URL"),
                                                   ("http://localhost/base?query=1", 3, "malformed target URL"),
                                                   ("madeup://localhost/", 43, "--ipfs-gateway was given a malformed URL")])
def test_ipfs_invalid_gateway(run_cli, gateway, code, message):
    r = cli(run_cli, "--ipfs-gateway", gateway, "ipfs://bafy.test/path")
    assert r.exit_code == code, r.stderr
    assert r.stdout == ""
    assert message in r.stderr


@pytest.mark.parametrize("suffix,query,expected", [
    ("", "+x=%ab&upper=%AB&first=%aB&second=%Ab&bad=%gg&half=%a&percent=%", "/?x=%AB&upper=%AB&first=%AB&second=%AB&bad=%gg&half=%a&percent=%"),
    ("?old=yes&", "+next=1", "/?old=yes&next=1"),
    ("?", "+next=1", "/?next=1"),
    ("", "a=b=c", "/?a=b%3Dc"),
    ("", "=one two/é", "/?one+two%2F%C3%A9"),
    ("", "+", "/"),
])
def test_url_query_appends_and_hex(run_cli, suffix, query, expected):
    with server([response()]) as (url, req):
        r = cli(run_cli, "--url-query", query, url + "/" + suffix)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    assert req[0]["line"] == f"GET {expected} HTTP/1.1"


@pytest.mark.parametrize("host,normalized,zone", [
    ("[0:0:0:0:0:0:0:1]", "[::1]", ""),
    ("[FE80:0:0:0:0:0:0:1%25eth0]", "[fe80::1]", "eth0"),
    ("[fe80::1%eth0]", "[fe80::1]", "eth0"),
    ("[::ffff:192.0.2.1]", "[::ffff:192.0.2.1]", ""),
])
def test_ipv6_via_forward_proxy(run_cli, host, normalized, zone):
    with server([response()]) as (proxy, req):
        r = cli(run_cli, "-g", "--noproxy", "", "--proxy", proxy, f"http://{host}:8080/path",
                "-w", "|%{url.host}|%{url.zoneid}")
    assert (r.exit_code, r.stdout, r.stderr) == (0, f"ok|{normalized}|{zone}", "")
    authority = normalized if not zone else normalized[:-1] + "%25" + zone + "]"
    assert req[0]["line"] == f"GET http://{authority}:8080/path HTTP/1.1"


@pytest.mark.parametrize("url,message", [
    ("http://[]/", "Bad IPv6 address"), ("http://[::1%]/", "Bad IPv6 address"),
    ("http://[::1%25]/", "Bad IPv6 address"), ("http://[::1%bad space]/", "Bad IPv6 address"),
    ("http://[::1]junk/", "Port number was not a decimal number between 0 and 65535"),
    ("http:////localhost/", "Unsupported number of slashes following scheme"),
    ("http://host%00/", "Bad hostname"), ("http://host%2f/", "Bad hostname"),
    ("http://host%zz/", "Bad hostname"), ("http://user name@host/", "Bad user"),
    ("http://user:pass word@host/", "Bad password"),
])
def test_more_url_rejections(run_cli, url, message):
    r = cli(run_cli, "-g", url)
    assert r.exit_code == 3
    assert r.stdout == ""
    assert message in r.stderr


@pytest.mark.parametrize("params,provider,header_provider,region,service", [
    ("aws", "aws", "aws", "region", "service"),
    ("aws:amz", "aws", "amz", "region", "service"),
    ("", "aws", "amz", "region", "service"),
    ("aws:amz:custom", "aws", "amz", "custom", "service"),
    ("Vendor:Api:r:svc", "Vendor", "Api", "r", "svc"),
])
def test_sigv4_parameter_inference(run_cli, params, provider, header_provider, region, service):
    host = "service.region.example.test"
    date_header = "x-" + header_provider.lower() + "-date"
    with server([response()]) as (url, req):
        port = url.rsplit(":", 1)[1]
        r = cli(run_cli, "--resolve", f"{host}:{port}:127.0.0.1", "--aws-sigv4", params,
                "-u", "KEY:SECRET", "-H", f"{date_header}: 20250101T010203Z",
                "-H", "Host: custom.example", url.replace("127.0.0.1", host) + "/path")
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    request_type = provider.lower() + "4_request"
    scope = f"20250101/{region}/{service}/{request_type}"
    algorithm = provider.upper() + "4-HMAC-SHA256"
    names = "host;" + date_header
    empty = hashlib.sha256(b"").hexdigest()
    canonical = f"GET\n/path\n\nhost:custom.example\n{date_header}:20250101T010203Z\n\n{names}\n{empty}"
    to_sign = f"{algorithm}\n20250101T010203Z\n{scope}\n{hashlib.sha256(canonical.encode()).hexdigest()}"
    key = (provider.upper() + "4SECRET").encode()
    for part in ["20250101", region, service, request_type]:
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
    assert req[0]["headers"]["authorization"] == [f"{algorithm} Credential=KEY/{scope}, SignedHeaders={names}, Signature={signature}"]


def test_sigv4_missing_region(run_cli):
    with server([], expect=False) as (url, _):
        port = url.rsplit(":", 1)[1]
        r = cli(run_cli, "--resolve", f"service.test:{port}:127.0.0.1", "--aws-sigv4", "aws:amz", "-u", "key:secret",
                url.replace("127.0.0.1", "service.test"))
    assert r.exit_code == 3
    assert r.stdout == ""
    assert "aws-sigv4: region missing in parameters and hostname" in r.stderr


@pytest.mark.parametrize("query", ["&".join("x=1" for _ in range(128)), "&".join("x=1" for _ in range(129)) + "&"])
def test_sigv4_query_component_limit(run_cli, query):
    with server([], expect=False) as (url, _):
        r = cli(run_cli, "--aws-sigv4", "aws:amz:r:s3", "-u", "k:s", url + "/?" + query)
    assert r.exit_code == 100
    assert r.stdout == ""
    assert "HTTP request too large" in r.stderr


@pytest.mark.parametrize("upload", [False, True])
def test_digest_rewinds_request_body(run_cli, tmp_path, upload):
    file = tmp_path / "body"
    file.write_text("payload")
    challenge = 'WWW-Authenticate: Digest realm="testrealm", nonce="fixednonce", opaque="opaque-value", algorithm=MD5, qop="auth"'
    with server([response(b"", "401 Unauthorized", [challenge]), response()]) as (url, req):
        opts = ["-T", str(file)] if upload else ["-d", "payload", "-H", "Content-Length: 7"]
        r = cli(run_cli, "--digest", "-u", "alice:secret", *opts, url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    assert req[0]["body"] == b""
    assert req[1]["body"] == b"payload"
    verify_digest(req[1], "MD5", "auth")


def test_expect417_stream_retry(run_cli):
    early = b"HTTP/1.1 417 Expectation Failed\r\nContent-Length: 0\r\n\r\n"
    with server([(early,), response()]) as (url, req):
        r = cli(run_cli, "-T", "-", url, stdin="payload")
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    assert req[0]["headers"]["expect"] == ["100-continue"]
    assert "expect" not in req[1]["headers"]
    assert req[1]["body"] == b"payload"


def test_websocket_upgrade_refused(run_cli):
    with server([response(b"denied", "403 Forbidden")]) as (url, req):
        r = cli(run_cli, url.replace("http:", "ws:"))
    assert r.exit_code == 22
    assert r.stdout == ""
    assert "Refused WebSocket upgrade: 403" in r.stderr
    assert req[0]["headers"]["upgrade"] == ["websocket"]
    assert req[0]["headers"]["sec-websocket-version"] == ["13"]


def test_websocket_upgrade_and_payload(run_cli):
    def upgrade(req):
        key = req["headers"]["sec-websocket-key"][0]
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        return (f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n".encode()
                + b"\x81\x05hello\x88\x00")
    with server([upgrade]) as (url, _):
        r = cli(run_cli, url.replace("http:", "ws:"))
    assert (r.exit_code, r.stdout, r.stderr) == (0, "hello", "")
