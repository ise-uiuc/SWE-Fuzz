"""Functional HTTP behavior exercised through a local nginx subprocess."""

import http.client
import signal

import pytest

from test_r1_http import Nginx


@pytest.mark.parametrize("status,body", [(200, b"ready"), (201, b"created"), (204, b"")])
def test_http_response_status_and_body(tmp_path, status, body):
    with Nginx(tmp_path, f'''server {{
        listen 127.0.0.1:@PORT@;
        default_type text/plain;
        return {status} "{body.decode()}";
    }}''') as nginx:
        actual, headers, payload = nginx.request()
        assert actual == status
        assert payload == body
        if status != 204:
            assert headers["content-length"] == str(len(body))


@pytest.mark.parametrize("http2", ["off", "on"])
def test_http1_service_with_http2_configuration(tmp_path, http2):
    with Nginx(tmp_path, f'''server {{
        listen 127.0.0.1:@PORT@;
        http2 {http2};
        return 200 "$server_protocol";
    }}''') as nginx:
        assert nginx.request()[::2] == (200, b"HTTP/1.1")


def test_keepalive_reuses_connection_and_expires(tmp_path):
    with Nginx(tmp_path, '''server {
        listen 127.0.0.1:@PORT@;
        keepalive_timeout 1s;
        keepalive_requests 10;
        return 200 "$connection:$connection_requests";
    }''') as nginx:
        client = http.client.HTTPConnection("127.0.0.1", nginx.port, timeout=5)
        try:
            client.request("GET", "/")
            first = client.getresponse()
            assert first.status == 200
            connection, sequence = first.read().split(b":")
            assert sequence == b"1"
            transport = client.sock
            assert transport is not None

            client.request("GET", "/again")
            second = client.getresponse()
            assert second.status == 200
            assert second.read() == connection + b":2"
            assert client.sock is transport

            # A read blocks until nginx closes the idle keepalive connection.
            transport.settimeout(5)
            assert transport.recv(1) == b""
        finally:
            client.close()


def test_graceful_shutdown_closes_idle_connection(tmp_path):
    with Nginx(tmp_path, '''server {
        listen 127.0.0.1:@PORT@;
        keepalive_timeout 30s;
        return 200 ready;
    }''') as nginx:
        with nginx.connect() as client:
            client.sendall(b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n")
            response = http.client.HTTPResponse(client)
            response.begin()
            assert response.status == 200
            assert response.read() == b"ready"
            response.close()
            nginx.proc.send_signal(signal.SIGQUIT)
            assert client.recv(1) == b""
            assert nginx.proc.wait(timeout=5) == 0
