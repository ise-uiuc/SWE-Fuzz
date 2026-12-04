import hashlib
import hmac
import re

import pytest

from test_r1_http import response, server, tls_context
from test_r1_auth_redirect import verify_digest, digest_fields
from test_r1_caches import cache_rows


@pytest.mark.parametrize("host,expected", [
    ("0", "0.0.0.0"), ("0xffffffff", "255.255.255.255"), ("4294967295", "255.255.255.255"),
    ("127.16777215", "127.255.255.255"), ("127.0.65535", "127.0.255.255"),
    ("127.0.0.1.", "127.0.0.1"), ("127.1.", "127.0.0.1"),
    ("4294967296", "4294967296"), ("0x100000000", "0x100000000"), ("0x", "0x"),
    ("09", "09"), ("0xgg", "0xgg"), ("123abc", "123abc"),
    ("1.2.3.4.5", "1.2.3.4.5"), ("1..2", "1..2"),
    ("256.1", "256.1"), ("1.16777216", "1.16777216"),
    ("256.1.1", "256.1.1"), ("1.256.1", "1.256.1"), ("1.1.65536", "1.1.65536"),
    ("256.1.1.1", "256.1.1.1"), ("1.256.1.1", "1.256.1.1"),
    ("1.1.256.1", "1.1.256.1"), ("1.1.1.256", "1.1.1.256"),
])
def test_numeric_hostname_boundaries(run_cli, host, expected):
    with server([response()]) as (proxy, req):
        r = run_cli("-q", "-sS", "-g", "--max-time", "5", "--noproxy", "", "--proxy", proxy,
                    f"http://{host}/", "-w", "|%{url.host}")
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok|" + expected, "")
    assert req[0]["line"] == f"GET http://{expected}/ HTTP/1.1"


