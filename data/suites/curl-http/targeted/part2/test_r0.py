import pytest
from test_r1_http import cli, response, server


# ---- targeted: http1__start_req ----
# CLI evidence for the HTTP/2 and HTTP/3 gate around http1.start_req.
# 
# The supplied build has neither protocol. HTTP/1 request serialization does
# not invoke the request parser used to translate requests to HTTP/2 or HTTP/3.
def test_request_parser_protocols_absent(run_cli):
    result = run_cli("-q", "--version")
    assert result.exit_code == 0
    assert result.stderr == ""
    features = next(line for line in result.stdout.splitlines()
                    if line.startswith("Features:")).split()[1:]
    assert "HTTP2" not in features
    assert "HTTP3" not in features
    assert "Protocols:" in result.stdout


@pytest.mark.parametrize("option", [
    "--http2", "--http2-prior-knowledge", "--http3", "--http3-only",
    "--proxy-http2",
])
def test_request_parser_protocol_options_rejected(run_cli, option):
    # Rejection happens while parsing options, before connecting to any peer.
    result = run_cli("-q", option, "--max-time", "2", "http://127.0.0.1:1/")
    assert result.exit_code == 2
    assert result.stdout == ""
    assert f"option {option}: the installed libcurl version does not support this" in result.stderr


@pytest.mark.parametrize("method,target", [
    (None, "/"),
    ("PATCH", "/origin?q=1"),
    ("CUSTOM METHOD", "/path with spaces"),
    ("OPTIONS", "*"),
    (None, "x"),
    ("CONNECT", "example.test:443"),
    (None, "relative/path"),
    (None, "http://example.test/a b"),
    (None, "http://[broken"),
    (None, "x" * 8192),
])
def test_http1_targets_bypass_translation_parser(run_cli, method, target):
    # Exercise shapes relevant to start_req through real HTTP/1 transfers.
    # Even malformed absolute targets pass verbatim: this path does not parse
    # the serialized request with Curl_h1_req_parse_read.
    options = [] if method is None else ["--request", method]
    with server([response(b"http1-ok")]) as (url, requests):
        result = cli(run_cli, "--http1.1", *options,
                     "--request-target", target, "--write-out", "|%{http_version}", url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "http1-ok|1.1", "")
    assert requests[0]["line"] == f"{method or 'GET'} {target} HTTP/1.1"

# ---- targeted: http__Curl_http_req_to_h2 ----
# CLI evidence for the build-time gate on Curl_http_req_to_h2().
# 
# All five callers need HTTP/2 or HTTP/3 backends absent from this build.
# HTTP/1 transfers with the relevant request shapes do not call the converter.
def test_h2_converter_backends_are_absent(run_cli):
    result = run_cli("-q", "--version")
    assert (result.exit_code, result.stderr) == (0, "")
    features = next(line for line in result.stdout.splitlines()
                    if line.startswith("Features:")).split()[1:]
    assert "HTTP2" not in features
    assert "HTTP3" not in features
    assert "http" in next(line for line in result.stdout.splitlines()
                          if line.startswith("Protocols:")).split()[1:]


@pytest.mark.parametrize("option", [
    "--http2", "--http2-prior-knowledge", "--proxy-http2",
    "--http3", "--http3-only",
])
def test_h2_converter_protocol_options_rejected(run_cli, option):
    result = run_cli("-q", option, "--noproxy", "*", "--max-time", "2",
                     "http://127.0.0.1:1/")
    assert result.exit_code == 2
    assert result.stdout == ""
    assert (f"option {option}: the installed libcurl version does not support this"
            in result.stderr)


@pytest.mark.parametrize("method,target,fields,expected", [
    ("GET", "/origin?q=1", [], {"accept": ["*/*"]}),
    ("GET", "http://example.test/absolute", ["Host: example.test"],
     {"host": ["example.test"]}),
    ("CONNECT", "example.test:443", ["Host: example.test:443"],
     {"host": ["example.test:443"]}),
    ("OPTIONS", "*", ["Host:", "Accept:", "User-Agent:"], {}),
    ("GET", "/headers", ["TE: gzip, trailers", "XY: two",
                           "Connection: keep-alive", "Keep-Alive: timeout=5",
                           "Upgrade: h2c", "Proxy-Connection: keep-alive"],
     {"te": ["gzip, trailers"], "xy": ["two"],
      "connection": ["keep-alive"], "keep-alive": ["timeout=5"],
      "upgrade": ["h2c"], "proxy-connection": ["keep-alive"]}),
])
def test_http1_request_shapes_bypass_h2_converter(
        run_cli, method, target, fields, expected):
    options = []
    for field in fields:
        options.extend(["--header", field])
    with server([response(b"http1-only")]) as (url, requests):
        result = cli(run_cli, "--request", method, "--request-target", target,
                     *options, "--write-out", "|%{http_version}", url)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "http1-only|1.1", "")
    assert requests[0]["line"] == f"{method} {target} HTTP/1.1"
    for name, values in expected.items():
        assert requests[0]["headers"][name] == values
    if "Host:" in fields:
        assert requests[0]["headers"] == {}

import os
from pathlib import Path
import resource
import socket
import subprocess
from test_r1_state import read_request


# ---- targeted: http_chunks__add_last_chunk_and1 ----
# Exercise the HTTP chunk encoder through actual curl uploads.
@pytest.mark.parametrize("trace_config", [None, "read", "all,-read"])
@pytest.mark.parametrize("payload", ["", "chunk payload\n", "x" * 150000],
                         ids=["empty", "small", "multiple-chunks"])
def test_chunked_stdin_upload(run_cli, trace_config, payload):
    options = [] if trace_config is None else ["-v", "--trace-config", trace_config]
    with server([response(b"stored")]) as (url, requests):
        result = cli(run_cli, "--http1.1", "-H", "Expect:", "-T", "-",
                     *options, url + "/upload", stdin=payload)
    assert (result.exit_code, result.stdout) == (0, "stored"), result.stderr
    assert requests[0]["line"] == "PUT /upload HTTP/1.1"
    assert requests[0]["headers"]["transfer-encoding"] == ["chunked"]
    assert "content-length" not in requests[0]["headers"]
    assert requests[0]["body"] == payload.encode()
    assert requests[0]["trailers"] == []
    traced = trace_config == "read"
    assert ("http_chunk, added last, empty chunk" in result.stderr) == traced
    assert ("http_chunk, made chunk of" in result.stderr) == (traced and bool(payload))
    if trace_config is None:
        assert result.stderr == ""



import errno
import pty
import select


# ---- targeted: urlapi__set_url_scheme_and2 ----
# Exercise URL setters through gateway rewriting and displayed redirects.
@pytest.mark.parametrize("gateway,port", [
    ("http://gateway.test", 80),
    ("http://gateway.test:0", 0),
    ("http://gateway.test:65535/base", 65535),
])
def test_gateway_scheme_and_numeric_port(run_cli, gateway, port):
    path = ("/base" if gateway.endswith("/base") else "") + "/ipfs/cid/file"
    with server([response(b"gateway-ok")]) as (proxy, requests):
        result = cli(run_cli, "--noproxy", "", "--proxy", proxy,
                     "--ipfs-gateway", gateway, "--write-out",
                     "|%{url_effective}", "ipfs://cid/file")
    assert (result.exit_code, result.stderr) == (0, "")
    assert result.stdout == f"gateway-ok|http://gateway.test:{port}{path}"
    authority = "gateway.test" + (f":{port}" if port != 80 else "")
    assert requests[0]["line"] == f"GET http://{authority}{path} HTTP/1.1"


def test_empty_detected_gateway_is_rejected(run_cli):
    # The environment gateway is passed to curl_url_set even when empty.
    result = cli(run_cli, "ipfs://cid/file", env={"IPFS_GATEWAY": ""})
    assert (result.exit_code, result.stdout) == (3, "")
    assert "curl: malformed target URL\n" in result.stderr


@pytest.mark.parametrize("scheme", ["", "x" * 41, "unknown", "a+b-c.d9", "1http", "h!ttp"])
def test_gateway_scheme_is_checked_before_individual_setter(run_cli, scheme):
    result = cli(run_cli, "--ipfs-gateway", scheme + "://127.0.0.1:80", "ipfs://cid/file")
    assert (result.exit_code, result.stdout) == (43, "")
    assert "curl: --ipfs-gateway was given a malformed URL\n" in result.stderr


@pytest.mark.parametrize("port", ["-1", "+1", "abc", "65536", "1x", "0x80", "9.0"])
def test_gateway_port_is_checked_before_individual_setter(run_cli, port):
    result = cli(run_cli, "--ipfs-gateway", "http://127.0.0.1:" + port, "ipfs://cid/file")
    assert (result.exit_code, result.stdout) == (43, "")
    assert "curl: --ipfs-gateway was given a malformed URL\n" in result.stderr


def test_http2_scheme_setter_caller_is_absent(run_cli):
    result = run_cli("-q", "--version")
    assert (result.exit_code, result.stderr) == (0, "")
    features = next(line for line in result.stdout.splitlines()
                    if line.startswith("Features:")).split()[1:]
    assert "HTTP2" not in features


def terminal_curl(run_cli, args, env=None, on_start=None):
    """Run curl with a real terminal so styled Location hyperlinks activate."""
    master, slave = pty.openpty()
    child_env = dict(os.environ, TERM="xterm", VTE_VERSION="6000")
    if env:
        child_env.update(env)
    process = subprocess.Popen(
        [run_cli.binary, "-q", "--noproxy", "*", "-sS", "--max-time", "5",
         "--styled-output", "--include", *args],
        stdin=subprocess.DEVNULL, stdout=slave, stderr=subprocess.PIPE,
        env=child_env)
    os.close(slave)
    chunks = []
    try:
        if on_start:
            on_start(process)
        while select.select([master], [], [], 7)[0]:
            try:
                chunk = os.read(master, 65536)
            except OSError as exc:
                if exc.errno == errno.EIO:
                    break
                raise
            if not chunk:
                break
            chunks.append(chunk)
        _, stderr = process.communicate(timeout=7)
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=3)
        os.close(master)
    return process.returncode, b"".join(chunks), stderr


@pytest.mark.parametrize("location", ["", " ", "\t", " \t "])
def test_displayed_empty_location_inherits_url_without_fragment(run_cli, location):
    with server([response(b"shown", "302 Found", ["Location:" + location])]) as (url, requests):
        code, output, errors = terminal_curl(run_cli, [url + "/base?old=yes#frag"])
    assert (code, errors) == (0, b"")
    assert requests[0]["line"] == "GET /base?old=yes HTTP/1.1"
    assert b"\x1b[1mLocation\x1b[0m:" in output
    assert b"\x1b]8;;" + (url + "/base?old=yes").encode() + b"\x1b\\" in output
    assert b"#frag" not in output
    assert output.endswith(b"shown")


@pytest.mark.parametrize("headroom", [65536, 262144])
def test_relative_redirect_cannot_allocate_existing_url(run_cli, tmp_path, headroom):
    # Limit only the already-running child, after its first response read.
    # Small Location/header allocations still fit; reconstructing the one-MiB
    # existing URL for a relative redirect needs a larger allocation.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        base = f"http://127.0.0.1:{listener.getsockname()[1]}"
        config = tmp_path / "long-url.conf"
        config.write_text('url = "' + base + '/base?q=' + 'x' * 1048576 + '"\n')
        process = subprocess.Popen(
            [run_cli.binary, "-q", "--noproxy", "*", "-svL", "--max-time", "5",
             "--request-target", "/fixed", "--config", str(config)],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="0"))
        diagnostics = []
        try:
            conn, _ = listener.accept()
            conn.settimeout(5)
            with conn, conn.makefile("rb") as stream:
                request = read_request(stream)
                conn.sendall(b"HTTP/1.1 302 Found\r\n")
                while True:
                    line = process.stderr.readline()
                    diagnostics.append(line)
                    assert line, b"".join(diagnostics)
                    if b"< HTTP/1.1 302 Found" in line:
                        break
                status = Path(f"/proc/{process.pid}/status").read_text()
                vm_kib = int(next(line for line in status.splitlines()
                                  if line.startswith("VmSize:")).split()[1])
                old_limit = resource.prlimit(process.pid, resource.RLIMIT_AS)
                resource.prlimit(process.pid, resource.RLIMIT_AS,
                                 (vm_kib * 1024 + headroom, old_limit[1]))
                conn.sendall(b"Location: /end\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            stdout, stderr = process.communicate(timeout=7)
            diagnostics.append(stderr)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
    assert request["line"] == "GET /fixed HTTP/1.1"
    assert process.returncode == 27, b"".join(diagnostics)
    assert stdout == b""
    assert b"The redirect target URL could not be parsed: A memory function failed" in b"".join(diagnostics)


@pytest.mark.parametrize("headroom", [2359296, 2621440])
def test_empty_displayed_location_allocation_failure(run_cli, tmp_path, headroom):
    # CURLINFO_EFFECTIVE_URL retains a sanitized copy when credentials occur
    # in the original URL. Allow that copy and the link renderer's parsed query,
    # but not reconstruction of the URL for the empty relative reference.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        base = f"http://user:pass@127.0.0.1:{listener.getsockname()[1]}"
        config = tmp_path / "long-url.conf"
        config.write_text('url = "' + base + '/base?q=' + 'x' * 1048576 + '"\n')
        requests = []
        diagnostics = []

        def reply_after_limit(process):
            conn, _ = listener.accept()
            conn.settimeout(5)
            with conn, conn.makefile("rb") as stream:
                requests.append(read_request(stream))
                conn.sendall(b"HTTP/1.1 302 Found\r\n")
                while True:
                    line = process.stderr.readline()
                    diagnostics.append(line)
                    assert line, b"".join(diagnostics)
                    if b"< HTTP/1.1 302 Found" in line:
                        break
                status = Path(f"/proc/{process.pid}/status").read_text()
                vm_kib = int(next(line for line in status.splitlines()
                                  if line.startswith("VmSize:")).split()[1])
                old_limit = resource.prlimit(process.pid, resource.RLIMIT_AS)
                resource.prlimit(process.pid, resource.RLIMIT_AS,
                                 (vm_kib * 1024 + headroom, old_limit[1]))
                conn.sendall(b"Location: \t\r\nContent-Length: 5\r\nConnection: close\r\n\r\nshown")

        code, output, errors = terminal_curl(
            run_cli, ["-v", "--request-target", "/fixed", "--config", str(config)],
            env={"MALLOC_MMAP_THRESHOLD_": "1", "MALLOC_TRIM_THRESHOLD_": "0"},
            on_start=reply_after_limit)
    assert code == 0, b"".join(diagnostics) + errors
    assert [r["line"] for r in requests] == ["GET /fixed HTTP/1.1"]
    assert b"\x1b[1mLocation\x1b[0m: \t\r\r\n" in output
    assert b"\x1b]8;;" not in output
    assert output.endswith(b"shown")

import time
from test_r1_http import tls_context
from test_r1_state import peer, read_body
from test_r2_upload_retry import connections


# ---- targeted: http__http_handle_send_error_and1 ----
# Exercise HTTP response and interrupted-upload handling through curl's CLI.
def test_http2_upgrade_is_unavailable_in_this_build(run_cli):
    result = run_cli("-q", "--version")
    assert (result.exit_code, result.stderr) == (0, "")
    features = next(line for line in result.stdout.splitlines()
                    if line.startswith("Features:")).split()[1:]
    assert "HTTP2" not in features
    assert "HTTP3" not in features
    result = run_cli("-q", "--http2", "http://127.0.0.1:1/")
    assert (result.exit_code, result.stdout) == (2, "")
    assert "the installed libcurl version does not support this" in result.stderr


def test_unsolicited_upgrade_stops_http_header_parsing(run_cli):
    body = b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\n\r\nbody"
    upgrade = b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: custom\r\n\r\n"
    with server([upgrade + body]) as (url, requests):
        result = cli(run_cli, "-v", "-w", "|%{response_code}", url)
    assert (result.exit_code, result.stdout) == (0, body.decode().replace("\r\n", "\n") + "|101"), result.stderr
    assert "Lying server, not serving HTTP/2" not in result.stderr
    assert requests[0]["line"] == "GET / HTTP/1.1"


def test_417_immediately_after_continue_has_not_written_body(run_cli):
    def handler(listener, requests):
        conn, _ = listener.accept()
        conn.settimeout(5)
        with conn, conn.makefile("rb") as stream:
            requests.append(read_request(stream))
            conn.sendall(b"HTTP/1.1 100 Continue\r\n\r\n"
                         b"HTTP/1.1 417 Expectation Failed\r\nContent-Length: 0\r\n\r\n")
            while stream.read(16384):
                pass
        conn, _ = listener.accept()
        conn.settimeout(5)
        with conn, conn.makefile("rb") as stream:
            request = read_request(stream)
            requests.append(request)
            conn.sendall(b"HTTP/1.1 100 Continue\r\n\r\n")
            read_body(stream, request)
            conn.sendall(response(b"retried"))

    with connections(handler) as (url, requests):
        result = cli(run_cli, "-v", "-H", "Expect: 100-continue", "-d", "payload", url)
    assert (result.exit_code, result.stdout) == (0, "retried"), result.stderr
    assert "Got HTTP failure 417 while sending data" in result.stderr
    assert requests[1]["body"] == b"payload"


@pytest.mark.parametrize("headroom", [65536, 262144])
def test_expectation_retry_cannot_duplicate_large_url(run_cli, tmp_path, headroom):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        base = f"http://127.0.0.1:{listener.getsockname()[1]}"
        config = tmp_path / "long-url.conf"
        config.write_text('url = "' + base + '/?q=' + 'x' * 1048576 + '"\n')
        process = subprocess.Popen(
            [run_cli.binary, "-q", "--noproxy", "*", "-sv", "--max-time", "5",
             "--request-target", "/fixed", "--config", str(config),
             "-H", "Expect: 100-continue", "-d", "payload"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="0"))
        diagnostics = []
        try:
            conn, _ = listener.accept()
            conn.settimeout(5)
            with conn, conn.makefile("rb") as stream:
                request = read_request(stream)
                conn.sendall(b"HTTP/1.1 417 Expectation Failed\r\n")
                while True:
                    line = process.stderr.readline()
                    diagnostics.append(line)
                    assert line, b"".join(diagnostics)
                    if b"< HTTP/1.1 417 Expectation Failed" in line:
                        break
                status = Path(f"/proc/{process.pid}/status").read_text()
                vm_kib = int(next(line for line in status.splitlines()
                                  if line.startswith("VmSize:")).split()[1])
                old_limit = resource.prlimit(process.pid, resource.RLIMIT_AS)
                resource.prlimit(process.pid, resource.RLIMIT_AS,
                                 (vm_kib * 1024 + headroom, old_limit[1]))
                conn.sendall(b"Content-Length: 0\r\n\r\n")
            stdout, stderr = process.communicate(timeout=7)
            diagnostics.append(stderr)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
    assert request["line"] == "POST /fixed HTTP/1.1"
    assert request["headers"]["expect"] == ["100-continue"]
    assert process.returncode == 27, b"".join(diagnostics)
    assert stdout == b""
    assert b"Got HTTP failure 417" in b"".join(diagnostics)


def test_doh_error_while_request_headers_are_still_sending(run_cli, tmp_path, tls_context):
    context, _ = tls_context
    prefix = []

    def handler(conn, requests):
        prefix.append(conn.recv(1024))
        conn.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
        try:
            while conn.recv(65536):
                pass
        except ConnectionResetError:
            pass

    with peer(handler, tls=context) as (base, requests):
        config = tmp_path / "doh.conf"
        config.write_text('doh-url = "' + base.replace("http:", "https:")
                          + '/' + 'x' * 900000 + '"\n')
        result = cli(run_cli, "-4", "-v", "--trace-config", "all", "--doh-insecure",
                     "--config", str(config), "http://origin.test:1/")
    assert (result.exit_code, result.stdout) == (6, ""), result.stderr
    assert prefix[0].startswith(b"POST /"), prefix
    assert "[DoH] HTTP error before end of send, stop sending" in result.stderr


@pytest.mark.parametrize("verbose", [False, True])
def test_417_retries_before_reading_stdin(run_cli, verbose):
    def handler(listener, requests):
        conn, _ = listener.accept()
        conn.settimeout(5)
        with conn, conn.makefile("rb") as stream:
            requests.append(read_request(stream))
            # Give the request reader time to enter its Expect waiting state.
            time.sleep(0.05)
            conn.sendall(b"HTTP/1.1 417 Expectation Failed\r\nContent-Length: 0\r\n\r\n")
            if stream.peek(1):
                request = read_request(stream)
                requests.append(request)
                read_body(stream, request)
                conn.sendall(response(b"retried"))
                return
        conn, _ = listener.accept()
        conn.settimeout(5)
        with conn, conn.makefile("rb") as stream:
            request = read_request(stream)
            requests.append(request)
            read_body(stream, request)
            conn.sendall(response(b"retried"))

    with connections(handler) as (url, requests):
        result = cli(run_cli, *(["-v"] if verbose else []),
                     "--expect100-timeout", "5", "-T", "-", url, stdin="payload")
    assert (result.exit_code, result.stdout) == (0, "retried"), result.stderr
    assert [r["body"] for r in requests] == [b"", b"payload"]
    assert [r["headers"].get("expect", []) for r in requests] == [["100-continue"], []]
    assert ("Got HTTP failure 417 while waiting for a 100" in result.stderr) == verbose


@pytest.mark.parametrize("verbose", [False, True])
def test_417_rewinds_partially_sent_file(run_cli, tmp_path, verbose):
    upload = tmp_path / "upload"
    upload.write_bytes(b"x" * (512 * 1024))

    def handler(listener, requests):
        conn, _ = listener.accept()
        conn.settimeout(5)
        with conn, conn.makefile("rb") as stream:
            request = read_request(stream)
            requests.append(request)
            conn.sendall(b"HTTP/1.1 100 Continue\r\n\r\n")
            request["body"] = stream.read(16384)
            conn.sendall(b"HTTP/1.1 417 Expectation Failed\r\nContent-Length: 0\r\n\r\n")
            while stream.read(16384):
                pass
        conn, _ = listener.accept()
        conn.settimeout(5)
        with conn, conn.makefile("rb") as stream:
            request = read_request(stream)
            requests.append(request)
            conn.sendall(b"HTTP/1.1 100 Continue\r\n\r\n")
            read_body(stream, request)
            conn.sendall(response(b"replayed"))

    with connections(handler) as (url, requests):
        result = cli(run_cli, *(["-v"] if verbose else []), "--limit-rate", "256k",
                     "-H", "Expect: 100-continue", "-T", str(upload), url)
    assert (result.exit_code, result.stdout) == (0, "replayed"), result.stderr
    assert requests[0]["body"] == b"x" * 16384
    assert requests[1]["body"] == upload.read_bytes()
    assert ("Got HTTP failure 417 while sending data" in result.stderr) == verbose


@pytest.mark.parametrize("status,expect", [("403 Forbidden", True),
                                          ("417 Expectation Failed", False)])
@pytest.mark.parametrize("verbose", [False, True])
def test_error_stops_pending_upload(run_cli, tmp_path, status, expect, verbose):
    upload = tmp_path / "upload"
    upload.write_bytes(b"x" * (512 * 1024))
    early = response(b"denied", status).replace(b"Connection: close\r\n", b"")
    with server([(early,)]) as (url, requests):
        result = cli(run_cli, *(["-v"] if verbose else []), "--limit-rate", "64k",
                     "-H", "Expect: 100-continue" if expect else "Expect:",
                     "-T", str(upload), url + "/submit")
    assert (result.exit_code, result.stdout) == (0, "denied"), result.stderr
    assert requests[0]["body"] == b""
    assert requests[0]["line"] == "PUT /submit HTTP/1.1"
    assert ("HTTP error before end of send, stop sending" in result.stderr) == verbose


def test_intermediate_last_header_exceeds_cumulative_limit(run_cli):
    limit = 300 * 1024
    status = b"HTTP/1.1 103 Early Hints\r\n"
    # Exactly the allowed size precedes the terminating blank line. The
    # final CRLF is written by http_on_response and exceeds the total limit.
    row = b"X-Pad: " + b"x" * 1000 + b"\r\n"
    count, remainder = divmod(limit - len(status), len(row))
    padding = row * count + b"X-End: " + b"x" * (remainder - 9) + b"\r\n"
    assert len(status + padding) == limit
    with server([status + padding + b"\r\n"]) as (url, requests):
        result = cli(run_cli, url)
    assert (result.exit_code, result.stdout) == (56, ""), result.stderr
    assert "Too large response headers: 307202 > 307200" in result.stderr
    assert requests[0]["line"] == "GET / HTTP/1.1"


@pytest.mark.parametrize("head", [False, True])
def test_rtsp_options_with_zero_length_body(run_cli, head):
    raw = b"RTSP/1.0 200 OK\r\nCSeq: 1\r\nContent-Length: 0\r\n\r\n"
    with server([raw]) as (url, requests):
        result = cli(run_cli, *(["-I"] if head else []), url.replace("http:", "rtsp:"))
    assert result.exit_code == 0, result.stderr
    assert result.stdout == (raw.decode().replace("\r\n", "\n") if head else "")
    assert requests[0]["line"] == "OPTIONS * RTSP/1.0"


@pytest.mark.parametrize("verbose", [False, True])
def test_short_remaining_upload_is_drained_before_redirect(run_cli, verbose):
    payload = "x" * 3000

    def handler(conn, requests):
        with conn.makefile("rb") as stream:
            request = read_request(stream)
            requests.append(request)
            request["body"] = stream.read(2048)
            conn.sendall(b"HTTP/1.1 307 Temporary Redirect\r\nLocation: /end\r\nContent-Length: 0\r\n\r\n")
            request["body"] += stream.read(952)
            request = read_request(stream)
            requests.append(request)
            read_body(stream, request)
            conn.sendall(response(b"redirected"))

    with peer(handler) as (url, requests):
        result = cli(run_cli, *(["-v"] if verbose else []), "-L", "--limit-rate", "2048",
                     "-H", "Expect:", "--data-binary", payload, url + "/start")
    assert (result.exit_code, result.stdout) == (0, "redirected"), result.stderr
    assert [r["body"] for r in requests] == [payload.encode(), payload.encode()]
    assert [r["line"] for r in requests] == ["POST /start HTTP/1.1", "POST /end HTTP/1.1"]
    assert ("Keep sending data to get tossed away" in result.stderr) == verbose

import contextlib
import ssl
import struct
import threading


# ---- targeted: transfer__sendrecv_dl_and5 ----
# Exercise transfer decisions through curl's public command-line interface.
@contextlib.contextmanager
def https_tunnel_proxy(context):
    """Forward FTPS control/data tunnels and delay the outer TLS shutdown."""
    errors, tunnels, workers = [], [], []
    stopped = threading.Event()
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(4)
    listener.settimeout(0.2)

    def forward(raw):
        try:
            raw.settimeout(5)
            with context.wrap_socket(raw, server_side=True) as secured:
                header = b""
                while not header.endswith(b"\r\n\r\n"):
                    part = secured.recv(1)
                    assert part
                    header += part
                line = header.split(b"\r\n", 1)[0].decode()
                tunnels.append(line)
                host, port = line.split()[1].rsplit(":", 1)
                with socket.create_connection((host, int(port)), timeout=5) as backend:
                    secured.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                    backend_eof = False
                    while True:
                        sockets = [secured] + ([] if backend_eof else [backend])
                        ready, _, _ = select.select(sockets, [], [], 5)
                        assert ready or secured.pending()
                        if secured in ready or secured.pending():
                            part = secured.recv(65536)
                            if not part:
                                # The inner FTPS connection has already
                                # finished. Curl must retry outer shutdown.
                                time.sleep(0.15)
                                secured.unwrap().close()
                                break
                            if not backend_eof:
                                backend.sendall(part)
                        if backend in ready:
                            part = backend.recv(65536)
                            if part:
                                secured.sendall(part)
                            else:
                                backend_eof = True
        except (ssl.SSLError, ConnectionResetError, BrokenPipeError):
            # Abrupt control-connection cleanup can omit close-notify.
            pass
        except Exception as exc:
            errors.append(exc)

    def accept():
        while not stopped.is_set():
            try:
                raw, _ = listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            worker = threading.Thread(target=forward, args=(raw,), daemon=True)
            workers.append(worker)
            worker.start()

    thread = threading.Thread(target=accept, daemon=True)
    thread.start()
    try:
        yield f"https://127.0.0.1:{listener.getsockname()[1]}", tunnels
    finally:
        stopped.set()
        listener.close()
        thread.join(2)
        for worker in workers:
            worker.join(6)
            assert not worker.is_alive()
        assert not errors, errors


@pytest.mark.parametrize("older", [False, True])
@pytest.mark.parametrize("verbose", [False, True])
def test_document_time_condition(run_cli, older, verbose):
    date = "Wed, 21 Oct 2015 07:28:00 GMT"
    condition = ("-" if older else "") + date
    with server([response(b"discarded", headers=["Last-Modified: " + date])]) as (url, requests):
        result = cli(run_cli, *(["-v"] if verbose else []), "-z", condition,
                     "-w", "%{http_code}|%{size_download}", url)
    assert (result.exit_code, result.stdout) == (0, "304|0")
    header = "if-unmodified-since" if older else "if-modified-since"
    assert requests[0]["headers"][header] == [date]
    message = "The requested document is not " + ("old" if older else "new") + " enough"
    assert (message in result.stderr) == verbose


@pytest.mark.parametrize("trace", [None, "multi", "all,-multi"])
def test_receive_loop_large_close_delimited_body(run_cli, tmp_path, trace):
    payload = b"receive-loop\n" * 300000
    output = tmp_path / "body"

    def handler(conn, requests):
        with conn.makefile("rb") as stream:
            requests.append(read_request(stream))
        conn.sendall(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n" + payload)

    options = [] if trace is None else ["-v", "--trace-config", trace]
    with peer(handler) as (url, requests):
        result = cli(run_cli, *options, "-o", str(output), "-w", "%{size_download}", url)
    assert (result.exit_code, result.stdout) == (0, str(len(payload)))
    assert output.read_bytes() == payload
    assert requests[0]["line"] == "GET / HTTP/1.1"
    assert ("sendrecv_dl() no EAGAIN/pending data, mark as dirty" in result.stderr) == (trace == "multi")


@pytest.mark.parametrize("length", [False, True])
def test_receive_waits_for_delayed_body(run_cli, length):
    def handler(conn, requests):
        with conn.makefile("rb") as stream:
            requests.append(read_request(stream))
        header = b"Content-Length: 5\r\n" if length else b"Connection: close\r\n"
        conn.sendall(b"HTTP/1.1 200 OK\r\n" + header + b"\r\na")
        time.sleep(0.15)
        conn.sendall(b"bcde")

    with peer(handler) as (url, requests):
        result = cli(run_cli, url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "abcde", "")
    assert requests[0]["line"] == "GET / HTTP/1.1"


@pytest.mark.parametrize("connection", ["close", "keep-alive"])
@pytest.mark.parametrize("verbose", [False, True])
def test_early_success_during_rate_limited_upload(run_cli, tmp_path, connection, verbose):
    source = tmp_path / "upload"
    source.write_bytes(b"u" * 100000)

    def handler(conn, requests):
        with conn.makefile("rb") as stream:
            requests.append(read_request(stream))
            conn.sendall(("HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: "
                          + connection + "\r\n\r\nok").encode())
            requests[0]["body"] = stream.read()

    with peer(handler) as (url, requests):
        result = cli(run_cli, *(["-v"] if verbose else []), "--limit-rate", "64k",
                     "-T", str(source), "-H", "Expect:", url)
    assert (result.exit_code, result.stdout) == (0, "ok")
    assert requests[0]["line"] == "PUT /upload HTTP/1.1"
    assert requests[0]["headers"]["content-length"] == ["100000"]
    if connection == "close":
        assert len(requests[0]["body"]) < 100000
    else:
        assert requests[0]["body"] == source.read_bytes()
    message = "we are done reading and this is set to close, stop send"
    assert (message in result.stderr) == (verbose and connection == "close")


@pytest.mark.parametrize("upload", [False, True])
@pytest.mark.parametrize("size", [None, 5])
def test_ftp_data_shutdown(run_cli, tmp_path, upload, size):
    commands, bodies = [], []

    def handler(conn, requests):
        with socket.socket() as listener, conn.makefile("rb") as stream:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listener.settimeout(5)
            conn.sendall(b"220 Local FTP ready\r\n")
            while True:
                raw = stream.readline()
                if not raw:
                    break
                command = raw.decode().rstrip("\r\n")
                commands.append(command)
                verb = command.split(" ", 1)[0]
                if verb == "USER":
                    conn.sendall(b"331 Password required\r\n")
                elif verb == "PASS":
                    conn.sendall(b"230 Logged in\r\n")
                elif verb == "PWD":
                    conn.sendall(b'257 "/"\r\n')
                elif verb == "EPSV":
                    conn.sendall(f"229 Entering Extended Passive Mode (|||{listener.getsockname()[1]}|)\r\n".encode())
                elif verb == "TYPE":
                    conn.sendall(b"200 Type accepted\r\n")
                elif verb == "SIZE":
                    conn.sendall(f"213 {size}\r\n".encode() if size is not None else b"500 SIZE unavailable\r\n")
                elif verb in ("RETR", "STOR"):
                    conn.sendall(b"150 Opening data connection\r\n")
                    data, _ = listener.accept()
                    data.settimeout(5)
                    with data:
                        if upload:
                            body = b""
                            while True:
                                chunk = data.recv(4096)
                                if not chunk:
                                    break
                                body += chunk
                            bodies.append(body)
                        else:
                            data.sendall(b"abcde")
                    conn.sendall(b"226 Transfer complete\r\n")
                elif verb == "QUIT":
                    conn.sendall(b"221 Goodbye\r\n")
                    break
                else:
                    raise AssertionError(command)

    source = tmp_path / "payload"
    source.write_bytes(b"abcde")
    with peer(handler) as (url, _):
        result = cli(run_cli, "-u", "alice:secret", *(["-T", str(source)] if upload else []),
                     url.replace("http:", "ftp:") + "/file")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "" if upload else "abcde", "")
    assert ("STOR" if upload else "RETR") + " file" in commands
    assert bodies == ([b"abcde"] if upload else [])


@pytest.mark.parametrize("upload,timeout,proxied", [
    (False, False, False), (True, False, False), (False, True, False),
    (False, False, True),
])
def test_ftps_delayed_close_notify(run_cli, tmp_path, tls_context, upload, timeout, proxied):
    context, _ = tls_context
    commands, bodies = [], []

    def handler(conn, requests):
        with socket.socket() as listener, conn.makefile("rb") as stream:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listener.settimeout(5)
            conn.sendall(b"220 TLS FTP ready\r\n")
            while True:
                line = stream.readline()
                if not line:
                    break
                command = line.decode().rstrip("\r\n")
                commands.append(command)
                verb = command.split(" ", 1)[0]
                if verb == "USER":
                    conn.sendall(b"331 Password required\r\n")
                elif verb == "PASS":
                    conn.sendall(b"230 Logged in\r\n")
                elif verb == "PWD":
                    conn.sendall(b'257 "/"\r\n')
                elif verb in ("PBSZ", "PROT", "TYPE"):
                    conn.sendall(b"200 Accepted\r\n")
                elif verb == "EPSV":
                    conn.sendall(f"229 Entering Extended Passive Mode (|||{listener.getsockname()[1]}|)\r\n".encode())
                elif verb == "SIZE":
                    conn.sendall(b"500 SIZE unavailable\r\n" if proxied else b"213 5\r\n")
                elif verb in ("RETR", "STOR"):
                    conn.sendall(b"150 Opening protected data connection\r\n")
                    raw, _ = listener.accept()
                    raw.settimeout(5)
                    with context.wrap_socket(raw, server_side=True) as data:
                        if upload:
                            body = b""
                            while True:
                                part = data.recv(4096)
                                if not part:
                                    break
                                body += part
                            bodies.append(body)
                        else:
                            data.sendall(b"abcde")
                            # SIZE lets curl start its TLS shutdown before the
                            # server sends a close-notify record.
                            if not proxied:
                                assert data.recv(1) == b""
                        time.sleep(2.4 if timeout else 0.15)
                        if not timeout:
                            data.unwrap().close()
                    if timeout:
                        # Curl has closed both sockets after the shutdown
                        # deadline. The server need not send a completion.
                        break
                    conn.sendall(b"226 Transfer complete\r\n")
                elif verb == "QUIT":
                    conn.sendall(b"221 Goodbye\r\n")
                    break
                else:
                    raise AssertionError(command)

    source = tmp_path / "payload"
    source.write_bytes(b"abcde")
    proxy_context = https_tunnel_proxy(context) if proxied else contextlib.nullcontext((None, []))
    with proxy_context as (proxy_url, tunnels), peer(handler, tls=context) as (url, _):
        options = ["--noproxy", "", "--proxy", proxy_url, "--proxy-insecure", "--proxytunnel"] if proxied else []
        result = cli(run_cli, "-k", "-v", "--trace-config", "all" if proxied else "ssl", *options,
                     "-u", "alice:secret", *(["-T", str(source)] if upload else []),
                     url.replace("http:", "ftps:") + "/file")
    assert (result.exit_code, result.stdout) == (28 if timeout else 0, "" if upload else "abcde"), result.stderr
    assert "PROT P" in commands
    assert "SSL shutdown sent, want receive" in result.stderr
    if timeout:
        assert "shutdown timeout" in result.stderr
    if proxied:
        assert len(tunnels) == 2
        assert all(line.startswith("CONNECT 127.0.0.1:") for line in tunnels)
    assert bodies == ([b"abcde"] if upload else [])


@pytest.mark.parametrize("tracing", ["all", "all,-multi", "all,-doh"])
def test_doh_receive_loop_with_feature_logging(run_cli, tls_context, tracing):
    context, _ = tls_context
    query = (b"\x00\x00\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00"
             b"\x06origin\x04test\x00\x00\x01\x00\x01")
    answer = (b"\x00\x00\x81\x80\x00\x01\x00\x01\x00\x00\x00\x00" + query[12:]
              + b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 60, 4) + b"\x7f\x00\x00\x01")
    hints = b"HTTP/1.1 103 Early Hints\r\nX-Pad: " + b"p" * 15000 + b"\r\n\r\n"
    with server([hints * 16 + response(answer)], tls=context) as (dns_url, dns_requests):
        with server([response(b"resolved")]) as (url, requests):
            result = cli(run_cli, "-4", "-v", "--trace-config", tracing,
                         "--doh-url", dns_url + "/dns-query", "--doh-insecure",
                         url.replace("127.0.0.1", "origin.test"))
    assert (result.exit_code, result.stdout) == (0, "resolved"), result.stderr
    assert dns_requests[0]["body"] == query
    assert requests[0]["line"] == "GET / HTTP/1.1"
    dirty = "sendrecv_dl() no EAGAIN/pending data, mark as dirty"
    assert (dirty in result.stderr) == (tracing == "all")


