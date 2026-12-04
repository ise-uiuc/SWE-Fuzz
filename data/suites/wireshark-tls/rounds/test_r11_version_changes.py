"""Version changes retain old decoders when new key generation fails."""
import pytest
from test_r1_wire import *
from test_r1_reassembly import dtls_record, dhs
from test_r1_decryption import log13


def test_dtls13_change_cipher_spec_cannot_generate_legacy_keyring(run_cli, tmp_path):
    ch = u16(0xfefd)+CRANDOM+b'\0\0'+vec(u16(0x1301))+b'\1\0'+vec(ext(43,b'\2\xfe\xfc'))
    sh = server_hello(ext(43,u16(0xfefc)),0x1301,version=0xfefd)[4:]
    cap = pcap(tmp_path/'ccs.pcap',[packet(dtls_record(22,dhs(1,ch)),udp=True),
        packet(dtls_record(22,dhs(2,sh)),True,True),packet(dtls_record(20,b'\1'),udp=True)])
    keys = tmp_path/'keys'; keys.write_text(log13()+'CLIENT_RANDOM '+CRANDOM.hex()+' '+('99'*48)+'\n')
    debug = tmp_path/'debug'
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,dtls','-o','tls.keylog_file:'+str(keys),
            '-o','tls.debug_file:'+str(debug),'-2','-T','fields','-e','dtls.record.content_type')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['22','22','20']
    assert 'ssl_generate_keyring_material: detected TLS 1.3. Should not have been called!' in debug.read_text()


@pytest.mark.parametrize('cipher', [2,0x2f])
def test_tls13_renegotiation_rejects_retained_legacy_record_cipher(run_cli, tmp_path, cipher):
    cap = tcp_capture(tmp_path/'renegotiate.pcap',[
        (False,record(22,client_hello(cipher=cipher))),
        (True,record(22,server_hello(cipher=cipher))),
        (False,record(20,b'\1')),
        (True,record(22,server_hello(ext(43,u16(0x304)),cipher))),
        (False,record(23,b'\0'*48))])
    keys = tmp_path/'keys'; keys.write_text(log13()+'CLIENT_RANDOM '+CRANDOM.hex()+' '+('99'*48)+'\n')
    debug = tmp_path/'debug'
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),
            '-o','tls.debug_file:'+str(debug),'-2','-T','fields','-e','tls.record.content_type')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['22','22','20','22','']
    assert 'ssl_decrypt_record Invalid cipher suite for the protocol version!' in debug.read_text()
