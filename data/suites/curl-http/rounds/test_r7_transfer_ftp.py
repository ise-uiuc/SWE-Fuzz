import socket

import pytest

from test_r1_http import cli
from test_r1_state import peer


@pytest.mark.parametrize('upload,payload,size,code,message', [
    (False, b'abcde', 5, 0, ''),
    (False, b'ab', 5, 18, 'curl: (18) transfer closed with 3 bytes remaining to read\n'),
    (False, b'abcde', None, 0, ''),
    (True, b'payload', None, 0, ''),
])
def test_ftp_data_transfer_shares_transfer_loop(run_cli, tmp_path, upload, payload, size, code, message):
    commands, bodies = [], []

    def handler(conn, requests):
        with socket.socket() as listener, conn.makefile('rb') as stream:
            listener.bind(('127.0.0.1', 0))
            listener.listen(1)
            listener.settimeout(5)
            conn.sendall(b'220 Local FTP ready\r\n')
            while True:
                raw = stream.readline()
                if not raw:
                    break
                command = raw.decode().rstrip('\r\n')
                commands.append(command)
                verb = command.split(' ', 1)[0]
                if verb == 'USER':
                    conn.sendall(b'331 Password required\r\n')
                elif verb == 'PASS':
                    conn.sendall(b'230 Logged in\r\n')
                elif verb == 'PWD':
                    conn.sendall(b'257 "/"\r\n')
                elif verb == 'EPSV':
                    conn.sendall(f'229 Entering Extended Passive Mode (|||{listener.getsockname()[1]}|)\r\n'.encode())
                elif verb == 'TYPE':
                    conn.sendall(b'200 Type accepted\r\n')
                elif verb == 'SIZE':
                    conn.sendall(f'213 {size}\r\n'.encode() if size is not None else b'500 SIZE unavailable\r\n')
                elif verb in ('RETR', 'STOR'):
                    conn.sendall(b'150 Opening data connection\r\n')
                    data, _ = listener.accept()
                    data.settimeout(5)
                    with data:
                        if upload:
                            body = b''
                            while True:
                                chunk = data.recv(4096)
                                if not chunk:
                                    break
                                body += chunk
                            bodies.append(body)
                        else:
                            data.sendall(payload)
                    conn.sendall(b'226 Transfer complete\r\n')
                elif verb == 'QUIT':
                    conn.sendall(b'221 Goodbye\r\n')
                    break
                else:
                    raise AssertionError(command)

    source = tmp_path / 'payload'
    source.write_bytes(payload)
    with peer(handler) as (url, _):
        result = cli(run_cli, '-u', 'alice:secret', *(['-T', str(source)] if upload else []),
                     url.replace('http:', 'ftp:') + '/file')
    assert (result.exit_code, result.stdout, result.stderr) == (code, '' if upload else payload.decode(), message)
    assert commands[:3] == ['USER alice', 'PASS secret', 'PWD']
    assert 'EPSV' in commands
    assert 'TYPE I' in commands
    assert ('STOR' if upload else 'RETR') + ' file' in commands
    assert bodies == ([payload] if upload else [])