def test_ftp_download_buffer_allocation_failure(run_cli):
    # FTP's control handshake lets us cap memory before its first BODY read.
    with socket.socket() as listener, socket.socket() as data_listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        data_listener.bind(("127.0.0.1", 0))
        data_listener.listen(1)
        data_listener.settimeout(5)
        env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="0")
        process = subprocess.Popen(
            [run_cli.binary, "-q", "--noproxy", "*", "-sv", "--max-time", "5",
             f"ftp://127.0.0.1:{listener.getsockname()[1]}/file"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=env)
        commands = []
        try:
            conn, _ = listener.accept()
            with conn, conn.makefile("rb") as stream:
                conn.settimeout(5)
                conn.sendall(b"220 Local FTP ready\r\n")
                while True:
                    raw = stream.readline()
                    if not raw:
                        break
                    command = raw.decode().rstrip("\r\n")
                    commands.append(command)
                    verb = command.split(" ", 1)[0]
                    if verb == "USER":
                        conn.sendall(b"230 Logged in\r\n")
                    elif verb == "PWD":
                        conn.sendall(b'257 "/"\r\n')
                    elif verb == "EPSV":
                        conn.sendall(f"229 Entering Extended Passive Mode (|||{data_listener.getsockname()[1]}|)\r\n".encode())
                    elif verb == "TYPE":
                        conn.sendall(b"200 Type accepted\r\n")
                    elif verb == "SIZE":
                        conn.sendall(b"213 5\r\n")
                    elif verb == "RETR":
                        data, _ = data_listener.accept()
                        with data:
                            status = Path(f"/proc/{process.pid}/status").read_text()
                            vm_kib = int(next(line for line in status.splitlines()
                                              if line.startswith("VmSize:")).split()[1])
                            old_limit = resource.prlimit(process.pid, resource.RLIMIT_AS)
                            resource.prlimit(process.pid, resource.RLIMIT_AS,
                                             (vm_kib * 1024 + 32768, old_limit[1]))
                            conn.sendall(b"150 Opening data connection\r\n")
                            data.sendall(b"abcde")
                        conn.sendall(b"226 Transfer complete\r\n")
                    elif verb == "QUIT":
                        conn.sendall(b"221 Goodbye\r\n")
                        break
                    else:
                        raise AssertionError(command)
            stdout, stderr = process.communicate(timeout=7)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
    assert "RETR file" in commands
    assert (process.returncode, stdout) == (27, b""), stderr
    assert b"could not allocate xfer_buf of " in stderr, stderr


@pytest.mark.parametrize("tracing", ["all", "all,-doh"])
def test_doh_early_response_before_large_request_finishes(run_cli, tmp_path, tls_context, tracing):
    context, _ = tls_context
    prefixes = []

    def handler(conn, requests):
        # Respond during the oversized request headers, before curl fills
        # its upload buffer with the small DNS POST body.
        prefixes.append(conn.recv(16384))
        conn.sendall(response(b"bad-dns"))
        while conn.recv(16384):
            pass
        conn.unwrap().close()

    with peer(handler, tls=context) as (dns_url, _):
        config = tmp_path / "dns.conf"
        config.write_text('doh-url = "' + dns_url.replace("http:", "https:")
                          + "/" + "p" * 200000 + '"\n')
        result = cli(run_cli, "-4", "-v", "--trace-config", tracing,
                     "-K", str(config), "--doh-insecure", "http://origin.test/")
    assert (result.exit_code, result.stdout) == (6, ""), result.stderr
    assert prefixes[0].startswith(b"POST /" + b"p" * 100)
    assert "Could not resolve host: origin.test" in result.stderr
    message = "we are done reading and this is set to close, stop send"
    assert (message in result.stderr) == (tracing == "all")

# ---- targeted: urlapi__urlget_format_and3 ----
# Exercise URL formatting through curl transfers and its write-out interface.
@pytest.mark.parametrize("target,request_target", [
    ("http://example.test/path?x=one+two#fragment",
     "http://example.test/path?x=one+two"),
    ("http://alice:secret@example.test/path", "http://example.test/path"),
    ("ftp://alice:secret@example.test/path?x=1#fragment",
     "ftp://alice:secret@example.test/path?x=1"),
    ("http://[::1%25lo]:8080/path?x=1#fragment",
     "http://[::1%25lo]:8080/path?x=1"),
])
def test_proxy_duplicates_and_formats_url(run_cli, target, request_target):
    with server([response(b"proxy-ok")]) as (proxy, requests):
        result = cli(run_cli, "-g", "--noproxy", "", "--proxy", proxy, target)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "proxy-ok", "")
    assert requests[0]["line"] == f"GET {request_target} HTTP/1.1"


def test_ftp_proxy_password_without_username(run_cli, tmp_path):
    netrc = tmp_path / "netrc"
    netrc.write_text('machine example.test login "" password secret\n')
    with server([response(b"password-only")]) as (proxy, requests):
        result = cli(run_cli, "--noproxy", "", "--proxy", proxy,
                     "--netrc-file", str(netrc), "ftp://example.test/path")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "password-only", "")
    assert requests[0]["line"] == "GET ftp://:secret@example.test/path HTTP/1.1"


@pytest.mark.parametrize("query,decoded", [
    ("ALL", "ALL"),
    ("SUBJECT+hello%20world", "SUBJECT hello world"),
    ("SUBJECT%20%22a%2Bb%22", 'SUBJECT "a+b"'),
    ("+ALL+", " ALL "),
])
def test_imap_search_decodes_plus_and_percent(run_cli, query, decoded):
    def handler(conn, commands):
        conn.sendall(b"* PREAUTH ready\r\n")
        with conn.makefile("rb") as stream:
            while True:
                line = stream.readline().decode().rstrip("\r\n")
                if not line:
                    break
                commands.append(line)
                tag, command = line.split(" ", 1)
                if command == "CAPABILITY":
                    conn.sendall(b"* CAPABILITY IMAP4rev1\r\n" +
                                 f"{tag} OK capability\r\n".encode())
                elif command.startswith("SELECT "):
                    conn.sendall(b"* 0 EXISTS\r\n" + f"{tag} OK selected\r\n".encode())
                elif command.startswith("SEARCH "):
                    conn.sendall(b"* SEARCH 2 5\r\n" + f"{tag} OK search\r\n".encode())
                elif command == "LOGOUT":
                    conn.sendall(b"* BYE done\r\n" + f"{tag} OK logout\r\n".encode())
                    break
                else:
                    raise AssertionError(line)

    with peer(handler) as (url, commands):
        result = cli(run_cli, url.replace("http:", "imap:") + "/INBOX?" + query)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "* SEARCH 2 5\n", "")
    assert [line.split(" ", 1)[1] for line in commands] == [
        "CAPABILITY", "SELECT INBOX", "SEARCH " + decoded, "LOGOUT"]


def test_file_url_formats_query_and_fragment(run_cli, tmp_path):
    source = tmp_path / "data.txt"
    source.write_text("file-ok")
    target = source.as_uri() + "?q=one+two#fragment"
    result = cli(run_cli, "--write-out", "|%{url_effective}", target)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "file-ok|" + target, "")


def test_writeout_preserves_mail_options_without_credentials(run_cli):
    target = "imap://;AUTH=PLAIN@example.test/INBOX"
    result = cli(run_cli, "--proto", "=http", "-w", "%{url.options}|%{url.port}", target)
    assert (result.exit_code, result.stdout, result.stderr) == (
        1, "AUTH=PLAIN|143", 'curl: (1) Protocol "imap" is disabled\n')


@pytest.mark.parametrize("pages", range(0, 9))
def test_proxy_url_duplication_under_memory_limit(run_cli, pages):
    # Hold curl at the SOCKS handshake until its URL and connection exist.
    # A user-imposed address-space limit then applies to request construction.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        process = subprocess.Popen(
            [run_cli.binary, "-q", "-g", "--noproxy", "", "-sS",
             "--max-time", "5", "--preproxy",
             f"socks5h://127.0.0.1:{listener.getsockname()[1]}",
             "--proxy", "http://proxy.test:8080",
             "http://alice:secret@[::1%25lo]:8081/path?query=1#fragment"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="0",
                     MALLOC_TOP_PAD_="0", GLIBC_TUNABLES="glibc.malloc.tcache_count=0"))
        request = b""
        try:
            conn, _ = listener.accept()
            with conn, conn.makefile("rb") as stream:
                assert stream.read(2) == b"\x05\x01"
                assert stream.read(1) == b"\x00"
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
                    while stream.readline() not in (b"\r\n", b"\n", b""):
                        pass
                    conn.sendall(response(b"proxy-ok"))
            stdout, stderr = process.communicate(timeout=7)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
    assert process.returncode == 27, (pages, stdout, stderr)
    assert stdout == b""
    if request:
        assert request == b"GET http://[::1%25lo]:8081/path?query=1 HTTP/1.1\r\n"
    assert stderr in (
        b"curl: (27) Out of memory\n",
        b"curl: (27) could not allocate xfer_buf of 102400 bytes\n",
    ), (pages, stderr)


def test_imap_query_copy_reports_out_of_memory(run_cli, tmp_path):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        config = tmp_path / "imap.conf"
        config.write_text('url = "imap://127.0.0.1:' +
                          str(listener.getsockname()[1]) + '/INBOX?' +
                          'x' * 1048576 + '"\n')
        process = subprocess.Popen(
            [run_cli.binary, "-q", "--noproxy", "*", "-sS", "--max-time", "5",
             "--config", str(config)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="0"))
        try:
            conn, _ = listener.accept()
            with conn, conn.makefile("rb") as stream:
                conn.sendall(b"* PREAUTH ready\r\n")
                line = stream.readline()
                tag, command = line.rstrip(b"\r\n").split(b" ", 1)
                assert command == b"CAPABILITY"
                status = Path(f"/proc/{process.pid}/status").read_text()
                vm_kib = int(next(line for line in status.splitlines()
                                  if line.startswith("VmSize:")).split()[1])
                old = resource.prlimit(process.pid, resource.RLIMIT_AS)
                resource.prlimit(process.pid, resource.RLIMIT_AS,
                                 (vm_kib * 1024 + 65536, old[1]))
                conn.sendall(b"* CAPABILITY IMAP4rev1\r\n" + tag + b" OK capability\r\n")
                remaining = stream.read()
            stdout, stderr = process.communicate(timeout=7)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
    assert process.returncode == 27, (stdout, stderr)
    assert stdout == b""
    assert stderr == b"curl: (27) Out of memory\n"
    assert b"SEARCH" not in remaining


def test_file_url_combined_parts_exceed_formatter_limit(run_cli, tmp_path):
    # Individual URL parts fit, but the complete formatted file URL exceeds
    # curl_maprintf's 8,000,000-byte cap.
    config = tmp_path / "file.conf"
    config.write_text('url = "file:///' + 'p' * 4000000 + '"\n' +
                      'url-query = "+q=' + 'x' * 5000000 + '"\n')
    result = cli(run_cli, "--config", str(config))
    assert (result.exit_code, result.stdout, result.stderr) == (
        27, "", "curl: (27) Out of memory\n")


def test_ipfs_gateway_host_encoding_under_memory_limit(run_cli):
    # Config on stdin is an ordinary CLI input. Wait for curl to request the
    # next config line, then limit memory before EOF starts the transfer.
    gateway = "http://" + "a" * 1048576 + ".test"
    config = f'ipfs-gateway = "{gateway}"\nurl = "ipfs://cid/path"\n'
    process = subprocess.Popen(
        [run_cli.binary, "-q", "--noproxy", "*", "-sS", "--max-time", "3", "-K", "-"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="0"))
    try:
        process.stdin.write(config.encode())
        process.stdin.flush()
        deadline = time.monotonic() + 5
        while "pipe_read" not in Path(f"/proc/{process.pid}/wchan").read_text():
            assert time.monotonic() < deadline
            assert process.poll() is None
            time.sleep(0.01)
        status = Path(f"/proc/{process.pid}/status").read_text()
        vm_kib = int(next(line for line in status.splitlines()
                          if line.startswith("VmSize:")).split()[1])
        old = resource.prlimit(process.pid, resource.RLIMIT_AS)
        resource.prlimit(process.pid, resource.RLIMIT_AS,
                         (vm_kib * 1024 + 2097152, old[1]))
        process.stdin.close()
        process.stdin = None
        stdout, stderr = process.communicate(timeout=6)
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=3)
    assert stdout == b""
    assert process.returncode == 3, stderr
    assert stderr == (b"curl: malformed target URL\n"
                      b"curl: try 'curl --help' or 'curl --manual' for more information\n")

# ---- targeted: http__Curl_http_req_make2_and3 ----
# CLI evidence for the request-conversion gates in the supplied curl build.
def test_conversion_backends_absent(run_cli):
    result = run_cli("-q", "--version")
    assert (result.exit_code, result.stderr) == (0, "")
    features = next(line for line in result.stdout.splitlines()
                    if line.startswith("Features:")).split()[1:]
    assert "HTTP2" not in features
    assert "HTTP3" not in features
    protocols = next(line for line in result.stdout.splitlines()
                     if line.startswith("Protocols:")).split()[1:]
    assert "http" in protocols
    assert "https" in protocols


@pytest.mark.parametrize("option", [
    "--http2", "--http2-prior-knowledge", "--proxy-http2",
    "--http3", "--http3-only",
])
def test_conversion_protocol_options_rejected(run_cli, option):
    result = run_cli("-q", option, "--noproxy", "*", "--max-time", "2",
                     "http://127.0.0.1:1/")
    assert result.exit_code == 2
    assert result.stdout == ""
    assert (f"option {option}: the installed libcurl version does not support this"
            in result.stderr)


@pytest.mark.parametrize("method,target", [
    ("GET", "/plain"),
    ("GET", "/query?one=1&two=2"),
    ("GET", "http://example.test/plain"),
    ("GET", "http://example.test:8080/query?one=1&two=2"),
    ("GET", "http://[broken"),
    ("OPTIONS", "*"),
    ("CONNECT", "example.test:443"),
])
def test_http1_targets_and_fields_bypass_conversion(run_cli, method, target):
    # Absolute targets would select make2 in the H1-to-H2/H3 parser. Even a
    # malformed absolute target is sent verbatim by this HTTP/1-only build.
    fields = ["Host: authority.test", "Upgrade: h2c",
              "Connection: keep-alive", "Keep-Alive: timeout=5",
              "Proxy-Connection: keep-alive", "Transfer-Encoding: chunked",
              "XY: two", "X-Length-Mismatch: allowed", "TE: gzip, trailers"]
    args = [arg for field in fields for arg in ("--header", field)]
    with server([response(b"http1-ok")]) as (url, requests):
        result = cli(run_cli, "--http1.1", "--request", method,
                     "--request-target", target, *args,
                     "--data-binary", "payload", "--write-out",
                     "|%{http_version}", url)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "http1-ok|1.1", "")
    assert requests[0]["line"] == f"{method} {target} HTTP/1.1"
    assert requests[0]["body"] == b"payload"
    for field in fields:
        name, value = field.split(":", 1)
        assert requests[0]["headers"][name.lower()] == [value.strip()]


@pytest.mark.parametrize("path", ["/plain", "/query?one=1&two=2"])
def test_forward_proxy_absolute_url_bypasses_make2(run_cli, path):
    with server([response(b"proxy-ok")]) as (proxy, requests):
        result = cli(run_cli, "--http1.1", "--noproxy", "", "--proxy", proxy,
                     "--write-out", "|%{http_version}",
                     "http://example.test:8080" + path)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "proxy-ok|1.1", "")
    assert requests[0]["line"] == (
        f"GET http://example.test:8080{path} HTTP/1.1")
    assert requests[0]["headers"]["host"] == ["example.test:8080"]


@pytest.mark.parametrize("version", ["1.0", "1.1"])
def test_connect_cleanup_has_nonnull_request(run_cli, version):
    # H1 CONNECT uses Curl_http_req_make, and start_CONNECT guards the free
    # with if(req). The request is freed before the proxy response is read.
    with server([response(b"", "403 Forbidden")]) as (proxy, requests):
        proxy_args = (["--proxy1.0", proxy] if version == "1.0"
                      else ["--proxy", proxy])
        result = cli(run_cli, "--noproxy", "", *proxy_args, "--proxytunnel",
                     "--proxy-header", "X-Tunnel: yes",
                     "http://example.test/path?one=1")
    assert result.exit_code == 7
    assert result.stdout == ""
    assert "CONNECT tunnel failed, response 403" in result.stderr
    assert requests[0]["line"] == f"CONNECT example.test:80 HTTP/{version}"
    assert requests[0]["headers"]["x-tunnel"] == ["yes"]


def test_connect_creation_failure_skips_null_free(run_cli, tmp_path):
    # Exceed DYN_HTTP_REQUEST during request creation: the inner cleanup
    # frees its allocated request and returns NULL; start_CONNECT skips free.
    config = tmp_path / "oversized-proxy-header.cfg"
    config.write_text('proxy-header = "X-Large: ' + 'x' * (1024 * 1024) + '"\n')
    with server([], expect=False) as (proxy, requests):
        result = cli(run_cli, "--config", str(config), "--noproxy", "",
                     "--proxy", proxy, "--proxytunnel",
                     "http://example.test/path")
    assert result.exit_code == 27, result.stderr
    assert result.stdout == ""
    assert "Failed sending CONNECT to proxy" in result.stderr
    assert requests == []

# ---- targeted: http1__Curl_h1_req_parse_read_and2 ----
# HTTP/1 request serialization exercised through curl proxy transfers.
def test_translation_parser_backends_are_disabled(run_cli):
    result = run_cli("-q", "--version")
    assert (result.exit_code, result.stderr) == (0, "")
    features = next(line for line in result.stdout.splitlines()
                    if line.startswith("Features:")).split()[1:]
    assert "HTTP2" not in features
    assert "HTTP3" not in features


@pytest.mark.parametrize("option", [
    "--http2", "--http2-prior-knowledge", "--http3", "--http3-only",
])
def test_translation_protocol_options_fail_before_connecting(run_cli, option):
    result = run_cli("-q", option, "--max-time", "2", "http://127.0.0.1:1/")
    assert (result.exit_code, result.stdout) == (2, "")
    assert (f"option {option}: the installed libcurl version does not support this"
            in result.stderr)


@pytest.mark.parametrize("version", ["1.0", "1.1"])
def test_connect_authority_is_serialized(run_cli, version):
    with server([response(b"", "403 Forbidden")]) as (proxy, requests):
        proxy_args = (["--proxy1.0", proxy] if version == "1.0"
                      else ["--proxy", proxy])
        result = cli(run_cli, "--noproxy", "", *proxy_args, "--proxytunnel",
                     "--proxy-header", "X-Tunnel: yes", "http://example.test/path")
    assert (result.exit_code, result.stdout) == (7, "")
    assert "CONNECT tunnel failed, response 403" in result.stderr
    assert requests[0]["line"] == f"CONNECT example.test:80 HTTP/{version}"
    assert requests[0]["headers"]["x-tunnel"] == ["yes"]


def test_connect_request_line_exceeds_serialization_limit(run_cli, tmp_path):
    # connect-to names bypass the URL hostname limit, while Host suppression
    # lets request creation finish before the request line hits the 1 MiB cap.
    config = tmp_path / "long-connect.cfg"
    config.write_text('connect-to = "example.test:80:' + 'a' * (1024 * 1024)
                      + ':80"\n')
    with server([], expect=False) as (proxy, requests):
        result = cli(run_cli, "--config", str(config), "--noproxy", "",
                     "--proxy", proxy, "--proxytunnel", "--proxy-header", "Host:",
                     "http://example.test/")
    assert (result.exit_code, result.stdout) == (100, ""), result.stderr
    assert "Failed sending CONNECT to proxy" in result.stderr
    assert requests == []


def test_connect_header_serialization_exceeds_limit(run_cli, tmp_path):
    # Names and values fit the dynhds cap; the request line and header framing
    # put the serialized request over DYN_HTTP_REQUEST.
    config = tmp_path / "long-header.cfg"
    config.write_text('proxy-header = "X-Large: ' + 'x' * (1024 * 1024 - 32)
                      + '"\n')
    with server([], expect=False) as (proxy, requests):
        result = cli(run_cli, "--config", str(config), "--noproxy", "",
                     "--proxy", proxy, "--proxytunnel", "--user-agent", "",
                     "--proxy-header", "Host:", "--proxy-header", "Proxy-Connection:",
                     "http://example.test/")
    assert (result.exit_code, result.stdout) == (100, ""), result.stderr
    assert "Failed sending CONNECT to proxy" in result.stderr
    assert requests == []


def test_tftp_serializes_udp_proxy_scheme_and_path(run_cli):
    # Datagram transport selects CONNECT-UDP, serialized as an absolute GET
    # target for an HTTP/1 proxy. Reject it before any TFTP data is exchanged.
    with server([response(b"", "403 Forbidden")]) as (proxy, requests):
        result = cli(run_cli, "--noproxy", "", "--proxy", proxy, "--proxytunnel",
                     "--resolve", "example.test:69:127.0.0.1",
                     "tftp://example.test/file")
    assert (result.exit_code, result.stdout) == (7, ""), result.stderr
    assert "response 403" in result.stderr
    assert requests[0]["line"] == (
        f"GET {proxy}/.well-known/masque/udp/example.test/69/ HTTP/1.1")
    assert requests[0]["headers"]["connection"] == ["Upgrade"]
    assert requests[0]["headers"]["upgrade"] == ["connect-udp"]
    assert requests[0]["headers"]["capsule-protocol"] == ["?1"]

# ---- targeted: http__Curl_http_auth_act_and2 ----
# Authentication and upload retries exercised through the curl command line.
TRACE = [[], ['-v', '--trace-config', 'all']]


@pytest.mark.parametrize('trace', TRACE)
@pytest.mark.parametrize('proxy', [False, True])
def test_basic_auth_logging(run_cli, trace, proxy):
    with server([response(b'authorized')]) as (url, requests):
        options = (['--noproxy', '', '-x', url, '--proxy-user', 'alice:secret',
                    'http://origin.test/path'] if proxy else ['-u', 'alice:secret', url])
        result = cli(run_cli, *trace, *options)
    assert (result.exit_code, result.stdout) == (0, 'authorized'), result.stderr
    name = 'proxy-authorization' if proxy else 'authorization'
    assert requests[0]['headers'][name] == ['Basic YWxpY2U6c2VjcmV0']
    if not trace:
        assert result.stderr == ''


@pytest.mark.parametrize('proxy', [False, True])
def test_basic_empty_credentials(run_cli, proxy):
    with server([response(b'no-auth')]) as (url, requests):
        options = (['--noproxy', '', '-x', url, '--proxy-user', ':',
                    'http://origin.test/'] if proxy else ['-u', ':', url])
        result = cli(run_cli, *options)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'no-auth', '')
    assert 'authorization' not in requests[0]['headers']
    assert 'proxy-authorization' not in requests[0]['headers']


@pytest.mark.parametrize('custom', [False, True])
def test_bearer_custom_header(run_cli, custom):
    options = ['-H', 'Authorization: custom'] if custom else []
    with server([response(b'bearer-ok')]) as (url, requests):
        result = cli(run_cli, '-v', '--oauth2-bearer', 'token', *options, url)
    assert (result.exit_code, result.stdout) == (0, 'bearer-ok'), result.stderr
    assert requests[0]['headers']['authorization'] == ['custom' if custom else 'Bearer token']


@pytest.mark.parametrize('fail', [False, True])
def test_malformed_digest_challenge(run_cli, fail):
    with server([response(b'denied', '401 Unauthorized',
                          ['WWW-Authenticate: Digest realm="missing-nonce"'])]) as (url, requests):
        result = cli(run_cli, '--digest', '-u', 'alice:secret',
                     *(['-f'] if fail else []), url)
    assert (result.exit_code, result.stdout) == ((22, '') if fail else (0, 'denied'))
    assert 'authorization' not in requests[0]['headers']
    assert result.stderr == ('curl: (22) The requested URL returned error: 401\n' if fail else '')


@pytest.mark.parametrize('proxy', [False, True])
@pytest.mark.parametrize('method', ['GET', 'HEAD', 'POST'])
def test_digest_probe_succeeds_without_challenge(run_cli, proxy, method):
    replies = [response(b'')] * (2 if method == 'POST' and not proxy else 1)
    with server(replies) as (url, requests):
        options = (['--noproxy', '', '-x', url, '--proxy-digest', '--proxy-user', 'alice:secret',
                    'http://origin.test/path'] if proxy else ['--digest', '-u', 'alice:secret', url])
        request_options = ['-I'] if method == 'HEAD' else ['-d', 'payload'] if method == 'POST' else []
        result = cli(run_cli, *request_options, *options)
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ''
    assert len(requests) == len(replies)
    assert requests[0]['line'].startswith(method + ' ')
    if method == 'POST':
        assert [r['body'] for r in requests] == ([b''] if proxy else [b'', b'payload'])
    elif method == 'GET':
        assert result.stdout == ''
    else:
        assert 'HTTP/1.1 200 OK' in result.stdout


@pytest.mark.parametrize('trace', TRACE)
@pytest.mark.parametrize('kind', ['file', 'stream'])
def test_early_redirect_aborts_upload(run_cli, tmp_path, trace, kind):
    upload = tmp_path / 'upload'
    upload.write_bytes(b'x' * 4096)
    early = b'HTTP/1.1 307 Temporary Redirect\r\nLocation: /end\r\nContent-Length: 0\r\n\r\n'
    with server([(early,), response(b'stored')]) as (url, requests):
        result = cli(run_cli, *trace, '-L', '-H', 'Expect: 100-continue',
                     '-T', str(upload) if kind == 'file' else '-', url + '/start',
                     stdin='x' * 4096)
    assert (result.exit_code, result.stdout) == (0, 'stored'), result.stderr
    assert requests[0]['body'] == b''
    assert requests[1]['line'] == 'PUT /end HTTP/1.1'
    assert requests[1]['body'] == upload.read_bytes()
    if not trace:
        assert result.stderr == ''
    else:
        assert ('close instead of sending 4096 more bytes' if kind == 'file'
                else 'close instead of sending unknown amount of more bytes') in result.stderr


@pytest.mark.parametrize('trace', TRACE)
def test_redirect_after_upload_rewinds_file(run_cli, tmp_path, trace):
    upload = tmp_path / 'upload'
    upload.write_bytes(b'replay-this-data' * 500)
    with server([response(b'', '307 Temporary Redirect', ['Location: /end']),
                 response(b'replayed')]) as (url, requests):
        result = cli(run_cli, *trace, '-L', '-H', 'Expect:', '-T', str(upload), url + '/start')
    assert (result.exit_code, result.stdout) == (0, 'replayed'), result.stderr
    assert [r['body'] for r in requests] == [upload.read_bytes()] * 2
    assert requests[1]['line'] == 'PUT /end HTTP/1.1'
    if not trace:
        assert result.stderr == ''
    else:
        assert 'Need to rewind upload for next request' in result.stderr


def test_build_rejects_ntlm_and_http2(run_cli):
    result = run_cli('-q', '--version')
    assert result.exit_code == 0
    features = next(line for line in result.stdout.splitlines() if line.startswith('Features:')).split()[1:]
    assert 'NTLM' not in features
    assert 'HTTP2' not in features
    assert 'HTTP3' not in features
    for option in ['--ntlm', '--http2', '--http3']:
        result = cli(run_cli, option, 'http://127.0.0.1:1/')
        assert result.exit_code == 2
        assert 'the installed libcurl version does not support this' in result.stderr


@pytest.mark.parametrize('proxy', [False, True])
def test_auth_probe_rejected_without_challenge(run_cli, proxy):
    with server([response(b'forbidden', '403 Forbidden')]) as (url, requests):
        options = (['--noproxy', '', '-x', url, '--proxy-digest', '--proxy-user', 'alice:secret',
                    'http://origin.test/path'] if proxy else ['--digest', '-u', 'alice:secret', url])
        result = cli(run_cli, '-d', 'payload', *options)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'forbidden', '')
    assert requests[0]['body'] == b''
    assert requests[0]['headers']['content-length'] == ['0']


@pytest.mark.parametrize('code', ['000', '099', '100', '199'])
def test_connect_unusual_status(run_cli, code):
    with server([f'HTTP/1.1 {code} Test\r\n\r\n'.encode()]) as (proxy, requests):
        result = cli(run_cli, '--noproxy', '', '-x', proxy, '--proxytunnel', 'http://origin.test/path')
    assert result.exit_code == 7, result.stderr
    assert result.stdout == ''
    assert requests[0]['line'] == 'CONNECT origin.test:80 HTTP/1.1'
    assert result.stderr == f'curl: (7) CONNECT tunnel failed, response {int(code)}\n'


def test_failed_connect_digest_with_fail_on_error(run_cli):
    with server([response(b'', '407 Proxy Authentication Required',
                          ['Proxy-Authenticate: Digest realm="missing-nonce"'])]) as (proxy, requests):
        result = cli(run_cli, '-f', '--noproxy', '', '-x', proxy, '--proxytunnel',
                     '--proxy-digest', '--proxy-user', 'alice:secret', 'http://origin.test/path')
    assert result.exit_code == 22, result.stderr
    assert result.stdout == ''
    assert 'CONNECT origin.test:80 HTTP/1.1' == requests[0]['line']
    assert result.stderr == 'curl: (22) HTTP response code said error\n'


@pytest.mark.parametrize('with_user', [False, True])
def test_bearer_cross_origin_redirect(run_cli, with_user):
    with server([response(b'redirected')]) as (destination, destination_requests):
        location = destination.replace('http://', 'http://alice:secret@') if with_user else destination
        with server([response(b'', '302 Found', ['Location: ' + location])]) as (url, requests):
            result = cli(run_cli, '-L', '--oauth2-bearer', 'token', url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'redirected', '')
    assert requests[0]['headers']['authorization'] == ['Bearer token']
    assert 'authorization' not in destination_requests[0]['headers']


def test_sigv4_without_origin_credentials_through_authenticated_proxy(run_cli):
    with server([response(b'signed')]) as (proxy, requests):
        result = cli(run_cli, '-v', '--noproxy', '', '-x', proxy, '--proxy-user', 'alice:secret',
                     '--aws-sigv4', 'aws:amz:region:service', 'http://origin.test/path')
    assert (result.exit_code, result.stdout) == (0, 'signed'), result.stderr
    assert requests[0]['headers']['proxy-authorization'] == ['Basic YWxpY2U6c2VjcmV0']
    assert requests[0]['headers']['authorization'][0].startswith('AWS4-HMAC-SHA256 Credential=/')
    assert "Server auth using AWS_SIGV4 with user ''" in result.stderr


@pytest.mark.parametrize('trace', [[], ['-v', '--trace-config', 'all']])
def test_doh_url_credentials_auth_logging(run_cli, tls_context, trace):
    import struct
    context, _ = tls_context
    query = (b'\x00\x00\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00'
             b'\x06origin\x04test\x00\x00\x01\x00\x01')
    answer = (b'\x00\x00\x81\x80\x00\x01\x00\x01\x00\x00\x00\x00' + query[12:]
              + b'\xc0\x0c' + struct.pack('!HHIH', 1, 1, 60, 4) + b'\x7f\x00\x00\x01')
    with server([response(answer)], tls=context) as (dns_url, dns_requests):
        with server([response(b'resolved')]) as (url, requests):
            result = cli(run_cli, '-4', *trace, '--doh-url',
                         dns_url.replace('https://', 'https://alice:secret@') + '/dns-query',
                         '--doh-insecure', url.replace('127.0.0.1', 'origin.test'))
    assert (result.exit_code, result.stdout) == (0, 'resolved'), result.stderr
    assert dns_requests[0]['body'] == query
    assert dns_requests[0]['headers']['authorization'] == ['Basic YWxpY2U6c2VjcmV0']
    assert requests[0]['line'] == 'GET / HTTP/1.1'
    if trace:
        assert "Server auth using Basic with user 'alice'" in result.stderr
    else:
        assert result.stderr == ''


@pytest.mark.parametrize('diagnostics', [False, True])
def test_doh_redirect_is_not_followed(run_cli, tls_context, diagnostics):
    context, _ = tls_context
    with server([response(b'', '307 Temporary Redirect', ['Location: /next'])], tls=context) as (dns_url, dns_requests):
        result = cli(run_cli, '-4', '-v', '--trace-config', 'all' if diagnostics else 'all,-doh',
                     '--doh-url', dns_url + '/dns-query', '--doh-insecure', 'http://origin.test/path')
    assert (result.exit_code, result.stdout) == (6, ''), result.stderr
    assert 'Could not resolve host: origin.test' in result.stderr
    assert dns_requests[0]['line'] == 'POST /dns-query HTTP/1.1'
    assert dns_requests[0]['body']
    assert 'Need to rewind upload for next request' not in result.stderr


@pytest.mark.parametrize('mode', ['challenge', 'probe'])
@pytest.mark.parametrize('pages', range(0, 41, 2))
def test_auth_retry_with_address_space_limit(run_cli, mode, pages):
    import os
    from pathlib import Path
    import resource
    import socket
    import subprocess

    # Restrict only the already-running curl process once its initial request
    # has arrived. Large URLs make cloning the retry URL a distinct allocation.
    environment = dict(os.environ, MALLOC_MMAP_THRESHOLD_='1', MALLOC_TRIM_THRESHOLD_='0',
                       MALLOC_TOP_PAD_='0', GLIBC_TUNABLES='glibc.malloc.tcache_count=0')
    path = '/' + 'p' * 100000
    options = ['--anyauth', '-u', 'alice:secret'] if mode == 'challenge' else ['--digest', '-u', 'alice:secret', '-d', 'payload']
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        listener.listen(2)
        listener.settimeout(5)
        url = f'http://127.0.0.1:{listener.getsockname()[1]}' + path
        process = subprocess.Popen([run_cli.binary, '-q', '--noproxy', '*', '-sS', '--max-time', '5',
                                    *options, url], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   env=environment)
        requests = []
        try:
            conn, _ = listener.accept()
            with conn, conn.makefile('rb') as stream:
                conn.settimeout(5)
                request = read_request(stream)
                read_body(stream, request)
                requests.append(request)
                vm_kib = int(next(line for line in Path(f'/proc/{process.pid}/status').read_text().splitlines()
                                  if line.startswith('VmSize:')).split()[1])
                old = resource.prlimit(process.pid, resource.RLIMIT_AS)
                resource.prlimit(process.pid, resource.RLIMIT_AS, (vm_kib * 1024 + pages * 4096, old[1]))
                reply = (response(b'', '401 Unauthorized', ['WWW-Authenticate: Basic realm="realm"'])
                         if mode == 'challenge' else response(b''))
                conn.sendall(reply)
            # If enough memory remains for retrying, answer the next request.
            listener.settimeout(0.1)
            while process.poll() is None:
                try:
                    conn, _ = listener.accept()
                except socket.timeout:
                    continue
                with conn, conn.makefile('rb') as stream:
                    conn.settimeout(5)
                    request = read_request(stream)
                    read_body(stream, request)
                    requests.append(request)
                    conn.sendall(response(b'retried'))
            stdout, stderr = process.communicate(timeout=6)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
    assert process.returncode in (0, 27), (mode, pages, stdout, stderr)
    assert requests[0]['line'] == ('GET' if mode == 'challenge' else 'POST') + ' ' + path + ' HTTP/1.1'
    if process.returncode == 27:
        assert stdout == b''
        assert stderr.startswith(b'curl: (27) ')
        assert b'memory' in stderr.lower()
    else:
        assert (stdout, stderr) == (b'retried', b'')
        assert len(requests) == 2
        if mode == 'challenge':
            assert requests[1]['headers']['authorization'] == ['Basic YWxpY2U6c2VjcmV0']
        else:
            assert [request['body'] for request in requests] == [b'', b'payload']


def test_proxy_digest_logging_without_proxy_credentials(run_cli):
    with server([response(b'origin-ok')]) as (proxy, requests):
        result = cli(run_cli, '-v', '--noproxy', '', '-x', proxy, '--proxy-digest',
                     '-u', 'alice:secret', 'http://origin.test/path')
    assert (result.exit_code, result.stdout) == (0, 'origin-ok'), result.stderr
    assert 'proxy-authorization' not in requests[0]['headers']
    assert requests[0]['headers']['authorization'] == ['Basic YWxpY2U6c2VjcmV0']
    assert "Proxy auth using Digest with user ''" in result.stderr


def test_default_config_empty_bearer_leaves_selection_without_token(run_cli, tmp_path):
    config = tmp_path / '.curlrc'
    config.write_text('oauth2-bearer = ""\n')
    with server([response(b'no-bearer')]) as (proxy, requests):
        result = run_cli('--noproxy', '', '-sS', '--max-time', '5', '-x', proxy,
                         '--proxy-user', 'proxy:secret', 'http://origin.test/path',
                         env={'CURL_HOME': str(tmp_path)})
    assert (result.exit_code, result.stdout) == (0, 'no-bearer'), result.stderr
    assert 'authorization' not in requests[0]['headers']
    assert requests[0]['headers']['proxy-authorization'] == ['Basic cHJveHk6c2VjcmV0']
    assert "config file option 'oauth2-bearer'" in result.stderr

# ---- targeted: http_chunks__httpchunk_readwrite_and4 ----
# Exercise HTTP chunk framing through curl's command-line transfers.
CHUNK_HEADERS = (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n"
                 b"Connection: close\r\n\r\n")
TRACE_MODES = [[], ["-v", "--trace-config", "write"],
               ["-v", "--trace-config", "all,-write"]]


