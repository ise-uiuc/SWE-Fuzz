"""Long-header connection tracking with zero-length identifiers and ALPN aliases."""
import pytest
from test_r1_wire import *
from test_r1_quic import protected, initial_secret, crypto, SCID, CCID, DCID
from test_r1_decryption import log13, CAS, SAS, SHS
from test_r1_reassembly import stream
from test_r1_reassembly import h3_handshake


@pytest.mark.parametrize('alpn', ['doq-draft-02','unknown'])
def test_initial_alpn_alias_selection(run_cli, tmp_path, alpn):
    ch = client_hello(ext(43,b'\2\3\4')+ext(16,vec(vec(alpn.encode(),1))),0x1301)
    cap = pcap(tmp_path/'alpn.pcap',[packet(protected(crypto(ch)+b'\0'*20),udp=True)])
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-2','-T','fields',
            '-e','quic.packet_number','-e','tls.handshake.extensions_alpn_str')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['0\t'+alpn]


@pytest.mark.parametrize('server_cid', [b'',SCID])
def test_initial_connection_with_empty_destination_id(run_cli, tmp_path, server_cid):
    frames = b'\1'+b'\0'*20
    cap = pcap(tmp_path/'empty-dcid.pcap',[
        packet(protected(frames,dcid=b'',secret=initial_secret(dcid=b'')),udp=True),
        packet(protected(frames,server=True,scid=server_cid,secret=initial_secret(server=True,dcid=b'')),True,True)])
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-2','-T','fields',
            '-e','quic.connection.number','-e','quic.dcid','-e','quic.scid','-e','quic.packet_number')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['0\t\t'+CCID.hex()+'\t0',
        '0\t'+CCID.hex()+'\t'+server_cid.hex()+'\t0']


@pytest.mark.parametrize('empty_dcid', [False,True])
def test_server_zero_rtt_packet_has_no_valid_decryption_context(run_cli, tmp_path, empty_dcid):
    frames = b'\1'+b'\0'*20
    cap = pcap(tmp_path/'server-0rtt.pcap',[
        packet(protected(frames),udp=True),
        packet(protected(frames,server=True),True,True),
        packet(protected(frames,server=True,kind='0rtt',secret=CAS,dcid=b'' if empty_dcid else CCID),True,True)])
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-2','-Y','frame.number == 3',
            '-T','fields','-e','quic.long.packet_type','-e','_ws.expert.message')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['1\t'+('' if empty_dcid else 'Unknown QUIC connection. Missing Initial Packet or migrated connection?,')+'Failed to decrypt packet number']


@pytest.mark.parametrize('cipher', [0x1304,0x1305])
@pytest.mark.parametrize('kind', ['handshake','short'])
def test_quic_ccm_cipher_requires_lengths_before_authentication(run_cli, tmp_path, cipher, kind):
    # QUIC's HP permits AES, but its PP path does not supply CCM lengths.
    ch = client_hello(ext(43,b'\2\3\4'),cipher)
    sh = server_hello(ext(43,u16(0x304)),cipher)
    cap = pcap(tmp_path/'ccm.pcap',[
        packet(protected(crypto(ch)+b'\0'*20),udp=True),
        packet(protected(crypto(sh)+b'\0'*20,server=True),True,True),
        packet(protected(b'\1'+b'\0'*20,kind=kind,secret=CAS if kind == 'short' else SHS,
                         server=kind == 'handshake',dcid=CCID if kind == 'handshake' else SCID),kind == 'handshake',True)])
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-o','tls.keylog_file:'+str(keys),
            '-2','-Y','frame.number == 3','-T','fields','-e','quic.packet_number','-e','_ws.expert.message')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['\tFailed to create decryption context: Decryption (authenticate) failed: Invalid state']


@pytest.mark.parametrize('alpn', ['doq-draft-02','roq-draft-01'])
def test_quic_application_alpn_aliases(run_cli, tmp_path, alpn):
    alpn_extension = ext(16,vec(vec(alpn.encode(),1)))
    ch = client_hello(ext(43,b'\2\3\4')+alpn_extension,0x1301)
    sh = server_hello(ext(43,u16(0x304)),0x1301)
    # DNS-over-QUIC contains a two-byte message length and a DNS question.
    dns = u16(0)+u16(0x100)+u16(1)+b'\0'*6+b'\7example\4test\0'+u16(1)+u16(1)
    payload = vec(dns) if alpn.startswith('doq-') else b'\xff'*32
    cap = pcap(tmp_path/'application-alpn.pcap',[
        packet(protected(crypto(ch)+b'\0'*20),udp=True),
        packet(protected(crypto(sh)+b'\0'*20,server=True),True,True),
        packet(protected(crypto(hs(8,vec(alpn_extension))+hs(20,b'v'*32)),server=True,kind='handshake',secret=SHS),True,True),
        packet(protected(stream(payload,fin=True)+b'\0'*20,kind='short',secret=CAS,dcid=SCID),udp=True)])
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-o','tls.keylog_file:'+str(keys),
            '-2','-Y','frame.number == 4','-T','fields','-e','quic.stream_data','-e','dns.qry.name')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == [payload.hex()+'\t'+('example.test' if alpn.startswith('doq-') else '')]


@pytest.mark.parametrize('fin', [False,True])
def test_http3_empty_stream_frame_fin_dispatch(run_cli, tmp_path, fin):
    cap = pcap(tmp_path/'empty-stream.pcap',h3_handshake()+[
        packet(protected(stream(b'',fin=fin)+b'\0'*20,kind='short',secret=CAS,dcid=SCID),udp=True)])
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-o','tls.keylog_file:'+str(keys),
            '-2','-Y','frame.number == 4','-T','fields',
            '-e','quic.stream.fin','-e','quic.stream.length','-e','quic.stream.stream_id')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == [str(fin)+'\t0\t0']
