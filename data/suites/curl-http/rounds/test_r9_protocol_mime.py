import base64
import hashlib

import pytest

from test_r1_http import cli, response, server


@pytest.mark.parametrize('frame,message', [
    (b'\x83\x00', '[WS] invalid opcode: 83'),
    (b'\x81\x80\x00\x00\x00\x00', '[WS] masked input frame'),
])
def test_websocket_bad_frame_in_upgrade_response(run_cli, frame, message):
    def upgrade(request):
        key = request['headers']['sec-websocket-key'][0]
        accept = base64.b64encode(hashlib.sha1(
            (key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest()).decode()
        return (f'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n'
                f'Connection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n'.encode() + frame)
    with server([upgrade]) as (url, requests):
        result = cli(run_cli, url.replace('http:', 'ws:'))
    assert (result.exit_code, result.stdout) == (56, '')
    assert message in result.stderr
    assert requests[0]['headers']['upgrade'] == ['websocket']
    assert requests[0]['headers']['sec-websocket-version'] == ['13']


@pytest.mark.parametrize('host,missing', [('service', 'service'), ('service.region', 'region')])
def test_sigv4_inferred_component_requires_following_dot(run_cli, host, missing):
    with server([], expect=False) as (proxy, requests):
        result = cli(run_cli, '--noproxy', '', '-x', proxy, '--aws-sigv4', 'aws:amz',
                     '-u', 'KEY:SECRET', 'http://' + host + '/')
    assert requests == []
    assert (result.exit_code, result.stdout, result.stderr) == (
        3, '', 'curl: (3) aws-sigv4: ' + missing + ' missing in parameters and hostname\n')


def test_multipart_generated_content_type_exceeds_format_limit(run_cli, tmp_path):
    config = tmp_path / 'curl.conf'
    config.write_text('header = "Content-Type: ' + 'x' * 7999985 + '"\n')
    with server([], expect=False) as (url, requests):
        result = cli(run_cli, '-K', str(config), '-F', 'field=value', url)
    assert requests == []
    assert (result.exit_code, result.stdout, result.stderr) == (27, '', 'curl: (27) Out of memory\n')


def test_multipart_missing_file_fails_before_http_request(run_cli, tmp_path):
    missing = tmp_path / 'missing'
    with server([], expect=False) as (url, requests):
        result = cli(run_cli, '-F', 'file=@' + str(missing), url)
    assert requests == []
    assert (result.exit_code, result.stdout, result.stderr) == (
        26, '', 'curl: (26) Failed to open/read local data from file/application\n')


def test_uppercase_chunk_hex_size_is_accepted(run_cli):
    raw = (b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n'
           b'A\r\n0123456789\r\n0\r\n\r\n')
    with server([raw]) as (url, requests):
        result = cli(run_cli, url)
    assert (result.exit_code, result.stdout, result.stderr) == (0, '0123456789', '')
    assert requests[0]['line'] == 'GET / HTTP/1.1'


def test_chunked_upload_file_truncated_before_continue(run_cli, tmp_path):
    from test_r1_state import peer, read_request

    source = tmp_path / 'upload'
    source.write_bytes(b'payload')

    def handler(conn, requests):
        with conn.makefile('rb') as stream:
            requests.append(read_request(stream))
            # curl has already obtained the file length, but Expect has
            # prevented it from reading any bytes. Truncate before releasing
            # the upload so the chunk encoder receives a real reader error.
            source.write_bytes(b'')
            conn.sendall(b'HTTP/1.1 100 Continue\r\n\r\n')
            requests[0]['body'] = stream.read()

    with peer(handler) as (url, requests):
        result = cli(run_cli, '-T', str(source), '-H', 'Transfer-Encoding: chunked',
                     '-H', 'Expect: 100-continue', '--expect100-timeout', '5', url)
    assert (result.exit_code, result.stdout) == (26, '')
    assert 'client read function EOF fail, only 0/7 of needed bytes read' in result.stderr
    assert requests[0]['headers']['transfer-encoding'] == ['chunked']
    assert requests[0]['body'] == b''