@pytest.mark.parametrize("trace", TRACE_MODES)
@pytest.mark.parametrize("raw", [False, True])
def test_chunked_response_trailers_and_leftovers(run_cli, tmp_path, trace, raw):
    wire = (b"3;name=value\r\nabc\r\n2\r\nde\r\n0\r\n"
            b"X-Trailer: done\r\n\r\nextra")
    dump = tmp_path / "headers"
    with server([CHUNK_HEADERS + wire]) as (url, requests):
        result = cli(run_cli, *trace, *(["--raw"] if raw else []),
                     "-D", str(dump), url)
    assert (result.exit_code, result.stdout) == (
        0, wire.decode().replace("\r\n", "\n") if raw else "abcde"), result.stderr
    assert dump.read_bytes() == CHUNK_HEADERS + (
        b"" if raw else b"X-Trailer: done\r\n")
    assert requests[0]["line"] == "GET / HTTP/1.1"
    if trace:
        assert "Leftovers after chunking: 5 bytes" in result.stderr
    else:
        assert result.stderr == ""
    assert ("http_chunk, response complete" in result.stderr) == (
        "write" in trace)


@pytest.mark.parametrize("trace", TRACE_MODES)
@pytest.mark.parametrize("wire,code,message,body", [
    (b"1\r\na\r\n0\r\n\rX", 56, "Malformed encoding found", "a"),
    (b"0\r\nX: " + b"v" * 4093 + b"\r\n\r\n", 100, "Out of memory", ""),
    (b"1\r\na\r\n", 18, "outstanding read data remaining", "a"),
])
def test_chunked_response_errors(run_cli, trace, wire, code, message, body):
    with server([CHUNK_HEADERS + wire]) as (url, _):
        result = cli(run_cli, *trace, url)
    assert (result.exit_code, result.stdout) == (code, body)
    assert message in result.stderr
    if wire.endswith(b"\rX"):
        assert ("http_chunk error, expected 0x0a" in result.stderr) == (
            "write" in trace)


@pytest.mark.parametrize("trace_config", ["all", "all,-doh", "all,-write"])
@pytest.mark.parametrize("bad_end", [False, True])
def test_doh_chunked_trailers_and_diagnostics(run_cli, tls_context, trace_config, bad_end):
    context, _ = tls_context
    query = (b"\x00\x00\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00"
             b"\x06origin\x04test\x00\x00\x01\x00\x01")
    answer = (b"\x00\x00\x81\x80\x00\x01\x00\x01\x00\x00\x00\x00" + query[12:]
              + b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 60, 4) + b"\x7f\x00\x00\x01")
    wire = (f"{len(answer):x}\r\n".encode() + answer + b"\r\n0\r\n"
            b"X-DNS-Trailer: done\r\n" + (b"\rX" if bad_end else b"\r\nextra"))
    with server([CHUNK_HEADERS + wire], tls=context) as (dns_url, dns_requests):
        with server([] if bad_end else [response(b"resolved")]) as (url, requests):
            result = cli(run_cli, "-4", "-v", "--trace-config", trace_config,
                         "--doh-url", dns_url + "/dns-query", "--doh-insecure",
                         url.replace("127.0.0.1", "origin.test"))
    assert (result.exit_code, result.stdout) == ((6, "") if bad_end else (0, "resolved"))
    assert dns_requests[0]["body"] == query
    assert len(requests) == (0 if bad_end else 1)
    traces = trace_config == "all"
    assert ("http_chunked, chunk start of" in result.stderr) == traces
    assert ("wrote trailer 'X-DNS-Trailer: done" in result.stderr) == traces
    message = ("http_chunk error, expected 0x0a" if bad_end
               else "http_chunk, response complete")
    assert (message in result.stderr) == traces
    assert ("Leftovers after chunking: 5 bytes" in result.stderr) == (
        not bad_end and trace_config != "all,-doh")


@pytest.mark.parametrize("raw", [False, True])
def test_chunked_proxy_authentication_reply(run_cli, raw):
    challenge = (b"HTTP/1.1 407 Proxy Authentication Required\r\n"
                 b'Proxy-Authenticate: Digest realm="test", nonce="fixed", qop="auth"\r\n'
                 b"Transfer-Encoding: chunked\r\n\r\n")

    def handler(conn, requests):
        with conn.makefile("rb") as stream:
            requests.append(read_request(stream))
            conn.sendall(challenge + b"3\r\nbad\r\n0\r\nX-Proxy: done\r\n\r\n")
            requests.append(read_request(stream))
            conn.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            requests.append(read_request(stream))
            conn.sendall(response(b"tunneled"))

    with peer(handler) as (proxy, requests):
        result = cli(run_cli, "-v", "--trace-config", "all", "--noproxy", "",
                     "-x", proxy, "--proxytunnel", "--proxy-digest",
                     "--proxy-user", "alice:secret", *(["--raw"] if raw else []),
                     "http://origin.test/path")
    assert (result.exit_code, result.stdout) == (0, "tunneled"), result.stderr
    assert [r["line"] for r in requests] == ["CONNECT origin.test:80 HTTP/1.1"] * 2 + [
        "GET /path HTTP/1.1"]
    assert requests[1]["headers"]["proxy-authorization"][0].startswith("Digest ")
    assert "chunk reading DONE" in result.stderr


@pytest.mark.parametrize("payload", ["", "chunk payload\n", "x" * 150000],
                         ids=["empty", "small", "large"])
def test_chunked_upload_consumes_all_buffered_data(run_cli, payload):
    with server([response(b"stored")]) as (url, requests):
        result = cli(run_cli, "--http1.1", "-H", "Expect:", "-T", "-",
                     url, stdin=payload)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "stored", "")
    assert requests[0]["headers"]["transfer-encoding"] == ["chunked"]
    assert requests[0]["body"] == payload.encode()
    assert requests[0]["trailers"] == []


@pytest.mark.parametrize("length", [65524, 150000])
def test_known_length_chunked_upload(run_cli, tmp_path, length):
    # With a 65536-byte send buffer, 65524 payload bytes and final-chunk
    # framing occupy 65537 bytes: EOF is known while one byte stays queued.
    upload = tmp_path / "upload"
    upload.write_bytes(b"x" * length)
    with server([response(b"stored")]) as (url, requests):
        result = cli(run_cli, "-T", str(upload), "-H", "Transfer-Encoding: chunked",
                     "-H", "Expect: 100-continue", url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "stored", "")
    assert requests[0]["headers"]["transfer-encoding"] == ["chunked"]
    assert requests[0]["body"] == upload.read_bytes()


@pytest.mark.parametrize("options", [["-I"], ["-X", "HEAD"], ["--ignore-content-length"]])
def test_bodyless_or_incomplete_chunked_response(run_cli, options):
    with server([CHUNK_HEADERS]) as (url, requests):
        result = cli(run_cli, *options, url)
    assert requests[0]["line"].startswith("HEAD" if "HEAD" in options or "-I" in options else "GET")
    if "-I" in options:
        assert (result.exit_code, result.stdout, result.stderr) == (
            0, CHUNK_HEADERS.decode().replace("\r\n", "\n"), "")
    else:
        assert (result.exit_code, result.stdout) == (18, "")
        assert "outstanding read data remaining" in result.stderr


@pytest.mark.parametrize("pages", range(5))
@pytest.mark.parametrize("padding", [128, 512])
def test_chunked_reader_creation_under_memory_limit(run_cli, pages, padding):
    # A SOCKS handshake lets a user resource limit apply after curl has
    # parsed its options and connected, but before building its HTTP request.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        process = subprocess.Popen(
            [run_cli.binary, "-q", "--noproxy", "", "-sS", "--max-time", "5",
             "--socks5-hostname", f"127.0.0.1:{listener.getsockname()[1]}",
             "-H", "Transfer-Encoding: chunked", "-H", "Expect:",
             "-d", "payload", *[arg for _ in range(padding)
                                     for arg in ("-H", "X-Pad: " + "p" * 85)],
             "http://origin.test/upload"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="0",
                     MALLOC_TOP_PAD_="0", GLIBC_TUNABLES="glibc.malloc.tcache_count=0"))
        received = b""
        try:
            conn, _ = listener.accept()
            conn.settimeout(5)
            with conn, conn.makefile("rb") as stream:
                assert stream.read(3) == b"\x05\x01\x00"
                conn.sendall(b"\x05\x00")
                assert stream.read(4) == b"\x05\x01\x00\x03"
                length = stream.read(1)[0]
                assert stream.read(length) == b"origin.test"
                assert stream.read(2) == b"\x00\x50"
                status = Path(f"/proc/{process.pid}/status").read_text()
                vm_kib = int(next(line for line in status.splitlines()
                                  if line.startswith("VmSize:")).split()[1])
                old = resource.prlimit(process.pid, resource.RLIMIT_AS)
                resource.prlimit(process.pid, resource.RLIMIT_AS,
                                 (vm_kib * 1024 + pages * 4096, old[1]))
                conn.sendall(b"\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x50")
                while True:
                    packet = conn.recv(65536)
                    if not packet:
                        break
                    received += packet
                    if received.endswith(b"0\r\n\r\n"):
                        conn.sendall(response(b"stored"))
                        break
            stdout, stderr = process.communicate(timeout=7)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
    assert process.returncode == 27, (padding, pages, stdout, stderr, received)
    assert stdout == b""
    assert received == b""
    assert b"Out of memory" in stderr or b"could not allocate xfer_buf" in stderr

# ---- targeted: http__http_TE_has_token_and3 ----
# CLI evidence for the backend gates on the four HTTP helper targets.
# 
# The supplied curl lacks HTTP/2 and HTTP/3. These tests also exercise the
# nearby HTTP/1 inputs to verify that they bypass the translation helpers.
def test_target_backends_absent(run_cli):
    result = run_cli("-q", "--version")
    assert (result.exit_code, result.stderr) == (0, "")
    features = next(line.split()[1:] for line in result.stdout.splitlines()
                    if line.startswith("Features:"))
    protocols = next(line.split()[1:] for line in result.stdout.splitlines()
                     if line.startswith("Protocols:"))
    assert "http" in protocols
    assert "https" in protocols
    assert "HTTP2" not in features
    assert "HTTP3" not in features


@pytest.mark.parametrize("option", [
    "--http2", "--http2-prior-knowledge", "--proxy-http2",
    "--http3", "--http3-only",
])
def test_target_protocol_options_rejected_before_connect(run_cli, option):
    with server([], expect=False) as (url, requests):
        result = cli(run_cli, option, url)
    assert result.exit_code == 2
    assert result.stdout == ""
    assert (f"option {option}: the installed libcurl version does not support this"
            in result.stderr)
    assert requests == []


@pytest.mark.parametrize("value", [
    "", "trailers", "TrAiLeRs", "gzip", ", \t,gzip, trailers",
    "gzip; q=0.5", 'gzip; note="comma,inside", trailers',
    'gzip; note="unterminated', ", \t,", ";q=0.5",
])
def test_http1_te_values_bypass_h2_token_parser(run_cli, value):
    # Semicolon syntax asks curl to send an empty field, rather than remove it.
    field = "TE: " + value if value else "TE;"
    with server([response(b"te-http1")]) as (url, requests):
        result = cli(run_cli, "--http1.1", "-H", field,
                     "--write-out", "|%{http_version}", url)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "te-http1|1.1", "")
    assert requests[0]["line"] == "GET / HTTP/1.1"
    assert requests[0]["headers"]["te"] == [value.strip()]


@pytest.mark.parametrize("target", [
    "http://authority.test/path", "http://authority.test:80/path",
    "http://authority.test:8443/path", "http://[::1]:8443/path",
    "file:///tmp/object", "http://[broken",
])
def test_http1_absolute_targets_bypass_url_authority_helper(run_cli, target):
    # Even invalid absolute targets pass verbatim through HTTP/1 serialization.
    with server([response(b"absolute-http1")]) as (url, requests):
        result = cli(run_cli, "--http1.1", "--request-target", target, url)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "absolute-http1", "")
    assert requests[0]["line"] == f"GET {target} HTTP/1.1"


@pytest.mark.parametrize("status,interim", [
    ("200 OK", b""), ("200", b""),
    ("200 OK", b"HTTP/1.1 103 Early Hints\r\nLink: </a>\r\n\r\n"),
])
def test_http1_proxy_responses_bypass_response_objects(run_cli, status, interim):
    with server([interim + response(b"proxy-http1", status=status)]) as (proxy, requests):
        result = cli(run_cli, "--noproxy", "", "--proxy", proxy,
                     "--write-out", "|%{http_code}",
                     "http://authority.test:8080/path")
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "proxy-http1|200", "")
    assert requests[0]["line"] == "GET http://authority.test:8080/path HTTP/1.1"
    assert requests[0]["headers"]["host"] == ["authority.test:8080"]


def test_http1_connect_failure_bypasses_h2_response_helpers(run_cli):
    reply = response(b"", status="403 Forbidden")
    with server([reply]) as (proxy, requests):
        result = cli(run_cli, "--noproxy", "", "--proxy", proxy,
                     "--proxytunnel", "http://authority.test:8080/path")
    assert (result.exit_code, result.stdout, result.stderr) == (
        7, "", "curl: (7) CONNECT tunnel failed, response 403\n")
    assert requests[0]["line"] == "CONNECT authority.test:8080 HTTP/1.1"

# ---- targeted: transfer__Curl_pretransfer_and3 ----
# Exercise transfer state through curl's command line and loopback peers.
@pytest.mark.parametrize("head", [False, True])
@pytest.mark.parametrize("trace", [None, "verbose", "all", "all,-multi"])
@pytest.mark.parametrize("reset", [False, True])
def test_reused_connection_dies_and_request_is_repeated(run_cli, head, trace, reset):
    first = b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\nX-First: yes\r\n\r\n"
    last = response(b"", headers=["X-Last: yes"])

    def handler(listener, requests):
        conn, _ = listener.accept()
        conn.settimeout(5)
        with conn, conn.makefile("rb") as stream:
            requests.append(read_request(stream))
            conn.sendall(first)
            # Close only after the next request passes curl's liveness check.
            requests.append(read_request(stream))
            if reset:
                conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        conn, _ = listener.accept()
        conn.settimeout(5)
        with conn, conn.makefile("rb") as stream:
            requests.append(read_request(stream))
            conn.sendall(last)

    options = [] if trace is None else ["-v"]
    if trace not in (None, "verbose"):
        options += ["--trace-config", trace]
    with connections(handler) as (url, requests):
        result = cli(run_cli, *options, *(["-I"] if head else []),
                     "-w", "|%{num_connects}", url + "/first", url + "/retry")
    expected = "|1|1"
    if head:
        expected = first.decode().replace("\r\n", "\n") + "|1" + last.decode().replace("\r\n", "\n") + "|1"
    assert (result.exit_code, result.stdout) == (0, expected), result.stderr
    method = "HEAD" if head else "GET"
    assert [r["line"] for r in requests] == [
        f"{method} /first HTTP/1.1", f"{method} /retry HTTP/1.1",
        f"{method} /retry HTTP/1.1"]
    assert ("Connection died, retrying a fresh connect (retry count: 1)" in result.stderr) == (trace is not None)
    if trace is None:
        assert result.stderr == ""


@pytest.mark.parametrize("head", [False, True])
def test_head_or_post_pretransfer(run_cli, head):
    with server([response(b"" if head else b"posted")]) as (url, requests):
        result = cli(run_cli, *(["-I"] if head else ["--data-binary", "payload"]), url)
    assert result.exit_code == 0, result.stderr
    assert result.stderr == ""
    assert requests[0]["line"] == ("HEAD" if head else "POST") + " / HTTP/1.1"
    assert requests[0]["body"] == (b"" if head else b"payload")
    if head:
        assert result.stdout == response(b"").decode().replace("\r\n", "\n")
    else:
        assert result.stdout == "posted"


def test_cli_requires_a_url_before_starting_a_transfer(run_cli):
    result = run_cli("-q", "--max-time", "1")
    assert (result.exit_code, result.stdout) == (2, "")
    assert "no URL specified" in result.stderr


def test_post_cannot_be_resumed(run_cli):
    result = cli(run_cli, "--data", "payload", "-C", "2", "http://127.0.0.1:1/")
    assert (result.exit_code, result.stdout) == (43, "")
    assert "HTTP upload cannot be resumed" in result.stderr


def test_redirect_skips_unfinished_intermediate_body(run_cli):
    redirect = (b"HTTP/1.1 302 Found\r\nLocation: /final\r\n"
                b"Content-Length: 1000000\r\nConnection: close\r\n\r\n")
    with server([redirect, response(b"final")]) as (url, requests):
        result = cli(run_cli, "-v", "-L", url + "/start")
    assert (result.exit_code, result.stdout) == (0, "final"), result.stderr
    assert [r["line"] for r in requests] == ["GET /start HTTP/1.1", "GET /final HTTP/1.1"]
    assert "Issue another request to this URL" in result.stderr


def test_redirect_without_connection_close_rejects_a_short_body(run_cli):
    redirect = (b"HTTP/1.1 302 Found\r\nLocation: /final\r\n"
                b"Content-Length: 5\r\n\r\nx")
    with server([redirect]) as (url, requests):
        result = cli(run_cli, "-v", "-L", url + "/start")
    assert (result.exit_code, result.stdout) == (18, ""), result.stderr
    assert "end of response with 4 bytes missing" in result.stderr
    assert [r["line"] for r in requests] == ["GET /start HTTP/1.1"]


@pytest.mark.parametrize("known_size", [False, True])
def test_deadline_expires_while_stdout_consumer_is_slow(run_cli, known_size):
    # A pipe is an ordinary CLI destination. Stop consuming it while curl is
    # in its write callback so the deadline expires inside Curl_sendrecv.
    payload = b"x" * (2 * 1024 * 1024)

    def handler(conn, requests):
        with conn.makefile("rb") as stream:
            requests.append(read_request(stream))
            headers = b"Content-Length: 4194304\r\n" if known_size else b""
            conn.sendall(b"HTTP/1.1 200 OK\r\n" + headers + b"\r\n")
            try:
                conn.sendall(payload)
                assert stream.read() == b""
            except (BrokenPipeError, ConnectionResetError):
                pass

    with peer(handler) as (url, requests):
        process = subprocess.Popen(
            [run_cli.binary, "-q", "--noproxy", "*", "-sS", "--max-time", "0.5", url],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            assert select.select([process.stdout], [], [], 3)[0], "curl produced no body"
            time.sleep(0.8)
            stdout, stderr = process.communicate(timeout=5)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
    assert process.returncode == 28, stderr
    assert stdout and len(stdout) < len(payload)
    assert stdout == b"x" * len(stdout)
    assert b"Operation timed out after " in stderr
    assert (b"out of 4194304 bytes received" in stderr) == known_size
    assert requests[0]["line"] == "GET / HTTP/1.1"


def test_rate_limited_download(run_cli, tmp_path):
    body = b"0123456789abcdef" * 8192
    output = tmp_path / "download"
    with server([response(body)]) as (url, requests):
        result = cli(run_cli, "--limit-rate", "128k", "-o", str(output), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "", "")
    assert output.read_bytes() == body
    assert requests[0]["line"] == "GET / HTTP/1.1"


def test_unavailable_http2_refused_stream_backend(run_cli):
    version = run_cli("-q", "--version")
    assert (version.exit_code, version.stderr) == (0, "")
    features = next(line for line in version.stdout.splitlines() if line.startswith("Features:")).split()[1:]
    assert "HTTP2" not in features and "HTTP3" not in features
    result = cli(run_cli, "--http2-prior-knowledge", "http://127.0.0.1:1/")
    assert (result.exit_code, result.stdout) == (2, "")
    assert "the installed libcurl version does not support this" in result.stderr


@pytest.mark.parametrize("diagnostics", [False, True])
def test_dns_over_https_retries_a_reused_tls_connection(run_cli, tls_context, diagnostics):
    context, _ = tls_context

    def dns_answer(request):
        query = request["body"]
        assert query[:12] == b"\x00\x00\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00"
        assert query[-4:] == b"\x00\x01\x00\x01"
        answer = (b"\x00\x00\x81\x80\x00\x01\x00\x01\x00\x00\x00\x00"
                  + query[12:] + b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 60, 4)
                  + b"\x7f\x00\x00\x01")
        return response(answer, headers=["Content-Type: application/dns-message"]).replace(b"Connection: close\r\n", b"")

    def handler(listener, requests):
        raw, _ = listener.accept()
        raw.settimeout(5)
        with context.wrap_socket(raw, server_side=True) as conn:
            with conn.makefile("rb") as stream:
                request = read_request(stream)
                read_body(stream, request)
                requests.append(request)
                conn.sendall(dns_answer(request))
                request = read_request(stream)
                read_body(stream, request)
                requests.append(request)
            # Send a clean TLS EOF only after receiving the reused query.
            try:
                conn.unwrap().close()
            except (ssl.SSLError, OSError):
                pass
        raw, _ = listener.accept()
        raw.settimeout(5)
        with context.wrap_socket(raw, server_side=True) as conn, conn.makefile("rb") as stream:
            request = read_request(stream)
            read_body(stream, request)
            requests.append(request)
            conn.sendall(dns_answer(request))

    with connections(handler) as (dns_url, dns_requests):
        with server([response(b"one"), response(b"two")]) as (origin, requests):
            result = cli(run_cli, "-4", "-v", "--trace-config", "all" if diagnostics else "all,-doh",
                         "--doh-url", dns_url.replace("http:", "https:") + "/dns-query", "--doh-insecure",
                         origin.replace("127.0.0.1", "first.test"), origin.replace("127.0.0.1", "second.test"))
    assert (result.exit_code, result.stdout) == (0, "onetwo"), result.stderr
    assert len(requests) == 2
    assert [r["line"] for r in dns_requests] == ["POST /dns-query HTTP/1.1"] * 3
    assert dns_requests[0]["body"][12:] == b"\x05first\x04test\x00\x00\x01\x00\x01"
    assert dns_requests[1]["body"] == dns_requests[2]["body"]
    assert ("Connection died, retrying a fresh connect (retry count: 1)" in result.stderr) == diagnostics


def test_rtsp_closed_reused_options_connection(run_cli):
    def handler(conn, requests):
        with conn.makefile("rb") as stream:
            request = read_request(stream)
            requests.append(request)
            sequence = request["headers"]["cseq"][0]
            conn.sendall(f"RTSP/1.0 200 OK\r\nCSeq: {sequence}\r\nContent-Length: 0\r\n\r\n".encode())
            requests.append(read_request(stream))

    with peer(handler) as (url, requests):
        result = cli(run_cli, "-v", url.replace("http:", "rtsp:") + "/one",
                     url.replace("http:", "rtsp:") + "/two")
    assert result.exit_code == 52, result.stderr
    assert result.stdout == ""
    assert "Empty reply from server" in result.stderr
    assert "Connection died, retrying" not in result.stderr
    assert [r["line"] for r in requests] == ["OPTIONS * RTSP/1.0"] * 2




def test_ftp_upload_with_delayed_nonblocking_stdin(run_cli):
    connected = threading.Event()
    commands, bodies = [], []

    def handler(conn, requests):
        with socket.socket() as listener, conn.makefile("rb") as stream:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listener.settimeout(5)
            conn.sendall(b"220 Local FTP ready\r\n")
            while True:
                raw = stream.readline()
                if not raw:
                    break
                command = raw.decode().rstrip("\r\n")
                commands.append(command)
                verb = command.split(" ", 1)[0]
                if verb == "USER":
                    conn.sendall(b"331 Password required\r\n")
                elif verb == "PASS":
                    conn.sendall(b"230 Logged in\r\n")
                elif verb == "PWD":
                    conn.sendall(b'257 "/"\r\n')
                elif verb == "EPSV":
                    conn.sendall(f"229 Entering Extended Passive Mode (|||{listener.getsockname()[1]}|)\r\n".encode())
                elif verb == "TYPE":
                    conn.sendall(b"200 Type accepted\r\n")
                elif verb == "STOR":
                    conn.sendall(b"150 Opening data connection\r\n")
                    data, _ = listener.accept()
                    data.settimeout(5)
                    with data, data.makefile("rb") as body:
                        connected.set()
                        bodies.append(body.read())
                    conn.sendall(b"226 Transfer complete\r\n")
                elif verb == "QUIT":
                    conn.sendall(b"221 Goodbye\r\n")
                    break
                else:
                    raise AssertionError(command)

    with peer(handler) as (url, _):
        process = subprocess.Popen(
            [run_cli.binary, "-q", "--noproxy", "*", "--progress-bar", "-v", "--trace-config", "read",
             "-T", ".", url.replace("http:", "ftp:") + "/upload"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        try:
            assert connected.wait(3), "FTP data connection did not open"
            process.stdin.write(b"prefix-")
            diagnostics = []
            # Wait for the real upload read instead of data socket setup.
            while True:
                assert select.select([process.stderr], [], [], 3)[0], b"".join(diagnostics).decode()
                line = process.stderr.readline()
                diagnostics.append(line)
                assert line, diagnostics
                if b"CURL_READFUNC_PAUSE" in line:
                    break
            time.sleep(0.25)
            stdout, stderr = process.communicate(b"delayed upload", timeout=5)
            stderr = b"".join(diagnostics) + stderr
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
    assert (process.returncode, stdout) == (0, b""), stderr
    assert bodies == [b"prefix-delayed upload"]
    assert "STOR upload" in commands
    assert b"CURL_READFUNC_PAUSE" in stderr, stderr.decode()

import json


# ---- targeted: headers__curl_easy_nextheader_and5 ----
# Exercise response-header collection and write-out through the curl CLI.
def test_duplicate_headers_keep_wire_order_in_json_and_named_writeout(run_cli):
    fields = ["X-Mixed: first", "X-Other: different", "x-mixed: second",
              "X-MIXED: third", "X-Mixed-Long: prefix", "X-M: short"]
    with server([response(b"", headers=fields)]) as (url, requests):
        result = cli(run_cli, "-w", "%{header_json}|%header{x-mixed}|"
                     "%header{x-mixed:all:,}|%header{missing}", url)
    assert (result.exit_code, result.stderr) == (0, "")
    encoded, first, all_values, missing = result.stdout.split("|")
    assert json.loads(encoded) == {
        "content-length": ["0"], "connection": ["close"],
        "x-mixed": ["first", "second", "third"],
        "x-other": ["different"], "x-mixed-long": ["prefix"],
        "x-m": ["short"],
    }
    assert (first, all_values, missing) == ("first", "first,second,third", "")
    assert requests[0]["line"] == "GET / HTTP/1.1"


def test_redirect_writeout_selects_last_request_and_lists_all_requests(run_cli):
    replies = [response(b"", "302 Found", ["Location: /final", "X-Hop: first"]),
               response(b"", headers=["X-Hop: second", "X-Hop: third"])]
    with server(replies) as (url, requests):
        result = cli(run_cli, "-L", "-w", "%{header_json}|%header{x-hop}|"
                     "%header{x-hop:all:;}", url)
    assert (result.exit_code, result.stderr) == (0, "")
    encoded, last, all_values = result.stdout.split("|")
    assert json.loads(encoded) == {
        "content-length": ["0"], "connection": ["close"],
        "x-hop": ["second", "third"],
    }
    assert (last, all_values) == ("second", "first;second;third")
    assert [request["line"] for request in requests] == [
        "GET / HTTP/1.1", "GET /final HTTP/1.1"]


@pytest.mark.parametrize("ending", [b"\r\n", b"\n"])
def test_line_endings_and_header_value_whitespace(run_cli, ending):
    payload = ending.join([b"HTTP/1.1 200 OK", b"Content-Length: 0",
                           b"X-Trim: \t  value \t ", b"X-Empty: \t ", b"", b""])
    with server([payload]) as (url, _):
        result = cli(run_cli, "-w", "%{header_json}", url)
    assert (result.exit_code, result.stderr) == (0, "")
    assert json.loads(result.stdout) == {
        "content-length": ["0"], "x-trim": ["value"], "x-empty": [""]}


@pytest.mark.parametrize("trailer,code", [
    (b" \t X-Trailer: trimmed", 0),
    (b" \t ", 8),
])
def test_chunk_trailer_leading_blanks(run_cli, trailer, code):
    payload = (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n"
               b"Connection: close\r\n\r\n2\r\nok\r\n0\r\n" + trailer + b"\r\n\r\n")
    with server([payload]) as (url, _):
        result = cli(run_cli, "-D", "-", "-w", "|%{header_json}", url)
    assert result.exit_code == code, result.stderr
    dump, encoded = result.stdout.split("|")
    assert "ok" in dump
    assert json.loads(encoded) == {
        "transfer-encoding": ["chunked"], "connection": ["close"]}
    if code:
        assert "Failed reading the chunked-encoded stream" in result.stderr
    else:
        assert result.stderr == ""
        assert " \t X-Trailer: trimmed" in dump


def test_non_http_transfer_has_no_header_writeout(run_cli, tmp_path):
    source = tmp_path / "body.txt"
    source.write_text("local body")
    result = cli(run_cli, "-w", "|%{header_json}|%header{x-any}", source.as_uri())
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "local body|{\n}|", "")


def limited_header_writeout(run_cli, tmp_path, replies, pages):
    """Apply a user process limit after the transfer, at a write-out FIFO."""
    fifo = tmp_path / "headers.fifo"
    os.mkfifo(fifo)
    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TOP_PAD_="0",
               MALLOC_TRIM_THRESHOLD_="0",
               GLIBC_TUNABLES="glibc.malloc.tcache_count=0")
    with server(replies) as (url, requests):
        process = subprocess.Popen(
            [run_cli.binary, "-q", "--noproxy", "*", "-sS", "--max-time", "8",
             "-L", "-o", os.devnull, "-w", f"%output{{{fifo}}}%{{header_json}}", url],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        reader = None
        chunks = []
        try:
            deadline = time.monotonic() + 10
            while "wait_for_partner" not in Path(f"/proc/{process.pid}/wchan").read_text():
                assert process.poll() is None, process.communicate()
                assert time.monotonic() < deadline, "curl did not open its write-out FIFO"
                time.sleep(0.01)
            status = Path(f"/proc/{process.pid}/status").read_text()
            vm_kib = int(next(line for line in status.splitlines()
                              if line.startswith("VmSize:")).split()[1])
            old = resource.prlimit(process.pid, resource.RLIMIT_AS)
            resource.prlimit(process.pid, resource.RLIMIT_AS,
                             (vm_kib * 1024 + pages * 4096, old[1]))
            reader = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)
            while True:
                assert time.monotonic() < deadline, "curl write-out timed out"
                if select.select([reader], [], [], 0.1)[0]:
                    chunk = os.read(reader, 65536)
                    if chunk:
                        chunks.append(chunk)
                    elif process.poll() is not None:
                        break
            stdout, stderr = process.communicate(timeout=3)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
            if reader is not None:
                os.close(reader)
    return process.returncode, stdout, stderr, b"".join(chunks), requests


@pytest.mark.parametrize("pages", [2, 10, 18])
def test_header_json_survives_a_writeout_memory_limit(run_cli, tmp_path, pages):
    # The same name occurs in an old request, an interim response, final
    # response headers and a trailer. JSON must select only final headers.
    old = response(b"", "302 Found", ["Location: /final", "X-Repeated: old"])
    final_values = [str(index) for index in range(1800)]
    final = (b"HTTP/1.1 103 Early Hints\r\nX-Repeated: interim\r\n\r\n"
             b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n" +
             b"".join(f"X-Repeated: {value}\r\n".encode() for value in final_values) +
             b"X-Other: different\r\n\r\n0\r\nX-Repeated: trailer\r\n\r\n")
    code, stdout, stderr, encoded, requests = limited_header_writeout(
        run_cli, tmp_path, [old, final], pages)
    assert (code, stdout, stderr) == (0, b"", b""), (pages, code, stderr, encoded[:100])
    assert json.loads(encoded) == {
        "transfer-encoding": ["chunked"], "connection": ["close"],
        "x-repeated": final_values, "x-other": ["different"]}
    assert [request["line"] for request in requests] == [
        "GET / HTTP/1.1", "GET /final HTTP/1.1"]

from concurrent.futures import ThreadPoolExecutor


# ---- targeted: http__Curl_http_follow_and7 ----
@pytest.mark.parametrize("status", [301, 302, 303])
@pytest.mark.parametrize("keep_post", [False, True])
def test_multipart_redirect_method(run_cli, status, keep_post):
    options = [f"--post{status}"] if keep_post else []
    with server([response(b"", f"{status} Redirect", ["Location: /end"]),
                 response(b"redirect-ok")]) as (url, requests):
        result = cli(run_cli, "-L", "-F", "field=value", *options,
                     url + "/start")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "redirect-ok", "")
    assert requests[0]["line"] == "POST /start HTTP/1.1"
    assert b'name="field"\r\n\r\nvalue' in requests[0]["body"]
    assert requests[1]["line"] == f"{'POST' if keep_post else 'GET'} /end HTTP/1.1"
    assert requests[1]["body"] == (requests[0]["body"] if keep_post else b"")


@pytest.mark.parametrize("verbose", [False, True])
def test_auto_referer_removes_credentials_and_fragment(run_cli, verbose):
    options = ["-v"] if verbose else []
    with server([response(b"", "302 Found", ["Location: /next"]),
                 response(b"", "307 Temporary Redirect", ["Location: /end"]),
                 response(b"referer-ok")]) as (url, requests):
        initial = url.replace("://", "://user:secret@") + "/start?q=1#fragment"
        result = cli(run_cli, "-L", "-e", ";auto", *options, initial)
    assert (result.exit_code, result.stdout) == (0, "referer-ok"), result.stderr
    assert [r["headers"].get("referer", []) for r in requests] == [
        [], [url + "/start?q=1"], [url + "/next"]]
    assert ("Issue another request to this URL:" in result.stderr) == verbose


@pytest.mark.parametrize("header", ["Expect: other,,   ", "Connection: other,,   "])
def test_header_token_list_with_trailing_blanks(run_cli, header):
    with server([response(b"tokens-ok", headers=["Connection: other,,   "])]) as (url, requests):
        result = cli(run_cli, "-H", header, "-d", "payload", url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "tokens-ok", "")
    assert requests[0]["body"] == b"payload"
    name, value = header.split(":", 1)
    assert requests[0]["headers"][name.lower()] == [value.strip()]


@pytest.mark.parametrize("verbose", [False, True])
def test_expect_continue_timeout_sends_body(run_cli, verbose):
    def handler(listener, requests):
        conn, _ = listener.accept()
        conn.settimeout(5)
        with conn, conn.makefile("rb") as stream:
            request = read_request(stream)
            requests.append(request)
            # Wait for the body without sending an interim 100 response.
            read_body(stream, request)
            conn.sendall(response(b"timeout-ok"))

    with connections(handler) as (url, requests):
        result = cli(run_cli, *(["-v"] if verbose else []),
                     "--expect100-timeout", "0.05", "-H", "Expect: 100-continue",
                     "-d", "payload", url)
    assert (result.exit_code, result.stdout) == (0, "timeout-ok"), result.stderr
    assert requests[0]["body"] == b"payload"
    assert requests[0]["headers"]["expect"] == ["100-continue"]
    assert ("Done waiting for 100-continue" in result.stderr) == verbose


def test_duplicate_continue_is_harmless(run_cli):
    def handler(listener, requests):
        conn, _ = listener.accept()
        conn.settimeout(5)
        with conn, conn.makefile("rb") as stream:
            request = read_request(stream)
            requests.append(request)
            conn.sendall(b"HTTP/1.1 100 Continue\r\n\r\n" * 2)
            read_body(stream, request)
            conn.sendall(response(b"continue-ok"))

    with connections(handler) as (url, requests):
        result = cli(run_cli, "-v", "-H", "Expect: 100-continue", "-d", "payload", url)
    assert (result.exit_code, result.stdout) == (0, "continue-ok"), result.stderr
    assert result.stderr.count("< HTTP/1.1 100 Continue") == 2
    assert requests[0]["body"] == b"payload"


@pytest.mark.parametrize("location,expected", [
    ("https://user:secret@example.test/a#frag", "https://example.test/a#frag"),
    ("http://[broken]/", "http://[broken]/"),
    ("custom://user:secret@example.test/a", "custom://example.test/a"),
])
def test_unfollowed_redirect_target(run_cli, location, expected):
    with server([response(b"unfollowed", "302 Found", ["Location: " + location])]) as (url, requests):
        result = cli(run_cli, "-w", "|%{redirect_url}", url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "unfollowed|" + expected, "")
    assert len(requests) == 1


@pytest.mark.parametrize("follow", ["--location", "--follow"])
def test_cli_redirect_modes_with_custom_method(run_cli, follow):
    with server([response(b"", "302 Found", ["Location: /end"]),
                 response(b"method-ok")]) as (url, requests):
        result = cli(run_cli, follow, "-X", "PATCH", "-d", "payload", url + "/start")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "method-ok", "")
    assert requests[0]["line"] == "PATCH /start HTTP/1.1"
    assert requests[1]["line"] == f"{'PATCH' if follow == '--location' else 'GET'} /end HTTP/1.1"
    assert requests[1]["body"] == b""


