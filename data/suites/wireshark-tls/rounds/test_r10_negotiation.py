"""Inconsistent TLS negotiations are still captures a user can dissect."""
import pytest
from test_r1_wire import *
from test_r1_decryption import log13


@pytest.mark.parametrize('version', [0x300, 0x301, 0x302, 0x303])
def test_early_decoder_rejects_legacy_server_version(run_cli, tmp_path, version):
    early = b'\x55'*32
    cap = tcp_capture(tmp_path/'downgrade.pcap', [
        (False, record(22, client_hello(ext(43,b'\2\3\4')+ext(42,b''), 0x1301))),
        (False, tls13_record(early, 0, b'GET /early HTTP/1.1\r\n\r\n')),
        (True, record(22, server_hello(cipher=0x2f, version=version), version)),
        (False, tls13_record(early, 1, b'late-data'))])
    keys = tmp_path/'keys'; keys.write_text(log13())
    debug = tmp_path/'debug'
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.keylog_file:'+str(keys),
            '-o', 'tls.debug_file:'+str(debug), '-2', '-T', 'fields', '-e', 'http.request.uri',
            '-e', 'tls.handshake.version')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['\t0x0303', '/early\t', f'\t0x{version:04x}', '\t']
    assert 'ssl_decrypt_record Invalid cipher suite for the protocol version!' in debug.read_text()


def test_tls13_server_hello_without_client_random(run_cli, tmp_path):
    cap = tcp_capture(tmp_path/'orphan.pcap', [
        (True, record(22, server_hello(ext(43,u16(0x304)), 0x1301))),
        (True, record(22, hs(20,b'v'*32)))])
    debug = tmp_path/'debug'
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.debug_file:'+str(debug),
            '-2', '-T', 'fields', '-e', 'tls.handshake.type')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['2', '20']
    assert 'tls13_load_secret missing Client Random' in debug.read_text()
