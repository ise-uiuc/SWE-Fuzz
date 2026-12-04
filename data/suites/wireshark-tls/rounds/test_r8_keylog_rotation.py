"""Stream a capture to tshark while a user replaces its configured key log."""
import select
import subprocess
import time
import pytest
from test_r1_wire import *
from test_r1_decryption import prf


@pytest.mark.parametrize('replacement', ['rename', 'remove', 'append'])
def test_keylog_changes_during_piped_capture(run_cli, tmp_path, replacement):
    master = b'\x99'*48
    app = b'GET /rotated-keylog HTTP/1.1\r\nHost: example.test\r\n\r\n'
    kb = prf(master, b'key expansion', SRANDOM+CRANDOM, 40)
    explicit = b'\x55'*8
    encrypted = explicit+aes(kb[:16], app, 9, kb[32:36]+explicit,
                             b'\0'*8+b'\x17\3\3'+u16(len(app)), 16)
    ch = record(22, client_hello(cipher=0x9c))
    sh = record(22, server_hello(cipher=0x9c))
    first = pcap(tmp_path/'first.pcap', [packet(ch), packet(sh, True)]).read_bytes()
    rest = pcap(tmp_path/'rest.pcap', [packet(record(20,b'\1')+record(23,encrypted), seq=1+len(ch))]).read_bytes()[24:]
    keys = tmp_path/'keys'; keys.write_text('# no secrets yet\n')
    contents = 'CLIENT_RANDOM '+CRANDOM.hex()+' '+master.hex()+'\n'
    debug = tmp_path/'debug'
    lib = Path(__file__).resolve().parents[4]/'.deps/env/lib'
    env = dict(os.environ, LD_LIBRARY_PATH=str(lib)+':'+os.environ.get('LD_LIBRARY_PATH',''))
    command = [str(run_cli.binary), '-r', '-', '-l', '-d', 'tcp.port==8443,tls',
        '-o', 'tls.keylog_file:'+str(keys), '-o', 'tls.debug_file:'+str(debug),
        '-T', 'fields', '-e', 'frame.number', '-e', 'http.request.uri']
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env) as proc:
        try:
            proc.stdin.write(first); proc.stdin.flush()
            prefix = b''
            deadline = time.monotonic()+20
            while prefix.count(b'\n') < 2:
                ready, _, _ = select.select([proc.stdout], [], [], max(0, deadline-time.monotonic()))
                assert ready, 'tshark did not flush the first two decoded packets'
                chunk = os.read(proc.stdout.fileno(), 4096)
                assert chunk, 'tshark exited before accepting the remaining capture'
                prefix += chunk
            assert prefix == b'1\t\n2\t\n'
            if replacement == 'rename':
                new = tmp_path/'new'; new.write_text(contents); new.replace(keys)
            elif replacement == 'remove':
                keys.unlink()
            else:
                with keys.open('a') as keyfile:
                    keyfile.write(contents)
            stdout, stderr = proc.communicate(input=rest, timeout=20)
            assert proc.returncode == 0, stderr.decode()
            assert stdout == (b'3\t\n' if replacement == 'remove' else b'3\t/rotated-keylog\n')
            log = debug.read_text()
            if replacement == 'append':
                assert 'matched client_random' in log
            else:
                assert 'ssl_load_keyfile file got deleted, trying to re-open' in log
                assert ('ssl_load_keyfile failed to open SSL keylog' in log) == (replacement == 'remove')
        finally:
            if proc.poll() is None:
                proc.kill(); proc.wait()