@pytest.mark.parametrize("options,expected", [
    (["-d", "abc", "-r", "2-4"], {"content-range": ["bytes 2-4/3"]}),
    (["-d", "abc", "-r", "2-4", "-H", "Content-Range: custom"], {"content-range": ["custom"]}),
    (["-r", "2-4", "-H", "Range: custom"], {"range": ["custom"]}),
    (["-I", "-r", "2-4"], {"range": ["bytes=2-4"]}),
    (["-z", "=Wed, 21 Oct 2015 07:28:00 GMT"], {"last-modified": ["Wed, 21 Oct 2015 07:28:00 GMT"]}),
    (["-z", "Wed, 21 Oct 2015 07:28:00 GMT", "-H", "If-Modified-Since: custom"], {"if-modified-since": ["custom"]}),
    (["-z", "-Wed, 21 Oct 2015 07:28:00 GMT", "-H", "If-Unmodified-Since: custom"], {"if-unmodified-since": ["custom"]}),
])
def test_range_and_time_header_overrides(run_cli, options, expected):
    raw = response()
    with server([raw]) as (url, req):
        r = run_cli("-q", "-sS", "--noproxy", "*", "--max-time", "5", *options, url)
    assert r.exit_code == 0 and r.stderr == ""
    assert r.stdout == (raw.split(b"\r\n\r\n")[0].decode().replace("\r\n", "\n") + "\n\n" if "-I" in options else "ok")
    for name, value in expected.items():
        assert req[0]["headers"][name] == value


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_redirect_file_upload(run_cli, tmp_path, status):
    source = tmp_path / "upload"
    source.write_text("payload")
    with server([response(b"", f"{status} Redirect", ["Location: /end"]), response()]) as (url, req):
        r = run_cli("-q", "-sS", "--noproxy", "*", "--max-time", "5", "-L", "-T", str(source), url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    method = "GET" if status == 303 else "PUT"
    assert req[1]["line"] == f"{method} /end HTTP/1.1"
    assert req[1]["body"] == (b"" if status == 303 else b"payload")


def test_digest_peer_change(run_cli):
    challenge = 'WWW-Authenticate: Digest realm="testrealm", nonce="fixednonce", opaque="opaque-value", algorithm=MD5, qop="auth"'
    with server([response(b"", "401 Unauthorized", [challenge]), response()]) as (dest, second):
        with server([response(b"", "401 Unauthorized", [challenge]), response(b"", "302 Found", ["Location: " + dest])]) as (url, first):
            r = run_cli("-q", "-sS", "--noproxy", "*", "--max-time", "5", "--location-trusted", "--digest", "-u", "alice:secret", url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    verify_digest(first[1], "MD5", "auth")
    assert "authorization" not in second[0]["headers"]
    verify_digest(second[1], "MD5", "auth")


def test_digest_origin_and_proxy_together(run_cli):
    challenge = 'Digest realm="testrealm", nonce="fixednonce", opaque="opaque-value", algorithm=MD5, qop="auth"'
    with server([response(b"", "407 Proxy Authentication Required", ["Proxy-Authenticate: " + challenge]),
                 response(b"", "401 Unauthorized", ["WWW-Authenticate: " + challenge]), response()]) as (proxy, req):
        r = run_cli("-q", "-sS", "--noproxy", "", "--proxy", proxy, "--max-time", "5", "--digest", "-u", "alice:secret",
                    "--proxy-digest", "--proxy-user", "alice:secret", "http://example.test/path")
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    verify_digest(req[1], "MD5", "auth", proxy=True)
    verify_digest(req[2], "MD5", "auth")
    proxy_auth = digest_fields(req[2]["headers"]["proxy-authorization"][0])
    assert proxy_auth["nc"] == "00000002"
    md5 = lambda s: hashlib.md5(s.encode()).hexdigest()
    expected = md5(f'{md5("alice:testrealm:secret")}:fixednonce:00000002:{proxy_auth["cnonce"]}:auth:{md5("GET:/path")}')
    assert proxy_auth["response"] == expected


@pytest.mark.parametrize("challenge", ["Digestx", "Digest", "Digest\tbroken", "Basic", "Bearer"])
def test_auth_malformed_prefixes(run_cli, challenge):
    with server([response(b"denied", "401 Unauthorized", ["WWW-Authenticate: " + challenge])] * (2 if challenge == "Basic" else 1)) as (url, _):
        r = run_cli("-q", "-sS", "--noproxy", "*", "--max-time", "5", "--anyauth", "-u", "alice:secret", "-f", url)
    assert r.exit_code == 22 and r.stdout == ""
    assert "The requested URL returned error: 401" in r.stderr


@pytest.mark.parametrize("entries,host,upgraded", [
    ('.example.test "unlimited"\n.sub.example.test "unlimited"\n', "a.sub.example.test", True),
    ('example.test "unlimited"\n', "sub.example.test", False),
    ('.example.test "unlimited"\n', "badexample.test", False),
    ('.example.test "unlimited"\n', "other.test", False),
])
def test_hsts_longest_subdomain_match(run_cli, tmp_path, tls_context, entries, host, upgraded):
    ctx, _ = tls_context
    cache = tmp_path / "hsts"
    cache.write_text(entries)
    with server([response()], tls=ctx if upgraded else None) as (url, _):
        port = url.rsplit(":", 1)[1]
        url = url.replace("https:", "http:").replace("127.0.0.1", host)
        r = run_cli("-q", "-sS", "--noproxy", "*", "--max-time", "5", "-k", "--resolve", f"{host}:{port}:127.0.0.1",
                    "--hsts", str(cache), "-w", "|%{scheme}", url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok|" + ("https" if upgraded else "http"), "")
    assert cache_rows(cache) == entries.splitlines()


@pytest.mark.parametrize("timestamp", ["bad", "20250101T010203Z"])
def test_sigv4_date_header_validation(run_cli, timestamp):
    with server([response()]) as (url, req):
        r = run_cli("-q", "-sS", "--noproxy", "*", "--max-time", "5", "--aws-sigv4", "aws:amz:r:svc",
                    "-u", "KEY:SECRET", "-H", "x-amz-date: " + timestamp, url + "/")
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    signing_time = "" if timestamp == "bad" else timestamp
    date = signing_time[:8]
    scope = f"{date}/r/svc/aws4_request"
    names = "host;x-amz-date"
    canonical = f'GET\n/\n\nhost:{req[0]["headers"]["host"][0]}\nx-amz-date:{timestamp}\n\n{names}\n{hashlib.sha256(b"").hexdigest()}'
    to_sign = f"AWS4-HMAC-SHA256\n{signing_time}\n{scope}\n{hashlib.sha256(canonical.encode()).hexdigest()}"
    key = b"AWS4SECRET"
    for part in [date, "r", "svc", "aws4_request"]:
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
    assert req[0]["headers"]["authorization"] == [f"AWS4-HMAC-SHA256 Credential=KEY/{scope}, SignedHeaders={names}, Signature={signature}"]
