import hashlib
import hmac
import re
from urllib.parse import quote, parse_qsl, urlsplit

import pytest

from test_r1_http import cli, response, server


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("keep_post", [False, True])
def test_redirect_methods(run_cli, status, keep_post):
    first = response(b"ignored", f"{status} Redirect", ["Location: ../final?x=a b#fragment"])
    args = ["-L", "-d", "payload", "--referer", ";auto"]
    if keep_post and status in (301, 302, 303):
        args += [f"--post{status}"]
    with server([first, response(b"final", headers=["X-Final: yes"])]) as (url, req):
        r = cli(run_cli, *args, "-w", "|%{num_redirects}|%header{location}|%header{x-final}", url + "/dir/start")
    assert (r.exit_code, r.stdout, r.stderr) == (0, "final|1||yes", "")
    method = "POST" if keep_post or status in (307, 308) else "GET"
    assert req[1]["line"] == f"{method} /final?x=a+b HTTP/1.1"
    assert req[1]["body"] == (b"payload" if method == "POST" else b"")
    assert req[1]["headers"]["referer"] == [url + "/dir/start"]


@pytest.mark.parametrize("options,headers,code,message", [
    (["-L", "--max-redirs", "0"], ["Location: /again"], 47, "Maximum (0) redirects followed"),
    (["-L"], ["Location: http://[bad]/"], 3, "The redirect target URL could not be parsed: Bad IPv6 address"),
    (["-L"], ["Location: /one", "Location: /two"], 8, "Multiple Location headers"),
    (["-L", "--proto-redir", "=https"], ["Location: /insecure"], 1, 'Protocol "http" is disabled (in redirect)'),
])
def test_redirect_errors(run_cli, options, headers, code, message):
    with server([response(b"", "302 Redirect", headers)]) as (url, _):
        r = cli(run_cli, *options, url)
    assert r.exit_code == code, r.stderr
    assert message in r.stderr
    assert r.stdout == ""


