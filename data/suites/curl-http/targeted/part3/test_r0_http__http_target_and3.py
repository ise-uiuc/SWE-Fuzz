"""Exercise HTTP request construction through real curl CLI transfers."""

import os
from pathlib import Path
import resource
import socket
import subprocess

import pytest

from test_r1_http import cli, response, server


@pytest.mark.parametrize("part", ["user", "password"])
def test_ftp_proxy_credentials_exceed_url_encoder_limit(run_cli, tmp_path, part):
    # Encoding '%' triples the component length past the formatter's cap.
    large = "%" * 2666667
    credentials = large + ":secret" if part == "user" else "alice:" + large
    config = tmp_path / "credentials.conf"
    config.write_text('user = "' + credentials + '"\n')
    with server([], expect=False) as (proxy, requests):
        result = cli(run_cli, "-K", str(config), "--noproxy", "", "-x", proxy,
                     "ftp://origin.test/path")
    assert requests == []
    assert (result.exit_code, result.stdout, result.stderr) == (
        27, "", "curl: (27) Out of memory\n")


def test_proxy_rejects_host_before_http_header_buffer(run_cli, tmp_path):
    # Origin validation caps hostnames at 65535, below the HTTP buffer cap.
    config = tmp_path / "host.conf"
    config.write_text('url = "http://' + "h" * (1024 * 1024) + '/"\n')
    with server([], expect=False) as (proxy, requests):
        result = cli(run_cli, "-K", str(config), "--noproxy", "", "-x", proxy)
    assert requests == []
    assert (result.exit_code, result.stdout, result.stderr) == (
        3, "", "curl: (3) Too long hostname (maximum is 65535)\n")


@pytest.mark.parametrize("options,target", [
    ([], "ftp://origin.test/object"),
    (["-B"], "ftp://origin.test/object"),
    (["-u", "a b:p@ss"], "ftp://a%20b:p%40ss@origin.test/object"),
])
def test_ftp_forwarding_proxy_request(run_cli, options, target):
    with server([response(b"proxied")]) as (proxy, requests):
        result = cli(run_cli, "--noproxy", "", "-x", proxy, *options,
                     "ftp://origin.test/object#discarded")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "proxied", "")
    assert requests[0]["line"] == f"GET {target} HTTP/1.1"
    assert requests[0]["headers"]["host"] == ["origin.test:21"]


def test_multipart_reader_sends_form(run_cli):
    with server([response(b"stored")]) as (url, requests):
        result = cli(run_cli, "-F", "field=value", url + "/submit")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "stored", "")
    assert requests[0]["line"] == "POST /submit HTTP/1.1"
    content_type = requests[0]["headers"]["content-type"][0]
    assert content_type.startswith("multipart/form-data; boundary=")
    boundary = content_type.split("boundary=", 1)[1].encode()
    assert requests[0]["body"] == (
        b"--" + boundary + b'\r\nContent-Disposition: form-data; name="field"'
        b"\r\n\r\nvalue\r\n--" + boundary + b"--\r\n")


def test_rtsp_sigv4_computes_method_for_non_http_protocol(run_cli):
    reply = b"RTSP/1.0 200 OK\r\nCSeq: 1\r\nContent-Length: 0\r\n\r\n"
    with server([reply], expect=False) as (url, requests):
        result = cli(run_cli, "--aws-sigv4", "aws:amz:region:service",
                     "-u", "key:secret", url.replace("http:", "rtsp:") + "/media")
    assert result.exit_code == 0, result.stderr
    assert result.stdout == ""
    assert requests[0]["line"] == "OPTIONS * RTSP/1.0"
    assert requests[0]["headers"]["authorization"][0].startswith("AWS4-HMAC-SHA256 ")


@pytest.mark.parametrize("kind,pages,parts", [
    (kind, pages, 0)
    for kind in ("http", "ftp", "host", "origin")
    for pages in range(-12, 25)
] + [
    ("mime", pages, parts)
    for parts in (1, 2, 3, 4, 7, 8, 15, 16, 31, 32, 63, 64)
    for pages in range(-8, 41)
])
def test_request_construction_with_address_space_limit(run_cli, kind, pages, parts):
    # A real SOCKS preproxy holds the connection before HTTP construction.
    # Restrict only curl's address space, then finish the proxy handshake.
    # Negative headroom also tests failure of the initial small Host buffer.
    options = []
    target = "http://alice:secret@origin.test/path?query=1#fragment"
    if kind == "ftp":
        target = "ftp://origin.test/path"
        options = ["-u", "a b:p@ss"]
    elif kind == "host":
        options = ["-H", "Host: " + "h" * 60000]
    elif kind == "origin":
        target = "http://" + "h" * 60000 + "/path"
    elif kind == "mime":
        target = "http://origin.test/path"
        options = ["-H", "Expect:"]
        for index in range(parts):
            options += ["-F", f"field{index}=value"]
    allocation_env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="0",
                          MALLOC_TOP_PAD_="0", GLIBC_TUNABLES="glibc.malloc.tcache_count=0")
    if kind == "mime":
        # Keep the form's small header allocations in the heap. Varying the
        # number of parts exhausts it after header preparation, at the reader.
        allocation_env["MALLOC_MMAP_MAX_"] = "0"
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        process = subprocess.Popen(
            [run_cli.binary, "-q", "--noproxy", "", "-sS", "--max-time", "5",
             "--preproxy", f"socks5h://127.0.0.1:{listener.getsockname()[1]}",
             "--proxy", "http://proxy.test:8080", *options, target],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=allocation_env)
        request = b""
        try:
            conn, _ = listener.accept()
            with conn, conn.makefile("rb") as stream:
                conn.settimeout(6)
                assert stream.read(3) == b"\x05\x01\x00"
                conn.sendall(b"\x05\x00")
                assert stream.read(4) == b"\x05\x01\x00\x03"
                length = stream.read(1)[0]
                assert stream.read(length) == b"proxy.test"
                assert stream.read(2) == (8080).to_bytes(2, "big")
                status = Path(f"/proc/{process.pid}/status").read_text()
                vm_kib = int(next(line for line in status.splitlines()
                                  if line.startswith("VmSize:")).split()[1])
                old = resource.prlimit(process.pid, resource.RLIMIT_AS)
                resource.prlimit(process.pid, resource.RLIMIT_AS,
                                 (vm_kib * 1024 + pages * 4096, old[1]))
                conn.sendall(b"\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x50")
                request = stream.readline()
                if request:
                    headers = {}
                    while True:
                        line = stream.readline()
                        if line in (b"\r\n", b"\n", b""):
                            break
                        name, value = line.split(b":", 1)
                        headers[name.lower()] = value.strip()
                    if b"content-length" in headers:
                        stream.read(int(headers[b"content-length"]))
                    conn.sendall(response(b"limited-ok"))
            stdout, stderr = process.communicate(timeout=7)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
    assert process.returncode in (0, 27), (kind, pages, stdout, stderr)
    if process.returncode == 27:
        assert stdout == b""
        assert stderr in (
            b"curl: (27) Out of memory\n",
            b"curl: (27) could not allocate xfer_buf of 102400 bytes\n",
        ), (kind, pages, stderr)
    else:
        assert request
        assert (stdout, stderr) == (b"limited-ok", b"")
    if request:
        expected = (b"POST" if kind.startswith("mime") else b"GET") + b" "
        expected += (b"ftp://a%20b:p%40ss@origin.test/path" if kind == "ftp"
                     else target.encode() if kind in ("origin", "mime")
                     else b"http://origin.test/path?query=1")
        assert request == expected + b" HTTP/1.1\r\n"