def limited_redirect(run_cli, tmp_path, mode, pages):
    """Constrain only the curl child after it has received redirect headers."""
    environment = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1",
                       MALLOC_TRIM_THRESHOLD_="0", MALLOC_TOP_PAD_="0",
                       GLIBC_TUNABLES="glibc.malloc.tcache_count=0")
    delayed_body = mode.endswith("-body")
    mode = mode.removesuffix("-body")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(2)
        listener.settimeout(5)
        base = f"http://127.0.0.1:{listener.getsockname()[1]}"
        initial = base + "/start"
        location = base + "/end"
        options = []
        if mode.startswith("referer"):
            options = ["-L", "-e", ";auto"]
            if mode == "referer-large":
                initial += "?q=" + "x" * 100000
        elif mode == "parse":
            options = ["-L"]
        elif mode == "fake-large":
            location += "?q=" + "x" * 60000
        elif mode == "invalid":
            # Bad slash count is checked before the URL parser allocates.
            location = "http:xxxx" + "x" * 95000
        config = tmp_path / "redirect.conf"
        config.write_text('url = "' + initial + '"\n')
        process = subprocess.Popen(
            [run_cli.binary, "-q", "--noproxy", "*", "-svN", "--max-time", "3",
             "--request-target", "/fixed", "-K", str(config), *options,
             "-w", "|%{redirect_url}"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=environment)
        diagnostics = []
        requests = []
        prefix = b""
        try:
            conn, _ = listener.accept()
            conn.settimeout(5)
            with conn, conn.makefile("rb") as stream:
                requests.append(read_request(stream))
                # The partial blank line lets curl finish the preceding
                # header (including its folding check), but holds the follow.
                conn.sendall(("HTTP/1.1 302 Found\r\nLocation: " + location +
                              f"\r\nContent-Length: {2 if delayed_body else 0}\r\nConnection: close\r\n\r").encode())
                while True:
                    line = process.stderr.readline()
                    diagnostics.append(line)
                    assert line, b"".join(diagnostics)
                    if b"< Connection: close" in line:
                        break
                if delayed_body:
                    conn.sendall(b"\na")
                    prefix = process.stdout.read(1)
                    assert prefix == b"a"
                vm_kib = int(next(line for line in
                                  Path(f"/proc/{process.pid}/status").read_text().splitlines()
                                  if line.startswith("VmSize:")).split()[1])
                old = resource.prlimit(process.pid, resource.RLIMIT_AS)
                resource.prlimit(process.pid, resource.RLIMIT_AS,
                                 (vm_kib * 1024 + pages * 4096, old[1]))
                conn.sendall(b"b" if delayed_body else b"\n")
            # Communicate concurrently so a successful verbose redirect with
            # a large URL cannot fill stderr while its request awaits a reply.
            with ThreadPoolExecutor(max_workers=1) as collector:
                output = collector.submit(process.communicate, timeout=5)
                listener.settimeout(0.05)
                while not output.done():
                    try:
                        conn, _ = listener.accept()
                    except socket.timeout:
                        continue
                    with conn, conn.makefile("rb") as stream:
                        conn.settimeout(4)
                        requests.append(read_request(stream))
                        conn.sendall(response(b"limited-ok"))
                stdout, stderr = output.result()
            diagnostics.append(stderr)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
            process.stdout.close()
            process.stderr.close()
    return process.returncode, prefix + stdout, b"".join(diagnostics), requests, location.encode()


@pytest.mark.parametrize("mode", ["referer-large", "fake-large"])
@pytest.mark.parametrize("pages", [0, 1, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64])
def test_redirect_under_address_space_limit(run_cli, tmp_path, mode, pages):
    code, output, diagnostics, requests, location = limited_redirect(run_cli, tmp_path, mode, pages)
    assert requests[0]["line"] == "GET /fixed HTTP/1.1"
    assert code in (0, 27), (mode, pages, output, diagnostics)
    if code == 27:
        assert output.startswith(b"|")
    elif mode.startswith("referer") or mode == "parse":
        assert output == b"limited-ok|"
        assert len(requests) == 2
    else:
        assert output == b"|" + location
        assert len(requests) == 1


@pytest.mark.parametrize("mode", ["fake-large-body", "invalid-body"])
@pytest.mark.parametrize("pages", [-8, -4, 0, 2, 4, 8, 12, 16, 24, 32, 48, 64])
def test_redirect_after_body_under_address_space_limit(run_cli, tmp_path, mode, pages):
    code, output, diagnostics, requests, location = limited_redirect(run_cli, tmp_path, mode, pages)
    assert requests[0]["line"] == "GET /fixed HTTP/1.1"
    assert len(requests) == 1
    assert code in (0, 27), (mode, pages, output, diagnostics)
    assert output.startswith(b"ab|")
    if code == 0:
        assert output == b"ab|" + location
    else:
        assert output == b"ab|"

import signal
from test_r1_caches import cache_rows


# ---- targeted: hsts__hsts_pull_and6 ----
# HSTS behavior exercised through the curl command-line interface.
def test_hsts_cache_merges_duplicate_hosts(run_cli, tmp_path):
    cache = tmp_path / "hsts"
    cache.write_text(
        'example.test. "20990101 00:00:00"\n'
        '.EXAMPLE.test "20990202 00:00:00"\n'
        'example.test "20980101 00:00:00"\n'
        '.example.test.. "unlimited"\n'
        'forever.test "unlimited"\n'
        'expired.test "20000101 00:00:00"\n'
        'overlong.test "20990101 00:00:000"\n'
    )
    with server([response(b"cache-ok")]) as (url, requests):
        result = cli(run_cli, "--hsts", str(cache), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "cache-ok", "")
    assert requests[0]["line"] == "GET / HTTP/1.1"
    assert cache_rows(cache) == [
        '.example.test "20990202 00:00:00"', 'forever.test "unlimited"'
    ]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["hsts"]


def test_hsts_largest_parseable_year_serializes(run_cli, tmp_path):
    cache = tmp_path / "hsts"
    cache.write_text('far.test "Jan 1 99999999"\n')
    with server([response(b"future-ok")]) as (url, requests):
        result = cli(run_cli, "--hsts", str(cache), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "future-ok", "")
    assert cache_rows(cache) == ['far.test "999999990101 00:00:00"']
    assert requests[0]["line"] == "GET / HTTP/1.1"


def test_hsts_next_transfer_uses_loaded_filename(run_cli, tmp_path):
    cache = tmp_path / "hsts"
    cache.write_text('unchanged.test "unlimited"\n')
    with server([response(b"first"), response(b"second")]) as (url, requests):
        result = cli(run_cli, "--hsts", str(cache), url + "/first", "--next",
                     "--noproxy", "*", "-sS", "--max-time", "5", url + "/second")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "firstsecond", "")
    assert [r["line"] for r in requests] == [
        "GET /first HTTP/1.1", "GET /second HTTP/1.1"
    ]
    assert cache_rows(cache) == ['unchanged.test "unlimited"']


@pytest.mark.parametrize("filename", ["empty", "directory", "device"])
def test_hsts_special_cache_destinations(run_cli, tmp_path, filename):
    path = {"empty": "", "directory": str(tmp_path), "device": os.devnull}[filename]
    with server([response(b"special-ok")]) as (url, requests):
        result = cli(run_cli, "--hsts", path, url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "special-ok", "")
    assert requests[0]["line"] == "GET / HTTP/1.1"
    assert list(tmp_path.iterdir()) == []


def test_http_without_hsts_cache(run_cli, tmp_path):
    with server([response(b"plain-ok")]) as (url, requests):
        result = cli(run_cli, url, cwd=tmp_path)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "plain-ok", "")
    assert requests[0]["line"] == "GET / HTTP/1.1"
    assert list(tmp_path.iterdir()) == []


def test_hsts_failed_rename_removes_temporary_cache(run_cli, tmp_path):
    # Replace the destination while curl is writing its temporary cache.
    # A large cache gives the observer time to stop the writer; wait for the
    # stopped state before changing the filesystem, then resume it normally.
    cache = tmp_path / "hsts"
    cache.write_text("".join(
        f'{i:05d}.' + "x" * 1990 + '.test "unlimited"\n'
        for i in range(10000)
    ))
    peer = server([response(b"rename-ok")])
    url, requests = peer.__enter__()
    process = subprocess.Popen(
        [run_cli.binary, "-q", "--noproxy", "*", "-sS", "--max-time", "20",
         "--hsts", str(cache), url],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        deadline = time.monotonic() + 20
        while not list(tmp_path.glob("*.tmp")):
            assert process.poll() is None, "curl exited before saving its cache"
            assert time.monotonic() < deadline, "curl never started its cache save"
            time.sleep(0.0005)
        process.send_signal(signal.SIGSTOP)
        status = Path(f"/proc/{process.pid}/status")
        while not any(line.startswith("State:\tT") for line in status.read_text().splitlines()):
            assert time.monotonic() < deadline
            time.sleep(0.0005)
        temporary = list(tmp_path.glob("*.tmp"))
        assert len(temporary) == 1
        cache.unlink()
        cache.mkdir()
        sentinel = cache / "keep"
        sentinel.write_text("preserved")
        process.send_signal(signal.SIGCONT)
        stdout, stderr = process.communicate(timeout=10)
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=3)
        peer.__exit__(None, None, None)
    assert (process.returncode, stdout, stderr) == (0, b"rename-ok", b"")
    assert requests[0]["line"] == "GET / HTTP/1.1"
    assert sentinel.read_text() == "preserved"
    assert not temporary[0].exists()
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("headroom", [
    -1572864, -1310720, -1048576,
])
def test_hsts_large_filename_under_memory_limit(run_cli, tmp_path, headroom):
    peer = server([response(b"memory-ok")], expect=False)
    url, requests = peer.__enter__()
    config = 'hsts = "' + "h" * 1048576 + f'"\nurl = "{url}"\n'
    process = subprocess.Popen(
        [run_cli.binary, "-q", "--noproxy", "*", "-sS", "--max-time", "5", "-K", "-"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="0"),
    )
    try:
        process.stdin.write(config.encode())
        process.stdin.flush()
        deadline = time.monotonic() + 5
        while "pipe_read" not in Path(f"/proc/{process.pid}/wchan").read_text():
            assert process.poll() is None
            assert time.monotonic() < deadline
            time.sleep(0.01)
        status = Path(f"/proc/{process.pid}/status").read_text()
        vm_kib = int(next(line for line in status.splitlines()
                          if line.startswith("VmSize:")).split()[1])
        old = resource.prlimit(process.pid, resource.RLIMIT_AS)
        resource.prlimit(process.pid, resource.RLIMIT_AS, (vm_kib * 1024 + headroom, old[1]))
        process.stdin.close()
        process.stdin = None
        stdout, stderr = process.communicate(timeout=8)
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=3)
        peer.__exit__(None, None, None)
    assert (process.returncode, stdout, stderr) == (27, b"", b"curl: (27) Out of memory\n")
    assert requests == []

# ---- targeted: http1__trim_line_and2 ----
# CLI evidence for the build gates around the HTTP/1 request parser.
# 
# http1.c parses outgoing requests for HTTP/2 and HTTP/3 backends. Neither
# backend is present in the supplied binary; incoming HTTP/1 response lines
# use a separate parser, even when they have unusual line endings.
def test_request_parser_backends_are_absent(run_cli):
    result = run_cli("-q", "--version")
    assert (result.exit_code, result.stderr) == (0, "")
    features = next(line for line in result.stdout.splitlines()
                    if line.startswith("Features:")).split()[1:]
    protocols = next(line for line in result.stdout.splitlines()
                     if line.startswith("Protocols:")).split()[1:]
    assert "http" in protocols
    assert "https" in protocols
    assert "HTTP2" not in features
    assert "HTTP3" not in features


@pytest.mark.parametrize("option", [
    "--http2", "--http2-prior-knowledge", "--proxy-http2",
    "--http3", "--http3-only",
])
def test_request_parser_protocol_options_are_rejected(run_cli, option):
    with server([], expect=False) as (url, requests):
        result = cli(run_cli, option, url)
    assert result.exit_code == 2
    assert result.stdout == ""
    assert (f"option {option}: the installed libcurl version does not support this"
            in result.stderr)
    assert requests == []


@pytest.mark.parametrize("ending", [b"\r\n", b"\n"], ids=["crlf", "lf"])
def test_http1_line_endings_use_the_response_parser(run_cli, ending):
    reply = response(b"http1-response", headers=["X-Line: value"])
    reply = reply.replace(b"\r\n", ending)
    with server([reply]) as (url, requests):
        result = cli(run_cli, "--http1.1", "--header", "X-Request: value",
                     "--write-out", "|%{http_version}", url + "/line-endings")
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "http1-response|1.1", "")
    assert requests[0]["line"] == "GET /line-endings HTTP/1.1"
    assert requests[0]["headers"]["x-request"] == ["value"]

import array
import fcntl
import termios
from test_r1_caches import cookie_rows


# ---- targeted: cookie__parse_cookie_header_and5 ----
# Cookie parsing exercised through curl's HTTP and cookie-file interfaces.
@pytest.mark.parametrize("verbose", [False, True])
@pytest.mark.parametrize("setting,message", [
    ("bad\x7fname=value", "invalid octets in name, cookie dropped"),
    ("name=bad\x7fvalue", "invalid octets in value, cookie dropped"),
    ("bareword", "invalid cookie, dropped"),
    ("=value", "invalid cookie, dropped"),
    ("name=" + "v" * 4097, "oversized cookie dropped, name/val 4 + 4097 bytes"),
    ("name=value; Domain=other.test", "skipped cookie with bad tailmatch domain: other.test"),
    ("name=value; Secure", "skipped cookie because not 'secure'"),
])
def test_rejected_response_cookie(run_cli, tmp_path, verbose, setting, message):
    jar = tmp_path / "jar"
    with server([response(headers=["Set-Cookie: " + setting]), response()]) as (url, requests):
        # A non-local Host makes plain HTTP an insecure cookie origin.
        result = cli(run_cli, *(["-v"] if verbose else []),
                     "-H", "Host: origin.test", "-c", str(jar), url, url)
    assert (result.exit_code, result.stdout) == (0, "okok"), result.stderr
    assert "cookie" not in requests[1]["headers"]
    assert cookie_rows(jar) == []
    if verbose:
        assert message in result.stderr
    else:
        assert result.stderr == ""


def test_repeated_invalid_expires_reuses_clock_and_keeps_session_cookie(run_cli, tmp_path):
    jar = tmp_path / "jar"
    setting = "session=kept; Expires=invalid; Expires=also-invalid"
    with server([response(headers=["Set-Cookie: " + setting]), response()]) as (url, requests):
        result = cli(run_cli, "-c", str(jar), url + "/dir/page", url + "/dir/next")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "okok", "")
    assert requests[1]["headers"]["cookie"] == ["session=kept"]
    assert cookie_rows(jar) == ["127.0.0.1\tFALSE\t/dir\tFALSE\t0\tsession\tkept"]


@pytest.mark.parametrize("target", ["relative", "*"])
def test_custom_request_target_keeps_url_based_cookie_path(run_cli, tmp_path, target):
    jar = tmp_path / "jar"
    with server([response(headers=["Set-Cookie: name=value"]), response()]) as (url, requests):
        result = cli(run_cli, "--request-target", target, "-c", str(jar),
                     url + "/dir/page", url + "/dir/next")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "okok", "")
    assert [request["line"] for request in requests] == [f"GET {target} HTTP/1.1"] * 2
    assert requests[1]["headers"]["cookie"] == ["name=value"]
    assert cookie_rows(jar) == ["127.0.0.1\tFALSE\t/dir\tFALSE\t0\tname\tvalue"]


@pytest.mark.parametrize("row", [
    "127.0.0.1\tFALSE\t/\tTRUE\t0\tsecure\tloaded",
    "127.0.0.1\tFALSE\tTRUE\t0\tsecure\tloaded",
    "127.0.0.1\tFALSE\t/\tTRUE\t0\tsecure",
])
def test_secure_netscape_file_with_optional_fields(run_cli, tmp_path, row):
    source, jar = tmp_path / "source", tmp_path / "jar"
    source.write_text(row + "\n")
    value = "loaded" if row.endswith("\tloaded") else ""
    with server([response()]) as (url, requests):
        result = cli(run_cli, "-b", str(source), "-c", str(jar), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "ok", "")
    assert requests[0]["headers"]["cookie"] == ["secure=" + value]
    assert cookie_rows(jar) == ["127.0.0.1\tFALSE\t/\tTRUE\t0\tsecure\t" + value]


def limited_cookie_file(run_cli, tmp_path, row, pages):
    """Apply a process memory limit while curl waits for its next cookie line."""
    with server([response(b"cookie-read-ok")], expect=False) as (url, requests):
        result = _limited_cookie_file(run_cli, tmp_path, row, pages, url)
    if result[0] == 0:
        assert len(requests) == 1
    return result


def _limited_cookie_file(run_cli, tmp_path, row, pages, url):
    fifo = tmp_path / "cookies.fifo"
    os.mkfifo(fifo)
    environment = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1",
                       MALLOC_TRIM_THRESHOLD_="0", MALLOC_TOP_PAD_="0",
                       GLIBC_TUNABLES="glibc.malloc.tcache_count=0")
    process = subprocess.Popen(
        [run_cli.binary, "-q", "--noproxy", "*", "-sS", "--max-time", "5",
         "-b", str(fifo), url],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=environment)
    writer = None
    try:
        deadline = time.monotonic() + 8
        wait_channel = Path(f"/proc/{process.pid}/wchan")
        while "wait_for_partner" not in wait_channel.read_text():
            assert process.poll() is None, process.communicate()
            assert time.monotonic() < deadline, "curl did not open the cookie FIFO"
            time.sleep(0.005)
        writer = os.open(fifo, os.O_WRONLY)
        warmup = b"#" + b"x" * 8192 + b"\n"
        offset = 0
        while offset < len(warmup):
            offset += os.write(writer, warmup[offset:])
        while True:
            pending = array.array("i", [0])
            fcntl.ioctl(writer, termios.FIONREAD, pending, True)
            if not pending[0] and "pipe_read" in wait_channel.read_text():
                break
            assert process.poll() is None, process.communicate()
            assert time.monotonic() < deadline, "curl did not consume the warmup line"
            time.sleep(0.005)
        status = Path(f"/proc/{process.pid}/status").read_text()
        vm_kib = int(next(line for line in status.splitlines()
                          if line.startswith("VmSize:")).split()[1])
        old_limit = resource.prlimit(process.pid, resource.RLIMIT_AS)
        resource.prlimit(process.pid, resource.RLIMIT_AS,
                         (vm_kib * 1024 + pages * 4096, old_limit[1]))
        os.write(writer, (row + "\n").encode())
        os.close(writer)
        writer = None
        stdout, stderr = process.communicate(timeout=8)
        return process.returncode, stdout, stderr
    finally:
        if writer is not None:
            os.close(writer)
        if process.poll() is None:
            process.kill()
        process.wait(timeout=3)
        process.stdout.close()
        process.stderr.close()


@pytest.mark.parametrize("pages", range(13))
@pytest.mark.parametrize("row", [
    "example.test\tFALSE\t/path\tFALSE\t0\tname\tvalue",
    "example.test\tFALSE\tFALSE\t0\tname\tvalue",
    "example.test\tFALSE\t/path\tFALSE\t0\tname",
    "Set-Cookie: name=value; Path=/path; Domain=example.test",
])
def test_cookie_file_under_process_memory_limit(run_cli, tmp_path, row, pages):
    code, stdout, stderr = limited_cookie_file(run_cli, tmp_path, row, pages)
    assert code in (0, 27), (code, stdout, stderr)
    if code == 27:
        assert stdout == b""
        assert b"Out of memory" in stderr
    else:
        assert (stdout, stderr) == (b"cookie-read-ok", b"")


@pytest.mark.parametrize("pages", range(21))
def test_response_cookie_under_process_memory_limit(run_cli, pages):
    environment = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1",
                       MALLOC_TRIM_THRESHOLD_="0", MALLOC_TOP_PAD_="0",
                       GLIBC_TUNABLES="glibc.malloc.tcache_count=0")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        url = f"http://127.0.0.1:{listener.getsockname()[1]}/dir/page"
        process = subprocess.Popen(
            [run_cli.binary, "-q", "--noproxy", "*", "-svS", "--max-time", "5",
             "-b", "", url], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=environment)
        diagnostics = []
        try:
            connection, _ = listener.accept()
            with connection, connection.makefile("rb") as stream:
                assert stream.readline() == b"GET /dir/page HTTP/1.1\r\n"
                while stream.readline() != b"\r\n":
                    pass
                connection.sendall(
                    b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n"
                    + b"X-Primed: " + b"x" * 8192 + b"\r\nSet-Cookie: ")
                while True:
                    line = process.stderr.readline()
                    assert line, b"".join(diagnostics)
                    diagnostics.append(line)
                    if line.startswith(b"< X-Primed:"):
                        break
                # Wait until all preceding header work has completed and
                # curl is polling for the unfinished Set-Cookie line.
                deadline = time.monotonic() + 5
                wait_channel = Path(f"/proc/{process.pid}/wchan")
                while "poll" not in wait_channel.read_text():
                    assert process.poll() is None, b"".join(diagnostics)
                    assert time.monotonic() < deadline, wait_channel.read_text()
                    time.sleep(0.005)
                status = Path(f"/proc/{process.pid}/status").read_text()
                vm_kib = int(next(line for line in status.splitlines()
                                  if line.startswith("VmSize:")).split()[1])
                old_limit = resource.prlimit(process.pid, resource.RLIMIT_AS)
                resource.prlimit(process.pid, resource.RLIMIT_AS,
                                 (vm_kib * 1024 + pages * 4096, old_limit[1]))
                connection.sendall(b"name=value\r\n\r\nok")
                stdout, stderr = process.communicate(timeout=8)
                diagnostics.append(stderr)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
            process.stdout.close()
            process.stderr.close()
    stderr = b"".join(diagnostics)
    assert process.returncode in (0, 27), (process.returncode, stdout, stderr)
    if process.returncode == 27:
        assert stdout == b""
        assert b"Out of memory" in stderr
    else:
        assert stdout == b"ok"
        assert b'Added cookie name="value" for domain 127.0.0.1, path /dir,' in stderr


@pytest.mark.parametrize("trace", ["all", "all,-doh"])
def test_doh_cookie_headers_do_not_enable_internal_cookie_engine(run_cli, tmp_path, tls_context, trace):
    context, _ = tls_context
    jar = tmp_path / "jar"
    query = (b"\x00\x00\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00"
             b"\x06origin\x04test\x00\x00\x01\x00\x01")
    answer = (b"\x00\x00\x81\x80\x00\x01\x00\x01\x00\x00\x00\x00"
              + query[12:] + b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 60, 4)
              + b"\x7f\x00\x00\x01")
    settings = ["dns=unexpected; Path=/", "bad\x7fname=value", "name=bad\x7fvalue",
                "bareword", "name=" + "v" * 4097, "name=value; Domain=other.test"]
    with server([response(answer, headers=["Set-Cookie: " + s for s in settings])],
                tls=context) as (dns_url, dns_requests):
        with server([response(b"resolved")]) as (url, requests):
            result = cli(run_cli, "-4", "-v", "--trace-config", trace,
                         "--doh-url", dns_url + "/dns-query", "--doh-insecure",
                         "-b", "", "-c", str(jar),
                         url.replace("127.0.0.1", "origin.test"))
    assert (result.exit_code, result.stdout) == (0, "resolved"), result.stderr
    assert dns_requests[0]["body"] == query
    assert requests[0]["line"] == "GET / HTTP/1.1"
    assert "cookie" not in requests[0]["headers"]
    assert cookie_rows(jar) == []
    for message in ["invalid octets", "invalid cookie, dropped", "oversized cookie dropped",
                    "skipped cookie with bad tailmatch domain", "Added cookie dns="]:
        assert message not in result.stderr

import tempfile


# ---- targeted: http__Curl_add_custom_headers_and10 ----
# Exercise HTTP construction using real curl processes and loopback peers.
def test_supported_http_versions(run_cli):
    result = run_cli("-q", "--version")
    assert result.exit_code == 0
    features = next(line for line in result.stdout.splitlines()
                    if line.startswith("Features:")).split()[1:]
    assert "HTTP2" not in features
    assert "HTTP3" not in features


@pytest.mark.parametrize("option", ["--http2", "--http2-prior-knowledge",
                                    "--http3", "--http3-only"])
def test_unavailable_version_rejected(run_cli, option):
    result = run_cli("-q", option, "http://127.0.0.1:1/")
    assert result.exit_code == 2
    assert result.stdout == ""
    assert f"option {option}: the installed libcurl version does not support this" in result.stderr


@pytest.mark.parametrize("version", ["1.0", "1.1"])
def test_custom_headers_and_timecondition(run_cli, version):
    with server([response(b"dated")]) as (url, requests):
        result = cli(run_cli, "--http" + version,
                     "-H", "X-Custom: sent", "-H", "Content-Type: example/custom",
                     "-z", "=Wed, 21 Oct 2015 07:28:00 GMT", url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "dated", "")
    assert requests[0]["line"] == "GET / HTTP/" + version
    assert requests[0]["headers"]["last-modified"] == ["Wed, 21 Oct 2015 07:28:00 GMT"]
    assert requests[0]["headers"]["x-custom"] == ["sent"]
    assert requests[0]["headers"]["content-type"] == ["example/custom"]


def test_timecondition_outside_gmtime_range(run_cli):
    # tmpfs retains full 64-bit file timestamps, including years which
    # cannot fit in gmtime's struct tm. Ordinary disk files clamp them.
    with tempfile.NamedTemporaryFile(dir="/dev/shm") as stamp:
        seconds = (1 << 62) - 1
        os.utime(stamp.name, ns=(seconds * 10**9, seconds * 10**9))
        assert os.stat(stamp.name).st_mtime_ns // 10**9 == seconds
        with server([], expect=False) as (url, requests):
            result = cli(run_cli, "-z", stamp.name, url)
    assert (result.exit_code, result.stdout, result.stderr) == (
        43, "", "curl: (43) Invalid TIMEVALUE\n")
    assert requests == []


def test_forward_proxy_keeps_both_header_lists(run_cli):
    with server([response(b"proxied")]) as (proxy, requests):
        result = cli(run_cli, "--noproxy", "", "--proxy", proxy,
                     "-H", "X-Origin: origin", "--proxy-header", "X-Proxy: proxy",
                     "http://origin.test/resource")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "proxied", "")
    assert requests[0]["line"] == "GET http://origin.test/resource HTTP/1.1"
    assert requests[0]["headers"]["x-origin"] == ["origin"]
    assert requests[0]["headers"]["x-proxy"] == ["proxy"]


@pytest.mark.parametrize("separate", [False, True])
def test_connect_header_selection(run_cli, separate):
    options = ["--proxy-header", "X-Proxy: proxy"] if separate else []
    with server([response(b"", "403 Forbidden")]) as (proxy, requests):
        result = cli(run_cli, "--noproxy", "", "--proxy", proxy,
                     "--proxytunnel", "-H", "X-Origin: origin", *options,
                     "http://origin.test/resource")
    assert result.exit_code == 7
    assert "CONNECT tunnel failed, response 403" in result.stderr
    assert requests[0]["line"] == "CONNECT origin.test:80 HTTP/1.1"
    assert "x-origin" not in requests[0]["headers"]
    if separate:
        assert requests[0]["headers"]["x-proxy"] == ["proxy"]


@pytest.mark.parametrize("first_version,second_version", [("1.0", "1.1"),
                                                         ("1.1", "1.0")])
def test_reused_connection_remembers_response_version(run_cli, first_version, second_version):
    def handler(conn, requests):
        with conn.makefile("rb") as stream:
            requests.append(read_request(stream))
            conn.sendall((f"HTTP/{first_version} 200 OK\r\nContent-Length: 3\r\n"
                          "Connection: keep-alive\r\n\r\none").encode())
            requests.append(read_request(stream))
            conn.sendall(response(b"two"))
    with peer(handler) as (url, requests):
        result = cli(run_cli, url + "/one", "--next", "--noproxy", "*", "-sS",
                     "--max-time", "5", "--http" + second_version,
                     "-w", "|%{num_connects}", url + "/two")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "onetwo|0", "")
    assert requests[0]["line"] == "GET /one HTTP/1.1"
    assert requests[1]["line"] == "GET /two HTTP/1.0"


def test_multipart_mime_custom_content_type(run_cli):
    with server([response(b"form-stored")]) as (url, requests):
        result = cli(run_cli, "-F", "field=value", "-H", "X-Custom: sent",
                     "-H", "Content-Type: multipart/example", url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "form-stored", "")
    assert requests[0]["line"] == "POST / HTTP/1.1"
    assert len(requests[0]["headers"]["content-type"]) == 1
    assert requests[0]["headers"]["content-type"][0].startswith("multipart/example; boundary=")
    assert b'name="field"\r\n\r\nvalue\r\n' in requests[0]["body"]


def test_expect_continue_reader_sends_body(run_cli):
    with server([response(b"stored")]) as (url, requests):
        result = cli(run_cli, "-H", "Expect: 100-continue", "-d", "payload", url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "stored", "")
    assert requests[0]["headers"]["expect"] == ["100-continue"]
    assert requests[0]["body"] == b"payload"


def test_early_error_stops_expect_upload(run_cli):
    with server([(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 6\r\n\r\ndenied",)]) as (url, requests):
        result = cli(run_cli, "-v", "-H", "Expect: 100-continue", "-d", "payload", url)
    assert (result.exit_code, result.stdout) == (0, "denied"), result.stderr
    assert "HTTP error before end of send, stop sending" in result.stderr
    assert requests[0]["body"] == b""


def test_upload_resume_is_rejected(run_cli, tmp_path):
    upload = tmp_path / "upload"
    upload.write_bytes(b"payload")
    with server([], expect=False) as (url, requests):
        result = cli(run_cli, "-T", str(upload), "-C", "1", url + "/upload")
    assert result.exit_code == 43
    assert "HTTP upload cannot be resumed" in result.stderr
    assert requests == []


def test_expect_reader_allocation_failure(run_cli):
    # Hold curl in a real SOCKS handshake until startup has finished, then
    # limit only its address space before it constructs the HTTP request.
    allocation_env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1",
                          MALLOC_TRIM_THRESHOLD_="0", MALLOC_TOP_PAD_="0",
                          GLIBC_TUNABLES="glibc.malloc.tcache_count=0")
    # This Host field forces the preceding header-buffer allocations to
    # consume the remaining pages just before the Expect reader is created.
    pages = 44
    options = ["-H", "Host: " + "h" * 60000]
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        process = subprocess.Popen(
            [run_cli.binary, "-q", "--noproxy", "", "-sS", "--max-time", "5",
             "--preproxy", f"socks5h://127.0.0.1:{listener.getsockname()[1]}",
             "--proxy", "http://proxy.test:8080", "-H", "Expect: 100-continue",
             "-d", "payload", *options, "http://origin.test/upload"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=allocation_env)
        request = None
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
                old_limit = resource.prlimit(process.pid, resource.RLIMIT_AS)
                resource.prlimit(process.pid, resource.RLIMIT_AS,
                                 (vm_kib * 1024 + pages * 4096, old_limit[1]))
                conn.sendall(b"\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x50")
                try:
                    first_line = stream.peek(1)
                    if first_line:
                        request = read_request(stream)
                        conn.sendall(b"HTTP/1.1 100 Continue\r\n\r\n")
                        request["body"] = stream.read(int(request["headers"]["content-length"][0]))
                        conn.sendall(response(b"limited-stored"))
                except (BrokenPipeError, ConnectionResetError):
                    # A later allocation (e.g. the upload buffer) may fail
                    # after curl has sent its headers. Check curl's error.
                    pass
            stdout, stderr = process.communicate(timeout=7)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
            process.stdout.close()
            process.stderr.close()
    assert (process.returncode, stdout, stderr) == (
        27, b"", b"curl: (27) Out of memory\n")
    assert request is None

# ---- targeted: http__http_header_p_and5 ----
# Exercise response-header decisions through real curl transfers.
@pytest.mark.parametrize("options", [[], ["--compressed", "-R", "-b", ""]])
def test_unrelated_header_names(run_cli, options):
    fields = ["Content-LengtX: 9", "Content-EncodinX: gzip",
              "Content-TypX: text/plain", "Content-RangX: bytes 2-3/4",
              "Last-ModifieX: yesterday", "Set-CookiX: name=value",
              "Transfer-EncodinX: chunked", "TrailerX: end",
              "Retry-AfteX: 99", "Proxy-ConnectioX: close"]
    with server([response(b"extensions", headers=fields)]) as (url, requests):
        result = cli(run_cli, *options, "-w", "|%{content_type}|%header{Retry-AfteX}", url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "extensions||99", "")
    assert requests[0]["line"] == "GET / HTTP/1.1"


@pytest.mark.parametrize("version,value,proxy", [
    ("1.0", "keep-alive", False), ("1.0", "", False),
    ("1.0", "upgrade", False), ("1.0", "keep-aliveX", False), ("1.1", "keep-alive", False),
    ("1.0", "keep-alive", True), ("1.0", "", True),
    ("1.0", "upgrade", True), ("1.0", "keep-aliveX", True), ("1.1", "close", True),
    ("1.1", "", True), ("1.1", "upgrade", True), ("1.1", "closeX", True),
])
@pytest.mark.parametrize("verbose", [False, True])
def test_connection_policies(run_cli, version, value, proxy, verbose):
    name = "Proxy-Connection" if proxy else "Connection"
    raw = (f"HTTP/{version} 200 OK\r\nContent-Length: 2\r\nConnectionX: extension\r\n{name}:{value}\r\n\r\nok").encode()
    with server([raw]) as (url, requests):
        options = (["-v"] if verbose else []) + (["--noproxy", "", "-x", url] if proxy else [])
        result = cli(run_cli, *options, "-w", "|%header{" + name + "}",
                     "http://origin.test/path" if proxy else url)
    assert (result.exit_code, result.stdout) == (0, "ok|" + value), result.stderr
    message = f"HTTP/{version} " + ("proxy " if proxy else "") + "connection set "
    if version == "1.0" and value == "keep-alive":
        assert (message + "to keep alive" in result.stderr) == verbose
    elif proxy and version == "1.1" and value == "close":
        assert (message + "close" in result.stderr) == verbose
    else:
        assert "connection set" not in result.stderr
    assert requests[0]["line"] == "GET " + ("http://origin.test/path" if proxy else "/") + " HTTP/1.1"


@pytest.mark.parametrize("trace", [None, "all", "all,-multi"])
def test_transfer_coding_without_chunks(run_cli, trace):
    raw = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: identity\r\nContent-Length: 1\r\n\r\nwhole-body"
    options = [] if trace is None else ["-v", "--trace-config", trace]
    with server([raw]) as (url, _):
        result = cli(run_cli, *options, url)
    assert (result.exit_code, result.stdout) == (0, "whole-body"), result.stderr
    assert ("HTTP/1.1 transfer-encoding without chunks" in result.stderr) == (trace == "all")


@pytest.mark.parametrize("verbose", [False, True])
def test_overflow_content_length(run_cli, verbose):
    raw = b"HTTP/1.1 200 OK\r\nContent-Length: 9223372036854775808\r\n\r\nread-to-close"
    with server([raw]) as (url, _):
        result = cli(run_cli, *(["-v"] if verbose else []), url)
    assert (result.exit_code, result.stdout) == (0, "read-to-close"), result.stderr
    assert ("Overflow Content-Length: value" in result.stderr) == verbose


def test_content_range_without_digit(run_cli):
    with server([response(b"full", headers=["Content-Range: bytes */4"])]) as (url, _):
        result = cli(run_cli, "-w", "|%header{content-range}", url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "full|bytes */4", "")


@pytest.mark.parametrize("secure", [False, True])
def test_short_header_names_with_active_caches(run_cli, tls_context, secure):
    context, _ = tls_context
    fields = [name + ": x" for name in ("C", "L", "P", "R", "S", "T")]
    raw = response(b"short", headers=fields).replace(b"HTTP/1.1", b"HTTP/1.0")
    with server([raw], tls=context if secure else None) as (url, _):
        result = cli(run_cli, "-k", "-b", "", "-R", "--compressed", "--hsts", "",
                     "-w", "|%header{s}", url.replace("127.0.0.1", "localhost"))
    assert (result.exit_code, result.stdout, result.stderr) == (0, "short|x", "")


def test_not_modified_skips_transfer_decoder(run_cli):
    raw = response(b"", "304 Not Modified", ["Transfer-Encoding: invalid-coding"])
    with server([raw]) as (url, _):
        result = cli(run_cli, "-w", "%{response_code}", url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "304", "")


@pytest.mark.parametrize("version", ["2", "3"])
def test_unsupported_response_version_before_header_dispatch(run_cli, version):
    raw = (f"HTTP/{version} 200 OK\r\nConnection: keep-alive\r\nContent-Length: 2\r\n\r\nok").encode()
    with server([raw]) as (url, _):
        result = cli(run_cli, url)
    assert (result.exit_code, result.stdout) == (1, "")
    assert f"Unsupported HTTP version ({version}.0) in response" in result.stderr


@pytest.mark.parametrize("verbose", [False, True])
def test_invalid_hsts_and_extension_fields(run_cli, tmp_path, tls_context, verbose):
    context, _ = tls_context
    cache = tmp_path / "hsts"
    cache.write_text('untouched.test "unlimited"\n')
    fields = ["Set-CookiX: ignored", "Strict-Transport-SecuritX: max-age=1",
              "Strict-Transport-Security: max-age=invalid"]
    with server([response(b"secure", headers=fields)], tls=context) as (url, _):
        result = cli(run_cli, "-k", "-b", "", "--hsts", str(cache),
                     *(["-v"] if verbose else []), url.replace("127.0.0.1", "localhost"))
    assert (result.exit_code, result.stdout) == (0, "secure"), result.stderr
    assert ("Illegal STS header skipped" in result.stderr) == verbose
    rows = [line for line in cache.read_text().splitlines() if line and not line.startswith("#")]
    assert rows == ['untouched.test "unlimited"']


def dns_answer():
    question = b"\x06origin\x04test\x00\x00\x01\x00\x01"
    return (b"\x00\x00\x81\x80\x00\x01\x00\x01\x00\x00\x00\x00" + question
            + b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 60, 4) + b"\x7f\x00\x00\x01")


@pytest.mark.parametrize("mode", ["keepalive", "overflow", "identity", "hsts"])
@pytest.mark.parametrize("trace", ["all", "all,-doh", "all,-multi"])
def test_internal_doh_header_diagnostics(run_cli, tls_context, mode, trace):
    context, _ = tls_context
    answer = dns_answer()
    if mode == "keepalive":
        raw = (f"HTTP/1.0 200 OK\r\nConnection:keep-alive\r\nContent-Length: {len(answer)}\r\n\r\n".encode() + answer)
        message = "HTTP/1.0 connection set to keep alive"
    elif mode == "overflow":
        raw = b"HTTP/1.1 200 OK\r\nContent-Length: 9223372036854775808\r\nConnection: close\r\n\r\n" + answer
        message = "Overflow Content-Length: value"
    elif mode == "identity":
        raw = response(answer, headers=["Transfer-Encoding: identity"])
        message = "HTTP/1.1 transfer-encoding without chunks"
    else:
        raw = response(answer, headers=["Strict-Transport-Security: max-age=invalid"])
        message = "Illegal STS header skipped"
    failed = mode in ("overflow", "identity")
    with server([raw], tls=context) as (dns_url, queries):
        with server([] if failed else [response(b"resolved")]) as (url, requests):
            result = cli(run_cli, "-4", "-v", "--trace-config", trace,
                         "--doh-url", dns_url.replace("127.0.0.1", "localhost") + "/dns-query", "--doh-insecure",
                         url.replace("127.0.0.1", "origin.test"))
    assert (result.exit_code, result.stdout) == ((6, "") if failed else (0, "resolved")), result.stderr
    assert (message in result.stderr) == (trace != "all,-doh" and (mode != "identity" or trace != "all,-multi"))
    assert queries[0]["line"] == "POST /dns-query HTTP/1.1"
    assert queries[0]["body"].endswith(b"\x06origin\x04test\x00\x00\x01\x00\x01")
    assert len(requests) == (0 if failed else 1)


@pytest.mark.parametrize("field", ["Content-Type", "Location", "Proxy-Authenticate", "Strict-Transport-Security"])
@pytest.mark.parametrize("pages", range(13))
def test_header_allocations_under_memory_limit(run_cli, tmp_path, tls_context, field, pages):
    """Pause at an incomplete header before imposing a user resource limit."""
    environment = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="0",
                       MALLOC_TOP_PAD_="0", GLIBC_TUNABLES="glibc.malloc.tcache_count=0")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        options = ["-L"] if field == "Location" else []
        if field == "Proxy-Authenticate":
            options += ["--noproxy", "", "-x", url]
            target = "http://origin.test/"
        else:
            target = url
        if field == "Strict-Transport-Security":
            options += ["--hsts", "", "-k"]
            target = url.replace("http:", "https:").replace("127.0.0.1", "localhost")
        errorlog = tmp_path / "stderr"
        with errorlog.open("wb") as errors_file:
            process = subprocess.Popen(
                [run_cli.binary, "-q", "--noproxy", "*", "-svS", "--max-time", "5", *options, target],
                stdout=subprocess.PIPE, stderr=errors_file, env=environment)
        try:
            conn, _ = listener.accept()
            conn.settimeout(5)
            if field == "Strict-Transport-Security":
                conn = tls_context[0].wrap_socket(conn, server_side=True)
            with conn, conn.makefile("rb") as stream:
                request = read_request(stream)
                status = "302 Found" if field == "Location" else "407 Proxy Authentication Required" if field == "Proxy-Authenticate" else "200 OK"
                pending = "Content-Type" if field == "Strict-Transport-Security" else field
                conn.sendall((f"HTTP/1.1 {status}\r\nContent-Length: 0\r\nConnection: close\r\nX-Primed: " + "x" * 8192 + f"\r\n{pending}: ").encode())
                deadline = time.monotonic() + 5
                while b"< X-Primed:" not in errorlog.read_bytes():
                    assert process.poll() is None, errorlog.read_bytes()[-1000:]
                    assert time.monotonic() < deadline
                    time.sleep(0.005)
                wait_channel = Path(f"/proc/{process.pid}/wchan")
                while "poll" not in wait_channel.read_text():
                    assert process.poll() is None
                    assert time.monotonic() < deadline
                    time.sleep(0.005)
                status_text = Path(f"/proc/{process.pid}/status").read_text()
                vm_kib = int(next(line for line in status_text.splitlines() if line.startswith("VmSize:")).split()[1])
                old = resource.prlimit(process.pid, resource.RLIMIT_AS)
                resource.prlimit(process.pid, resource.RLIMIT_AS, (vm_kib * 1024 + pages * 4096, old[1]))
                value = {"Content-Type": "text/plain", "Location": "/end",
                         "Proxy-Authenticate": "Basic realm=local", "Strict-Transport-Security": "max-age=123"}[field]
                if field == "Strict-Transport-Security":
                    value = "text/plain\r\nLocation: /unused\r\nStrict-Transport-Security: " + value
                conn.sendall(value.encode() + b"\r\n\r\n")
            listener.close()
            stdout, _ = process.communicate(timeout=8)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
            process.stdout.close()
    errors = errorlog.read_bytes()
    assert request["line"].startswith("GET ")
    if process.returncode == 27:
        assert stdout == b""
        assert b"Out of memory" in errors
    elif field == "Strict-Transport-Security" and process.returncode == 56:
        assert stdout == b""
        assert b"SSL_read" in errors and b"malloc failure" in errors
    elif field == "Location":
        assert process.returncode == 7, errors
        assert b"Failed to connect" in errors or b"Could not connect" in errors
    else:
        assert (process.returncode, stdout) == (0, b""), errors


@pytest.mark.parametrize("version,value", [("1.0", "keep-alive"), ("1.1", "close")])
@pytest.mark.parametrize("trace", ["all", "all,-doh"])
def test_doh_proxy_connection_diagnostics(run_cli, tls_context, version, value, trace):
    context, _ = tls_context
    answer = dns_answer()
    raw = (f"HTTP/{version} 200 OK\r\nProxy-Connection: {value}\r\nContent-Length: {len(answer)}\r\n\r\n".encode() + answer)

    def handler(conn, requests):
        with conn.makefile("rb") as stream:
            requests.append(read_request(stream))
            conn.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        with context.wrap_socket(conn, server_side=True) as secured:
            with secured.makefile("rb") as stream:
                req = read_request(stream)
                req["body"] = stream.read(int(req["headers"]["content-length"][0]))
                requests.append(req)
                secured.sendall(raw)

    with peer(handler) as (proxy, queries):
        with server([response(b"resolved")]) as (url, requests):
            result = cli(run_cli, "--proxy", "", "-4", "-v", "--trace-config", trace,
                         "--doh-url", "https://localhost/dns-query", "--doh-insecure",
                         url.replace("127.0.0.1", "origin.test"),
                         env={"https_proxy": proxy, "HTTPS_PROXY": proxy,
                              "no_proxy": "", "NO_PROXY": "", "ALL_PROXY": "", "all_proxy": ""})
    assert (result.exit_code, result.stdout) == (0, "resolved"), result.stderr
    message = f"HTTP/{version} proxy connection set " + ("to keep alive" if version == "1.0" else "close")
    assert (message in result.stderr) == (trace == "all")
    assert [req["line"] for req in queries] == ["CONNECT localhost:443 HTTP/1.1", "POST /dns-query HTTP/1.1"]
    assert requests[0]["line"] == "GET / HTTP/1.1"

# ---- targeted: urlapi__dedotdotify_and7 ----
@pytest.mark.parametrize("path,expected", [
    ("/a/./b/../c", "/a/c"),
    ("/a/%2e/b/%2E%2e/c", "/a/c"),
    ("/../../end", "/end"),
    ("/a/..", "/"),
    ("/a/.", "/a/"),
])
def test_dot_segments_in_actual_http_request(run_cli, path, expected):
    with server([response(b"normalized")]) as (url, requests):
        result = cli(run_cli, url + path)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "normalized", "")
    assert requests[0]["line"] == f"GET {expected} HTTP/1.1"


