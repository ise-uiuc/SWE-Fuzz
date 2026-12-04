import os
import threading

import pytest

from test_r1_http import cli, response, server
from test_r1_state import peer, read_request


@pytest.mark.parametrize('status', ['HTTP/2garbage', 'HTTP/3x', 'HTTP/2 20 OK', 'HTTP/3 abc', 'HTTP/2 200!'])
def test_http_prefix_fallback_status_lines(run_cli, status):
    payload = status.encode() + b'\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok'
    with server([payload]) as (url, _):
        result = cli(run_cli, '-w', '|%{http_code}|%{http_version}', url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok|200|1', '')


@pytest.mark.parametrize('status', ['RTSP/1.0' + 'x' * 40 + ' 200 OK', 'RTSP/1.0 1000 OK', 'RTSP/1.0 -1 OK'])
def test_rtsp_invalid_status_fields(run_cli, status):
    payload = status.encode() + b'\r\nCSeq: 1\r\n\r\n'
    with server([payload]) as (url, _):
        result = cli(run_cli, url.replace('http:', 'rtsp:'))
    assert result.exit_code == 8
    assert result.stdout == ''
    assert 'Weird server reply' in result.stderr


def test_trailer_header_write_error_after_successful_body(run_cli, tmp_path):
    fifo = tmp_path / 'headers'
    os.mkfifo(fifo)
    closed = threading.Event()
    captured, errors = [], []
    headers = b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n'
    def consume_headers():
        try:
            with fifo.open('rb') as stream:
                captured.append(stream.read(len(headers)))
        except Exception as exc:
            errors.append(exc)
        finally:
            closed.set()
    consumer = threading.Thread(target=consume_headers, daemon=True)
    consumer.start()
    def handler(conn, requests):
        with conn.makefile('rb') as stream:
            requests.append(read_request(stream))
            conn.sendall(headers + b'3\r\nabc\r\n')
            assert closed.wait(5)
            conn.sendall(b'0\r\nX-Trailer: end\r\n\r\n')
    with peer(handler) as (url, _):
        result = cli(run_cli, '-D', fifo.name, url, cwd=tmp_path)
    consumer.join(5)
    assert not consumer.is_alive()
    assert errors == []
    assert captured == [headers]
    assert (result.exit_code, result.stdout) == (23, 'abc'), result.stderr
    assert 'curl: Failed writing headers to headers\n' in result.stderr


@pytest.mark.parametrize('trailer', [b'  X-Trailer: leading spaces', b'\tX-Trailer: leading tab'])
def test_leading_whitespace_in_chunk_trailers(run_cli, tmp_path, trailer):
    dump = tmp_path / 'headers'
    headers = b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n'
    with server([headers + b'3\r\nabc\r\n0\r\n' + trailer + b'\r\n\r\n']) as (url, _):
        result = cli(run_cli, '-D', str(dump), url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'abc', '')
    assert dump.read_bytes() == headers + trailer + b'\r\n'


def test_custom_cookie_header_suppresses_manual_cookie_option(run_cli):
    with server([response()]) as (url, requests):
        result = cli(run_cli, '-b', 'manual=ignored', '-H', 'Cookie: explicit=sent', url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, 'ok', '')
    assert requests[0]['headers']['cookie'] == ['explicit=sent']
