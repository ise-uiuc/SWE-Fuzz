"""Less common TLS key exchanges and extension boundaries on the wire."""
import pytest
from test_r1_wire import *
from test_r1_decryption import SHS, log13


@pytest.mark.parametrize('cipher,server_body,client_body,expected', [
    (0x0031, b'illegal', vec(b'public'), 'Diffie-Hellman Client Params'),
    (0x0032, vec(b'p')+vec(b'g')+vec(b'ys')+u16(0x0402)+vec(b'sig'), vec(b'public'), 'Diffie-Hellman Server Params'),
    (0xc004, b'\3'+u16(23)+vec(b'point',1)+u16(0x0403)+vec(b'sig'), vec(b'public',1), 'EC Diffie-Hellman Server Params'),
    (0xc00e, b'\3'+u16(23)+vec(b'point',1)+u16(0x0401)+vec(b'sig'), vec(b'public',1), 'EC Diffie-Hellman Server Params'),
    (0xc01c, b'srp', b'srp', 'SRP_SHA ciphersuites (RFC 5054) are not implemented'),
    (0xc01b, b'srp', b'srp', 'SRP_SHA ciphersuites (RFC 5054) are not implemented'),
    (0xe013, u16(0x0708)+vec(b'signature'), vec(b'encrypted'), 'ECC-SM2-EXPORT Server Params'),
])
def test_additional_key_exchange_families(run_cli, tmp_path, cipher, server_body, client_body, expected):
    cap = tcp_capture(tmp_path/'kex.pcap', [
        (False, record(22, client_hello(cipher=cipher))),
        (True, record(22, server_hello(cipher=cipher)+hs(12,server_body)+hs(14,b''))),
        (False, record(22, hs(16,client_body)))])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert expected in r.stdout
    assert 'Handshake Protocol: Client Key Exchange' in r.stdout


@pytest.mark.parametrize('body,expected', [
    (b'', 'No more room for vector of length 1'),
    (b'\3ab', 'Vector length 3 is too large, truncating it to 2'),
    (b'\0', 'No more room for vector of length 3'),
    (b'\0'+vec(b'\0',3), 'No more room for vector of length 3'),
    (b'\0'+vec(u24(0),3), 'Vector length 0 is smaller than minimum 1'),
])
def test_certificate_missing_vectors(run_cli, tmp_path, body, expected):
    cap = tcp_capture(tmp_path/'cert.pcap', [
        (False,record(22,client_hello(cipher=0x1301))),
        (True,record(22,server_hello(ext(43,u16(0x304)),0x1301))),
        (True,tls13_record(SHS,0,hs(11,body),22))])
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.keylog_file:'+str(keys), '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert expected in r.stdout


@pytest.mark.parametrize('body,expected', [
    (u16(0x1301)+u16(29)+vec(b'key'), 'No more room for vector of length 2'),
    (u16(0x1301)+u16(29)+vec(b'key')+vec(b''), 'No more room for vector of length 2'),
    (u16(0x1301)+u16(29)+vec(b'key')+vec(b'')+vec(b''), 'Encrypted SNI Length: 0'),
    (u16(0x1301)+u16(29)+vec(b'key')+vec(b'digest')+u16(10)+b'x', 'Vector length 10 is too large, truncating it to 1'),
])
def test_esni_nested_vectors(run_cli, tmp_path, body, expected):
    cap = tcp_capture(tmp_path/'esni.pcap', [(False,record(22,client_hello(ext(0xffce,body))))])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert expected in r.stdout


def test_esni_nonce_in_encrypted_extensions(run_cli, tmp_path):
    nonce = bytes(range(16))
    cap = tcp_capture(tmp_path/'esni.pcap', [
        (False,record(22,client_hello(cipher=0x1301))),
        (True,record(22,server_hello(ext(43,u16(0x304)),0x1301))),
        (True,tls13_record(SHS,0,hs(8,vec(ext(0xffce,nonce))),22))])
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.keylog_file:'+str(keys), '-2',
        '-T', 'fields', '-e', 'tls.esni.nonce')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['', '', nonce.hex()]


@pytest.mark.parametrize('body,expected', [
    (b'\1\0\1x'+b'p'*16, 'Heartbeat Request'),
    (b'\2\0\1x'+b'p'*16, 'Heartbeat Response'),
    (b'\1\xff\xff'+b'p'*17, 'Invalid heartbeat payload length (65535)'),
    (b'\xff\0\0'+b'p'*16, 'Encrypted Heartbeat'),
])
def test_heartbeat_plaintext_heuristic(run_cli, tmp_path, body, expected):
    cap = tcp_capture(tmp_path/'heartbeat.pcap', [(False,record(22,client_hello())),
        (True,record(22,server_hello())), (True,record(24,body))])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert expected in r.stdout