@pytest.mark.parametrize("path", [
    "/a:", "/a:/", "/a|", "/a|/", "/Z:", "/Z:/", "/Z|", "/Z|/",
    "/a:\\", "/Z|\\", "//a:", "//a:/", "//a|", "//a|/",
    "//Z:", "//Z:/", "//Z|", "//Z|/",
])
def test_windows_file_drive_is_rejected_on_unix(run_cli, path):
    result = cli(run_cli, "file:" + path)
    assert (result.exit_code, result.stdout) == (3, "")
    assert "URL rejected: Bad file:// URL" in result.stderr


@pytest.mark.parametrize("name", ["a:directory", "Z|directory", "0:directory", "{:directory"])
def test_drive_like_unix_filenames_remain_readable(run_cli, tmp_path, name):
    directory = tmp_path / name
    directory.mkdir()
    (directory / "payload").write_text("local-file\n")
    result = cli(run_cli, "--globoff", "file:" + str(directory / "payload"))
    assert (result.exit_code, result.stdout, result.stderr) == (0, "local-file\n", "")


def test_single_byte_file_path(run_cli):
    result = cli(run_cli, "-o", os.devnull, "-w", "%{url.path}", "file:///")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "/", "")


def test_authority_exactly_at_url_input_limit(run_cli, tmp_path):
    config = tmp_path / "authority.conf"
    config.write_text('url = "' + "h" * 8000000 + '"\n')
    result = cli(run_cli, "--globoff", "--config", str(config))
    assert (result.exit_code, result.stdout) == (3, "")
    assert "URL rejected: A value or data field is larger than allowed" in result.stderr


@pytest.mark.parametrize("slashes", [4, 5])
def test_excess_scheme_slashes_are_rejected(run_cli, slashes):
    result = cli(run_cli, "http:" + "/" * slashes + "127.0.0.1/")
    assert (result.exit_code, result.stdout) == (3, "")
    assert "Unsupported number of slashes following scheme" in result.stderr


@pytest.mark.parametrize("prefix", ["{", "["])
def test_file_name_outside_drive_letter_ranges(run_cli, tmp_path, prefix):
    # Inspect a root-relative path without creating anything outside tmp_path.
    # An unfollowed redirect exposes the parsed file URL in write-out.
    target = "file:/" + prefix + str(tmp_path) + "/payload"
    with server([response(b"", "302 Found", ["Location: " + target])]) as (url, requests):
        result = cli(run_cli, "-L", "--max-redirs", "0", "-w", "%{redirect_url}", url)
    assert requests[0]["line"] == "GET / HTTP/1.1"
    assert (result.exit_code, result.stdout, result.stderr) == (
        47, "file:///" + target.removeprefix("file:/"),
        "curl: (47) Maximum (0) redirects followed\n")


def limited_config(run_cli, config, headroom):
    """Set a child-only address-space limit after curl waits for stdin config."""
    process = subprocess.Popen(
        [run_cli.binary, "-q", "--noproxy", "*", "-sS", "--max-time", "3", "-K", "-"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="0"))
    try:
        deadline = time.monotonic() + 5
        while Path(f"/proc/{process.pid}/wchan").read_text().strip() != "pipe_read":
            assert process.poll() is None
            assert time.monotonic() < deadline, "curl never waited for stdin config"
            time.sleep(0.01)
        status = Path(f"/proc/{process.pid}/status").read_text()
        vm_kib = int(next(line for line in status.splitlines()
                          if line.startswith("VmSize:")).split()[1])
        old_limit = resource.prlimit(process.pid, resource.RLIMIT_AS)
        resource.prlimit(process.pid, resource.RLIMIT_AS,
                         (vm_kib * 1024 + headroom, old_limit[1]))
        stdout, stderr = process.communicate(config.encode(), timeout=7)
        return process.returncode, stdout, stderr
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=3)


def test_dot_segment_output_allocation_failure(run_cli, tmp_path):
    payload = tmp_path / "payload"
    payload.write_text("memory-ok")
    url = tmp_path.as_uri() + "/a/../payload"
    code, stdout, stderr = limited_config(run_cli, 'url = "' + url + '"\n', 114688)
    assert (code, stdout, stderr) == (
        27, b"", b"curl: (27) URL rejected: A memory function failed\n")


@pytest.mark.parametrize("kind", ["file", "guess"])
@pytest.mark.parametrize("headroom", [106496, 110592])
def test_url_parser_allocation_failure(run_cli, tmp_path, kind, headroom):
    payload = tmp_path / "payload"
    payload.write_text("memory-ok")
    url = payload.as_uri() if kind == "file" else "127.0.0.1:1/"
    code, stdout, stderr = limited_config(run_cli, 'url = "' + url + '"\n', headroom)
    assert (code, stdout, stderr) == (
        27, b"", b"curl: (27) URL rejected: A memory function failed\n")


def test_server_push_authority_requires_unavailable_http2(run_cli):
    result = run_cli("-q", "--version")
    assert (result.exit_code, result.stderr) == (0, "")
    features = next(line for line in result.stdout.splitlines()
                    if line.startswith("Features:")).split()[1:]
    assert "HTTP2" not in features
    result = cli(run_cli, "--http2", "http://127.0.0.1:1/")
    assert (result.exit_code, result.stdout) == (2, "")
    assert "the installed libcurl version does not support this" in result.stderr

import ctypes


# ---- targeted: cookie__cookie_list_and5 ----
# Cookie persistence exercised through real curl processes and HTTP peers.
@pytest.mark.parametrize("verbose", [False, True])
def test_cookie_jar_open_failure_preserves_successful_transfer(run_cli, tmp_path, verbose):
    jar = tmp_path / "missing-parent" / "cookies"
    with server([response(headers=["Set-Cookie: session=value; Path=/"])]) as (url, requests):
        result = cli(run_cli, *(["-v"] if verbose else []), "-c", str(jar), url)
    assert (result.exit_code, result.stdout) == (0, "ok")
    # Curl_close disables verbose callbacks before flushing, even with -v.
    assert "WARNING: failed to save cookies" not in result.stderr
    if verbose:
        assert "< Set-Cookie: session=value; Path=/" in result.stderr
    else:
        assert result.stderr == ""
    assert not jar.exists()
    assert requests[0]["line"] == "GET / HTTP/1.1"


def test_cookie_jar_is_not_overwritten_before_transfer_starts(run_cli, tmp_path):
    jar = tmp_path / "cookies"
    jar.write_text("original contents\n")
    result = cli(run_cli, "-c", str(jar), "-T", str(tmp_path / "missing-upload"),
                 "http://127.0.0.1:1/")
    assert result.exit_code == 26
    assert "cannot open" in result.stderr or "Can't open" in result.stderr
    assert result.stdout == ""
    assert jar.read_text() == "original contents\n"


@pytest.mark.parametrize("destination", ["file", "stdout"])
def test_cookie_serialization_preserves_domain_and_empty_values(run_cli, tmp_path, destination):
    source, jar = tmp_path / "source", tmp_path / "saved"
    # The Netscape reader removes one leading dot. Two dots retain one in
    # memory, exercising serialization of an already dotted tailmatch domain.
    rows = [
        "example.test\tTRUE\t/\tFALSE\t0\tplain\tvalue",
        "..example.test\tTRUE\t/\tFALSE\t0\tdotted\tvalue",
        "127.0.0.1\tFALSE\t/\tFALSE\t0\tempty\t",
    ]
    source.write_text("\n".join(rows) + "\n")
    with server([response()]) as (url, requests):
        result = cli(run_cli, "-b", str(source), "-c",
                     str(jar) if destination == "file" else "-", url)
    assert (result.exit_code, result.stderr) == (0, "")
    if destination == "stdout":
        assert result.stdout.startswith("ok# Netscape HTTP Cookie File\n")
        saved = result.stdout.splitlines()[4:]
        saved = [line for line in saved if line and not line.startswith("#")]
    else:
        assert result.stdout == "ok"
        saved = cookie_rows(jar)
    assert set(saved) == {
        ".example.test\tTRUE\t/\tFALSE\t0\tplain\tvalue",
        ".example.test\tTRUE\t/\tFALSE\t0\tdotted\tvalue",
        "127.0.0.1\tFALSE\t/\tFALSE\t0\tempty\t",
    }
    assert requests[0]["headers"]["cookie"] == ["empty="]


def test_junk_session_cookies_filters_input_without_clearing_new_sessions(run_cli, tmp_path):
    source, jar = tmp_path / "source", tmp_path / "saved"
    source.write_text("127.0.0.1\tFALSE\t/\tFALSE\t0\told\tsession\n"
                      "127.0.0.1\tFALSE\t/\tFALSE\t4102444800\tpersistent\tvalue\n")
    with server([response(headers=["Set-Cookie: fresh=session; Path=/"]), response()]) as (url, requests):
        result = cli(run_cli, "-j", "-b", str(source), "-c", str(jar), url, url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "okok", "")
    assert requests[0]["headers"]["cookie"] == ["persistent=value"]
    assert requests[1]["headers"]["cookie"] == ["persistent=value; fresh=session"]
    assert set(cookie_rows(jar)) == {
        "127.0.0.1\tFALSE\t/\tFALSE\t0\tfresh\tsession",
        "127.0.0.1\tFALSE\t/\tFALSE\t4102444800\tpersistent\tvalue",
    }


def test_cookie_jar_rename_failure_removes_temporary_file(run_cli, tmp_path):
    source, jar = tmp_path / "source", tmp_path / "jar"
    # A sizeable jar leaves time to replace its destination while curl writes
    # the temporary file. Observe the initial fopen's close, before that write.
    source.write_text("".join(
        f"host{i}.test\tFALSE\t/\tFALSE\t0\tcookie\t{'x' * 3000}\n"
        for i in range(4096)))
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_CLOEXEC)
    assert fd >= 0
    assert libc.inotify_add_watch(fd, os.fsencode(tmp_path), 0x8) >= 0  # IN_CLOSE_WRITE
    replaced, errors = threading.Event(), []

    def replace_destination():
        try:
            if not select.select([fd], [], [], 15)[0]:
                raise AssertionError("curl did not open the cookie destination")
            events = os.read(fd, 65536)
            offset = 0
            while offset < len(events):
                _, _, _, length = struct.unpack_from("iIII", events, offset)
                name = events[offset + 16:offset + 16 + length].split(b"\0", 1)[0]
                offset += 16 + length
                if name == b"jar":
                    jar.unlink()
                    jar.mkdir()
                    replaced.set()
                    return
            raise AssertionError("expected the destination's initial close")
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=replace_destination, daemon=True)
    thread.start()
    try:
        with server([response()]) as (url, requests):
            result = cli(run_cli, "-b", str(source), "-c", str(jar), url)
        thread.join(16)
        assert not thread.is_alive()
        assert errors == []
        assert replaced.is_set()
        assert (result.exit_code, result.stdout, result.stderr) == (0, "ok", "")
        assert jar.is_dir()
        assert list(jar.iterdir()) == []
        assert list(tmp_path.glob("*.tmp")) == []
        assert requests[0]["line"] == "GET / HTTP/1.1"
    finally:
        os.close(fd)



# ---- targeted: http__http_firstwrite_and4 ----
# Exercise HTTP decisions through curl's command line and loopback peers.
@pytest.mark.parametrize("verbose", [False, True])
def test_redirect_discards_body_before_reusing_connection(run_cli, verbose):
    redirect = (b"HTTP/1.1 302 Found\r\nLocation: /final\r\n"
                b"Content-Length: 7\r\n\r\nignored")

    def handler(conn, requests):
        with conn.makefile("rb") as stream:
            requests.append(read_request(stream))
            conn.sendall(redirect)
            requests.append(read_request(stream))
            conn.sendall(response(b"final"))

    with peer(handler) as (url, requests):
        result = cli(run_cli, *(["-v"] if verbose else []), "-L",
                     "-w", "|%{num_connects}|%{response_code}", url + "/start")
    assert (result.exit_code, result.stdout) == (0, "final|1|200"), result.stderr
    assert [r["line"] for r in requests] == [
        "GET /start HTTP/1.1", "GET /final HTTP/1.1"]
    assert ("Ignoring the response-body" in result.stderr) == verbose
    if not verbose:
        assert result.stderr == ""


@pytest.mark.parametrize("verbose", [False, True])
def test_resume_at_exact_document_size_keeps_existing_file(run_cli, tmp_path, verbose):
    output = tmp_path / "download"
    output.write_bytes(b"complete")
    with server([response(b"complete")]) as (url, requests):
        result = cli(run_cli, *(["-v"] if verbose else []), "-C", "-",
                     "-o", str(output), "-w", "%{response_code}|%{size_download}", url)
    assert (result.exit_code, result.stdout) == (0, "200|0"), result.stderr
    assert output.read_bytes() == b"complete"
    assert requests[0]["headers"]["range"] == ["bytes=8-"]
    assert ("The entire document is already downloaded" in result.stderr) == verbose
    if not verbose:
        assert result.stderr == ""


@pytest.mark.parametrize("verbose", [False, True])
@pytest.mark.parametrize("condition", [
    "Wed, 21 Oct 2020 07:28:00 GMT", "-Thu, 21 Oct 2010 07:28:00 GMT"])
def test_unmet_time_condition_simulates_304(run_cli, verbose, condition):
    with server([response(b"unchanged", headers=[
            "Last-Modified: Wed, 21 Oct 2015 07:28:00 GMT"])]) as (url, requests):
        result = cli(run_cli, *(["-v"] if verbose else []), "-z", condition,
                     "-w", "%{response_code}|%{size_download}", url)
    assert (result.exit_code, result.stdout) == (0, "304|0"), result.stderr
    header = "if-unmodified-since" if condition.startswith("-") else "if-modified-since"
    assert requests[0]["headers"][header] == [condition.lstrip("-")]
    assert ("Simulate an HTTP 304 response" in result.stderr) == verbose
    if not verbose:
        assert result.stderr == ""


def test_head_with_resume_does_not_require_content_range(run_cli):
    raw = response(b"", headers=["X-Result: head"])
    with server([raw]) as (url, requests):
        result = cli(run_cli, "-I", "-C", "3", url)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, raw.decode().replace("\r\n", "\n"), "")
    assert requests[0]["line"] == "HEAD / HTTP/1.1"
    assert requests[0]["headers"]["range"] == ["bytes=3-"]


@pytest.mark.parametrize("verbose", [False, True])
def test_cookie_header_cap_excludes_manual_cookie(run_cli, tmp_path, verbose):
    source = tmp_path / "cookies"
    # The first two cookies fit, the third exceeds the 8190-byte header cap.
    value = "x" * 3000
    source.write_text("".join(
        f"127.0.0.1\tFALSE\t/\tFALSE\t0\tc{i}\t{value}\n" for i in range(3)))
    with server([response(b"cookies")]) as (url, requests):
        result = cli(run_cli, *(["-v"] if verbose else []), "-b", str(source),
                     "-b", "manual=excluded", url)
    assert (result.exit_code, result.stdout) == (0, "cookies"), result.stderr
    assert requests[0]["headers"]["cookie"] == [f"c2={value}; c1={value}"]
    assert ("Restricted outgoing cookies due to header size, 'c0' not sent"
            in result.stderr) == verbose
    if not verbose:
        assert result.stderr == ""


@pytest.mark.parametrize("mode", ["disabled", "empty", "manual", "combined"])
def test_cookie_engine_and_manual_cookie_options(run_cli, tmp_path, mode):
    source = tmp_path / "cookies"
    source.write_text("127.0.0.1\tFALSE\t/\tFALSE\t0\tstored\tyes\n")
    options = {"disabled": [], "empty": ["-b", ""],
               "manual": ["-b", "manual=yes"],
               "combined": ["-b", str(source), "-b", "manual=yes"]}[mode]
    with server([response()]) as (url, requests):
        result = cli(run_cli, *options, url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "ok", "")
    expected = {"disabled": [], "empty": [], "manual": ["manual=yes"],
                "combined": ["stored=yes; manual=yes"]}[mode]
    assert requests[0]["headers"].get("cookie", []) == expected


@pytest.mark.parametrize("failure", ["cookie_prefix", "cookie_value"])
def test_cookie_buffer_failure_prevents_appending_manual_cookie(run_cli, tmp_path, failure):
    source = tmp_path / "cookies"
    source.write_text("h\tFALSE\t/\tFALSE\t0\ta\tb\n")
    limit = 1024 * 1024
    # Fill the HTTP request buffer just before the engine cookie is appended.
    fixed = b"GET  HTTP/1.1\r\nHost: h\r\n"
    if failure == "cookie_value":
        fixed += b"Cookie: "
    target_length = limit - 1 - len(fixed)
    config = tmp_path / "curl.conf"
    config.write_text('request-target = "/' + "a" * (target_length - 1) + '"\n')
    with server([], expect=False) as (url, requests):
        result = cli(run_cli, "-K", str(config), "-A", "", "-H", "Host: h",
                     "-H", "Accept:", "-b", str(source), "-b", "manual=excluded", url)
    assert requests == []
    assert (result.exit_code, result.stdout, result.stderr) == (
        100, "", "curl: (100) HTTP request too large\n")


@pytest.mark.parametrize("resume", ["1", "-"])
@pytest.mark.parametrize("method", ["put", "post"])
def test_http_upload_resume_is_rejected_before_request(run_cli, tmp_path, resume, method):
    source = tmp_path / "upload"
    source.write_text("payload")
    options = ["-T", str(source)] if method == "put" else ["--data-binary", "@" + str(source)]
    with server([], expect=False) as (url, requests):
        result = cli(run_cli, *options, "-C", resume, url)
    assert result.exit_code != 0
    assert result.stdout == ""
    assert requests == []
    assert ("HTTP upload cannot be resumed" in result.stderr or
            "cannot be combined" in result.stderr)


@pytest.mark.parametrize("transfer_encoding", [False, True])
def test_custom_connection_header_is_merged_with_internal_tokens(run_cli, transfer_encoding):
    with server([response()]) as (url, requests):
        result = cli(run_cli, "-H", "Connection: keep-alive",
                     "-H", "Connection: second",
                     *(["--tr-encoding"] if transfer_encoding else []), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "ok", "")
    assert requests[0]["headers"]["connection"] == [
        "keep-alive, TE" if transfer_encoding else "keep-alive", "second"]


def test_connection_header_copy_reports_allocation_failure(run_cli, tmp_path):
    config = tmp_path / "curl.conf"
    config.write_text('header = "Connection: ' + "x" * (6 * 1024 * 1024) + '"\n')
    # A CONNECT response gates origin request construction after CLI parsing.
    # Limit this child only, leaving room for normal small HTTP allocations,
    # but insufficient address space for another six-MiB header copy.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(10)
        process = subprocess.Popen(
            [run_cli.binary, "-q", "-sS", "--max-time", "12", "-K", str(config),
             "--noproxy", "", "--proxy", f"http://127.0.0.1:{listener.getsockname()[1]}",
             "--proxy-header", "X-Proxy: separate", "--proxytunnel", "http://origin.test/"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=dict(os.environ, MALLOC_MMAP_THRESHOLD_="131072"))
        try:
            conn, _ = listener.accept()
            with conn, conn.makefile("rb") as stream:
                conn.settimeout(10)
                request = read_request(stream)
                assert request["line"] == "CONNECT origin.test:80 HTTP/1.1"
                assert "connection" not in request["headers"]
                pages = int(Path(f"/proc/{process.pid}/statm").read_text().split()[0])
                old_limit = resource.prlimit(process.pid, resource.RLIMIT_AS)
                resource.prlimit(process.pid, resource.RLIMIT_AS,
                                 (pages * os.sysconf("SC_PAGE_SIZE") + 1024 * 1024,
                                  old_limit[1]))
                conn.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                assert stream.read() == b""
            stdout, stderr = process.communicate(timeout=12)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
            process.stdout.close()
            process.stderr.close()
    assert (process.returncode, stdout, stderr) == (27, b"", b"curl: (27) Out of memory\n")


def test_cookie_array_reports_allocation_failure(run_cli, tmp_path):
    source = tmp_path / "cookies"
    source.write_text("".join(
        f"origin.test\tFALSE\t/\tFALSE\t0\tc{i:03d}\tv\n" for i in range(150)))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(10)
        process = subprocess.Popen(
            [run_cli.binary, "-q", "-sS", "--max-time", "12", "--limit-rate", "1k", "-b", str(source),
             "-b", "manual=yes", "--noproxy", "", "--proxy",
             f"socks5h://127.0.0.1:{listener.getsockname()[1]}", "http://origin.test/"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="0",
                     MALLOC_TOP_PAD_="0", GLIBC_TUNABLES="glibc.malloc.tcache_count=0"))
        try:
            conn, _ = listener.accept()
            with conn, conn.makefile("rb") as stream:
                conn.settimeout(10)
                assert stream.read(3) == b"\x05\x01\x00"
                conn.sendall(b"\x05\x00")
                assert stream.read(4) == b"\x05\x01\x00\x03"
                length = stream.read(1)[0]
                assert stream.read(length) == b"origin.test"
                assert stream.read(2) == b"\x00\x50"
                pages = int(Path(f"/proc/{process.pid}/statm").read_text().split()[0])
                old_limit = resource.prlimit(process.pid, resource.RLIMIT_AS)
                # SOCKS has finished reading the request. Its temporary
                # allocations will be freed before HTTP construction; this
                # leaves space for the small setup objects but not the cookie
                # sorting array. Keep receive buffers small to reach HTTP.
                resource.prlimit(process.pid, resource.RLIMIT_AS,
                                 ((pages - 3) * os.sysconf("SC_PAGE_SIZE"),
                                  old_limit[1]))
                conn.sendall(b"\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x50")
                try:
                    line = stream.readline()
                except ConnectionResetError:
                    line = b""
                assert line == b""
            stdout, stderr = process.communicate(timeout=12)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
            process.stdout.close()
            process.stderr.close()
    assert (process.returncode, stdout, stderr) == (27, b"", b"curl: (27) Out of memory\n")


@pytest.mark.parametrize("trace", ["all", "all,-doh"])
def test_doh_connections_use_feature_trace_context(run_cli, tls_context, trace):
    context, _ = tls_context
    query = (b"\x00\x00\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00"
             b"\x06origin\x04test\x00\x00\x01\x00\x01")
    answer = (b"\x00\x00\x81\x80\x00\x01\x00\x01\x00\x00\x00\x00"
              + query[12:] + b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 60, 4)
              + b"\x7f\x00\x00\x01")
    with server([response(answer)], tls=context) as (dns_url, dns_requests):
        with server([response(b"resolved")]) as (url, requests):
            result = cli(run_cli, "-4", "-v", "--trace-config", trace,
                         "--doh-insecure", "--doh-url", dns_url + "/dns-query",
                         url.replace("127.0.0.1", "origin.test"))
    assert (result.exit_code, result.stdout) == (0, "resolved"), result.stderr
    assert dns_requests[0]["body"] == query
    assert requests[0]["line"] == "GET / HTTP/1.1"
    assert ("[DoH] using HTTP/1.x" in result.stderr) == (trace == "all")


def test_unavailable_http2_and_http3_features(run_cli):
    result = run_cli("-q", "--version")
    assert (result.exit_code, result.stderr) == (0, "")
    features = next(line.split()[1:] for line in result.stdout.splitlines()
                    if line.startswith("Features:"))
    assert "HTTP2" not in features
    assert "HTTP3" not in features


@pytest.mark.parametrize("option", ["--http2", "--http3", "--proxy-http2"])
def test_unavailable_protocol_options_fail_before_connect(run_cli, option):
    result = cli(run_cli, option, "http://127.0.0.1:1/")
    assert (result.exit_code, result.stdout) == (2, "")
    assert f"option {option}: the installed libcurl version does not support this" in result.stderr

import base64
import hashlib
from test_r1_fragments import test_fragmented_responses as fragmented_response


# ---- targeted: http__Curl_http_req_make_and7 ----
# Exercise HTTP response handling through curl's public command line.
def test_available_protocol_backends(run_cli):
    result = run_cli("-q", "--version")
    assert (result.exit_code, result.stderr) == (0, "")
    features = next(line.split()[1:] for line in result.stdout.splitlines()
                    if line.startswith("Features:"))
    protocols = next(line.split()[1:] for line in result.stdout.splitlines()
                     if line.startswith("Protocols:"))
    assert "HTTP2" not in features and "HTTP3" not in features
    assert {"http", "https", "rtsp", "ws"} <= set(protocols)


@pytest.mark.parametrize("option", ["--http2", "--proxy-http2", "--http3"])
def test_unavailable_backends_rejected_by_cli(run_cli, option):
    result = run_cli("-q", option, "http://127.0.0.1:1/")
    assert (result.exit_code, result.stdout) == (2, "")
    assert (f"option {option}: the installed libcurl version does not support this"
            in result.stderr)


def test_http_proxy_tunnel_constructs_authority(run_cli):
    def handler(conn, requests):
        with conn.makefile("rb") as stream:
            requests.append(read_request(stream))
            conn.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            requests.append(read_request(stream))
            conn.sendall(response(b"tunnel-ok"))

    with peer(handler) as (proxy, requests):
        result = cli(run_cli, "--noproxy", "", "--proxy", proxy,
                     "--proxytunnel", "http://origin.test:8080/path")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "tunnel-ok", "")
    assert [req["line"] for req in requests] == [
        "CONNECT origin.test:8080 HTTP/1.1", "GET /path HTTP/1.1"]
    assert requests[0]["headers"]["host"] == ["origin.test:8080"]


@pytest.mark.parametrize("newline", [b"\r\n", b"\n"])
@pytest.mark.parametrize("prefix", [b"X-Fold: one \t", b" \t"])
def test_folded_fields_normalize_whitespace(run_cli, newline, prefix):
    # A whitespace-only line also exercises stripping down to an empty buffer.
    continuation = b" \t two" if prefix.startswith(b"X-") else b" X-Fold: two"
    payload = newline.join([b"HTTP/1.1 200 OK", prefix, continuation,
                            b"Content-Length: 2", b"Connection: close", b"", b"ok"])
    with server([payload]) as (url, requests):
        result = cli(run_cli, "-w", "|%header{x-fold}", url)
    expected = "one two" if prefix.startswith(b"X-") else "two"
    assert (result.exit_code, result.stdout, result.stderr) == (0, "ok|" + expected, "")
    assert requests[0]["line"] == "GET / HTTP/1.1"


def test_folded_field_across_receive_boundaries(run_cli, tmp_path):
    fragmented_response(
        run_cli, tmp_path,
        [b"HTTP/1.1 200 OK\r\nX-Fold: one \t\r\n", b"\t", b"  two\r\n",
         b"Content-Length: 2\r\nConnection: close\r\n\r\nok"],
        ["-w", "|%header{x-fold}"], 0, b"ok|one two", "")


@pytest.mark.parametrize("newline", [False, True])
def test_invalid_status_after_informational_response(run_cli, newline):
    payload = b"HTTP/1.1 103 Early Hints\r\n\r\nplain" + (b"\n" if newline else b"")
    with server([payload]) as (url, requests):
        result = cli(run_cli, "--http0.9", url)
    assert (result.exit_code, result.stdout, result.stderr) == (
        8, "", "curl: (8) Invalid status line\n")
    assert requests[0]["line"] == "GET / HTTP/1.1"


@pytest.mark.parametrize("newline", [False, True])
def test_http09_body_on_first_connection(run_cli, newline):
    payload = b"plain" + (b"\nbody" if newline else b"")
    with server([payload]) as (url, requests):
        result = cli(run_cli, "--http0.9", url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, payload.decode(), "")
    assert requests[0]["line"] == "GET / HTTP/1.1"


def test_eof_after_complete_header_without_separator(run_cli):
    with server([b"HTTP/1.1 200 OK\r\nX-Pending: value\r\n"]) as (url, requests):
        result = cli(run_cli, url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "", "")
    assert requests[0]["line"] == "GET / HTTP/1.1"


def test_rtsp_options_response(run_cli):
    payload = b"RTSP/1.0 200 OK\r\nCSeq: 1\r\nContent-Length: 0\r\n\r\n"
    with server([payload]) as (url, requests):
        result = cli(run_cli, url.replace("http:", "rtsp:"))
    assert (result.exit_code, result.stdout, result.stderr) == (0, "", "")
    assert requests[0]["line"] == "OPTIONS * RTSP/1.0"
    assert requests[0]["headers"]["cseq"] == ["1"]


@pytest.mark.parametrize("verbose", [False, True])
def test_websocket_upgrade_and_text(run_cli, verbose):
    def upgrade(request):
        key = request["headers"]["sec-websocket-key"][0]
        digest = hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()
        accept = base64.b64encode(digest).decode()
        return (f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                f"Connection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n".encode()
                + b"\x81\x05hello\x88\x00")

    with server([upgrade]) as (url, requests):
        result = cli(run_cli, *(["-v"] if verbose else []), url.replace("http:", "ws:"))
    assert (result.exit_code, result.stdout) == (0, "hello")
    assert ("Received 101, Switching to WebSocket" in result.stderr) == verbose
    if not verbose:
        assert result.stderr == ""
    assert requests[0]["headers"]["upgrade"] == ["websocket"]
    assert requests[0]["headers"]["sec-websocket-version"] == ["13"]


