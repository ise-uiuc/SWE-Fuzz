import re

import pytest

from test_r1_http import cli, response, server, tls_context


def cookie_rows(path):
    return [line for line in path.read_text().splitlines()
            if line and (not line.startswith("#") or line.startswith("#HttpOnly_"))]


@pytest.mark.parametrize("setting,expected", [
    ("a=one", "127.0.0.1\tFALSE\t/dir\tFALSE\t0\ta\tone"),
    ("a=; Path=/", "127.0.0.1\tFALSE\t/\tFALSE\t0\ta\t"),
    ("a=value; Path=relative", "127.0.0.1\tFALSE\t/\tFALSE\t0\ta\tvalue"),
    ('a=value; Path="/dir/"; HttpOnly', "#HttpOnly_127.0.0.1\tFALSE\t/dir\tFALSE\t0\ta\tvalue"),
    ("a=one; Domain=127.0.0.1; Path=/", "127.0.0.1\tFALSE\t/\tFALSE\t0\ta\tone"),
    ("a=one; Domain=.127.0.0.1; Path=/; Secure", "127.0.0.1\tFALSE\t/\tTRUE\t0\ta\tone"),
    ("a=one; Expires=garbage; Unknown=yes", "127.0.0.1\tFALSE\t/dir\tFALSE\t0\ta\tone"),
    ("a=one; Expires=Wed, 21 Oct 2015 07:28:00 GMT", None),
    ("a=one; Max-Age=0", None),
    ("a=one; Max-Age=-5", None),
    ("a=one; Max-Age=garbage", None),
    ("a=one; Domain=example.test", None),
    ("a=one; Domain=0.0.1", None),
    ("a=one; Domain=com", None),
    ("noequals", None),
    ("=noname", None),
    ("__Secure-a=one", None),
    ("__Secure-a=one; Secure", "127.0.0.1\tFALSE\t/dir\tTRUE\t0\t__Secure-a\tone"),
    ("__Host-a=one; Secure; Path=/", "127.0.0.1\tFALSE\t/\tTRUE\t0\t__Host-a\tone"),
    ("__Host-a=one; Secure; Path=/dir", None),
    ("__Host-a=one; Path=/", None),
    ("a=v\x01", None),
    ("a\x01=v", None),
    ("a=" + "x" * 4096, None),
    ("a=" + "x" * 6000, None),
])
def test_set_cookie_validation(run_cli, tmp_path, setting, expected):
    jar = tmp_path / "cookies.txt"
    with server([response(headers=["Set-Cookie: " + setting]), response()]) as (url, req):
        r = cli(run_cli, "-c", str(jar), url + "/dir/start", url + "/dir/end")
    assert (r.exit_code, r.stdout, r.stderr) == (0, "okok", "")
    assert cookie_rows(jar) == ([] if expected is None else [expected])
    assert req[1]["headers"].get("cookie", []) == ([] if expected is None else [expected.split("\t")[-2] + "=" + expected.split("\t")[-1]])


def test_cookie_replacement_paths_and_manual(run_cli, tmp_path):
    jar = tmp_path / "cookies.txt"
    headers = ["Set-Cookie: a=root; Path=/", "Set-Cookie: a=dir; Path=/dir", "Set-Cookie: b=old; Path=/",
               "Set-Cookie: b=new; Path=/", "Set-Cookie: dead=yes; Path=/", "Set-Cookie: dead=gone; Max-Age=0; Path=/"]
    with server([response(headers=headers), response(), response(), response()]) as (url, req):
        r = cli(run_cli, "-c", str(jar), "-b", "manual=1", url + "/dir/start", url + "/dir/end", url + "/directory", url + "/")
    assert (r.exit_code, r.stdout, r.stderr) == (0, "okokokok", "")
    assert req[0]["headers"]["cookie"] == ["manual=1"]
    assert req[1]["headers"]["cookie"] == ["a=dir; b=new; a=root; manual=1"]
    assert req[2]["headers"]["cookie"] == ["b=new; a=root; manual=1"]
    assert req[3]["headers"]["cookie"] == ["b=new; a=root; manual=1"]
    assert set(cookie_rows(jar)) == {"127.0.0.1\tFALSE\t/\tFALSE\t0\ta\troot",
                                   "127.0.0.1\tFALSE\t/dir\tFALSE\t0\ta\tdir",
                                   "127.0.0.1\tFALSE\t/\tFALSE\t0\tb\tnew"}


