import pytest
from test_r1_wire import *
from test_r1_quic import protected, crypto, V2, SCID, CCID
from test_r1_reassembly import h3_handshake
from test_r1_decryption import CAS, SAS, log13


def test_quic_compatible_version_negotiation(run_cli,tmp_path):
    ch=client_hello(ext(43,b'\x02\x03\x04'),0x1301)
    sh=server_hello(ext(43,u16(0x304)),0x1301)
    cap=pcap(tmp_path/'compatible.pcap',[packet(protected(crypto(ch)+b'\0'*20),udp=True),
        packet(protected(crypto(sh)+b'\0'*20,server=True,version=V2),True,True)])
    r=cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-2','-T','fields','-e','quic.version','-e','quic.packet_number','-e','tls.handshake.type')
    assert r.exit_code==0,r.stderr
    assert r.stdout.splitlines()==['0x00000001\t0\t1','0x6b3343cf\t0\t2']


def test_quic_stateless_reset_token_matches_unknown_cid(run_cli,tmp_path):
    packets=h3_handshake()
    # NEW_CONNECTION_ID associates the reset token with the server endpoint.
    frames=b'\x18\x01\0\x08newcid01'+b'r'*16+b'\0'*20
    packets.append(packet(protected(frames,server=True,kind='short',secret=SAS),True,True))
    packets.append(packet(b'\x40'+b'unknown-reset-packet'+b'r'*16,True,True))
    cap=pcap(tmp_path/'reset.pcap',packets)
    keys=tmp_path/'keys';keys.write_text(log13())
    r=cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-o','tls.keylog_file:'+str(keys),'-2','-T','fields',
        '-e','quic.stateless_reset_token')
    assert r.exit_code==0,r.stderr
    assert r.stdout.splitlines()==['','','','',('72'*16)]


def test_quic_short_header_detected_after_port_migration(run_cli,tmp_path):
    packets=h3_handshake()
    packets.append(packet(protected(b'\x01'+b'\0'*20,kind='short',secret=CAS,dcid=SCID),udp=True,sport=23456))
    cap=pcap(tmp_path/'migrated.pcap',packets)
    keys=tmp_path/'keys';keys.write_text(log13())
    r=cli(run_cli,'-r',cap,'--enable-heuristic','quic','-o','tls.keylog_file:'+str(keys),'-2','-T','fields',
        '-e','quic.packet_number','-e','udp.srcport')
    assert r.exit_code==0,r.stderr
    assert r.stdout.splitlines()==['0\t12345','0\t8443','0\t8443','0\t23456']