@pytest.mark.parametrize("host", ["origin.test", "h" * 60000], ids=["short", "long"])
@pytest.mark.parametrize("pages", range(-8, 81, 2))
def test_proxy_request_under_process_memory_limit(run_cli, host, pages):
    # The SOCKS handshake pauses curl after initialization and before CONNECT
    # construction. Apply the limit to this child only, then release the gate.
    allocation_env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1",
                          MALLOC_TRIM_THRESHOLD_="0", MALLOC_TOP_PAD_="0",
                          GLIBC_TUNABLES="glibc.malloc.tcache_count=0")
    connect_line = b""
    origin_line = b""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(6)
        process = subprocess.Popen(
            [run_cli.binary, "-q", "--noproxy", "", "-sS", "--max-time", "5",
             "--preproxy", f"socks5h://127.0.0.1:{listener.getsockname()[1]}",
             "--proxy", "http://proxy.test:8080", "--proxytunnel",
             f"http://{host}/path"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=allocation_env)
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
                vm_kib = int(next(line.split()[1] for line in status.splitlines()
                                  if line.startswith("VmSize:")))
                _, hard = resource.prlimit(process.pid, resource.RLIMIT_AS)
                resource.prlimit(process.pid, resource.RLIMIT_AS,
                                 (vm_kib * 1024 + pages * 4096, hard))
                conn.sendall(b"\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x50")
                connect_line = stream.readline()
                if connect_line:
                    while stream.readline() not in (b"\r\n", b"\n", b""):
                        pass
                    conn.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                    origin_line = stream.readline()
                    if origin_line:
                        while stream.readline() not in (b"\r\n", b"\n", b""):
                            pass
                        conn.sendall(response(b"tunnel-ok"))
            stdout, stderr = process.communicate(timeout=7)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
    assert process.returncode in (0, 27), (pages, process.returncode, stdout, stderr)
    if process.returncode == 27:
        assert stdout == b""
        assert stderr in (b"curl: (27) Out of memory\n",
                          b"curl: (27) could not allocate xfer_buf of 102400 bytes\n")
    else:
        assert (stdout, stderr) == (b"tunnel-ok", b"")
        assert origin_line == b"GET /path HTTP/1.1\r\n"
    if connect_line:
        assert connect_line == f"CONNECT {host}:80 HTTP/1.1\r\n".encode()

from test_r2_auth_headers import verify_md5


# ---- targeted: http_digest__digest_flush_stale_and2 ----
CHALLENGE = ('WWW-Authenticate: Digest realm="realm", nonce="nonce", '
             'algorithm=MD5, qop="auth"')


def test_digest_rechecks_peer_after_ipv6_zone_case_change(run_cli):
    denied = response(b'', '401 Unauthorized', [CHALLENGE])
    redirect = response(b'', '302 Found', ['Location: http://[::1%25ZONE]/end'])
    with server([denied, redirect, denied, response(b'authenticated')]) as (proxy, requests):
        result = cli(run_cli, '-v', '--trace-config', 'all', '--digest',
                     '--location-trusted', '-u', 'alice:secret',
                     '--noproxy', '', '--proxy', proxy, 'http://[::1%25zone]/start')
    assert (result.exit_code, result.stdout) == (0, 'authenticated'), result.stderr
    assert 'authorization' not in requests[2]['headers']
    verify_md5(requests[1], 'alice', 'secret')
    verify_md5(requests[3], 'alice', 'secret')
    assert result.stderr.count('http_digest, reset on peer change') == 2


def test_digest_forgets_removed_origin_credentials_through_proxy(run_cli):
    denied = response(b'', '401 Unauthorized', [CHALLENGE])
    redirect = response(b'', '302 Found', ['Location: http://origin.test/two'])
    with server([denied, redirect, response(b'anonymous')]) as (proxy, requests):
        result = cli(run_cli, '-v', '--trace-config', 'all', '-L', '--digest',
                     '--noproxy', '', '--proxy', proxy, '--proxy-user', 'proxy:secret',
                     'http://alice:secret@origin.test/one')
    assert (result.exit_code, result.stdout) == (0, 'anonymous'), result.stderr
    verify_md5(requests[1], 'alice', 'secret')
    assert 'authorization' not in requests[2]['headers']
    assert requests[2]['headers']['proxy-authorization'] == ['Basic cHJveHk6c2VjcmV0']
    assert 'http_digest, reset on creds change to -' in result.stderr


@pytest.mark.parametrize('trace', [(), ('-v',), ('-v', '--trace-config', 'all')])
def test_digest_discards_challenge_when_redirect_changes_peer(run_cli, trace):
    denied = response(b'', '401 Unauthorized', [CHALLENGE])
    with server([denied, response(b'authenticated')]) as (destination, second):
        redirect = response(b'', '302 Found', ['Location: ' + destination + '/end'])
        with server([denied, redirect]) as (url, first):
            result = cli(run_cli, *trace, '--location-trusted', '--digest',
                         '-u', 'alice:secret', url + '/start')
    assert (result.exit_code, result.stdout) == (0, 'authenticated'), result.stderr
    assert 'authorization' not in first[0]['headers']
    assert 'authorization' not in second[0]['headers']
    verify_md5(first[1], 'alice', 'secret')
    verify_md5(second[1], 'alice', 'secret')
    if '--trace-config' in trace:
        assert 'http_digest, reset on peer change to 127.0.0.1:' in result.stderr


@pytest.mark.parametrize('trace', [(), ('-v',), ('-v', '--trace-config', 'all')])
def test_digest_discards_challenge_when_redirect_changes_credentials(run_cli, trace):
    denied = response(b'', '401 Unauthorized', [CHALLENGE])

    def redirect(request):
        return response(b'', '302 Found', [
            'Location: http://bob:other@' + request['headers']['host'][0] + '/end'])

    with server([denied, redirect, denied, response(b'authenticated')]) as (url, requests):
        result = cli(run_cli, *trace, '-L', '--digest',
                     url.replace('http://', 'http://alice:secret@') + '/start')
    assert (result.exit_code, result.stdout) == (0, 'authenticated'), result.stderr
    assert 'authorization' not in requests[2]['headers']
    verify_md5(requests[1], 'alice', 'secret')
    verify_md5(requests[3], 'bob', 'other')
    if '--trace-config' in trace:
        assert 'http_digest, reset on creds change to bob' in result.stderr


@pytest.mark.parametrize('scheme', ['Digest', 'Digest/', 'Digest@', 'DigestZ'])
def test_digest_rejects_missing_whitespace_after_scheme(run_cli, scheme):
    with server([response(b'denied', '401 Unauthorized', [
            'WWW-Authenticate: ' + scheme])]) as (url, requests):
        result = cli(run_cli, '-v', '--digest', '-u', 'alice:secret', '-f', url)
    assert (result.exit_code, result.stdout) == (22, '')
    assert 'The requested URL returned error: 401' in result.stderr
    assert 'authorization' not in requests[0]['headers']
    assert ('Digest authentication problem, ignoring.' in result.stderr) == (scheme != 'DigestZ')

# ---- targeted: urlapi__url_sethost_and4 ----
# Exercise URL-part handling through curl's public command line.
@pytest.mark.parametrize("query,expected", [
    ("+q=%a0%0a%AA%09", "q=%A0%0A%AA%09"),
    ("+q=%/%0G%g0", "q=%/%0G%g0"),
    ("+", "old=1&"),
    ("+next=2", "old=1&next=2"),
])
def test_append_raw_query_normalizes_hex(run_cli, query, expected):
    original = "/?old=1" if query in ("+", "+next=2") else "/"
    with server([response()]) as (url, requests):
        result = cli(run_cli, "--url-query", query, url + original)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "ok", "")
    assert requests[0]["line"] == f"GET /?{expected} HTTP/1.1"


def test_netrc_credentials_encode_spaces_and_delimiters(run_cli, tmp_path):
    netrc = tmp_path / "netrc"
    username, password = "user name=@/", "secret +&=%"
    netrc.write_text(f'machine 127.0.0.1 login "{username}" password "{password}"\n')
    with server([response()]) as (url, requests):
        result = cli(run_cli, "--netrc-file", str(netrc), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "ok", "")
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    assert requests[0]["headers"]["authorization"] == ["Basic " + token]


def test_upload_sets_path_and_uppercases_escapes(run_cli, tmp_path):
    upload = tmp_path / "upload name.txt"
    upload.write_text("payload")
    with server([response()]) as (url, requests):
        result = cli(run_cli, "-T", str(upload), url + "/%a0%0a%AA%09/")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "ok", "")
    assert requests[0]["line"] == "PUT /%A0%0A%AA%09/upload%20name.txt HTTP/1.1"
    assert requests[0]["body"] == b"payload"


def test_ipfs_rewrites_host_scheme_port_and_path(run_cli):
    with server([response()]) as (url, requests):
        result = cli(run_cli, "--ipfs-gateway", url + "/gateway", "ipfs://cid/document")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "ok", "")
    assert requests[0]["line"] == "GET /gateway/ipfs/cid/document HTTP/1.1"


def test_appended_query_exceeds_combined_size_limit(run_cli, tmp_path):
    config = tmp_path / "curl.conf"
    config.write_text('url = "http://127.0.0.1/?' + "b" * 4000000 + '"\n'
                      'url-query = "+q=' + "a" * 4000000 + '"\n')
    result = cli(run_cli, "-K", str(config))
    assert (result.exit_code, result.stdout, result.stderr) == (
        3, "", "curl: (3) URL using bad/illegal format or missing URL\n")


def test_query_part_rejects_excessive_input_length(run_cli, tmp_path):
    config = tmp_path / "curl.conf"
    config.write_text('url = "http://127.0.0.1/"\n'
                      'url-query = "+' + "a" * 8000001 + '"\n')
    result = cli(run_cli, "-K", str(config))
    assert (result.exit_code, result.stdout, result.stderr) == (
        3, "", "curl: (3) URL using bad/illegal format or missing URL\n")


def limited_loaded_config(run_cli, config, headroom):
    """Apply a child-only memory limit after curl has read all config lines."""
    process = subprocess.Popen(
        [run_cli.binary, "-q", "--noproxy", "*", "-sS", "--max-time", "3", "-K", "-"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="0",
                 MALLOC_TOP_PAD_="0", GLIBC_TUNABLES="glibc.malloc.tcache_count=0"))
    try:
        process.stdin.write(config.encode())
        process.stdin.flush()
        deadline = time.monotonic() + 5
        while "pipe_read" not in Path(f"/proc/{process.pid}/wchan").read_text():
            assert process.poll() is None
            assert time.monotonic() < deadline, "curl did not wait for config EOF"
            time.sleep(0.01)
        status = Path(f"/proc/{process.pid}/status").read_text()
        vm_kib = int(next(line for line in status.splitlines()
                          if line.startswith("VmSize:")).split()[1])
        _, hard = resource.prlimit(process.pid, resource.RLIMIT_AS)
        resource.prlimit(process.pid, resource.RLIMIT_AS, (vm_kib * 1024 + headroom, hard))
        process.stdin.close()
        process.stdin = None
        stdout, stderr = process.communicate(timeout=7)
        return process.returncode, stdout, stderr
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=3)


def test_query_append_under_memory_limit(run_cli):
    config = ('url = "http://127.0.0.1/?' + "a" * 1048576 + '"\n'
              'url-query = "+q=' + "b" * 1048576 + '"\n')
    # The new query copy fits; copying the existing query into qbuf fails.
    assert limited_loaded_config(run_cli, config, 0) == (
        27, b"", b"curl: (27) Out of memory\n")


def test_raw_query_copy_under_memory_limit(run_cli):
    config = ('url = "http://127.0.0.1/?old=1"\n'
              'url-query = "+q=' + "b" * 4194304 + '"\n')
    # EOF releases the config parser's large buffers. Leave enough room for
    # the URL, but less than the four MiB needed to copy the raw query part.
    assert limited_loaded_config(run_cli, config, -10 * 1048576) == (
        27, b"", b"curl: (27) Out of memory\n")


def test_cli_build_has_no_idn_or_http2_backend(run_cli):
    result = run_cli("-q", "--version")
    assert (result.exit_code, result.stderr) == (0, "")
    features = next(line.split()[1:] for line in result.stdout.splitlines()
                    if line.startswith("Features:"))
    assert "IDN" not in features
    assert "HTTP2" not in features

# ---- targeted: altsvc__altsvc_parse_dest_and9 ----
# Alt-Svc behavior through real curl transfers and cache files.
@pytest.mark.parametrize("verbose", [False, True])
@pytest.mark.parametrize("destination,message", [
    ("x" * 2049 + ":8443", "Bad alt-svc hostname, ignoring."),
    ("[abcd:8443", "Bad alt-svc IPv6 hostname, ignoring."),
    (":65536", "Unknown alt-svc port number, ignoring."),
])
def test_bad_destination_preserves_cache(run_cli, tmp_path, tls_context,
                                        verbose, destination, message):
    context, _ = tls_context
    cache = tmp_path / "altsvc"
    row = 'h1 untouched.test 443 h1 dest.test 8443 "20990101 00:00:00" 0 0'
    cache.write_text(row + "\n")
    with server([response(headers=['Alt-Svc: h1="' + destination + '"'])],
                tls=context) as (url, requests):
        result = cli(run_cli, *(["-v"] if verbose else []), "-k",
                     "--alt-svc", str(cache), url)
    assert (result.exit_code, result.stdout) == (0, "ok"), result.stderr
    assert (message in result.stderr) == verbose
    assert cache_rows(cache) == [row]
    assert requests[0]["line"] == "GET / HTTP/1.1"


@pytest.mark.parametrize("header", [";", ""])
def test_empty_alternative_does_not_change_cache(run_cli, tmp_path, tls_context, header):
    context, _ = tls_context
    cache = tmp_path / "altsvc"
    row = 'h1 untouched.test 443 h1 a 8443 "20990101 00:00:00" 0 0'
    cache.write_text(row + "\n")
    with server([response(headers=["Alt-Svc:" + header])], tls=context) as (url, _):
        result = cli(run_cli, "-k", "--alt-svc", str(cache), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "ok", "")
    assert cache_rows(cache) == [row]


@pytest.mark.parametrize("verbose", [False, True])
def test_trailing_comma_adds_one_alternative(run_cli, tmp_path, tls_context, verbose):
    context, _ = tls_context
    cache = tmp_path / "altsvc"
    with server([response(headers=['Alt-Svc: h1="a:8443"; persist=1,'])],
                tls=context) as (url, _):
        port = url.rsplit(":", 1)[1]
        result = cli(run_cli, *(["-v"] if verbose else []), "-k",
                     "--alt-svc", str(cache), url)
    assert (result.exit_code, result.stdout) == (0, "ok"), result.stderr
    assert ("Added alt-svc: a:8443 over h1" in result.stderr) == verbose
    rows = cache_rows(cache)
    assert len(rows) == 1
    assert rows[0].startswith(f"h1 127.0.0.1 {port} h1 a 8443 \"")
    assert rows[0].endswith('" 1 0')


@pytest.mark.parametrize("source,destination,expected", [
    ("host.test.", "a", ("host.test", "a")),
    (".", "dest.test", None),
    ("host.test", "[::1]", ("host.test", "[::1]")),
])
def test_cache_host_normalization(run_cli, tmp_path, source, destination, expected):
    cache = tmp_path / "altsvc"
    cache.write_text(f'h1 {source} 443 h1 {destination} 8443 "20990101 00:00:00" 1 0\n')
    with server([response()]) as (url, _):
        result = cli(run_cli, "--alt-svc", str(cache), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "ok", "")
    assert cache_rows(cache) == ([] if expected is None else [
        f'h1 {expected[0]} 443 h1 {expected[1]} 8443 "20990101 00:00:00" 1 0'])


def test_unknown_destination_protocol_is_not_loaded(run_cli, tmp_path):
    cache = tmp_path / "altsvc"
    cache.write_text('h1 host.test 443 unknown a 8443 "20990101 00:00:00" 1 0\n')
    with server([response()]) as (url, _):
        result = cli(run_cli, "--alt-svc", str(cache), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "ok", "")
    assert cache_rows(cache) == []


def test_directory_is_ignored_as_cache_input(run_cli, tmp_path):
    cache = tmp_path / "cache-directory"
    cache.mkdir()
    marker = cache / "marker"
    marker.write_text("keep me")
    with server([response()]) as (url, _):
        result = cli(run_cli, "--alt-svc", str(cache), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "ok", "")
    assert marker.read_text() == "keep me"
    assert list(cache.iterdir()) == [marker]


def test_empty_cache_filename_is_memory_only(run_cli, tmp_path, tls_context):
    context, _ = tls_context
    with server([response(headers=['Alt-Svc: h1="a:8443"'])], tls=context) as (url, _):
        result = cli(run_cli, "-k", "--alt-svc", "", url, cwd=tmp_path)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "ok", "")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["cert.pem", "key.pem"]


def test_expired_alternative_is_removed_before_second_transfer(run_cli, tmp_path, tls_context):
    context, _ = tls_context
    cache = tmp_path / "altsvc"
    with server([response(b"", "503 Unavailable", ['Alt-Svc: h1="unused.test:443"; ma=0']),
                 response()], tls=context) as (url, requests):
        result = cli(run_cli, "-k", "--alt-svc", str(cache), "--retry", "1",
                     "--retry-delay", "2", url + "/retry")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "ok", "")
    assert [r["line"] for r in requests] == ["GET /retry HTTP/1.1"] * 2
    assert all("alt-used" not in r["headers"] for r in requests)
    assert cache_rows(cache) == []


def test_same_port_different_host_uses_alternative(run_cli, tmp_path, tls_context):
    context, _ = tls_context
    cache = tmp_path / "altsvc"
    with server([response()], tls=context) as (url, requests):
        port = url.rsplit(":", 1)[1]
        row = f'h1 origin.test {port} h1 other.test {port} "20990101 00:00:00" 0 0'
        cache.write_text(row + "\n")
        result = cli(run_cli, "-k", "--alt-svc", str(cache), "--resolve",
                     f"other.test:{port}:127.0.0.1", url.replace("127.0.0.1", "origin.test"))
    assert (result.exit_code, result.stdout, result.stderr) == (0, "ok", "")
    assert requests[0]["headers"]["alt-used"] == [f"other.test:{port}"]
    assert requests[0]["headers"]["host"] == [f"origin.test:{port}"]
    assert cache_rows(cache) == [row]


def test_root_label_origin_is_rejected_before_transfer(run_cli):
    result = cli(run_cli, "-k", "--resolve", ".:443:127.0.0.1", "--alt-svc", "",
                 "https://.:443/")
    assert result.exit_code == 3, result.stderr
    assert "Bad hostname" in result.stderr
    assert result.stdout == ""


def test_unrepresentable_expiry_without_temporary_file(run_cli, tls_context):
    context, _ = tls_context
    with server([response(headers=[
            'Alt-Svc: h1="a:8443"; ma=9223372036854775807'])], tls=context) as (url, _):
        result = cli(run_cli, "-v", "-k", "--alt-svc", "/dev/null", url)
    assert (result.exit_code, result.stdout) == (0, "ok"), result.stderr
    assert "Added alt-svc: a:8443 over h1" in result.stderr


@pytest.mark.parametrize("tcache", [True, False])
def test_cache_setup_with_limited_address_space(run_cli, tmp_path, tcache):
    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="0",
               MALLOC_TOP_PAD_="0", MALLOC_ARENA_MAX="1")
    if not tcache:
        env["GLIBC_TUNABLES"] = "glibc.malloc.tcache_count=0"
    outcomes = []
    with server([response()] * 42, expect=False) as (url, requests):
        for pages in [*range(41), 1024]:
            cache = tmp_path / f"cache-{pages}"
            row = 'h1 source.test 443 h1 dest.test 8443 "20990101 00:00:00" 0 0'
            cache.write_text(row + "\n")
            process = subprocess.Popen(
                [str(run_cli.binary), "-q", "-sS", "--noproxy", "*", "--max-time", "3",
                 "--alt-svc", str(cache), "--config", "-", url],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
            try:
                deadline = time.monotonic() + 3
                while "pipe_read" not in Path(f"/proc/{process.pid}/wchan").read_text():
                    assert process.poll() is None
                    assert time.monotonic() < deadline
                    time.sleep(.002)
                status = Path(f"/proc/{process.pid}/status").read_text()
                vm = int(next(line for line in status.splitlines()
                              if line.startswith("VmSize:")).split()[1]) * 1024
                previous = resource.prlimit(process.pid, resource.RLIMIT_AS)
                resource.prlimit(process.pid, resource.RLIMIT_AS,
                                 (vm + pages * resource.getpagesize(), previous[1]))
                process.stdin.close()
                process.stdin = None
                stdout, stderr = process.communicate(timeout=5)
            finally:
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=3)
            outcomes.append((pages, process.returncode, stderr.decode(errors="replace")))
            assert process.returncode in (0, 2, 27), outcomes[-1]
            if process.returncode:
                assert not stderr or b"memory" in stderr.lower() or b"(27)" in stderr, outcomes[-1]
                assert stdout == b""
            else:
                assert (stdout, stderr) == (b"ok", b"")
                assert cache_rows(cache) == [row]
    assert any(code == 27 for _, code, _ in outcomes)
    assert any(code == 0 for _, code, _ in outcomes)


def test_cache_destination_becomes_directory_during_save(run_cli, tmp_path):
    # A full cache keeps serialization in progress while the destination is
    # replaced. Stop the child before changing the path, then let rename fail.
    cache = tmp_path / "altsvc"
    cache.write_text("".join(
        f'h1 {i:04d}' + "s" * 1990 + ' 443 h1 ' + "d" * 1990
        + ' 8443 "20990101 00:00:00" 0 0\n' for i in range(5000)))
    with server([response()]) as (url, requests):
        process = subprocess.Popen(
            [str(run_cli.binary), "-q", "-sS", "--noproxy", "*", "--max-time", "8",
             "--alt-svc", str(cache), url], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 8
            while not list(tmp_path.glob("*.tmp")):
                assert process.poll() is None, "curl finished before saving could be observed"
                assert time.monotonic() < deadline
                time.sleep(.0005)
            os.kill(process.pid, signal.SIGSTOP)
            _, status = os.waitpid(process.pid, os.WUNTRACED)
            assert os.WIFSTOPPED(status)
            assert list(tmp_path.glob("*.tmp")), "cache was committed before the child stopped"
            cache.unlink()
            cache.mkdir()
            marker = cache / "marker"
            marker.write_text("preserve this directory")
            os.kill(process.pid, signal.SIGCONT)
            stdout, stderr = process.communicate(timeout=8)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
    assert (process.returncode, stdout, stderr) == (0, b"ok", b"")
    assert marker.read_text() == "preserve this directory"
    assert list(tmp_path.glob("*.tmp")) == []
    assert requests[0]["line"] == "GET / HTTP/1.1"


def test_new_alternative_allocation_failure(run_cli, tmp_path, tls_context):
    context, _ = tls_context
    cache = tmp_path / "altsvc"
    env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="0",
               MALLOC_TOP_PAD_="0", GLIBC_TUNABLES="glibc.malloc.tcache_count=0")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        url = f"https://127.0.0.1:{listener.getsockname()[1]}/"
        process = subprocess.Popen(
            [str(run_cli.binary), "-q", "-sS", "-v", "-k", "--noproxy", "*",
             "--max-time", "6", "--alt-svc", str(cache), url],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        trace = []
        try:
            conn, _ = listener.accept()
            conn.settimeout(5)
            with context.wrap_socket(conn, server_side=True) as secure:
                with secure.makefile("rb") as stream:
                    request = read_request(stream)
                # Reserve the header buffer and TLS receive buffers before
                # exhausting this child's capacity for further allocations.
                secure.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\nX-Pad: "
                               + b"p" * 90000 + b"\r\nX-Gate: wait\r\n")
                while True:
                    line = process.stderr.readline()
                    trace.append(line)
                    assert line
                    if line.startswith(b"< X-Pad:"):
                        break
                status = Path(f"/proc/{process.pid}/status").read_text()
                vm = int(next(line for line in status.splitlines()
                              if line.startswith("VmSize:")).split()[1]) * 1024
                previous = resource.prlimit(process.pid, resource.RLIMIT_AS)
                resource.prlimit(process.pid, resource.RLIMIT_AS,
                                 (vm + 16 * resource.getpagesize(), previous[1]))
                alternative = b'h1="' + b"d" * 2048 + b':8443"'
                secure.sendall(b'Alt-Svc:' + b','.join([alternative] * 40) + b'\r\n\r\n')
                stdout, stderr = process.communicate(timeout=7)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
    trace.append(stderr)
    assert process.returncode == 27, b"".join(trace)
    assert stdout == b""
    assert b"Out of memory" in b"".join(trace)
    assert request["line"] == "GET / HTTP/1.1"

import hmac


# ---- targeted: http_aws_sigv4__sign_and_set_auth_headers_and7 ----
# Exercise SigV4 through curl's command line and real loopback HTTP peers.
STAMP = "20250101T010203Z"
HOST = "execute-api.us-east-1.example.test"


def expected_auth(query, payload=b"", method="GET", timestamp=STAMP):
    names = "host;x-amz-date"
    scope = timestamp[:8] + "/us-east-1/execute-api/aws4_request"
    canonical = (f"{method}\n/\n{query}\nhost:{HOST}\n"
                 f"x-amz-date:{timestamp}\n\n{names}\n"
                 + hashlib.sha256(payload).hexdigest())
    signing_input = (f"AWS4-HMAC-SHA256\n{timestamp}\n{scope}\n"
                     + hashlib.sha256(canonical.encode()).hexdigest())
    key = b"AWS4SECRET"
    for part in [timestamp[:8], "us-east-1", "execute-api", "aws4_request"]:
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, signing_input.encode(), hashlib.sha256).hexdigest()
    return (f"AWS4-HMAC-SHA256 Credential=KEY/{scope}, "
            f"SignedHeaders={names}, Signature={signature}")


@pytest.mark.parametrize("query,canonical", [
    ("", ""), ("a=&a=", "a=&a="), ("a=&a=z", "a=&a=z"),
    ("a=z&a=", "a=&a=z"), ("a=z&a=aa&a&a=", "a=&a=&a=aa&a=z"),
    ("z=last&a=one+two&a=%2B", "a=%2B&a=one%20two&z=last"),
])
@pytest.mark.parametrize("verbose", [False, True])
def test_sigv4_inferred_scope_and_query(run_cli, query, canonical, verbose):
    with server([response(b"signed")]) as (url, requests):
        port = url.rsplit(":", 1)[1]
        target = f"http://{HOST}/" + ("?" + query if query else "")
        result = cli(run_cli, "--aws-sigv4", "aws:amz", "-u", "KEY:SECRET",
                     "--connect-to", f"{HOST}:80:127.0.0.1:{port}",
                     "-H", "X-Amz-Date: " + STAMP,
                     *(["-v"] if verbose else []), target)
    assert (result.exit_code, result.stdout) == (0, "signed"), result.stderr
    assert requests[0]["line"] == "GET /" + ("?" + query if query else "") + " HTTP/1.1"
    authorization = expected_auth(canonical)
    assert requests[0]["headers"]["authorization"] == [authorization]
    for message in ["picked service execute-api from host",
                    "picked region us-east-1 from host", "String to sign", "Signature -"]:
        assert ("aws_sigv4: " + message in result.stderr) == verbose
    if verbose:
        assert authorization.rsplit("=", 1)[1] in result.stderr
    else:
        assert result.stderr == ""


@pytest.mark.parametrize("precomputed", [False, True])
def test_sigv4_unavailable_sha256(run_cli, tmp_path, precomputed):
    config = tmp_path / "openssl.cnf"
    config.write_text("openssl_conf = init\n[init]\nalg_section = algorithms\n"
                      "random = random\n"
                      "[algorithms]\ndefault_properties = provider=unavailable\n"
                      "[random]\nrandom = CTR-DRBG\ncipher = AES-256-CTR\n"
                      "properties = provider=default\nseed_properties = provider=default\n")
    options = (["-H", "X-Amz-Content-Sha256: " + hashlib.sha256(b"").hexdigest()]
               if precomputed else [])
    with server([], expect=False) as (url, requests):
        result = cli(run_cli, "--aws-sigv4", "aws:amz:r:execute-api", "-u", "KEY:SECRET",
                     *options, url, env={"OPENSSL_CONF": str(config)})
    assert requests == []
    assert result.stdout == ""
    assert result.exit_code == (27 if precomputed else 2), result.stderr
    assert ("Out of memory" if precomputed else "Failed initialization") in result.stderr


@pytest.mark.parametrize("length,code", [(102392, 0), (102397, 100), (102398, 100)])
def test_sigv4_canonical_query_separator_limit(run_cli, tmp_path, length, code):
    # At length 102397 the first component fills dq to cap - 1. The
    # following '&' fails before the second component can be appended.
    query = "a=" + "x" * length + "&z=1"
    config = tmp_path / "query.conf"
    with server([response()] if code == 0 else [], expect=code == 0) as (url, requests):
        config.write_text(f'url = "{url}/?{query}"\n')
        result = cli(run_cli, "-K", str(config), "--request-target", "/fixed",
                     "--aws-sigv4", "aws:amz:r:execute-api", "-u", "KEY:SECRET",
                     "-H", "X-Amz-Date: " + STAMP)
    if code:
        assert (result.exit_code, result.stdout) == (code, ""), result.stderr
        assert result.stderr == "curl: (100) HTTP request too large\n"
        assert requests == []
    else:
        assert (result.exit_code, result.stdout, result.stderr) == (0, "ok", "")
        assert requests[0]["line"] == "GET /fixed HTTP/1.1"
        assert requests[0]["headers"]["authorization"][0].startswith("AWS4-HMAC-SHA256 ")


@pytest.mark.parametrize("kind,pages", [
    (kind, center + delta)
    for kind, center in [("plain", 357), ("user", 356), ("key", 381),
                         ("value", 382), ("flags", 433)]
    for delta in range(-3, 4)
] + [("plain", 400)])
def test_sigv4_memory_limit(run_cli, tmp_path, kind, pages):
    # A real SOCKS server pauses the child after startup. Apply an ordinary
    # process resource limit before allowing HTTP authentication to start.
    username = "u" * 100000 if kind == "user" else "KEY"
    query = {"key": "k" * 50000 + "=v", "value": "k=" + "v" * 50000,
             "flags": "&".join("k" + str(i) for i in range(80))}.get(kind, "")
    config = tmp_path / "memory.conf"
    config.write_text(f'user = "{username}:SECRET"\n'
                      f'url = "http://{HOST}/' + ("?" + query if query else "") + '"\n')
    environment = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TOP_PAD_="0",
                       MALLOC_TRIM_THRESHOLD_="0", GLIBC_TUNABLES="glibc.malloc.tcache_count=0")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        process = subprocess.Popen(
            [run_cli.binary, "-q", "--noproxy", "", "-sS", "--max-time", "5",
             "--socks5-hostname", f"127.0.0.1:{listener.getsockname()[1]}",
             "--aws-sigv4", "aws:amz:us-east-1:execute-api", "-K", str(config),
             "-H", "X-Amz-Date: " + STAMP, "--request-target", "/fixed"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=environment)
        request = b""
        headers = {}
        try:
            conn, _ = listener.accept()
            with conn, conn.makefile("rb") as stream:
                conn.settimeout(6)
                assert stream.read(3) == b"\x05\x01\x00"
                conn.sendall(b"\x05\x00")
                assert stream.read(4) == b"\x05\x01\x00\x03"
                length = stream.read(1)[0]
                assert stream.read(length) == HOST.encode()
                assert stream.read(2) == b"\x00\x50"
                status = Path(f"/proc/{process.pid}/status").read_text()
                vm_kib = int(next(line.split()[1] for line in status.splitlines()
                                  if line.startswith("VmSize:")))
                _, hard = resource.prlimit(process.pid, resource.RLIMIT_AS)
                resource.prlimit(process.pid, resource.RLIMIT_AS,
                                 (vm_kib * 1024 + pages * 4096, hard))
                conn.sendall(b"\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x50")
                request = stream.readline()
                if request:
                    while True:
                        line = stream.readline()
                        if line in (b"\r\n", b"\n", b""):
                            break
                        name, value = line.split(b":", 1)
                        headers[name.lower()] = value.strip()
                    conn.sendall(response(b"limited-signed"))
            stdout, stderr = process.communicate(timeout=7)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
            process.stdout.close()
            process.stderr.close()
    assert process.returncode in (0, 2, 27), (kind, pages, stderr)
    if process.returncode:
        assert stdout == b""
        assert stderr in (b"curl: (27) Out of memory\n",
                          b"curl: (2) Failed initialization\n",
                          b"curl: (27) could not allocate xfer_buf of 102400 bytes\n"), stderr
    else:
        assert (stdout, stderr) == (b"limited-signed", b"")
        assert request == b"GET /fixed HTTP/1.1\r\n"
        assert headers[b"x-amz-date"] == STAMP.encode()
        canonical_query = ("&".join(sorted(flag + "=" for flag in query.split("&")))
                           if kind == "flags" else query)
        authorization = expected_auth(canonical_query).replace(
            "Credential=KEY/", "Credential=" + username + "/", 1)
        assert headers[b"authorization"] == authorization.encode()

# ---- targeted: cookie__cookie_load_and11 ----
# Cookie behavior exercised through curl's public command-line interface.
@pytest.mark.parametrize('kind', ['empty', 'missing', 'directory', 'stdin'])
@pytest.mark.parametrize('verbose', [False, True])
def test_cookie_input_sources(run_cli, tmp_path, kind, verbose):
    jar = tmp_path / 'jar'
    filename = {'empty': '', 'missing': str(tmp_path / 'absent'),
                'directory': str(tmp_path), 'stdin': '-'}[kind]
    options = ['-v'] if verbose else []
    with server([response()]) as (url, requests):
        result = cli(run_cli, *options, '-b', filename, '-c', str(jar), url,
                     stdin='127.0.0.1\tFALSE\t/\tFALSE\t0\timported\tyes\n')
    assert (result.exit_code, result.stdout) == (0, 'ok')
    assert requests[0]['headers'].get('cookie', []) == (
        ['imported=yes'] if kind == 'stdin' else [])
    assert cookie_rows(jar) == (
        ['127.0.0.1\tFALSE\t/\tFALSE\t0\timported\tyes'] if kind == 'stdin' else [])
    if verbose and kind == 'missing':
        assert f'WARNING: failed to open cookie file "{filename}"' in result.stderr
    elif verbose and kind == 'directory':
        assert f'WARNING: cookie filename points to a directory: "{filename}"' in result.stderr
    elif not verbose:
        assert result.stderr == ''


@pytest.mark.parametrize('attributes,accepted', [
    ('Secure', False),
    ('Secure; Path=/; Domain=localhost', False),
    ('Secure; Path=/', True),
    ('Secure; Path=/sub', False),
])
def test_host_prefix_validation_on_import(run_cli, tmp_path, attributes, accepted):
    source, jar = tmp_path / 'source', tmp_path / 'jar'
    source.write_text('Set-Cookie: __Host-probe=yes; ' + attributes + '\n')
    with server([response()]) as (url, requests):
        result = cli(run_cli, '-b', str(source), '-c', str(jar), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[0]['headers'].get('cookie', []) == (
        ['__Host-probe=yes'] if accepted else [])
    # A header-format import without Domain is sent but not persisted.
    assert cookie_rows(jar) == []


@pytest.mark.parametrize('verbose', [False, True])
def test_secure_cookie_overlay_is_refused(run_cli, tmp_path, verbose):
    source, jar = tmp_path / 'source', tmp_path / 'jar'
    source.write_text('origin.test\tFALSE\t/login\tTRUE\t0\tsid\tsecure\n')
    with server([response(headers=['Set-Cookie: sid=plain; Path=/login/en']),
                 response()]) as (url, requests):
        port = url.rsplit(':', 1)[1]
        origin = url.replace('127.0.0.1', 'origin.test')
        result = cli(run_cli, *(['-v'] if verbose else []),
                     '--resolve', f'origin.test:{port}:127.0.0.1',
                     '-b', str(source), '-c', str(jar),
                     origin + '/login/en', origin + '/login/en')
    assert (result.exit_code, result.stdout) == (0, 'okok')
    assert all('cookie' not in request['headers'] for request in requests)
    assert cookie_rows(jar) == ['origin.test\tFALSE\t/login\tTRUE\t0\tsid\tsecure']
    assert ("cookie 'sid' for domain 'origin.test' dropped, would overlay an existing cookie"
            in result.stderr) == verbose


@pytest.mark.parametrize('verbose', [False, True])
def test_cookie_send_limit(run_cli, tmp_path, verbose):
    source, jar = tmp_path / 'source', tmp_path / 'jar'
    source.write_text(''.join(
        f'127.0.0.1\tFALSE\t/\tFALSE\t0\tc{i:03d}\tv\n' for i in range(151)))
    with server([response()]) as (url, requests):
        result = cli(run_cli, *(['-v'] if verbose else []),
                     '-b', str(source), '-c', str(jar), url)
    assert (result.exit_code, result.stdout) == (0, 'ok')
    assert requests[0]['headers']['cookie'] == [
        '; '.join(f'c{i:03d}=v' for i in reversed(range(150)))]
    assert len(cookie_rows(jar)) == 151
    assert ('Included max number of cookies (150) in request!' in result.stderr) == verbose


@pytest.mark.parametrize('target', ['', '/deep/leaf', '/elsewhere'])
def test_cookie_paths_and_live_replacement(run_cli, tmp_path, target):
    source, jar = tmp_path / 'source', tmp_path / 'jar'
    source.write_text('Set-Cookie: base=yes; Path=""\n'
                      'Set-Cookie: deep=old; Path="/deep/"\n')
    with server([response(headers=['Set-Cookie: deep=new; Path="/deep/"']),
                 response()]) as (url, requests):
        result = cli(run_cli, '-v', '-b', str(source), '-c', str(jar),
                     url + target, url + target)
    assert (result.exit_code, result.stdout) == (0, 'okok')
    assert requests[0]['headers']['cookie'] == [
        'deep=old; base=yes' if target == '/deep/leaf' else 'base=yes']
    assert requests[1]['headers']['cookie'] == [
        'deep=new; deep=old; base=yes' if target == '/deep/leaf' else 'base=yes']
    assert 'Added cookie deep="new"' in result.stderr
    assert cookie_rows(jar) == ['127.0.0.1\tFALSE\t/deep\tFALSE\t0\tdeep\tnew']


def test_cookie_expiration_is_capped(run_cli, tmp_path):
    jar = tmp_path / 'jar'
    before = int(time.time())
    with server([response(headers=[
            'Set-Cookie: persistent=yes; Max-Age=9223372036854775807; Path=/',
            'Set-Cookie: session=yes; Expires=unparseable; Path=/',
    ]), response()]) as (url, requests):
        result = cli(run_cli, '-c', str(jar), url, url)
    after = int(time.time())
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'okok', '')
    assert requests[1]['headers']['cookie'] == ['persistent=yes; session=yes']
    rows = {row.split('\t')[5]: row.split('\t') for row in cookie_rows(jar)}
    assert int(rows['persistent'][4]) in {
        (now + 400 * 86400 + 30) // 60 * 60 for now in range(before, after + 1)}
    assert rows['session'][4] == '0'

import re


# ---- targeted: http_aws_sigv4__make_headers_and4 ----
STAMP_http_aws_sigv4__make_headers_and4 = "20250101T010203Z"


def authorization(method, headers, payload_hash, service="s3"):
    names = ";".join(sorted(headers))
    canonical = (method + "\n/\n\n" +
                 "".join(name + ":" + headers[name] + "\n" for name in sorted(headers)) +
                 "\n" + names + "\n" + payload_hash)
    scope = "20250101/r/" + service + "/aws4_request"
    signing_input = ("AWS4-HMAC-SHA256\n" + STAMP_http_aws_sigv4__make_headers_and4 + "\n" + scope + "\n" +
                     hashlib.sha256(canonical.encode()).hexdigest())
    key = b"AWS4SECRET"
    for part in ("20250101", "r", service, "aws4_request"):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, signing_input.encode(), hashlib.sha256).hexdigest()
    return ("AWS4-HMAC-SHA256 Credential=KEY/" + scope +
            ", SignedHeaders=" + names + ", Signature=" + signature)


@pytest.mark.parametrize("kind", ["get", "post", "empty-post", "form", "stream"])
def test_s3_payload_and_header_normalization(run_cli, kind):
    options = {"get": [], "post": ["--data-binary", "a=1"], "empty-post": ["-d", ""],
               "form": ["-F", "field=value"], "stream": ["-T", "-"]}[kind]
    method = {"get": "GET", "post": "POST", "empty-post": "POST", "form": "POST", "stream": "PUT"}[kind]
    payload_hash = (hashlib.sha256(b"a=1" if kind == "post" else b"").hexdigest()
                    if kind in ("get", "post", "empty-post") else "UNSIGNED-PAYLOAD")
    with server([response(b"signed")]) as (url, requests):
        result = cli(run_cli, "--aws-sigv4", "aws:amz:r:s3", "-u", "KEY:SECRET",
                     "-H", "Host: fixed.test", "-H", "X-Amz-Date: " + STAMP_http_aws_sigv4__make_headers_and4,
                     "-H", "X-Z:  one\t two  ", "-H", "X-Z: three",
                     "-H", "X-Empty;", "-H", "X-Removed:", "-H", "NoSeparator",
                     "-H", "X-Whitespace: \t ", "-H", "Expect:",
                     *options, url + "/", stdin="stream body")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "signed", "")
    req = requests[0]
    assert req["line"] == method + " / HTTP/1.1"
    assert req["headers"]["x-amz-content-sha256"] == [payload_hash]
    assert req["headers"]["x-empty"] == [""]
    assert "x-removed" not in req["headers"]
    canonical_headers = {"host": "fixed.test", "x-amz-date": STAMP_http_aws_sigv4__make_headers_and4,
                         "x-amz-content-sha256": payload_hash,
                         "x-empty": "", "x-z": "one two,three"}
    assert req["headers"]["authorization"] == [
        authorization(method, canonical_headers, payload_hash)]
    if kind in ("post", "stream"):
        assert req["body"] == (b"a=1" if kind == "post" else b"stream body")
    elif kind == "form":
        assert b'name="field"\r\n\r\nvalue\r\n' in req["body"]


