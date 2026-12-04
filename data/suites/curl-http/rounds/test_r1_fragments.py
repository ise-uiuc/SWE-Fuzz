import re
import subprocess
import threading

import pytest

from test_r1_http import cli, response, server
from test_r1_state import peer, read_request


@pytest.mark.parametrize("parts,options,code,out,message", [
    ([b"HT", b"TP/1.1 200 OK\r", b"\nX-Fold: one\r\n", b"\t", b" ", b"two\r\n",
      b"Content-Length: 3\r\n\r\n", b"abc"], ["-w", "|%header{x-fold}"], 0, b"abc|one two", ""),
    ([b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n", b"3", b"\r", b"\n", b"a", b"bc", b"\r", b"\n",
      b"0\r\nX-Trail", b": yes\r", b"\n", b"Other: no\r\n", b"\r", b"\n"], [], 0, b"abc", ""),
    ([b"HTTP/1.1 200 OK\r\nX: one\r\n", b"\t", b"two\r\n", b"Content-Length: 0\r\n\r\n"],
     ["-w", "%header{x}"], 0, b"one two", ""),
    ([b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n", b"X: one\r\n", b"\r\n", b"ab"], [], 0, b"ab", ""),
    ([b"pl", b"ain\n", b"body"], ["--http0.9"], 0, b"plain\nbody", ""),
    ([b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\nX: one\r\n", b"Bad\r\n\r\n"], [], 8, b"", "Header without colon"),
])
def test_fragmented_responses(run_cli, tmp_path, parts, options, code, out, message):
    # curl's TCP trace acknowledges each recv. Only then does the peer send
    # the next fragment, so adjacent fragments cannot share one recv buffer.
    acknowledgements = [threading.Event() for _ in parts]
    output = tmp_path / "output"
    def handler(conn, reqs):
        with conn.makefile("rb") as stream:
            reqs.append(read_request(stream))
            for index, part in enumerate(parts):
                conn.sendall(part)
                if index != len(parts) - 1:
                    assert acknowledgements[index].wait(6), (index, part)
    with peer(handler) as (url, _):
        process = subprocess.Popen([run_cli.binary, "-q", "--noproxy", "*", "-sv", "--max-time", "5",
                                    "--trace-config", "tcp", "-o", str(output), *options, url],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        logs = []
        received = 0
        index = 0
        target = len(parts[0])
        for line in iter(process.stderr.readline, b""):
            logs.append(line)
            match = re.search(rb'\[TCP\] recv\(len=\d+\) -> 0, (\d+)', line, re.I)
            if match:
                received += int(match[1])
                while received >= target and index < len(parts) - 1:
                    acknowledgements[index].set()
                    index += 1
                    target += len(parts[index])
        stdout, _ = process.communicate(timeout=8)
    assert process.returncode == code, b"".join(logs).decode()
    actual = output.read_bytes() if output.exists() else b""
    assert actual + stdout == out
    assert all(event.is_set() for event in acknowledgements[:-1])
    if message:
        assert message in b"".join(logs).decode()


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_follow_obeys_response_method(run_cli, status):
    with server([response(b"", f"{status} Redirect", ["Location: /end"]), response()]) as (url, req):
        r = cli(run_cli, "--follow", "-X", "PATCH", "-d", "payload", url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    method = "GET" if status in (301, 302, 303) else "PATCH"
    assert req[1]["line"] == f"{method} /end HTTP/1.1"
    assert req[1]["body"] == (b"" if method == "GET" else b"payload")


def test_redirect_preserves_custom_method(run_cli):
    with server([response(b"", "303 See Other", ["Location: /end"]), response()]) as (url, req):
        r = cli(run_cli, "-L", "-X", "PATCH", "-d", "payload", url)
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    assert req[1]["line"] == "PATCH /end HTTP/1.1"
    assert req[1]["body"] == b""


@pytest.mark.parametrize("head", [False, True])
def test_redirect_head_and_credentials_in_referer(run_cli, head):
    with server([response(b"", "303 See Other", ["Location: /end"]), response(b"")]) as (url, req):
        r = cli(run_cli, "-L", "--referer", ";auto", *(["-I"] if head else []),
                url.replace("http://", "http://alice:secret@") + "/start#fragment")
    assert r.exit_code == 0, r.stderr
    assert r.stderr == ""
    assert req[1]["headers"]["referer"] == [url + "/start"]
    assert req[1]["line"] == ("HEAD" if head else "GET") + " /end HTTP/1.1"
    if not head:
        assert r.stdout == ""
    else:
        assert r.stdout == (response(b"", "303 See Other", ["Location: /end"]) + response(b"")).decode().replace("\r\n", "\n")
