import base64

import hashlib

import hmac

import re

from urllib.parse import quote

import pytest

from test_r1_http import cli, response, server

from test_r1_auth_redirect import verify_digest

def test_expect417_stream_retry__r5(run_cli):
    from test_r1_state import peer, read_request, read_body

    early = b"HTTP/1.1 417 Expectation Failed\r\nContent-Length: 0\r\n\r\n"
    def handler(conn, requests):
        with conn.makefile('rb') as stream:
            requests.append(read_request(stream))
            conn.sendall(early)
            # Curl retries on this still-open connection before consuming
            # stdin. Keep it alive through the second request.
            request = read_request(stream)
            requests.append(request)
            read_body(stream, request)
            conn.sendall(response())
    with peer(handler) as (url, req):
        r = cli(run_cli, '--expect100-timeout', '5', "-T", "-", url, stdin="payload")
    assert (r.exit_code, r.stdout, r.stderr) == (0, "ok", "")
    assert req[0]["headers"]["expect"] == ["100-continue"]
    assert "expect" not in req[1]["headers"]
    assert req[1]["body"] == b"payload"