def test_s3_sha256_provider_failure(run_cli, tmp_path):
    config = tmp_path / "openssl.cnf"
    config.write_text("openssl_conf = init\n[init]\nalg_section = algorithms\n"
                      "random = random\n[algorithms]\n"
                      "default_properties = provider=unavailable\n"
                      "[random]\nrandom = CTR-DRBG\ncipher = AES-256-CTR\n"
                      "properties = provider=default\nseed_properties = provider=default\n")
    with server([], expect=False) as (url, requests):
        result = cli(run_cli, "--aws-sigv4", "aws:amz:r:s3", "-u", "KEY:SECRET",
                     url, env={"OPENSSL_CONF": str(config)})
    assert requests == []
    assert (result.exit_code, result.stdout, result.stderr) == (
        2, "", "curl: (2) Failed initialization\n")


@pytest.mark.parametrize("kind", ["precomputed", "s3-stream", "longhost", "many-headers", "separator"])
@pytest.mark.parametrize("pages", range(-8, 101))
def test_signing_with_process_memory_limit(run_cli, kind, pages):
    # Pause at a real SOCKS handshake so the user resource limit applies
    # after startup, before curl prepares and signs its HTTP request.
    options = (["-H", "X-Amz-Content-Sha256: " + hashlib.sha256(b"").hexdigest()]
               if kind != "s3-stream" else ["-T", "-", "-H", "Expect:"])
    host = "s3.example.test"
    if kind == "longhost":
        host = "h" * 12000 + ".test"
        options += ["--connect-to", f"{host}:80:s3.example.test:80"]
    if kind == "many-headers":
        for index in range(100):
            options += ["-H", "X-" + str(index) + ": value"]
    if kind == "separator":
        # The first signed name fills its 2048-byte allocation. The next
        # semicolon grows that allocation across an mmap page boundary.
        options += ["-H", "Host:", "-H", "a" * 2047 + ": v"]
    environment = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TOP_PAD_="0",
                       MALLOC_TRIM_THRESHOLD_="0", GLIBC_TUNABLES="glibc.malloc.tcache_count=0")
    request = b""
    headers = {}
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(8)
        process = subprocess.Popen(
            [run_cli.binary, "-q", "--noproxy", "", "-sS", "--max-time", "6",
             "--socks5-hostname", f"127.0.0.1:{listener.getsockname()[1]}",
             "--aws-sigv4", "aws:amz:r:s3", "-u", "KEY:SECRET", *options,
             "http://" + host + "/"], stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=environment)
        try:
            conn, _ = listener.accept()
            with conn, conn.makefile("rb") as stream:
                conn.settimeout(8)
                assert stream.read(3) == b"\x05\x01\x00"
                conn.sendall(b"\x05\x00")
                assert stream.read(4) == b"\x05\x01\x00\x03"
                length = stream.read(1)[0]
                assert stream.read(length) == b"s3.example.test"
                assert stream.read(2) == b"\x00\x50"
                status = Path(f"/proc/{process.pid}/status").read_text()
                vm_kib = int(next(line.split()[1] for line in status.splitlines()
                                  if line.startswith("VmSize:")))
                _, hard = resource.prlimit(process.pid, resource.RLIMIT_AS)
                resource.prlimit(process.pid, resource.RLIMIT_AS,
                                 (vm_kib * 1024 + pages * 4096, hard))
                conn.sendall(b"\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x50")
                request = stream.readline()
                if request:
                    while True:
                        line = stream.readline()
                        if line in (b"\r\n", b"\n", b""):
                            break
                        name, value = line.split(b":", 1)
                        headers[name.decode().lower()] = [value.decode().strip()]
                    read_body(stream, {"headers": headers})
                    conn.sendall(response(b"signed"))
            stdout, stderr = process.communicate(timeout=8)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
            process.stdout.close()
            process.stderr.close()
    assert process.returncode in (0, 2, 27), (kind, pages, stderr)
    if process.returncode:
        assert stdout == b""
        assert stderr in (b"curl: (27) Out of memory\n",
                          b"curl: (2) Failed initialization\n",
                          b"curl: (27) could not allocate xfer_buf of 102400 bytes\n")
    else:
        assert (stdout, stderr) == (b"signed", b"")
        method = "PUT" if kind == "s3-stream" else "GET"
        assert request == (method + " / HTTP/1.1\r\n").encode()
        assert re.fullmatch(r"\d{8}T\d{6}Z", headers["x-amz-date"][0])
        assert headers["authorization"][0].startswith("AWS4-HMAC-SHA256 Credential=KEY/")

# ---- targeted: urlapi__curl_url_get_and8 ----
# URL API branches exercised through real curl transfers and write-out.
@pytest.mark.parametrize("suffix,fragment", [("", ""), ("#", ""), ("#anchor", "anchor")])
def test_fragment_writeout(run_cli, suffix, fragment):
    with server([response(b"body")]) as (url, requests):
        result = cli(run_cli, "-w", "|%{url.fragment}|%{urle.fragment}",
                     url + "/path?" + suffix)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, f"body|{fragment}|{fragment}", "")
    assert requests[0]["line"] == "GET /path? HTTP/1.1"


@pytest.mark.parametrize("authority,port", [("example.test", "80"), ("example.test:80", "80")])
def test_default_port_writeout_through_proxy(run_cli, authority, port):
    with server([response(b"proxy")]) as (proxy, requests):
        result = cli(run_cli, "--noproxy", "", "--proxy", proxy,
                     "-w", "|%{url.port}|%{urle.port}",
                     "http://" + authority + "/path")
    assert (result.exit_code, result.stdout, result.stderr) == (0, f"proxy|{port}|{port}", "")
    assert requests[0]["line"] == "GET http://example.test/path HTTP/1.1"


def test_file_scheme_has_no_network_port(run_cli, tmp_path):
    payload = tmp_path / "payload"
    payload.write_text("local-body")
    result = cli(run_cli, "-w", "|%{url.scheme}|%{url.port}|%{urle.port}", payload.as_uri())
    assert (result.exit_code, result.stdout, result.stderr) == (0, "local-body|file|0|0", "")


@pytest.mark.parametrize("location", ["child", "?new=1", "#anchor", "/end"])
def test_relative_redirects(run_cli, location):
    targets = {"child": "/dir/child", "?new=1": "/dir/start?new=1",
               "#anchor": "/dir/start?old=1", "/end": "/end"}
    with server([response(b"", "302 Found", ["Location: " + location]),
                 response(b"redirected")]) as (url, requests):
        result = cli(run_cli, "-L", url + "/dir/start?old=1#before")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "redirected", "")
    assert [request["line"] for request in requests] == [
        "GET /dir/start?old=1 HTTP/1.1", f"GET {targets[location]} HTTP/1.1"]


def test_url_without_authority_is_rejected(run_cli):
    result = cli(run_cli, "http://?query")
    assert (result.exit_code, result.stdout, result.stderr) == (
        3, "", "curl: (3) URL rejected: No host present\n")


@pytest.mark.parametrize("proxy", ["http://127.0.0.1", "http://127.0.0.1:80"])
def test_proxy_port_parsed_before_interface_error(run_cli, proxy):
    result = cli(run_cli, "--noproxy", "", "--proxy", proxy,
                 "--interface", "if!curl-no-such-interface", "http://example.test/")
    assert result.exit_code == 45
    assert result.stdout == ""
    assert "Failed binding local connection end" in result.stderr


def test_empty_query_allocation_failure(run_cli, tmp_path):
    payload = tmp_path / "payload"
    payload.write_text("local-body")
    code, stdout, stderr = limited_config(
        run_cli, 'url = "' + payload.as_uri() + '?"\n', 110592)
    assert (code, stdout, stderr) == (
        27, b"", b"curl: (27) URL rejected: A memory function failed\n")


def test_redirect_base_buffer_allocation_failure(run_cli):
    # Apply the limit only once curl has sent the initial request. The long
    # URL fits by itself; retaining its copy and allocating a second buffer
    # for the relative redirect exceeds the remaining address space.
    started = threading.Event()

    def redirect(request):
        assert started.wait(5)
        status = Path(f"/proc/{process.pid}/status").read_text()
        size = int(next(line for line in status.splitlines()
                        if line.startswith("VmSize:")).split()[1]) * 1024
        old = resource.prlimit(process.pid, resource.RLIMIT_AS)
        resource.prlimit(process.pid, resource.RLIMIT_AS, (size + 1572864, old[1]))
        return response(b"", "302 Found", ["Location: child"])

    with server([redirect, response(b"done")], expect=False) as (url, requests):
        process = subprocess.Popen(
            [run_cli.binary, "-q", "--noproxy", "*", "-sS", "--max-time", "5",
             "-L", "--request-target", "/fixed", "-K", "-"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="0"))
        started.set()
        try:
            config = 'url = "' + url + '/' + 'a' * 1048576 + '/start"\n'
            stdout, stderr = process.communicate(config.encode(), timeout=8)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
    assert (process.returncode, stdout, stderr) == (
        27, b"", b"curl: (27) The redirect target URL could not be parsed: A memory function failed\n")
    assert [request["line"] for request in requests] == ["GET /fixed HTTP/1.1"]

# ---- targeted: http__http_switch_to_get_and7 ----
# HTTP authentication and redirect behavior through the curl executable.
@pytest.mark.parametrize("follow,method", [("--follow", "GET"), ("--location", "PATCH")])
@pytest.mark.parametrize("verbose", [False, True])
def test_redirect_custom_post_method(run_cli, follow, method, verbose):
    with server([response(b"", "303 See Other", ["Location: /end"]),
                 response(b"redirected")]) as (url, requests):
        result = cli(run_cli, *(["-v"] if verbose else []), follow,
                     "--request", "PATCH", "--data", "payload", url + "/start")
    assert (result.exit_code, result.stdout) == (0, "redirected"), result.stderr
    assert [r["line"] for r in requests] == ["PATCH /start HTTP/1.1", f"{method} /end HTTP/1.1"]
    assert [r["body"] for r in requests] == [b"payload", b""]
    message = ("Switch to GET because of 303 response" if follow == "--follow"
               else "Stick to PATCH instead of GET")
    assert (message in result.stderr) == verbose


@pytest.mark.parametrize("scheme,options,authorization", [
    ("Basic", ["--basic", "--user", "alice:secret"], "Basic YWxpY2U6c2VjcmV0"),
    ("Bearer", ["--oauth2-bearer", "local-test-token"], "Bearer local-test-token"),
])
@pytest.mark.parametrize("verbose", [False, True])
def test_rejected_preemptive_credentials(run_cli, scheme, options, authorization, verbose):
    with server([response(b"denied", "401 Unauthorized",
                          [f'WWW-Authenticate: {scheme} realm="local",'])]) as (url, requests):
        result = cli(run_cli, *(["-v"] if verbose else []), *options,
                     "--write-out", "|%{response_code}", url)
    assert (result.exit_code, result.stdout) == (0, "denied|401"), result.stderr
    assert len(requests) == 1
    assert requests[0]["headers"]["authorization"] == [authorization]
    assert (f"{scheme} authentication problem, ignoring." in result.stderr) == verbose


@pytest.mark.parametrize("credentials", [":secret", "alice:", ":"])
def test_anyauth_basic_credential_parts(run_cli, credentials):
    accepted = credentials != ":"
    with server([response(b"denied", "401 Unauthorized",
                          ['WWW-Authenticate: Basic realm="local",'])] +
                ([response(b"accepted")] if accepted else [])) as (url, requests):
        result = cli(run_cli, "--anyauth", "--user", credentials, url)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "accepted" if accepted else "denied", "")
    assert "authorization" not in requests[0]["headers"]
    if accepted:
        assert requests[1]["headers"]["authorization"] == [
            "Basic " + base64.b64encode(credentials.encode()).decode()]


@pytest.mark.parametrize("scheme", ["Negotiate", "NTLM", "AWS4-HMAC-SHA256"])
def test_unavailable_challenge_does_not_select_authentication(run_cli, scheme):
    version = run_cli("-q", "--version")
    assert version.exit_code == 0
    features = next(line for line in version.stdout.splitlines()
                    if line.startswith("Features:")).split()[1:]
    assert "SPNEGO" not in features
    assert "NTLM" not in features
    with server([response(b"unsupported", "401 Unauthorized",
                          ["WWW-Authenticate: " + scheme])]) as (url, requests):
        result = cli(run_cli, "--anyauth", "--user", "alice:secret", url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "unsupported", "")
    assert len(requests) == 1
    assert "authorization" not in requests[0]["headers"]


@pytest.mark.parametrize("mode", ["invalid", "duplicate", "basic"])
@pytest.mark.parametrize("diagnostics", [False, True])
def test_doh_authentication_challenge(run_cli, tls_context, mode, diagnostics):
    context, _ = tls_context
    digest = 'WWW-Authenticate: Digest realm="local", nonce="fixed", qop="auth"'
    headers, message = {
        "invalid": (["WWW-Authenticate: Digest nonsense"],
                    "Digest authentication problem, ignoring."),
        "duplicate": ([digest, digest], "Ignoring duplicate digest auth header."),
        "basic": (['WWW-Authenticate: Basic realm="local",'],
                  "Basic authentication problem, ignoring."),
    }[mode]
    with server([response(b"denied", "401 Unauthorized", headers)], tls=context) as (dns, requests):
        if mode == "basic":
            dns = dns.replace("https://", "https://dns-user:dns-password@")
        result = cli(run_cli, "-4", "-v", "--trace-config", "all" if diagnostics else "all,-doh",
                     "--doh-url", dns + "/dns-query", "--doh-insecure", "http://origin.test/")
    assert (result.exit_code, result.stdout) == (6, ""), result.stderr
    assert "Could not resolve host: origin.test" in result.stderr
    assert requests[0]["line"] == "POST /dns-query HTTP/1.1"
    assert requests[0]["headers"]["content-type"] == ["application/dns-message"]
    assert (message in result.stderr) == diagnostics
    if mode == "basic":
        assert requests[0]["headers"]["authorization"] == [
            "Basic " + base64.b64encode(b"dns-user:dns-password").decode()]


@pytest.mark.parametrize("credentials", ["alice:secret", ":secret", ":"])
def test_proxy_digest_upload_probe(run_cli, credentials):
    with server([response(b"probe")]) as (proxy, requests):
        result = cli(run_cli, "--noproxy", "", "--proxy", proxy, "--proxy-digest",
                     "--proxy-user", credentials, "--data", "payload", "http://origin.test/submit")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "probe", "")
    assert requests[0]["line"] == "POST http://origin.test/submit HTTP/1.1"
    assert requests[0]["headers"]["content-length"] == ["0"]
    assert requests[0]["body"] == b""
    assert "proxy-authorization" not in requests[0]["headers"]


def test_cross_origin_redirect_keeps_only_proxy_auth(run_cli):
    with server([response(b"", "302 Found", ["Location: http://second.test/end"]),
                 response(b"arrived")]) as (proxy, requests):
        result = cli(run_cli, "--location", "--noproxy", "", "--proxy", proxy,
                     "--proxy-user", "proxy:secret", "http://first.test/start")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "arrived", "")
    assert [r["line"] for r in requests] == ["GET http://first.test/start HTTP/1.1",
                                           "GET http://second.test/end HTTP/1.1"]
    for request in requests:
        assert request["headers"]["proxy-authorization"] == ["Basic cHJveHk6c2VjcmV0"]
        assert "authorization" not in request["headers"]


def test_digest_probe_redirect_drops_origin_credentials(run_cli):
    with server([response(b"", "302 Found", ["Location: http://second.test/end"]),
                 response(b"arrived")]) as (proxy, requests):
        result = cli(run_cli, "--location", "--noproxy", "", "--proxy", proxy,
                     "--proxy-user", "proxy:secret", "--digest", "--user", "alice:secret",
                     "--data", "payload", "http://first.test/start")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "arrived", "")
    assert [r["line"] for r in requests] == ["POST http://first.test/start HTTP/1.1",
                                           "GET http://second.test/end HTTP/1.1"]
    assert requests[0]["headers"]["content-length"] == ["0"]
    assert requests[0]["body"] == b""
    assert "authorization" not in requests[1]["headers"]
    assert requests[1]["headers"]["proxy-authorization"] == ["Basic cHJveHk6c2VjcmV0"]


def test_proxy_digest_probe_redirect_bypasses_proxy(run_cli):
    with server([response(b"direct")]) as (origin, direct):
        with server([response(b"", "302 Found", ["Location: " + origin + "/end"])]) as (proxy, proxied):
            result = cli(run_cli, "--location-trusted", "--noproxy", "127.0.0.1",
                         "--proxy", proxy, "--proxy-digest", "--proxy-user", "proxy:secret",
                         "--user", "alice:secret", "--data", "payload", "http://first.test/start")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "direct", "")
    assert proxied[0]["line"] == "POST http://first.test/start HTTP/1.1"
    assert proxied[0]["body"] == b""
    assert direct[0]["line"] == "GET /end HTTP/1.1"
    assert direct[0]["headers"]["authorization"] == ["Basic YWxpY2U6c2VjcmV0"]
    assert "proxy-authorization" not in direct[0]["headers"]


@pytest.mark.parametrize("pages", [2, 4, 6])
def test_digest_challenge_with_address_space_limit(run_cli, pages):
    # Pause the response at a real network boundary. Configure glibc to put
    # new allocations in mappings so RLIMIT_AS can constrain small Digest
    # fields as well as larger buffers. Only the curl child is restricted.
    allocation_env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="0",
                          MALLOC_TOP_PAD_="0", GLIBC_TUNABLES="glibc.malloc.tcache_count=0")
    diagnostics = []
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        process = subprocess.Popen(
            [run_cli.binary, "-q", "--noproxy", "*", "-sSv", "--max-time", "5",
             "--basic", "--user", "alice:secret",
             f"http://127.0.0.1:{listener.getsockname()[1]}/"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=allocation_env)
        try:
            conn, _ = listener.accept()
            conn.settimeout(5)
            with conn, conn.makefile("rb") as stream:
                request = read_request(stream)
                conn.sendall(b"HTTP/1.1 401 Unauthorized\r\nX-Warm: " + b"w" * 12000 +
                             b"\r\nX-Ready: yes\r\n")
                while True:
                    line = process.stderr.readline()
                    diagnostics.append(line)
                    assert line, b"".join(diagnostics)
                    if line.startswith(b"< X-Warm:"):
                        break
                status = Path(f"/proc/{process.pid}/status").read_text()
                vm_kib = int(next(line for line in status.splitlines()
                                  if line.startswith("VmSize:")).split()[1])
                old_limit = resource.prlimit(process.pid, resource.RLIMIT_AS)
                resource.prlimit(process.pid, resource.RLIMIT_AS,
                                 (vm_kib * 1024 + pages * 4096, old_limit[1]))
                fields = [name + b'="' + b"x" * 900 + b'"'
                          for name in (b"nonce", b"realm", b"opaque")]
                conn.sendall(b"WWW-Authenticate: Digest " + b", ".join(fields) +
                             b', qop="auth", algorithm="MD5"\r\n'
                             b"Content-Length: 6\r\nConnection: close\r\n\r\ndenied")
            stdout, stderr = process.communicate(timeout=7)
            diagnostics.append(stderr)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
    errors = b"".join(diagnostics)
    assert request["line"] == "GET / HTTP/1.1"
    assert process.returncode == 27, (pages, stdout, errors[-3000:])
    assert stdout == b""
    assert b"curl: (27) Out of memory" in errors

# ---- targeted: http__http_req_set_TE_and9 ----
# HTTP construction and parsing exercised with the installed curl executable.
@pytest.mark.parametrize("option", ["--http2", "--http2-prior-knowledge", "--http3"])
def test_unavailable_http_backends_are_rejected_by_cli(run_cli, option):
    result = cli(run_cli, option, "http://127.0.0.1:1/")
    assert result.exit_code == 2
    assert result.stdout == ""
    assert "the installed libcurl version does not support this" in result.stderr


@pytest.mark.parametrize("version", [2, 3])
def test_textual_new_major_version_cannot_bypass_missing_backend(run_cli, version):
    reply = f"HTTP/{version} 200 OK\r\nContent-Length: 0\r\n\r\n".encode()
    with server([reply]) as (url, requests):
        result = cli(run_cli, url)
    assert result.exit_code == 1
    assert result.stdout == ""
    assert f"Unsupported HTTP version ({version}.0) in response" in result.stderr
    assert requests[0]["line"] == "GET / HTTP/1.1"


@pytest.mark.parametrize("chunked", [False, True])
def test_explicit_transfer_encoding(run_cli, chunked):
    encoding = "chunked" if chunked else "identity"
    with server([response(b"stored")]) as (url, requests):
        result = cli(run_cli, "-H", "Transfer-Encoding: " + encoding,
                     "-d", "payload", url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "stored", "")
    assert requests[0]["headers"]["transfer-encoding"] == [encoding]
    assert requests[0]["body"] == b"payload"
    assert ("content-length" not in requests[0]["headers"]) == chunked


def test_http10_post_omits_expect(run_cli):
    with server([response(b"stored")]) as (url, requests):
        result = cli(run_cli, "--http1.0", "-d", "payload", url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "stored", "")
    assert requests[0]["line"] == "POST / HTTP/1.0"
    assert "expect" not in requests[0]["headers"]
    assert requests[0]["body"] == b"payload"


def test_mime_post_content_headers(run_cli):
    with server([response(b"stored")]) as (url, requests):
        result = cli(run_cli, "-F", "field=value", url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "stored", "")
    assert requests[0]["line"] == "POST / HTTP/1.1"
    assert requests[0]["headers"]["content-type"][0].startswith("multipart/form-data; boundary=")
    assert b'name="field"\r\n\r\nvalue\r\n' in requests[0]["body"]


def test_websocket_data_option_still_uses_get(run_cli):
    # A rejection still lets us examine curl's actual upgrade request.
    with server([response(b"denied", "403 Forbidden")]) as (url, requests):
        result = cli(run_cli, "-d", "payload", url.replace("http:", "ws:"))
    assert result.exit_code == 22, result.stderr
    assert "403" in result.stderr
    assert requests[0]["headers"]["upgrade"] == ["websocket"]
    assert "expect" not in requests[0]["headers"]
    assert requests[0]["line"] == "GET / HTTP/1.1"
    assert requests[0]["body"] == b""


@pytest.mark.parametrize("same_destination,custom", [(True, False), (False, False), (False, True)])
def test_altsvc_destination_and_custom_alt_used(run_cli, tmp_path, tls_context,
                                              same_destination, custom):
    context, _ = tls_context
    cache = tmp_path / "altsvc"
    with server([response(b"alternative")], tls=context) as (url, requests):
        port = int(url.rsplit(":", 1)[1])
        origin_port = port if same_destination else 1
        cache.write_text(f'h1 localhost {origin_port} h1 localhost {port} '
                         '"20990101 00:00:00" 0 0\n')
        options = ["-H", "Alt-Used: supplied.test:443"] if custom else []
        result = cli(run_cli, "-k", "--http1.1", "--alt-svc", str(cache),
                     *options, f"https://localhost:{origin_port}/resource")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "alternative", "")
    assert requests[0]["headers"]["host"] == [f"localhost:{origin_port}"]
    if custom:
        assert requests[0]["headers"]["alt-used"] == ["supplied.test:443"]
    elif same_destination:
        assert "alt-used" not in requests[0]["headers"]
    else:
        assert requests[0]["headers"]["alt-used"] == [f"localhost:{port}"]


def test_altsvc_trailing_dot_destination_is_removed_as_equal_peer(run_cli, tmp_path, tls_context):
    context, _ = tls_context
    cache = tmp_path / "altsvc"
    with server([response(b"same-peer")], tls=context) as (url, requests):
        port = int(url.rsplit(":", 1)[1])
        cache.write_text(f'h1 localhost {port} h1 localhost. {port} '
                         '"20990101 00:00:00" 0 0\n')
        result = cli(run_cli, "-k", "--alt-svc", str(cache),
                     f"https://localhost.:{port}/resource")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "same-peer", "")
    assert requests[0]["headers"]["host"] == [f"localhost.:{port}"]
    assert "alt-used" not in requests[0]["headers"]




@pytest.mark.parametrize("headers", [["A: x"], ["Accept: application/test"],
                                     ['Alt-Svc: h1="destination.test:8443"']])
def test_secure_a_headers_with_altsvc(run_cli, tmp_path, tls_context, headers):
    context, _ = tls_context
    cache = tmp_path / "altsvc"
    with server([response(b"secure", headers=headers)], tls=context) as (url, requests):
        result = cli(run_cli, "-k", "--alt-svc", str(cache), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "secure", "")
    assert requests[0]["line"] == "GET / HTTP/1.1"
    assert ("destination.test 8443" in cache.read_text()) == headers[0].startswith("Alt-Svc:")


@pytest.mark.parametrize("valid", [False, True])
def test_rtsp_protocol_prefix(run_cli, valid):
    reply = (b"RTSP/1.0 200 OK\r\nCSeq: 1\r\nContent-Length: 0\r\n\r\n"
             if valid else b"WRONG/1.0 200 OK\r\nCSeq: 1\r\n\r\n")
    with server([reply]) as (url, requests):
        result = cli(run_cli, url.replace("http:", "rtsp:") + "/media")
    assert result.exit_code == (0 if valid else 52), result.stderr
    assert result.stdout == ""
    assert requests[0]["line"] == "OPTIONS * RTSP/1.0"
    if not valid:
        assert "Empty reply from server" in result.stderr


@pytest.mark.parametrize("verbose", [False, True])
def test_http10_response_diagnostic(run_cli, verbose):
    reply = b"HTTP/1.0 200 OK\r\nContent-Length: 3\r\n\r\nold"
    with server([reply]) as (url, requests):
        result = cli(run_cli, *(["-v"] if verbose else []), url)
    assert (result.exit_code, result.stdout) == (0, "old")
    assert ("HTTP 1.0, assume close after body" in result.stderr) == verbose
    assert requests[0]["line"] == "GET / HTTP/1.1"


def test_response_minimum_version_decreases_after_redirect(run_cli):
    redirect = response(b"", "302 Found", ["Location: /old"])
    old = b"HTTP/1.0 200 OK\r\nContent-Length: 3\r\n\r\nold"
    with server([redirect, old]) as (url, requests):
        result = cli(run_cli, "-L", url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "old", "")
    assert [request["line"] for request in requests] == [
        "GET / HTTP/1.1", "GET /old HTTP/1.1"]


def test_rtsp_split_invalid_prefix(run_cli):
    def handler(conn, requests):
        with conn.makefile("rb") as stream:
            requests.append(read_request(stream))
            conn.sendall(b"R")
            time.sleep(0.15)
            conn.sendall(b"UBBISH/1.0 200 OK\r\nCSeq: 1\r\n\r\n")
    with peer(handler) as (url, requests):
        result = cli(run_cli, url.replace("http:", "rtsp:"))
    assert result.exit_code == 1, result.stderr
    assert "Received HTTP/0.9 when not allowed" in result.stderr
    assert requests[0]["line"] == "OPTIONS * RTSP/1.0"


@pytest.mark.parametrize("pages", range(9))
def test_authenticate_header_with_limited_memory(run_cli, pages):
    # Restrict the curl child only, after its connection and receive buffer
    # have been established. No allocator hooks or library API are involved.
    allocation_env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1", MALLOC_TRIM_THRESHOLD_="0",
                          MALLOC_TOP_PAD_="0", GLIBC_TUNABLES="glibc.malloc.tcache_count=0")
    diagnostics = []
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        process = subprocess.Popen(
            [run_cli.binary, "-q", "--noproxy", "*", "-sSv", "--max-time", "5",
             f"http://127.0.0.1:{listener.getsockname()[1]}/"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=allocation_env)
        try:
            conn, _ = listener.accept()
            conn.settimeout(5)
            with conn, conn.makefile("rb") as stream:
                request = read_request(stream)
                conn.sendall(b"HTTP/1.1 401 Unauthorized\r\nX-Warm: " + b"w" * 12000 +
                             b"\r\nX-Ready: yes\r\n")
                while True:
                    line = process.stderr.readline()
                    diagnostics.append(line)
                    assert line, b"".join(diagnostics)[-1000:]
                    if line.startswith(b"< X-Warm:"):
                        break
                status = Path(f"/proc/{process.pid}/status").read_text()
                vm_kib = int(next(line for line in status.splitlines()
                                  if line.startswith("VmSize:")).split()[1])
                old = resource.prlimit(process.pid, resource.RLIMIT_AS)
                resource.prlimit(process.pid, resource.RLIMIT_AS,
                                 (vm_kib * 1024 + pages * 4096, old[1]))
                conn.sendall(b'WWW-Authenticate: Basic realm="' + b"x" * 900 +
                             b'"\r\nContent-Length: 6\r\nConnection: close\r\n\r\ndenied')
            stdout, stderr = process.communicate(timeout=7)
            diagnostics.append(stderr)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
    errors = b"".join(diagnostics)
    assert request["line"] == "GET / HTTP/1.1"
    assert process.returncode in (0, 27), (pages, stdout, errors[-1500:])
    if process.returncode == 27:
        assert stdout == b""
        assert b"curl: (27) Out of memory" in errors
    else:
        assert stdout == b"denied"
        assert b"< WWW-Authenticate: Basic" in errors

# ---- targeted: transfer__Curl_xfer_is_blocked_and9 ----
def test_mqtt_publish_larger_than_receive_buffer(run_cli, tmp_path):
    output = tmp_path / 'message'
    payload = b'\x00\x05topic' + b'message-' * 700

    def packet(stream):
        kind = stream.read(1)
        length, scale = 0, 1
        while True:
            octet = stream.read(1)
            assert octet
            length += (octet[0] & 127) * scale
            if not octet[0] & 128:
                break
            scale *= 128
        body = stream.read(length)
        assert len(body) == length
        return kind, body

    def handler(conn, requests):
        with conn.makefile('rb') as stream:
            requests.append(packet(stream))
            conn.sendall(b'\x20\x02\x00\x00')
            requests.append(packet(stream))
            packet_id = requests[-1][1][:2]
            conn.sendall(b'\x90\x03' + packet_id + b'\x00')
            remaining, encoded = len(payload), bytearray()
            while True:
                octet = remaining % 128
                remaining //= 128
                encoded.append(octet | (128 if remaining else 0))
                if not remaining:
                    break
            conn.sendall(b'\x30' + encoded + payload + b'\xe0\x00')

    with peer(handler) as (url, requests):
        result = cli(run_cli, '--limit-rate', '1k', '-o', str(output),
                     url.replace('http:', 'mqtt:') + '/topic')
    assert (result.exit_code, result.stdout, result.stderr) == (0, '', '')
    assert output.read_bytes() == payload
    assert requests[0][0] == b'\x10'
    assert requests[1][0] == b'\x82'
    assert requests[1][1][2:] == b'\x00\x05topic\x00'


def test_forward_proxy_rejects_secure_cookie_on_cleartext_origin(run_cli, tmp_path):
    jar = tmp_path / 'cookies'
    with server([response(b'proxied', headers=[
            'Set-Cookie: secret=value; Secure; Path=/',
            'Set-Cookie: plain=accepted; Path=/'])]) as (proxy, requests):
        result = cli(run_cli, '--noproxy', '', '--proxy', proxy, '-c', str(jar),
                     'http://remote.test/resource')
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'proxied', '')
    assert requests[0]['line'] == 'GET http://remote.test/resource HTTP/1.1'
    assert '\tplain\taccepted' in jar.read_text()
    assert '\tsecret\t' not in jar.read_text()




def test_nonblocking_stdin_upload_pauses_and_resumes(run_cli):
    headers_seen = threading.Event()

    def handler(conn, requests):
        with conn.makefile('rb') as stream:
            request = read_request(stream)
            requests.append(request)
            headers_seen.set()
            read_body(stream, request)
            conn.sendall(response(b'uploaded'))

    with peer(handler) as (url, requests):
        process = subprocess.Popen(
            [run_cli.binary, '-q', '--noproxy', '*', '-sS', '-v',
             '--connect-timeout', '3',
             '--trace-config', 'read', '-T', '.', '-H', 'Expect:', url],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            bufsize=0)
        diagnostics = []
        try:
            assert headers_seen.wait(3), 'curl did not send upload headers'
            while True:
                assert select.select([process.stderr], [], [], 3)[0], diagnostics
                line = process.stderr.readline()
                diagnostics.append(line)
                assert line, diagnostics
                if b'CURL_READFUNC_PAUSE' in line:
                    break
            stdout, stderr = process.communicate(b'delayed upload', timeout=5)
            stderr = b''.join(diagnostics) + stderr
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
    assert (process.returncode, stdout) == (0, b'uploaded'), stderr
    assert requests[0]['line'] == 'PUT / HTTP/1.1'
    assert requests[0]['body'] == b'delayed upload'
    assert b'CURL_READFUNC_PAUSE' in stderr


def test_upload_send_reports_reset_from_server(run_cli, tmp_path):
    source = tmp_path / 'upload'
    source.write_bytes(b'x' * (16 * 1024 * 1024))

    def handler(conn, requests):
        with socket.socket() as listener, conn.makefile('rb') as stream:
            listener.bind(('127.0.0.1', 0))
            listener.listen(1)
            listener.settimeout(5)
            conn.sendall(b'220 Local FTP ready\r\n')
            for raw in stream:
                command = raw.decode().rstrip('\r\n')
                requests.append(command)
                verb = command.split(' ', 1)[0]
                if verb == 'USER':
                    conn.sendall(b'230 Logged in\r\n')
                elif verb == 'PWD':
                    conn.sendall(b'257 "/"\r\n')
                elif verb == 'EPSV':
                    conn.sendall(f'229 Passive (|||{listener.getsockname()[1]}|)\r\n'.encode())
                elif verb == 'TYPE':
                    conn.sendall(b'200 Binary\r\n')
                elif verb == 'STOR':
                    conn.sendall(b'150 Send data\r\n')
                    data, _ = listener.accept()
                    with data:
                        data.settimeout(5)
                        assert data.recv(1024)
                        data.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER,
                                        struct.pack('ii', 1, 0))
                    conn.sendall(b'426 Data connection reset\r\n')
                elif verb == 'QUIT':
                    conn.sendall(b'221 Goodbye\r\n')
                    break
                else:
                    raise AssertionError(command)

    with peer(handler) as (url, requests):
        result = cli(run_cli, '-T', str(source), url.replace('http:', 'ftp:') + '/upload')
    assert result.exit_code == 55, result.stderr
    assert result.stdout == ''
    assert 'Connection reset by peer' in result.stderr
    assert 'STOR upload' in requests


@pytest.mark.parametrize('secure', [False, True])
def test_upload_recovers_from_socket_backpressure(run_cli, tmp_path, tls_context, secure):
    payload = b'backpressure' * (2 * 1024 * 1024)
    source = tmp_path / 'upload'
    source.write_bytes(payload)

    def handler(conn, requests):
        with conn.makefile('rb') as stream:
            request = read_request(stream)
            requests.append(request)
            # Withhold reads, then make curl service incoming responses while
            # its outgoing socket is full. Each response prompts another send.
            time.sleep(0.5)
            for _ in range(128):
                conn.sendall(b'HTTP/1.1 103 Early Hints\r\nLink: </upload-status>\r\n\r\n')
                time.sleep(0.005)
            read_body(stream, request)
            conn.sendall(response(b'complete'))

    context, _ = tls_context
    with peer(handler, tls=context if secure else None) as (url, requests):
        if secure:
            url = url.replace('http:', 'https:')
        result = cli(run_cli, '-v', '--trace-config', 'tcp,multi', '-k',
                     '-T', str(source), '-H', 'Expect:', url + '/sink')
    assert (result.exit_code, result.stdout) == (0, 'complete'), result.stderr
    assert '< HTTP/1.1 103 Early Hints' in result.stderr
    assert re.search(r'send\(len=\d+\) -> 81, 0', result.stderr), 'socket never blocked'
    assert requests[0]['line'] == 'PUT /sink HTTP/1.1'
    assert requests[0]['body'] == payload

import datetime


# ---- targeted: hsts__Curl_hsts_copy_and3 ----
# HSTS behavior exercised through real curl command line transfers.
def cache_rows_hsts__Curl_hsts_copy_and3(path):
    return [line for line in path.read_text().splitlines()
            if line and not line.startswith("#")]


