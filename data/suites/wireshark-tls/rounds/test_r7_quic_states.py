"""QUIC connection state after unavailable secrets and malformed peer traffic."""
import pytest
from test_r1_wire import *
from test_r1_quic import protected, crypto, SCID, CCID, DCID
from test_r1_decryption import CAS, SAS, SHS, log13


@pytest.mark.parametrize('alpn',[b'\0',b'h',b'h3',b'd',b'do',b'doq',b'r',b'ro',b'roq'])
def test_incomplete_alpn_prefixes_keep_quic_packets_decodable(run_cli,tmp_path,alpn):
    extension = ext(16,vec(vec(alpn,1)))
    ch = client_hello(ext(43,b'\2\3\4')+extension,0x1301)
    sh = server_hello(ext(43,u16(0x304)),0x1301)
    packets = [packet(protected(crypto(ch)+b'\0'*20),udp=True),
        packet(protected(crypto(sh)+b'\0'*20,server=True),True,True),
        packet(protected(crypto(hs(8,vec(extension))+hs(20,b'v'*32)),server=True,kind='handshake',secret=SHS),True,True),
        packet(protected(b'\x01'+b'\0'*20,kind='short',secret=CAS,dcid=SCID),udp=True)]
    cap = pcap(tmp_path/'prefix.pcap',packets)
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-o','tls.keylog_file:'+str(keys),'-2',
        '-Y','frame.number == 4','-T','fields','-e','quic.packet_number','-e','_ws.expert.message')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.splitlines() == ['0\t']


@pytest.mark.parametrize('cipher,keys,message', [
    (0x1301,'', 'Secrets are not available'),
    (5,'legacy', 'Unsupported cipher algorithm'),
    (2,'legacy', 'Missing TLS handshake, unsupported ciphers or padding'),
])
@pytest.mark.parametrize('server',[False,True])
def test_short_header_cipher_failures_and_subsequent_packets(run_cli,tmp_path,cipher,keys,message,server):
    ch = client_hello(ext(43,b'\2\3\4'),cipher)
    sh = server_hello(ext(43,u16(0x304)),cipher)
    dcid = CCID if server else SCID
    opaque = b'\x41'+dcid+b'\0\0'+b'a'*32
    cap = pcap(tmp_path/'unavailable.pcap', [packet(protected(crypto(ch)+b'\0'*20),udp=True),
        packet(protected(crypto(sh)+b'\0'*20,server=True),True,True),
        packet(opaque,server,True),packet(opaque,server,True)])
    keyfile = tmp_path/'keys'
    keyfile.write_text(''.join(name+' '+CRANDOM.hex()+' '+('44'*20)+'\n' for name in
        ('CLIENT_TRAFFIC_SECRET_0','SERVER_TRAFFIC_SECRET_0')) if keys else '')
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-o','tls.keylog_file:'+str(keyfile),
        '-2','-Y','frame.number >= 3','-T','fields','-e','quic.connection.number','-e','_ws.expert.message')
    assert r.exit_code == 0,r.stderr
    expected = '0\tFailed to create decryption context: '+message
    assert r.stdout.splitlines() == [expected,expected if cipher==2 else '0\t']


def test_server_zero_rtt_with_zero_length_destination_id(run_cli,tmp_path):
    frames = b'\x01'+b'\0'*20
    packets = [packet(protected(frames,scid=b''),udp=True),
        packet(protected(frames,server=True,dcid=b'',scid=SCID),True,True),
        packet(protected(frames,kind='0rtt',server=True,dcid=b'',secret=SAS),True,True)]
    cap = pcap(tmp_path/'server-0rtt.pcap',packets)
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-2','-Y','frame.number == 3','-T','fields',
        '-e','quic.connection.number','-e','quic.packet_number','-e','_ws.expert.message')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.strip('\n') == '0\t\tFailed to decrypt packet number'


def test_short_header_key_phase_failure_preserves_original_keys(run_cli,tmp_path):
    ch = client_hello(ext(43,b'\2\3\4'),0x1301)
    sh = server_hello(ext(43,u16(0x304)),0x1301)
    frames = b'\x01'+b'\0'*20
    bad = protected(frames,kind='short',dcid=SCID,secret=label(CAS,'quic ku',32),hpsecret=CAS,phase=1,pn=1)
    bad = bad[:-1]+bytes([bad[-1]^1])
    packets = [packet(protected(crypto(ch)+b'\0'*20),udp=True),
        packet(protected(crypto(sh)+b'\0'*20,server=True),True,True),
        packet(protected(frames,kind='short',dcid=SCID,secret=CAS),udp=True),
        packet(bad,udp=True),packet(protected(frames,kind='short',dcid=SCID,secret=CAS,pn=2),udp=True)]
    cap = pcap(tmp_path/'phase.pcap',packets)
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-o','tls.keylog_file:'+str(keys),'-2',
        '-Y','frame.number >= 3','-T','fields','-e','quic.packet_number','-e','_ws.expert.message')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.splitlines() == ['0\t','\tFailed to create decryption context: Decryption (checktag) failed: Checksum error','2\t']
