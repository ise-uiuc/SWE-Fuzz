"""Negotiated cipher suites whose cipher or record-number protection is absent."""
import pytest
from test_r1_wire import *
from test_r1_reassembly import dhs, dtls_record
from test_r1_decryption import log13


@pytest.mark.parametrize('cipher', [0xe009, 0xe00a])
def test_sm1_cipher_cannot_generate_tls_record_keys(run_cli, tmp_path, cipher):
    cap = tcp_capture(tmp_path/'sm1.pcap', [
        (False, record(22,client_hello(cipher=cipher))),
        (True, record(22,server_hello(cipher=cipher))),
        (False, record(20,b'\1')+record(23,b'\0'*48))])
    keys = tmp_path/'keys'; keys.write_text('CLIENT_RANDOM '+CRANDOM.hex()+' '+('99'*48)+'\n')
    debug = tmp_path/'debug'
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.keylog_file:'+str(keys),
            '-o', 'tls.debug_file:'+str(debug), '-2', '-T', 'fields',
            '-e', 'tls.handshake.ciphersuite', '-e', 'tls.record.content_type')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == [f'0x{cipher:04x}\t22', f'0x{cipher:04x}\t22', '\t20,23']
    assert "ssl_generate_keyring_material can't find cipher SM1" in debug.read_text()


def test_dtls13_sm4_sequence_number_protection_is_unsupported(run_cli, tmp_path):
    ch = u16(0xfefd)+CRANDOM+b'\0\0'+vec(u16(0xc6))+b'\1\0'+vec(ext(43,b'\2\xfe\xfc'))
    sh = server_hello(ext(43,u16(0xfefc)),0xc6,version=0xfefd)[4:]
    cap = pcap(tmp_path/'sm4.pcap', [packet(dtls_record(22,dhs(1,ch)),udp=True),
        packet(dtls_record(22,dhs(2,sh)),True,True),
        packet(b'\x2e\0\0'+vec(b'\0'*32),True,True)])
    keys = tmp_path/'keys'; keys.write_text(log13())
    debug = tmp_path/'debug'
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,dtls', '-o', 'tls.keylog_file:'+str(keys),
            '-o', 'tls.debug_file:'+str(debug), '-2', '-T', 'fields',
            '-e', 'dtls.handshake.ciphersuite', '-e', 'dtls.handshake.type')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['0x00c6\t1', '0x00c6\t2', '\t']
    assert 'not supported encryption algorithm for DTLSv1.3' in debug.read_text()
    assert "tls13_generate_keys can't init server decoder" in debug.read_text()


def test_tls13_psk_negotiation_without_a_transcript_hash_algorithm(run_cli, tmp_path):
    cap = tcp_capture(tmp_path/'psk.pcap', [
        (False,record(22,client_hello(ext(43,b'\2\3\4'),0xc09c))),
        (True,record(22,server_hello(ext(43,u16(0x304))+ext(41,u16(0)),0xc09c)))])
    debug = tmp_path/'debug'
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.psk:'+('ab'*32),
            '-o', 'tls.debug_file:'+str(debug), '-2', '-T', 'fields', '-e', 'tls.handshake.type')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['1','2']
    assert "tls13_load_secret_from_psk can't find hash function Not Applicable" in debug.read_text()