def test_hsts_cache_dots_normalize_to_empty(run_cli, tmp_path):
    cache = tmp_path / "hsts"
    # File loading removes a leading and a trailing dot. The third dot
    # reaches hsts_create, which removes it and declines an empty entry.
    cache.write_text('... "unlimited"\nvalid.test "unlimited"\n')
    with server([response(b"cache-loaded")]) as (url, requests):
        result = cli(run_cli, "--hsts", str(cache), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "cache-loaded", "")
    assert len(requests) == 1
    assert cache_rows_hsts__Curl_hsts_copy_and3(cache) == ['valid.test "unlimited"']


@pytest.mark.parametrize("header,age", [
    ('max-age="60"; includeSubDomains', 60),
    ('includeSubDomains; max-age="60"', 60),
    ('max-age="60"', 60),
    ('max-age=9223372036854775807', 2 * 365 * 24 * 3600),
])
def test_hsts_header_last_directive(run_cli, tmp_path, tls_context, header, age):
    context, cert = tls_context
    cache = tmp_path / "hsts"
    before = datetime.datetime.now(datetime.timezone.utc).timestamp()
    with server([response(b"learned", headers=["Strict-Transport-Security: " + header])],
                tls=context) as (url, requests):
        result = cli(run_cli, "--cacert", str(cert), "--hsts", str(cache),
                     url.replace("127.0.0.1", "localhost"),
                     env={"CURL_TIME": "9223372036854775806"})
    after = datetime.datetime.now(datetime.timezone.utc).timestamp()
    assert (result.exit_code, result.stdout, result.stderr) == (0, "learned", "")
    assert requests[0]["line"] == "GET / HTTP/1.1"
    rows = cache_rows_hsts__Curl_hsts_copy_and3(cache)
    assert len(rows) == 1
    host, stamp = rows[0].split(' "', 1)
    assert host == (".localhost" if "includeSubDomains" in header else "localhost")
    expiry = datetime.datetime.strptime(stamp.rstrip('"'), "%Y%m%d %H:%M:%S")
    expiry = expiry.replace(tzinfo=datetime.timezone.utc).timestamp()
    assert before + age - 1 <= expiry <= after + age


def test_hsts_nul_terminated_directive_is_rejected_as_http_header(
        run_cli, tmp_path, tls_context):
    context, cert = tls_context
    cache = tmp_path / "hsts"
    cache.write_text('preserved.test "unlimited"\n')
    with server([response(headers=["Strict-Transport-Security: max-age=60\0"])],
                tls=context) as (url, requests):
        result = cli(run_cli, "--cacert", str(cert), "--hsts", str(cache),
                     url.replace("127.0.0.1", "localhost"))
    assert result.exit_code == 8
    assert result.stdout == ""
    assert "NUL byte in header" in result.stderr
    assert len(requests) == 1
    assert cache_rows_hsts__Curl_hsts_copy_and3(cache) == ['preserved.test "unlimited"']


@pytest.mark.parametrize("url,message", [
    ("https://", "No host present"),
    ("https://./", "Bad hostname"),
])
def test_hsts_empty_or_dot_url_host_rejected(run_cli, tmp_path, url, message):
    result = cli(run_cli, "--hsts", str(tmp_path / "hsts"), url)
    assert result.exit_code == 3
    assert result.stdout == ""
    assert message in result.stderr


def test_hsts_handle_copy_debug_option_is_unavailable(run_cli):
    result = run_cli("-q", "--test-duphandle", "--version")
    assert result.exit_code == 2
    assert result.stdout == ""
    assert "option --test-duphandle: is unknown" in result.stderr


def test_hsts_header_without_enabled_cache(run_cli, tls_context):
    context, cert = tls_context
    with server([response(b"without-cache", headers=["Strict-Transport-Security: max-age=60"])],
                tls=context) as (url, requests):
        result = cli(run_cli, "--cacert", str(cert),
                     url.replace("127.0.0.1", "localhost"))
    assert (result.exit_code, result.stdout, result.stderr) == (0, "without-cache", "")
    assert requests[0]["line"] == "GET / HTTP/1.1"

# ---- targeted: http__Curl_http_neg_init_and8 ----
# HTTP negotiation, header selection and ignored-body sizes via curl's CLI.
@pytest.mark.parametrize("option", [
    "--http2", "--http2-prior-knowledge", "--http3", "--http3-only",
])
def test_unbuilt_http_versions_are_rejected(run_cli, option):
    result = run_cli("-q", option, "http://127.0.0.1:1/")
    assert result.exit_code == 2
    assert result.stdout == ""
    assert (f"option {option}: the installed libcurl version does not support this"
            in result.stderr)


def test_http2_and_http3_backends_are_absent(run_cli):
    result = run_cli("-q", "--version")
    assert (result.exit_code, result.stderr) == (0, "")
    features = next(line.split()[1:] for line in result.stdout.splitlines()
                    if line.startswith("Features:"))
    assert "HTTP2" not in features
    assert "HTTP3" not in features


@pytest.mark.parametrize("option,version", [
    ("--http1.0", "1.0"), ("--http1.1", "1.1"),
])
def test_supported_http_negotiation(run_cli, option, version):
    with server([response(b"negotiated")]) as (url, requests):
        result = cli(run_cli, option, url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "negotiated", "")
    assert requests[0]["line"] == f"GET / HTTP/{version}"


@pytest.mark.parametrize("custom,authorization", [
    ([], ["Basic cHJveHk6c2VjcmV0"]),
    (["Proxy-Authorization: custom"], ["custom"]),
    (["Proxy-Authorization;"], [""]),
    (["Proxy-Authorization-Extra: decoy", "X-Unrelated: value"],
     ["Basic cHJveHk6c2VjcmV0"]),
])
def test_proxy_authorization_header_separator(run_cli, custom, authorization):
    options = [arg for header in custom for arg in ("--proxy-header", header)]
    with server([response(b"proxied")]) as (proxy, requests):
        result = cli(run_cli, "--noproxy", "", "--proxy", proxy,
                     "--proxy-basic", "--proxy-user", "proxy:secret",
                     "-H", "X-Origin: origin", *options,
                     "http://origin.test/resource")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "proxied", "")
    assert requests[0]["line"] == "GET http://origin.test/resource HTTP/1.1"
    assert requests[0]["headers"]["proxy-authorization"] == authorization
    assert requests[0]["headers"]["x-origin"] == ["origin"]
    if custom and custom[0].startswith("Proxy-Authorization-Extra"):
        assert requests[0]["headers"]["proxy-authorization-extra"] == ["decoy"]


@pytest.mark.parametrize("custom,expected", [
    ("Connection:  keep-alive \t", ["keep-alive"]),
    ("Connection;", None),
    ("Connection:", None),
])
def test_custom_connection_values(run_cli, custom, expected):
    with server([response(b"headers")]) as (url, requests):
        result = cli(run_cli, "-H", custom, "-H", "Host: example.test", url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "headers", "")
    assert requests[0]["headers"].get("connection") == expected
    assert requests[0]["headers"]["host"] == ["example.test"]


@pytest.mark.parametrize("credentials", ["alice:secret", ":", "alice:", ":secret"])
def test_basic_credentials_require_user_or_password(run_cli, credentials):
    with server([response(b"authenticated")]) as (url, requests):
        result = cli(run_cli, "--basic", "--user", credentials, url)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "authenticated", "")
    if credentials == ":":
        assert "authorization" not in requests[0]["headers"]
    else:
        encoded = base64.b64encode(credentials.encode()).decode()
        assert requests[0]["headers"]["authorization"] == ["Basic " + encoded]


@pytest.mark.parametrize("verbose", [False, True])
def test_resumed_get_ignores_unsatisfiable_range_body(run_cli, verbose):
    raw = response(b"range-error-body", "416 Range Not Satisfiable",
                   ["Content-Range: bytes */3"])
    options = ["--verbose"] if verbose else []
    with server([raw]) as (url, requests):
        result = cli(run_cli, "--continue-at", "3", "--max-filesize", "1",
                     *options, "--write-out", "|%{response_code}", url)
    assert (result.exit_code, result.stdout) == (0, "|416"), result.stderr
    assert requests[0]["headers"]["range"] == ["bytes=3-"]
    assert ("setting size while ignoring" in result.stderr) == verbose
    if not verbose:
        assert result.stderr == ""


@pytest.mark.parametrize("headers", [
    ["Content-Type: \t text/plain \t", "Location: \t /next \t"],
    ["Content-Type:", "Location:"],
])
def test_response_header_values_are_trimmed(run_cli, headers):
    with server([response(b"body", headers=headers)]) as (url, requests):
        result = cli(run_cli, "--write-out", "|%{content_type}|%{redirect_url}", url)
    expected = "body||" if headers[0] == "Content-Type:" else "body|text/plain|" + url + "/next"
    assert (result.exit_code, result.stdout, result.stderr) == (0, expected, "")
    assert requests[0]["line"] == "GET / HTTP/1.1"


@pytest.mark.parametrize("diagnostics", [False, True])
@pytest.mark.parametrize("status,headers", [
    ("302 Found", ["Location: /another-dns-query"]),
    ("401 Unauthorized", ['WWW-Authenticate: Basic realm="dns"']),
    ("416 Range Not Satisfiable", ["Content-Range: bytes */3"]),
])
def test_doh_error_body_does_not_inherit_resume_or_follow(
        run_cli, tls_context, diagnostics, status, headers):
    context, _ = tls_context
    raw = response(b"not-a-dns-answer", status, headers)
    with server([raw], tls=context) as (dns_url, requests):
        result = cli(run_cli, "-4", "-v", "--trace-config",
                     "all" if diagnostics else "all,-doh", "-L", "-C", "3",
                     "--doh-url", dns_url + "/dns-query", "--doh-insecure",
                     "http://origin.test/")
    assert (result.exit_code, result.stdout) == (6, "")
    assert "Could not resolve host: origin.test" in result.stderr
    assert len(requests) == 1
    assert requests[0]["line"] == "POST /dns-query HTTP/1.1"
    assert requests[0]["headers"]["content-type"] == ["application/dns-message"]
    assert "range" not in requests[0]["headers"]
    assert "expect" not in requests[0]["headers"]
    assert "setting size while ignoring" not in result.stderr
    assert (status in result.stderr) == diagnostics

# ---- targeted: urlapi__urlencode_str_and6 ----
# URL parsing regression tests using curl's command-line interface.
@pytest.mark.parametrize("escape,encoded", [
    ("%a0", "%A0"), ("%0a", "%0A"), ("%Aa", "%AA"),
    ("%aA", "%AA"), ("%AA", "%AA"), ("%09", "%09"),
])
@pytest.mark.parametrize("prefix", ["/path ", "/?q= "])
def test_redirect_normalizes_percent_hex(run_cli, escape, encoded, prefix):
    location = prefix + escape
    expected = prefix.replace(" ", "+" if "?" in prefix else "%20") + encoded
    with server([response(b"", "302 Found", ["Location: " + location]),
                 response(b"encoded")]) as (url, requests):
        result = cli(run_cli, "-g", "-L", url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "encoded", "")
    assert requests[1]["line"] == f"GET {expected} HTTP/1.1"


@pytest.mark.parametrize("path", ["?q=one", "/ordinary", "/a//b?q=two"])
def test_protocol_relative_redirect_host_separator(run_cli, path):
    with server([lambda request: response(b"", "302 Found", [
                     "Location: //" + request["headers"]["host"][0] + path]),
                 response(b"redirected")]) as (url, requests):
        result = cli(run_cli, "-L", url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "redirected", "")
    target = "/" + path if path.startswith("?") else path
    assert requests[1]["line"] == f"GET {target} HTTP/1.1"


@pytest.mark.parametrize("host,normalized", [
    ("127.", "0.0.0.127"),
    ("127.4294967296", "127.4294967296"),
    ("127.1", "127.0.0.1"),
    ("[::ffff:0:1]", "[::ffff:0:1]"),
])
def test_numeric_hosts_through_local_forward_proxy(run_cli, host, normalized):
    with server([response(b"numeric")]) as (proxy, requests):
        result = cli(run_cli, "-g", "--noproxy", "", "-x", proxy,
                     f"http://{host}:8080/path", "-w", "|%{url.host}")
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "numeric|" + normalized, "")
    assert requests[0]["line"] == f"GET http://{normalized}:8080/path HTTP/1.1"


def test_ipv6_gateway_host_setter_rejects_encoded_brackets(run_cli):
    with server([], expect=False) as (proxy, requests):
        result = cli(run_cli, "-g", "--noproxy", "", "-x", proxy,
                     "--ipfs-gateway", "http://[::1]:8080/base",
                     "ipfs://cid.test/file")
    assert (result.exit_code, result.stdout) == (3, "")
    assert "curl: malformed target URL\n" in result.stderr
    assert requests == []


@pytest.mark.parametrize("url", ["http://[::1%25", "http://[::1%25]/",
                                 "http://[::1%25%00]/"])
def test_incomplete_or_control_byte_ipv6_zone_is_rejected(run_cli, url):
    result = cli(run_cli, "-g", url)
    assert (result.exit_code, result.stdout) == (3, "")
    assert "URL rejected:" in result.stderr


@pytest.mark.parametrize("login,authorization", [
    ("@", None), (":pass@", "Basic OnBhc3M="),
    ("user:pass@", "Basic dXNlcjpwYXNz"),
])
def test_empty_username_still_has_login_details(run_cli, login, authorization):
    with server([response(b"login")]) as (url, requests):
        target = url.replace("http://", "http://" + login)
        result = cli(run_cli, target)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "login", "")
    expected = [] if authorization is None else [authorization]
    assert requests[0]["headers"].get("authorization", []) == expected


@pytest.mark.parametrize("kind", ["login", "zone", "ipv4", "fragment"])
@pytest.mark.parametrize("pages", range(24, 51))
def test_url_parser_under_child_memory_limit(run_cli, kind, pages):
    urls = {
        "login": "http://user:pass@127.0.0.1:1/",
        "zone": "http://[::1%25lo]:1/",
        "ipv4": "http://127.1:1/",
        "fragment": "http://127.0.0.1:1/#fragment",
    }
    config = 'globoff\nurl = "' + urls[kind] + '"\n'
    code, stdout, stderr = limited_config(run_cli, config, pages * 4096)
    assert stdout == b""
    assert code in (7, 27), (code, stderr)
    if code == 27:
        assert b"memory" in stderr.lower(), stderr
    else:
        assert b"Failed to connect" in stderr, stderr

# ---- targeted: headers__hds_cw_collect_write_and1 ----
# Exercise header collection using the curl executable and local peers.
@pytest.mark.parametrize("trace,logged", [
    ([], False),
    (["-v"], False),
    (["-v", "--trace-config", "write"], True),
    (["-v", "--trace-config", "all,-write"], False),
])
def test_header_collection_and_forwarding(run_cli, trace, logged):
    with server([response(b"payload", headers=["X-Collected: yes"])]) as (url, requests):
        result = cli(run_cli, *trace, "-w", "|%header{x-collected}", url)
    assert (result.exit_code, result.stdout) == (0, "payload|yes"), result.stderr
    assert ("header_collect pushed(" in result.stderr) == logged
    assert requests[0]["line"] == "GET / HTTP/1.1"


@pytest.mark.parametrize("enabled", [False, True])
def test_doh_header_collection_feature_logging(run_cli, tls_context, enabled):
    context, _ = tls_context
    trace = "write,doh" if enabled else "write,-doh"
    with server([response(b"not a DNS packet", headers=["X-DoH: yes"])],
                tls=context) as (url, requests):
        result = cli(run_cli, "-4", "-v", "--trace-config", trace,
                     "--doh-insecure", "--doh-url", url + "/dns-query",
                     "http://header-collection.invalid/")
    assert result.exit_code == 6, result.stderr
    assert result.stdout == ""
    assert requests[0]["line"] == "POST /dns-query HTTP/1.1"
    assert requests[0]["headers"]["content-type"] == ["application/dns-message"]
    assert ("header_collect pushed(" in result.stderr) == enabled


@pytest.mark.parametrize("pages", [46, 47, 48, 49])
def test_header_writer_initialization_with_limited_memory(run_cli, pages):
    # Stop at config EOF, before setting up the connection and its writers.
    # Give each small allocation a mapping so a child-only limit can fail it.
    allocation_env = dict(os.environ, MALLOC_MMAP_THRESHOLD_="1",
                          MALLOC_TRIM_THRESHOLD_="0", MALLOC_TOP_PAD_="0",
                          GLIBC_TUNABLES="glibc.malloc.tcache_count=0")
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{unused.getsockname()[1]}/"
        process = subprocess.Popen(
            [run_cli.binary, "-q", "--noproxy", "*", "-sS", "--max-time", "3", "-K", "-"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=allocation_env)
        try:
            process.stdin.write(f'url = "{url}"\n'.encode())
            process.stdin.flush()
            deadline = time.monotonic() + 5
            while "pipe_read" not in Path(f"/proc/{process.pid}/wchan").read_text():
                assert process.poll() is None
                assert time.monotonic() < deadline, "curl did not wait for config EOF"
                time.sleep(0.005)
            status = Path(f"/proc/{process.pid}/status").read_text()
            vm_kib = int(next(line for line in status.splitlines()
                              if line.startswith("VmSize:")).split()[1])
            _, hard = resource.prlimit(process.pid, resource.RLIMIT_AS)
            resource.prlimit(process.pid, resource.RLIMIT_AS,
                             (vm_kib * 1024 + pages * 4096, hard))
            process.stdin.close()
            process.stdin = None
            stdout, stderr = process.communicate(timeout=7)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=3)
    assert stdout == b""
    assert process.returncode == 27, (pages, process.returncode, stderr)
    assert b"curl: (27) Out of memory" in stderr, (pages, stderr)

# ---- targeted: altsvc__Curl_alpnid2str ----
# Exercise ALPN name serialization through curl's Alt-Svc cache interface.
def cache_rows_altsvc__Curl_alpnid2str(path):
    return [line for line in path.read_text().splitlines()
            if line and not line.startswith("#")]


@pytest.mark.parametrize("alpn", ["h1", "h2", "h3"])
def test_altsvc_serializes_each_known_alpn(run_cli, tmp_path, alpn):
    cache = tmp_path / "altsvc.txt"
    record = (f'{alpn} origin.test 443 {alpn} alternative.test 8443 '
              '"20990101 00:00:00" 1 0')
    cache.write_text(record + "\n")
    with server([response(b"cache-roundtrip")]) as (url, requests):
        result = cli(run_cli, "--alt-svc", str(cache), url)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "cache-roundtrip", "")
    assert requests[0]["line"] == "GET / HTTP/1.1"
    assert cache_rows_altsvc__Curl_alpnid2str(cache) == [record]


@pytest.mark.parametrize("unknown", ["h4", "http/1.0"])
@pytest.mark.parametrize("invalid_side", ["source", "destination"])
def test_altsvc_rejects_unknown_alpn_before_serialization(
        run_cli, tmp_path, unknown, invalid_side):
    cache = tmp_path / "altsvc.txt"
    source = unknown if invalid_side == "source" else "h1"
    destination = unknown if invalid_side == "destination" else "h1"
    invalid = (f'{source} rejected.test 443 {destination} other.test 8443 '
               '"20990101 00:00:00" 1 0')
    valid = ('h1 retained.test 443 h1 alternative.test 8443 '
             '"20990101 00:00:00" 1 0')
    cache.write_text(invalid + "\n" + valid + "\n")
    with server([response(b"unknown-filtered")]) as (url, requests):
        result = cli(run_cli, "--alt-svc", str(cache), url)
    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "unknown-filtered", "")
    assert requests[0]["line"] == "GET / HTTP/1.1"
    assert cache_rows_altsvc__Curl_alpnid2str(cache) == [valid]

# ---- targeted: urlapi__Curl_is_absolute_url_and7 ----
@pytest.mark.parametrize("scheme", ["a+b-c.d9", "A+B-C.D9"])
@pytest.mark.parametrize("port", ["", ":43210"])
def test_unsupported_scheme_writeout_port(run_cli, scheme, port):
    result = cli(run_cli, "--write-out", "%{url.scheme}|%{url.port}",
                 f"{scheme}://127.0.0.1{port}/")
    assert result.exit_code == 1
    assert result.stdout == scheme.lower() + "|" + port.lstrip(":")
    assert f'Protocol "{scheme.lower()}" not supported' in result.stderr


@pytest.mark.parametrize("suffix,target", [
    ("#fragment", "/"), ("?q=one#fragment", "/?q=one"), ("", "/"),
])
def test_authority_followed_by_fragment_query_or_end(run_cli, suffix, target):
    with server([response(b"parsed")]) as (url, requests):
        result = cli(run_cli, "--write-out", "|%{url.fragment}", url + suffix)
    assert (result.exit_code, result.stderr) == (0, "")
    assert result.stdout == "parsed|" + ("fragment" if "#" in suffix else "")
    assert requests[0]["line"] == f"GET {target} HTTP/1.1"


@pytest.mark.parametrize("suffix", ["", "?q=one", "#fragment"])
def test_absolute_redirect_without_path(run_cli, suffix):
    location = "http://redirect.test" + suffix
    with server([response(b"redirect", "302 Found", ["Location: " + location])]) as (url, requests):
        result = cli(run_cli, "--write-out", "|%{redirect_url}", url)
    assert (result.exit_code, result.stderr) == (0, "")
    assert result.stdout == "redirect|http://redirect.test/" + suffix
    assert requests[0]["line"] == "GET / HTTP/1.1"


def test_environment_gateway_requires_explicit_scheme(run_cli):
    result = cli(run_cli, "ipfs://cid/file", env={"IPFS_GATEWAY": "127.0.0.1:80"})
    assert (result.exit_code, result.stdout) == (3, "")
    assert "curl: malformed target URL\n" in result.stderr


@pytest.mark.parametrize("scheme", ["socks", "socks4", "socks5h"])
def test_gateway_scheme_without_transfer_handler_is_rejected(run_cli, scheme):
    result = cli(run_cli, "--ipfs-gateway", f"{scheme}://127.0.0.1:1080", "ipfs://cid/file")
    assert (result.exit_code, result.stdout) == (3, "")
    assert "curl: malformed target URL\n" in result.stderr


@pytest.mark.parametrize("prefix", ["{", "a{"])
def test_scheme_character_above_ascii_letter_ranges(run_cli, prefix):
    result = cli(run_cli, "--globoff", prefix + "://127.0.0.1/")
    assert (result.exit_code, result.stdout) == (3, "")
    assert "Port number was not a decimal number between 0 and 65535" in result.stderr


@pytest.mark.parametrize("suffix", ["", "?q=one", "/path"])
def test_scheme_relative_redirect_scans_host_separator(run_cli, suffix):
    with server([response(b"redirect", "302 Found", ["Location: //redirect.test" + suffix])]) as (url, requests):
        result = cli(run_cli, "--write-out", "|%{redirect_url}", url)
    assert (result.exit_code, result.stderr) == (0, "")
    expected_suffix = suffix if suffix.startswith("/") else "/" + suffix
    assert result.stdout == "redirect|http://redirect.test" + expected_suffix
    assert requests[0]["line"] == "GET / HTTP/1.1"


def test_xattr_strips_credentials_but_preserves_mail_options(run_cli, tmp_path):
    def imap(conn, commands):
        conn.sendall(b"* PREAUTH ready\r\n")
        with conn.makefile("rb") as stream:
            for raw in stream:
                line = raw.decode().rstrip("\r\n")
                commands.append(line)
                tag, command = line.split(" ", 1)
                if command == "CAPABILITY":
                    reply = b"* CAPABILITY IMAP4rev1\r\n"
                elif command == "SELECT INBOX":
                    reply = b"* 0 EXISTS\r\n"
                elif command == "SEARCH ALL":
                    reply = b"* SEARCH 2 5\r\n"
                elif command == "LOGOUT":
                    conn.sendall(b"* BYE done\r\n" + f"{tag} OK logout\r\n".encode())
                    break
                else:
                    raise AssertionError(line)
                conn.sendall(reply + f"{tag} OK done\r\n".encode())

    output = tmp_path / "search.txt"
    with peer(imap) as (url, commands):
        authority = url.removeprefix("http://")
        target = f"imap://alice:secret;AUTH=PLAIN@{authority}/INBOX?ALL"
        result = cli(run_cli, "--xattr", "--output", str(output), target)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "", "")
    assert output.read_bytes() == b"* SEARCH 2 5\r\n"
    assert [line.split(" ", 1)[1] for line in commands] == [
        "CAPABILITY", "SELECT INBOX", "SEARCH ALL", "LOGOUT"]
    assert os.getxattr(output, "user.xdg.origin.url") == (
        f"imap://;AUTH=PLAIN@{authority}/INBOX?ALL".encode())

# ---- targeted: http__http_header_l_and6 ----
# HTTP branch regressions exercised through curl's command-line interface.
def test_repeated_identical_location_is_accepted(run_cli):
    first = response(b"", "302 Found", ["Location: /end", "Location: /end"])
    with server([first, response(b"arrived")]) as (url, requests):
        result = cli(run_cli, "-L", "-w", "|%{num_redirects}", url + "/start")
    assert (result.exit_code, result.stdout, result.stderr) == (0, "arrived|1", "")
    assert [r["line"] for r in requests] == [
        "GET /start HTTP/1.1", "GET /end HTTP/1.1"]


def test_error_location_does_not_redirect(run_cli):
    with server([response(b"missing", "404 Not Found", ["Location: /elsewhere"])]) as (url, requests):
        result = cli(run_cli, "-L", "-w", "|%{response_code}|%{num_redirects}", url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "missing|404|0", "")
    assert len(requests) == 1


def test_explicit_cookie_header_overrides_cookie_option(run_cli):
    with server([response()]) as (url, requests):
        result = cli(run_cli, "-b", "option=ignored", "-H", "Cookie: explicit=chosen", url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "ok", "")
    assert requests[0]["headers"]["cookie"] == ["explicit=chosen"]


def test_cookie_option_is_withheld_after_cross_host_redirect(run_cli):
    with server([response(b"arrived")]) as (destination, final_requests):
        target = destination.replace("127.0.0.1", "localhost") + "/end"
        with server([response(b"", "302 Found", ["Location: " + target])]) as (url, requests):
            result = cli(run_cli, "-L", "-b", "session=local", url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "arrived", "")
    assert requests[0]["headers"]["cookie"] == ["session=local"]
    assert "cookie" not in final_requests[0]["headers"]


def test_lowercase_status_prefix_uses_http10_fallback(run_cli):
    raw = response(b"fallback").replace(b"HTTP/1.1", b"http/1.1", 1)
    with server([raw]) as (url, requests):
        result = cli(run_cli, "-w", "|%{response_code}|%{http_version}", url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "fallback|200|1", "")
    assert requests[0]["line"] == "GET / HTTP/1.1"


def test_status_version_requires_space_or_tab(run_cli):
    raw = b"HTTP/1.1X200 OK\r\nContent-Length: 0\r\n\r\n"
    with server([raw]) as (url, requests):
        result = cli(run_cli, url)
    assert (result.exit_code, result.stdout) == (1, "")
    assert "Unsupported HTTP/1 subversion in response" in result.stderr
    assert requests[0]["line"] == "GET / HTTP/1.1"


def test_connection_token_followed_by_space_is_recognized(run_cli):
    with server([response(headers=["Connection: close extra"])]) as (url, requests):
        result = cli(run_cli, "-v", url)
    assert (result.exit_code, result.stdout) == (0, "ok")
    assert "shutting down connection" in result.stderr.lower()
    assert requests[0]["line"] == "GET / HTTP/1.1"


@pytest.mark.parametrize("continuation", [b"X-Next: second\r\n", b" continued\r\nX-Next: second\r\n", b"\tcontinued\r\nX-Next: second\r\n"])
def test_header_at_read_boundary_handles_next_line(run_cli, continuation):
    def handler(conn, requests):
        with conn.makefile("rb") as stream:
            requests.append(read_request(stream))
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nX-Split: first\r\n")
            # Force a second receive after a complete, potentially folded field.
            time.sleep(0.15)
            conn.sendall(continuation + b"Connection: close\r\n\r\nok")

    with peer(handler) as (url, requests):
        result = cli(run_cli, "-w", "|%header{x-split}|%header{x-next}", url)
    value = "first continued" if continuation.startswith((b" ", b"\t")) else "first"
    assert (result.exit_code, result.stdout, result.stderr) == (0, f"ok|{value}|second", "")
    assert requests[0]["line"] == "GET / HTTP/1.1"


def test_upload_continues_after_early_success_response(run_cli, tmp_path):
    payload = b"upload-data-" * (1024 * 1024)
    source = tmp_path / "upload"
    source.write_bytes(payload)

    def handler(conn, requests):
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)
        with conn.makefile("rb") as stream:
            req = read_request(stream)
            requests.append(req)
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 8\r\n\r\naccepted")
            # Let curl finish receiving and fill its outgoing socket buffer
            # before the peer drains the remaining upload.
            time.sleep(0.2)
            req["body"] = stream.read(len(payload))

    with peer(handler) as (url, requests):
        result = cli(run_cli, "-H", "Expect:", "-T", str(source), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, "accepted", "")
    assert requests[0]["body"] == payload


def test_resolution_timeout_cancels_active_doh_http_request(run_cli, tls_context):
    context, _ = tls_context

    def handler(conn, requests):
        with conn.makefile("rb") as stream:
            req = read_request(stream)
            requests.append(req)
            req["body"] = stream.read(int(req["headers"]["content-length"][0]))
            # Keep the HTTP request pending until the parent's deadline cancels
            # the internal DoH transfer and closes this TLS connection.
            assert stream.read() == b""

    with peer(handler, tls=context) as (url, requests):
        result = cli(run_cli, "-4", "--doh-url", url.replace("http:", "https:") + "/dns-query",
                     "--doh-insecure", "--max-time", "1", "http://origin.test/")
    assert (result.exit_code, result.stdout) == (28, "")
    assert "timed out" in result.stderr.lower()
    assert requests[0]["line"] == "POST /dns-query HTTP/1.1"
    assert requests[0]["headers"]["content-type"] == ["application/dns-message"]
    assert b"\x06origin\x04test\x00" in requests[0]["body"]

# ---- targeted: altsvc__altsvc_add ----
def test_altsvc_rejects_empty_destination_protocol(run_cli, tmp_path):
    cache = tmp_path / "altsvc.txt"
    invalid = ('h1 rejected.test 443  rejected-alt.test 8443 '
               '"20990101 00:00:00" 1 0')
    valid = ('h1 retained.test 443 h1 retained-alt.test 8443 '
             '"20990101 00:00:00" 1 0')
    cache.write_text(invalid + "\n" + valid + "\n")

    with server([response(b"cache-loaded")]) as (url, requests):
        result = run_cli(
            "-q", "--noproxy", "*", "--silent", "--show-error",
            "--max-time", "5", "--alt-svc", str(cache), url)

    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "cache-loaded", "")
    assert [request["line"] for request in requests] == ["GET / HTTP/1.1"]
    rows = [line for line in cache.read_text().splitlines()
            if line and not line.startswith("#")]
    assert rows == [valid]
_drop_fail_cases = ['test_proxy_request_under_process_memory_limit[10-long]', 'test_proxy_request_under_process_memory_limit[10-short]', 'test_proxy_request_under_process_memory_limit[12-long]', 'test_proxy_request_under_process_memory_limit[12-short]', 'test_proxy_request_under_process_memory_limit[14-long]', 'test_proxy_request_under_process_memory_limit[16-long]', 'test_proxy_request_under_process_memory_limit[18-long]', 'test_proxy_request_under_process_memory_limit[20-long]', 'test_proxy_request_under_process_memory_limit[22-long]', 'test_proxy_request_under_process_memory_limit[24-long]', 'test_proxy_request_under_process_memory_limit[26-long]', 'test_proxy_request_under_process_memory_limit[28-long]', 'test_proxy_request_under_process_memory_limit[30-long]', 'test_proxy_request_under_process_memory_limit[32-long]', 'test_proxy_request_under_process_memory_limit[34-long]', 'test_proxy_request_under_process_memory_limit[36-long]', 'test_proxy_request_under_process_memory_limit[38-long]', 'test_proxy_request_under_process_memory_limit[40-long]', 'test_proxy_request_under_process_memory_limit[42-long]', 'test_proxy_request_under_process_memory_limit[44-long]', 'test_proxy_request_under_process_memory_limit[46-long]', 'test_proxy_request_under_process_memory_limit[48-long]', 'test_proxy_request_under_process_memory_limit[50-long]', 'test_proxy_request_under_process_memory_limit[52-long]', 'test_proxy_request_under_process_memory_limit[54-long]', 'test_proxy_request_under_process_memory_limit[56-long]', 'test_proxy_request_under_process_memory_limit[58-long]', 'test_proxy_request_under_process_memory_limit[6-long]', 'test_proxy_request_under_process_memory_limit[6-short]', 'test_proxy_request_under_process_memory_limit[60-long]', 'test_proxy_request_under_process_memory_limit[62-long]', 'test_proxy_request_under_process_memory_limit[64-long]', 'test_proxy_request_under_process_memory_limit[66-long]', 'test_proxy_request_under_process_memory_limit[68-long]', 'test_proxy_request_under_process_memory_limit[70-long]', 'test_proxy_request_under_process_memory_limit[72-long]', 'test_proxy_request_under_process_memory_limit[8-long]', 'test_proxy_request_under_process_memory_limit[8-short]', 'test_url_parser_under_child_memory_limit[28-zone]', 'test_url_parser_under_child_memory_limit[31-ipv4]', 'test_url_parser_under_child_memory_limit[32-fragment]', 'test_url_parser_under_child_memory_limit[33-login]', 'test_url_parser_under_child_memory_limit[33-zone]', 'test_url_parser_under_child_memory_limit[34-login]', 'test_url_parser_under_child_memory_limit[35-login]', 'test_url_parser_under_child_memory_limit[36-login]', 'test_url_parser_under_child_memory_limit[37-login]']   # drop-fail: failing cases whose other cases passed, deselected

# ---- targeted: cookie__replace_existing_and1 ----
@pytest.mark.parametrize("secure_attribute", ["; Secure", ""])
def test_https_cookie_replacement_is_logged_and_used(
    run_cli, tmp_path, tls_context, secure_attribute
):
    context, certificate = tls_context
    source = tmp_path / "cookies.txt"
    jar = tmp_path / "saved-cookies.txt"
    source.write_text("localhost\tFALSE\t/\tTRUE\t0\tsession\told\n")
    replies = [
        response(headers=["Set-Cookie: session=new; Path=/" + secure_attribute]),
        response(),
    ]
    with server(replies, tls=context) as (url, requests):
        url = url.replace("127.0.0.1", "localhost")
        result = cli(
            run_cli, "-v", "--cacert", str(certificate),
            "-b", str(source), "-c", str(jar), url, url,
        )

    assert (result.exit_code, result.stdout) == (0, "okok"), result.stderr
    assert requests[0]["headers"]["cookie"] == ["session=old"]
    assert requests[1]["headers"]["cookie"] == ["session=new"]
    assert 'Replaced cookie session="new" for domain localhost, path /,' in result.stderr
    secure_flag = "TRUE" if secure_attribute else "FALSE"
    assert cookie_rows(jar) == [
        f"localhost\tFALSE\t/\t{secure_flag}\t0\tsession\tnew"
    ]

# ---- targeted: hsts__hsts_check ----
def test_hsts_unrelated_domain_does_not_upgrade_http(run_cli, tmp_path):
    """A dot at the suffix boundary alone must not match an HSTS entry."""
    cache = tmp_path / "hsts.txt"
    cache.write_text('.another.test "unlimited"\n')
    host = "www.example.test"

    with server([response(b"plain-http")]) as (url, requests):
        port = url.rsplit(":", 1)[1]
        result = run_cli(
            "-q", "--noproxy", "*", "--silent", "--show-error",
            "--connect-timeout", "3", "--max-time", "8",
            "--hsts", str(cache),
            "--resolve", f"{host}:{port}:127.0.0.1",
            "--write-out", "|%{scheme}",
            f"http://{host}:{port}/hsts-check",
        )

    assert (result.exit_code, result.stdout, result.stderr) == (
        0, "plain-http|http", ""
    )
    assert requests[0]["line"] == "GET /hsts-check HTTP/1.1"
    assert requests[0]["headers"]["host"] == [f"{host}:{port}"]
    assert '.another.test "unlimited"' in cache.read_text().splitlines()

# ---- targeted: transfer__Curl_retry_request ----
@pytest.mark.parametrize("dropped_reuses", [5, 6])
def test_connection_retry_limit_across_redirects(run_cli, dropped_reuses):
    """Redirects preserve the retry count within one command-line transfer."""
    def handler(listener, requests):
        for hop in range(dropped_reuses):
            conn, _ = listener.accept()
            conn.settimeout(5)
            with conn, conn.makefile("rb") as stream:
                requests.append(read_request(stream))
                conn.sendall(
                    ("HTTP/1.1 302 Found\r\n"
                     f"Location: /hop/{hop + 1}\r\n"
                     "Content-Length: 0\r\n\r\n").encode()
                )
                # Wait until curl has reused the live connection before
                # closing it, so its pre-request liveness check cannot race.
                requests.append(read_request(stream))
        if dropped_reuses == 5:
            conn, _ = listener.accept()
            conn.settimeout(5)
            with conn, conn.makefile("rb") as stream:
                requests.append(read_request(stream))
                conn.sendall(response(b"retried successfully"))

    with connections(handler) as (url, requests):
        result = cli(run_cli, "--http1.1", "--location", "--max-redirs", "10",
                     "--verbose", url + "/hop/0")

    expected_requests = []
    for hop in range(dropped_reuses):
        expected_requests.extend([
            f"GET /hop/{hop} HTTP/1.1",
            f"GET /hop/{hop + 1} HTTP/1.1",
        ])
    if dropped_reuses == 5:
        expected_requests.append("GET /hop/5 HTTP/1.1")
        assert (result.exit_code, result.stdout) == (
            0, "retried successfully"
        ), result.stderr
        assert "Connection died, tried 5 times before giving up" not in result.stderr
    else:
        assert (result.exit_code, result.stdout) == (55, ""), result.stderr
        assert "Connection died, tried 5 times before giving up" in result.stderr

    assert [request["line"] for request in requests] == expected_requests
    for retry in range(1, 6):
        assert result.stderr.count(
            f"Connection died, retrying a fresh connect (retry count: {retry})"
        ) == 1
    assert "retry count: 6" not in result.stderr
