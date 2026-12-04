import contextlib
import socket
import threading

import pytest

from test_r1_http import cli, response, server
from test_r1_state import read_request, read_body


@contextlib.contextmanager
def connections(handler):
    """Let a scripted peer handle several connections in sequence."""
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen(8)
    listener.settimeout(6)
    requests, errors = [], []
    def serve():
        try:
            handler(listener, requests)
        except Exception as exc:
            errors.append(exc)
    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{listener.getsockname()[1]}', requests
    finally:
        listener.close()
        thread.join(7)
        assert not thread.is_alive()
        assert errors == []


@pytest.mark.parametrize('head', [False, True])
def test_retry_connection_closed_after_reused_request(run_cli, head):
    first = b'HTTP/1.1 200 OK\r\nContent-Length: 0\r\nX-First: yes\r\n\r\n'
    final = response(b'', headers=['X-Last: yes'])
    def handler(listener, requests):
        conn, _ = listener.accept()
        conn.settimeout(5)
        with conn, conn.makefile('rb') as stream:
            requests.append(read_request(stream))
            conn.sendall(first)
            requests.append(read_request(stream))
            # Closing after receiving the reused request avoids a timing race
            # between curl's connection liveness check and this peer's close.
        conn, _ = listener.accept()
        conn.settimeout(5)
        with conn, conn.makefile('rb') as stream:
            requests.append(read_request(stream))
            conn.sendall(final)
    with connections(handler) as (url, requests):
        result = cli(run_cli, '-v', *(['-I'] if head else []), '-w', '|%{num_connects}',
                     url + '/first', url + '/retry')
    expected = '|1|1' if not head else first.decode().replace('\r\n', '\n') + '|1' + final.decode().replace('\r\n', '\n') + '|1'
    assert (result.exit_code, result.stdout) == (0, expected), result.stderr
    assert 'Connection died, retrying a fresh connect (retry count: 1)' in result.stderr
    method = 'HEAD' if head else 'GET'
    assert [r['line'] for r in requests] == [f'{method} /first HTTP/1.1',
                                           f'{method} /retry HTTP/1.1', f'{method} /retry HTTP/1.1']


@pytest.mark.parametrize('kind', ['file', 'stream', 'form'])
def test_early_redirect_aborts_pending_upload_and_replays(run_cli, tmp_path, kind):
    data = tmp_path / 'upload'
    data.write_bytes(b'x' * 3000)
    early = b'HTTP/1.1 307 Temporary Redirect\r\nLocation: /end\r\nContent-Length: 0\r\n\r\n'
    options = {'file': ['-T', str(data)], 'stream': ['-T', '-'],
               'form': ['-F', 'field=<' + str(data)]}[kind]
    with server([(early,), response()]) as (url, requests):
        result = cli(run_cli, '-v', '-L', '-H', 'Expect: 100-continue',
                     *options, url + '/start', stdin='x' * 3000)
    assert (result.exit_code, result.stdout) == (0, 'ok'), result.stderr
    assert ('close instead of sending unknown amount of more bytes' if kind == 'stream'
            else 'close instead of sending') in result.stderr
    assert requests[0]['body'] == b''
    method = 'POST' if kind == 'form' else 'PUT'
    assert requests[1]['line'] == f'{method} /end HTTP/1.1'
    if kind == 'form':
        boundary = requests[1]['headers']['content-type'][0].split('boundary=')[1].encode()
        assert requests[1]['body'] == (b'--' + boundary + b'\r\nContent-Disposition: form-data; name="field"\r\n\r\n'
            + data.read_bytes() + b'\r\n--' + boundary + b'--\r\n')
    else:
        assert requests[1]['body'] == data.read_bytes()


def test_417_after_sending_upload_data_rewinds_file(run_cli, tmp_path):
    data = tmp_path / 'upload'
    data.write_bytes(b'x' * (512 * 1024))
    def handler(listener, requests):
        conn, _ = listener.accept()
        conn.settimeout(5)
        with conn, conn.makefile('rb') as stream:
            request = read_request(stream)
            requests.append(request)
            conn.sendall(b'HTTP/1.1 100 Continue\r\n\r\n')
            request['body'] = stream.read(16384)
            conn.sendall(b'HTTP/1.1 417 Expectation Failed\r\nContent-Length: 0\r\n\r\n')
            # Drain already-buffered bytes until curl closes this connection.
            while stream.read(16384):
                pass
        conn, _ = listener.accept()
        conn.settimeout(5)
        with conn, conn.makefile('rb') as stream:
            request = read_request(stream)
            requests.append(request)
            conn.sendall(b'HTTP/1.1 100 Continue\r\n\r\n')
            read_body(stream, request)
            conn.sendall(response())
    with connections(handler) as (url, requests):
        result = cli(run_cli, '-v', '-H', 'Expect: 100-continue', '--limit-rate', '256k',
                     '-T', str(data), url)
    assert (result.exit_code, result.stdout) == (0, 'ok'), result.stderr
    assert 'Got HTTP failure 417 while sending data' in result.stderr
    assert requests[0]['body'] == b'x' * 16384
    assert requests[1]['body'] == data.read_bytes()