@pytest.mark.parametrize("fresh", [False, True])
def test_cookie_file_formats(run_cli, tmp_path, fresh):
    source = tmp_path / "input.txt"
    jar = tmp_path / "output.txt"
    source.write_text("# Netscape HTTP Cookie File\n"
                      "127.0.0.1\tFALSE\t/\tFALSE\t0\tsession\tS\n"
                      "#HttpOnly_127.0.0.1\tFALSE\t/\tTRUE\t0\tsecret\tH\n"
                      "127.0.0.1\tFALSE\t/\tFALSE\t1\texpired\tE\n"
                      "127.0.0.1\tFALSE\t/\tFALSE\t0\tempty\n"
                      "127.0.0.1\tFALSE\tFALSE\t0\toldformat\tO\n"
                      "127.0.0.1\tFALSE\t/\tFALSE\tbad\tinvalid\tx\n"
                      "127.0.0.1\tFALSE\t/\tFALSE\t0\tbad\tx\textra\n"
                      "127.0.0.1\tFALSE\t/\tFALSE\t0\t__Secure-bad\tx\n"
                      "127.0.0.1\tFALSE\t/dir\tTRUE\t0\t__Host-bad\tx\n"
                      "127.0.0.1\tFALSE\t/\tFALSE\t0\tcontrol\tx\x01\n"
                      "Set-Cookie: imported=yes; Domain=127.0.0.1; Path=/\n"
                      "Set-Cookie: hostless=omitted; Path=/\n")
    with server([response()]) as (url, req):
        r = cli(run_cli, "-b", str(source), "-c", str(jar), *(["-j"] if fresh else []), url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    assert req[0]["headers"].get("cookie", []) == ([] if fresh else ["oldformat=O; imported=yes; session=S; secret=H; empty=; hostless=omitted"])
    assert set(cookie_rows(jar)) == (set() if fresh else {
        "127.0.0.1\tFALSE\t/\tFALSE\t0\tsession\tS",
        "#HttpOnly_127.0.0.1\tFALSE\t/\tTRUE\t0\tsecret\tH",
        "127.0.0.1\tFALSE\t/\tFALSE\t0\tempty\t",
        "127.0.0.1\tFALSE\t/\tFALSE\t0\toldformat\tO",
        ".127.0.0.1\tTRUE\t/\tFALSE\t0\timported\tyes"})


def test_cookie_stdin_and_stdout(run_cli):
    with server([response(headers=["Set-Cookie: added=2; Path=/"])]) as (url, req):
        r = cli(run_cli, "-b", "-", "-c", "-", url,
                stdin="127.0.0.1\tFALSE\t/\tFALSE\t0\tloaded\t1\n")
    assert r.exit_code == 0 and r.stderr == ""
    assert req[0]["headers"]["cookie"] == ["loaded=1"]
    assert r.stdout.startswith("ok# Netscape HTTP Cookie File\n")
    assert set(line for line in r.stdout.splitlines() if line.startswith("127.0.0.1\t")) == {
        "127.0.0.1\tFALSE\t/\tFALSE\t0\tloaded\t1", "127.0.0.1\tFALSE\t/\tFALSE\t0\tadded\t2"}


def test_cookie_domain_and_insecure_rejection(run_cli, tmp_path):
    jar = tmp_path / "cookies.txt"
    with server([response(headers=["Set-Cookie: domain=yes; Domain=.example.test; Path=/",
                                  "Set-Cookie: secure=no; Secure; Path=/",
                                  "Set-Cookie: host=only; Path=/"]), response(), response()]) as (url, req):
        port = url.rsplit(":", 1)[1]
        r = cli(run_cli, "-c", str(jar), "--resolve", f"www.example.test:{port}:127.0.0.1",
                "--resolve", f"sub.example.test:{port}:127.0.0.1",
                url.replace("127.0.0.1", "www.example.test"), url.replace("127.0.0.1", "sub.example.test"),
                url.replace("127.0.0.1", "www.example.test"))
    assert (r.exit_code, r.stdout, r.stderr) == (0, "okokok", "")
    assert req[1]["headers"]["cookie"] == ["domain=yes"]
    assert req[2]["headers"]["cookie"] == ["host=only; domain=yes"]
    assert set(cookie_rows(jar)) == {".example.test\tTRUE\t/\tFALSE\t0\tdomain\tyes",
                                   "www.example.test\tFALSE\t/\tFALSE\t0\thost\tonly"}


def cache_rows(path):
    return [line for line in path.read_text().splitlines() if line and not line.startswith("#")]


def test_hsts_file_roundtrip(run_cli, tmp_path):
    cache = tmp_path / "hsts.txt"
    cache.write_text(' # comment\n\nexpired.example "20000101 00:00:00"\n'
                     'example.test. "20990101 00:00:00"\n'
                     '.example.test "20990202 00:00:00"\n'
                     'example.test "20980101 00:00:00"\n'
                     'forever.test "unlimited"\n'
                     '. "20990101 00:00:00"\n'
                     'broken\nmissing "date\nwrong "nonsense"\n'
                     'extra.test "20990101 00:00:00" junk\n')
    with server([response()]) as (url, _):
        r = cli(run_cli, "--hsts", str(cache), url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    assert cache_rows(cache) == ['.example.test "20990202 00:00:00"', 'forever.test "unlimited"']


@pytest.mark.parametrize("host", ["localhost", "sub.example.test", "example.test."])
def test_hsts_upgrade_from_cache(run_cli, tmp_path, tls_context, host):
    ctx, _ = tls_context
    cache = tmp_path / "hsts.txt"
    cache.write_text('.example.test "unlimited"\nlocalhost "unlimited"\n')
    with server([response(b"secure")], tls=ctx) as (url, req):
        port = url.rsplit(":", 1)[1]
        r = cli(run_cli, "-k", "--hsts", str(cache), "--resolve", f"{host}:{port}:127.0.0.1",
                "-w", "|%{scheme}", url.replace("https:", "http:").replace("127.0.0.1", host))
    assert (r.exit_code, r.stdout, r.stderr) == (0, "secure|https", "")
    assert req[0]["line"] == "GET / HTTP/1.1"


@pytest.mark.parametrize("header,remaining", [
    ("max-age=0", []),
    (" ; max-age = \"0\" ; includeSubDomains ; unknown=value", []),
    ("max-age=0; max-age=1", ['localhost "unlimited"']),
    ("max-age=0; includeSubDomains; includeSubDomains", ['localhost "unlimited"']),
    ("includeSubDomains", ['localhost "unlimited"']),
    ("max-age=invalid", ['localhost "unlimited"']),
    ("max-age=-1", ['localhost "unlimited"']),
    ('max-age="unterminated', ['localhost "unlimited"']),
    ("unknown=value", ['localhost "unlimited"']),
])
def test_hsts_response_validation(run_cli, tmp_path, tls_context, header, remaining):
    ctx, cert = tls_context
    cache = tmp_path / "hsts.txt"
    cache.write_text('localhost "unlimited"\n')
    with server([response(headers=["Strict-Transport-Security: " + header])], tls=ctx) as (url, _):
        r = cli(run_cli, "--cacert", str(cert), "--hsts", str(cache), url.replace("127.0.0.1", "localhost"))
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    assert cache_rows(cache) == remaining


def test_hsts_add_update_and_ip_exclusion(run_cli, tmp_path, tls_context):
    ctx, cert = tls_context
    cache = tmp_path / "hsts.txt"
    with server([response(headers=["Strict-Transport-Security: max-age=300; includeSubDomains"]),
                 response(headers=["Strict-Transport-Security: max-age=999999999999999999999999"]),
                 response(headers=["Strict-Transport-Security: max-age=300"]),
                 response(headers=["Strict-Transport-Security: max-age=0"])], tls=ctx) as (url, _):
        host = url.replace("127.0.0.1", "localhost")
        a = cli(run_cli, "--cacert", str(cert), "--hsts", str(cache), host, host)
        assert a.exit_code == 0 and a.stdout == "okok"
        rows = cache_rows(cache)
        assert len(rows) == 1
        assert re.fullmatch(r'localhost "\d{8} \d{2}:\d{2}:\d{2}"', rows[0])
        b = cli(run_cli, "-k", "--hsts", str(cache), url, host)
    assert (b.exit_code, b.stdout, b.stderr) == (0, "okok", "")
    assert cache_rows(cache) == []


def test_altsvc_cache_roundtrip(run_cli, tmp_path):
    cache = tmp_path / "altsvc.txt"
    records = ['h1 example.test 443 h1 other.test 8443 "20990101 00:00:00" 1 0',
               'h2 example.test 443 h3 [::1] 8443 "20990101 00:00:00" 0 0',
               'h1 [::1] 443 h2 example.test 443 "20990101 00:00:00" 0 0']
    invalid = ['h1 expired.test 443 h1 other.test 8443 "20000101 00:00:00" 1 0',
               'h1 host 65536 h1 other 443 "20990101 00:00:00" 1 0',
               'h1 host 443 h1 other 443 "20990101 00:00:00" 2 0',
               'h1 host 443 h1 other 443 "20990101 00:00:00" 0 1',
               'h1 host 443 h1 other 443 "nonsense" 1 0',
               'h1 host 443 h1 other 443 "20990101 00:00:00" 1 0 extra', 'bad']
    cache.write_text(" # comment\n\n" + "\n".join(records + invalid) + "\n")
    with server([response()]) as (url, _):
        r = cli(run_cli, "--alt-svc", str(cache), url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    assert cache_rows(cache) == records


@pytest.mark.parametrize("header,expected", [
    ('h1=":8443"; ma=60; persist=1', [("h1", "localhost", "8443", "1")]),
    ('h2="other.test:443"; ma="60"; persist="1", h3="[::1]:8443"; ma=20',
     [("h2", "other.test", "443", "1"), ("h3", "[::1]", "8443", "0")]),
    ('unknown=":1111", h1=":8443"; extra=ignored; ma=60; persist=2', [("h1", "localhost", "8443", "0")]),
    ('h1=":8443"; ma=bad; persist=1', [("h1", "localhost", "8443", "0")]),
    ('h1=":8443"; ma=10x', [("h1", "localhost", "8443", "0")]),
    ('h1=":8443"; unknown="unterminated', [("h1", "localhost", "8443", "0")]),
    ('h1=":8443"; ma=999999999999999999999999999', [("h1", "localhost", "8443", "0")]),
    ('clear', []), (' clear ; anything', []), ('bad', []), ('h1=:8443', []),
    ('h1="bad"', []), ('h1="[bad:443"', []), ('h1="[::1]443"', []),
    ('h1=":65536"', []), ('h1=":abc"', []), ('h1=":443', []), ('unknown=":443"', []),
])
def test_altsvc_response_parsing(run_cli, tmp_path, tls_context, header, expected):
    ctx, cert = tls_context
    cache = tmp_path / "altsvc.txt"
    with server([response(headers=["Alt-Svc: " + header])], tls=ctx) as (url, _):
        r = cli(run_cli, "--cacert", str(cert), "--alt-svc", str(cache), url.replace("127.0.0.1", "localhost"))
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    rows = [re.fullmatch(r'h1 localhost (\d+) (\S+) (\S+) (\d+) "\d{8} \d{2}:\d{2}:\d{2}" ([01]) 0', row)
            for row in cache_rows(cache)]
    assert all(rows)
    assert [(m[2], m[3], m[4], m[5]) for m in rows] == expected


def test_altsvc_routing_and_clear(run_cli, tmp_path, tls_context):
    ctx, cert = tls_context
    cache = tmp_path / "altsvc.txt"
    with server([response(b"alternate", headers=["Alt-Svc: clear"])], tls=ctx) as (url, req):
        port = url.rsplit(":", 1)[1]
        cache.write_text(f'h1 localhost 12345 h1 localhost {port} "20990101 00:00:00" 1 0\n')
        r = cli(run_cli, "--cacert", str(cert), "--alt-svc", str(cache), "https://localhost:12345/path")
    assert (r.exit_code, r.stdout, r.stderr) == (0, "alternate", "")
    assert req[0]["headers"]["host"] == ["localhost:12345"]
    assert req[0]["headers"]["alt-used"] == [f"localhost:{port}"]
    assert cache_rows(cache) == []


@pytest.mark.parametrize("option", ["--alt-svc", "--hsts", "-b"])
def test_missing_cache_files(run_cli, tmp_path, option):
    path = tmp_path / "missing.txt"
    with server([response()]) as (url, _):
        r = cli(run_cli, option, str(path), url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    if option == "-b":
        assert not path.exists()
    else:
        assert cache_rows(path) == []
