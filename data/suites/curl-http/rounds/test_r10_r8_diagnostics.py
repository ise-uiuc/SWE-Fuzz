import pytest

from test_r1_caches import cache_rows, cookie_rows

from test_r1_http import cli, response, server, tls_context

def test_expectation_failure_reports_retry_before_upload__r10(run_cli):
    from test_r1_state import read_body, read_request
    from test_r2_upload_retry import connections

    early = response(b'', '417 Expectation Failed').replace(b'Connection: close\r\n', b'')
    def handler(listener, requests):
        conn, _ = listener.accept()
        conn.settimeout(5)
        with conn, conn.makefile('rb') as stream:
            requests.append(read_request(stream))
            conn.sendall(early)
            # A 417 received before curl starts waiting closes the connection;
            # a 417 during the wait can reuse it. Both paths retry the upload.
            if stream.peek(1):
                request = read_request(stream)
                requests.append(request)
                read_body(stream, request)
                conn.sendall(response())
                return
        conn, _ = listener.accept()
        conn.settimeout(5)
        with conn, conn.makefile('rb') as stream:
            request = read_request(stream)
            requests.append(request)
            read_body(stream, request)
            conn.sendall(response())
    with connections(handler) as (url, requests):
        result = cli(run_cli, '-v', '--expect100-timeout', '5',
                     '-T', '-', url, stdin='payload')
    assert (result.exit_code, result.stdout) == (0, 'ok')
    assert ('Got HTTP failure 417 while waiting for a 100' in result.stderr or
            'Got HTTP failure 417 while sending data' in result.stderr)
    assert [r['body'] for r in requests] == [b'', b'payload']
    assert [r['headers'].get('expect', []) for r in requests] == [['100-continue'], []]