def test_redirect_credentials(run_cli):
    with server([response()]) as (dest, req2):
        with server([response(b"", "302 Redirect", ["Location: " + dest + "/end"])]) as (url, req):
            r = cli(run_cli, "-L", "-u", "alice:secret", "-H", "Authorization: custom",
                    "-H", "Cookie: manual=1", url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    assert req[0]["headers"]["authorization"] == ["custom"]
    assert "authorization" not in req2[0]["headers"]
    assert "cookie" not in req2[0]["headers"]
    with server([response()]) as (dest, req2):
        with server([response(b"", "302 Redirect", ["Location: " + dest])]) as (url, _):
            r = cli(run_cli, "--location-trusted", "-u", "alice:secret", url)
    assert r.exit_code == 0 and r.stdout == "ok"
    assert req2[0]["headers"]["authorization"] == ["Basic YWxpY2U6c2VjcmV0"]


def digest_fields(value):
    assert value.startswith("Digest ")
    return {m[0]: m[1] or m[2] for m in re.findall(r'(\w+)=(?:"([^"]*)"|([^,\s]+))', value[7:])}


def verify_digest(req, algorithm, qop, nonce="fixednonce", proxy=False):
    name = "proxy-authorization" if proxy else "authorization"
    fields = digest_fields(req["headers"][name][0])
    assert fields["username"] == "alice"
    assert fields["realm"] == "testrealm"
    assert fields["nonce"] == nonce
    assert fields["opaque"] == "opaque-value"
    assert fields["algorithm"].lower() == algorithm.lower()
    base = algorithm.lower().replace("-sess", "").replace("-", "")
    def hash_text(s):
        return hashlib.new(base, s.encode()).hexdigest()
    ha1 = hash_text("alice:testrealm:secret")
    if algorithm.lower().endswith("-sess"):
        ha1 = hash_text(f'{ha1}:{nonce}:{fields["cnonce"]}')
    method = req["line"].split()[0]
    a2 = f'{method}:{fields["uri"]}'
    if qop == "auth-int":
        a2 += ":" + hashlib.new(base, req["body"]).hexdigest()
    ha2 = hash_text(a2)
    if qop:
        assert fields["qop"] == qop
        assert fields["nc"] == "00000001"
        expected = hash_text(f'{ha1}:{nonce}:{fields["nc"]}:{fields["cnonce"]}:{qop}:{ha2}')
    else:
        expected = hash_text(f"{ha1}:{nonce}:{ha2}")
    assert fields["response"] == expected
    return fields


@pytest.mark.parametrize("algorithm,qop", [("MD5", None), ("MD5", "auth"), ("MD5-sess", "auth"),
                                          ("SHA-256", "auth"), ("SHA-256-sess", "auth"),
                                          ("SHA-256", "auth-int")])
@pytest.mark.parametrize("proxy", [False, True])
def test_digest_auth(run_cli, algorithm, qop, proxy):
    ch = 'Digest realm="testrealm", nonce="fixednonce", opaque="opaque-value", algorithm=' + algorithm
    if qop:
        ch += f', qop="{qop}"'
    status = "407 Proxy Authentication Required" if proxy else "401 Unauthorized"
    header = "Proxy-Authenticate: " if proxy else "WWW-Authenticate: "
    with server([response(b"challenge", status, [header + ch]), response(b"authorized")]) as (url, req):
        if proxy:
            r = cli(run_cli, "--noproxy", "", "--proxy", url, "--proxy-digest", "--proxy-user", "alice:secret",
                    "http://example.test/path?x=1")
        else:
            r = cli(run_cli, "--digest", "-u", "alice:secret", url + "/path?x=1")
    assert (r.exit_code, r.stdout, r.stderr) == (0, "authorized", "")
    assert ("proxy-authorization" if proxy else "authorization") not in req[0]["headers"]
    fields = verify_digest(req[1], algorithm, qop, proxy=proxy)
    assert fields["uri"] == "/path?x=1"


def test_digest_stale_and_duplicates(run_cli):
    first = 'WWW-Authenticate: Digest realm="testrealm", nonce="fixednonce", opaque="opaque-value", algorithm=MD5, qop="auth"'
    second = 'WWW-Authenticate: Digest realm="testrealm", nonce="newnonce", opaque="opaque-value", algorithm=MD5, qop="auth", stale=true'
    with server([response(b"", "401 Unauthorized", [first, first]),
                 response(b"", "401 Unauthorized", [second]), response()]) as (url, req):
        r = cli(run_cli, "--anyauth", "-u", "alice:secret", url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    verify_digest(req[1], "MD5", "auth")
    verify_digest(req[2], "MD5", "auth", nonce="newnonce")


@pytest.mark.parametrize("challenge", ['Digest realm="x"', 'Digest realm="x", nonce="n", algorithm=unknown',
                                       'Basic realm="x"', 'Bearer realm="x"'])
def test_auth_rejection(run_cli, challenge):
    with server([response(b"denied", "401 Unauthorized", ["WWW-Authenticate: " + challenge])]) as (url, _):
        r = cli(run_cli, "--digest", "-u", "alice:secret", "-f", url)
    assert r.exit_code == 22
    assert r.stdout == ""
    assert "The requested URL returned error: 401" in r.stderr


def test_anyauth_basic_and_bearer(run_cli):
    with server([response(b"", "401 Unauthorized", ['WWW-Authenticate: Basic realm="x"']), response(), response()]) as (url, req):
        a = cli(run_cli, "--anyauth", "-u", "alice:secret", url)
        b = cli(run_cli, "--oauth2-bearer", "token-value", url)
    assert (a.exit_code, a.stdout, b.exit_code, b.stdout) == (0, "ok", 0, "ok")
    assert req[1]["headers"]["authorization"] == ["Basic YWxpY2U6c2VjcmV0"]
    assert req[2]["headers"]["authorization"] == ["Bearer token-value"]


@pytest.mark.parametrize("service,path,query,options,payload_hash", [
    ("s3", "/bucket/object", "", [], None),
    ("s3", "/bucket/a%20b", "z=2&a=2&a=1&flag&empty=&plus=%2b&space=a+b", [], None),
    ("execute-api", "/a%2fb/@x", "z=%zz&q=%2F&q=%2B&x=1=2", ["-d", "abc"], None),
    ("s3", "/upload", "", ["-d", "abc"], None),
    ("s3", "/upload", "", ["-T", "-"], "UNSIGNED-PAYLOAD"),
    ("s3", "/upload", "", ["-H", "x-amz-content-sha256: UNSIGNED-PAYLOAD", "-d", "abc"], "UNSIGNED-PAYLOAD"),
    ("s3", "/", "", ["-H", "X-Z:  spaces   here  ", "-H", "x-z: again", "-H", "X-Empty;",
                           "-H", "X-Remove:", "-H", "X-Whitespace:   ", "-H", "nonsense"], None),
])
def test_sigv4_signatures(run_cli, service, path, query, options, payload_hash):
    with server([response()]) as (url, req):
        r = cli(run_cli, "--aws-sigv4", f"aws:amz:us-east-1:{service}", "-u", "AKID:SECRET",
                "-H", "X-Amz-Date: 20250101T010203Z", *options,
                url + path + ("?" + query if query else ""), stdin="abc")
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    request = req[0]
    auth = request["headers"]["authorization"][0]
    match = re.fullmatch(r"AWS4-HMAC-SHA256 Credential=AKID/(.*), SignedHeaders=([^,]+), Signature=([a-f0-9]{64})", auth)
    assert match, auth
    scope, names, signature = match.groups()
    assert scope == f"20250101/us-east-1/{service}/aws4_request"
    expected_names = ["host", "x-amz-date"]
    if service == "s3":
        expected_names += ["x-amz-content-sha256"]
    if "X-Empty;" in options:
        expected_names += ["x-empty", "x-z"]
    assert names.split(";") == sorted(expected_names)
    canonical_headers = "".join(name + ":" + ",".join(" ".join(v.split()) for v in request["headers"][name]) + "\n"
                                for name in names.split(";"))
    method, target, _ = request["line"].split()
    parts = urlsplit(target)
    canonical_path = parts.path if service == "s3" else quote(parts.path, safe="/-_.~")
    canonical_query = "&".join(k + "=" + v for k, v in sorted((quote(k, safe="-_.~"), quote(v, safe="-_.~"))
                                      for k, v in parse_qsl(parts.query, keep_blank_values=True)))
    body_hash = payload_hash or hashlib.sha256(request["body"]).hexdigest()
    if service == "s3":
        assert request["headers"]["x-amz-content-sha256"] == [body_hash]
    canonical = f"{method}\n{canonical_path}\n{canonical_query}\n{canonical_headers}\n{names}\n{body_hash}"
    to_sign = f"AWS4-HMAC-SHA256\n20250101T010203Z\n{scope}\n{hashlib.sha256(canonical.encode()).hexdigest()}"
    key = b"AWS4SECRET"
    for part in ["20250101", "us-east-1", service, "aws4_request"]:
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    assert signature == hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()


@pytest.mark.parametrize("params,options,code,message", [
    ("aws:amz:us-east-1:s3", ["--path-as-is"], 43, "Cannot use sigv4 authentication with path-as-is flag"),
    (":amz:region:s3", [], 43, "first aws-sigv4 provider cannot be empty"),
    ("aws:amz", [], 3, "aws-sigv4: service missing in parameters and hostname"),
])
def test_sigv4_errors(run_cli, params, options, code, message):
    with server([], expect=False) as (url, _):
        # localhost has no service/region components to infer.
        r = cli(run_cli, "--aws-sigv4", params, "-u", "key:secret", *options,
                url.replace("127.0.0.1", "localhost"))
    assert r.exit_code == code, r.stderr
    assert message in r.stderr
    assert r.stdout == ""


def test_sigv4_explicit_authorization(run_cli):
    with server([response()]) as (url, req):
        r = cli(run_cli, "--aws-sigv4", "aws:amz:us-east-1:s3", "-u", "key:secret", "-H", "Authorization: custom", url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    assert req[0]["headers"]["authorization"] == ["custom"]
