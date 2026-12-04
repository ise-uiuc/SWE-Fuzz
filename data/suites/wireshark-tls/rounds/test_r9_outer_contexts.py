"""Shared TLS/QUIC paths reached through outer authentication and PDU formats."""
import pytest
from test_r1_wire import *
from test_r1_decryption import SHS, CAS, SAS, log13
from test_r1_quic import protected, crypto, SCID, CCID


def upper_pdu(path, protocol, payload):
    tags = u16(12)+vec(protocol.encode()+b'\0')+b'\0'*4
    pcap(path,[tags+payload])
    data = path.read_bytes()
    path.write_bytes(data[:20]+struct.pack('<I',252)+data[24:])
    return path


def test_nts_exporter_without_outer_tls_session(run_cli, tmp_path):
    wire = u16(0x8001)+vec(u16(0))+u16(4)+vec(u16(15))+u16(5)+vec(b'cookie')+u16(0x8000)+vec(b'')
    cap = upper_pdu(tmp_path/'nts.pcap','nts-ke',wire)
    r = cli(run_cli, '-r', cap, '-o', 'nts-ke.extract_keys:TRUE', '-2',
        '-T', 'fields', '-e', 'nts-ke.type', '-e', 'nts-ke.cookie')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['1,4,5,0\t636f6f6b6965']


@pytest.mark.parametrize('eap_type', [13,21,25,55])
def test_eap_tls_hello_uses_authentication_endpoints(run_cli, tmp_path, eap_type):
    def eap_packet(data, server=False, identifier=1):
        eap = bytes([1 if server else 2,identifier])+u16(6+len(data))+bytes([eap_type,0])+data
        macs = bytes.fromhex('66778899aabb001122334455') if server else bytes.fromhex('00112233445566778899aabb')
        return macs+b'\x88\x8e'+b'\x02\0'+vec(eap)
    ch = record(22,client_hello(ext(0,vec(b'\0'+vec(b'eap.test')))))
    sh = record(22,server_hello()+hs(14,b''))
    cap = pcap(tmp_path/'eapol.pcap',[eap_packet(ch),eap_packet(sh,True,2)])
    r = cli(run_cli, '-r', cap, '-o', 'nameres.handshake_sni_addr_resolution:TRUE',
        '-o', 'nameres.use_external_name_resolver:FALSE', '-2', '-T', 'fields',
        '-e', 'eap.code', '-e', 'tls.handshake.type', '-e', 'tls.handshake.extensions_server_name')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['2\t1\teap.test','1\t2,14\t']


def test_quic_transport_parameters_in_tcp_tls_without_quic_context(run_cli, tmp_path):
    params = qvar(2)+qvar(16)+b'r'*16+qvar(0x2ab2)+qvar(0)
    params += qvar(0x0f739bbc1b666d04)+qvar(1)+qvar(1)
    params += qvar(0x0f739bbc1b666d07)+qvar(1)+qvar(2)
    cap = tcp_capture(tmp_path/'tcp-params.pcap',[
        (False,record(22,client_hello(ext(57,params))))])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'stateless_reset_token (len=16)' in r.stdout
    assert 'grease_quic_bit (len=0)' in r.stdout
    assert 'stateless_reset_token: '+('72'*16) in r.stdout


@pytest.mark.parametrize('server', [False,True])
@pytest.mark.parametrize('grease', [False,True])
def test_quic_server_grease_bit_parameter_and_short_headers(run_cli, tmp_path, server, grease):
    tp = ext(57,qvar(0x2ab2)+qvar(0)) if grease else b''
    ch = client_hello(ext(43,b'\2\3\4')+tp,0x1301)
    sh = server_hello(ext(43,u16(0x304)),0x1301)
    frames = b'\x01'+b'\0'*20
    secret, cid = (SAS,CCID) if server else (CAS,SCID)
    hdr = b'\x01'+cid+b'\0\0'
    wire = bytearray(hdr+aes(label(secret,'quic key',16),frames,9,label(secret,'quic iv',12),hdr,16))
    offset = 1+len(cid)
    mask = aes(label(secret,'quic hp',16),bytes(wire[offset+4:offset+20]))
    wire[0] ^= mask[0]&31
    wire[offset] ^= mask[1]; wire[offset+1] ^= mask[2]
    packets = [packet(protected(crypto(ch)+b'\0'*20),udp=True),
        packet(protected(crypto(sh)+b'\0'*20,server=True),True,True),
        packet(protected(crypto(hs(8,vec(tp))+hs(20,b'v'*32)),server=True,kind='handshake',secret=SHS),True,True),
        packet(bytes(wire),server,True)]
    cap = pcap(tmp_path/'grease.pcap',packets)
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,quic', '-o', 'tls.keylog_file:'+str(keys),
        '-2', '-Y', 'frame.number == 4', '-T', 'fields',
        '-e', 'quic.fixed_bit', '-e', 'quic.packet_number', '-e', '_ws.expert.message')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['False\t0\t']
