"""Shared TLS utilities reached from DTLS and authenticated TLS records."""
import pytest
from test_r1_wire import *
from test_r1_reassembly import dtls_record, dhs
from test_r1_decryption import SHS, log13


def test_dtls_ech_outer_without_tls_key_map(run_cli, tmp_path):
    ech = b'\0'+u16(1)+u16(1)+b'\7'+vec(b'k'*32)+vec(b'p'*16)
    extensions = ext(0xfe0d, ech)
    body = u16(0xfefd)+CRANDOM+b'\0\0'+vec(u16(0x2f))+b'\1\0'+vec(extensions)
    cap = pcap(tmp_path/'dtls-ech.pcap', [packet(dtls_record(22,dhs(1,body)),udp=True)])
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,dtls', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Extension: encrypted_client_hello (len=58)' in r.stdout
    assert 'Config Id: 7' in r.stdout
    assert 'Payload length: 16' in r.stdout


@pytest.mark.parametrize('kind,name', [(5,'End of Early Data'), (23,'Supplemental Data')])
def test_authenticated_server_handshake_dispatch(run_cli, tmp_path, kind, name):
    cap = tcp_capture(tmp_path/'server-handshake.pcap', [
        (False,record(22,client_hello(cipher=0x1301))),
        (True,record(22,server_hello(ext(43,u16(0x304)),0x1301))),
        (True,tls13_record(SHS,0,hs(kind,b''),22))])
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.keylog_file:'+str(keys),
            '-2', '-Y', 'frame.number == 3', '-T', 'fields', '-e', 'tls.handshake.type', '-e', '_ws.col.Info')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == [str(kind)+'\t'+name]
