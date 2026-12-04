"""Exercise Priority parser boundaries through a real nginx HTTP/2 listener."""

import struct

import pytest

from test_r1_h2 import H2, frame
from test_r1_http import Nginx


@pytest.mark.parametrize("priority", [None, "", "u=0, i"])
def test_absent_and_empty_priority_headers(tmp_path, priority):
    # Nginx starts the nginx executable on PATH with subprocess.Popen.
    with Nginx(tmp_path, '''server {
        listen 127.0.0.1:@PORT@;
        http2 on;
        return 200 "priority=[$http_priority]";
    }''') as nginx:
        client = H2(nginx)
        try:
            fields = [] if priority is None else [("priority", priority)]
            headers, body = client.request(fields=fields)
            assert headers[":status"] == "200"
            assert body == f"priority=[{priority or ''}]".encode()
        finally:
            client.close()


@pytest.mark.parametrize(
    "value, malformed",
    [
        ("", False),  # Empty field is still passed by address, never NULL.
        ("u=0, i", False),
        ("u=999999999999999", False),  # Largest permitted integer.
        ("u=-999999999999999", False),
        ("u=1000000000000000", True),  # First forbidden digit count.
        ("u=-1000000000000000", True),
        ("u=9223372036854775808", True),  # Beyond signed 64-bit range.
        ("u=-", True),  # No digits: rejected before ngx_atoi.
    ],
)
def test_priority_update_integer_boundaries(tmp_path, value, malformed):
    with Nginx(tmp_path, '''server {
        listen 127.0.0.1:@PORT@;
        http2 on;
        return 200 "priority update accepted request";
    }''') as nginx:
        client = H2(nginx)
        try:
            update = frame(16, 0, 0, struct.pack("!I", 1) + value.encode())
            headers, body = client.request(before=update)
            assert (headers[":status"], body) == (
                "200", b"priority update accepted request"
            )
        finally:
            client.close()

    log = (tmp_path / "error.log").read_text()
    diagnostic = (
        "client sent PRIORITY_UPDATE frame with malformed value for stream 1"
    )
    assert (diagnostic in log) == malformed, log
