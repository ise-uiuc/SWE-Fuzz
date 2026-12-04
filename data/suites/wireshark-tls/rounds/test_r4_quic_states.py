import pytest
from test_r1_wire import *
from test_r1_quic import protected, crypto, SCID
from test_r1_reassembly import h3_handshake, stream
from test_r1_decryption import CAS, SAS, log13
from test_r3_quic_crypto import cipher_packet


@pytest.mark.parametrize('overlap',[False,True])
@pytest.mark.parametrize('twopass',[False,True])
def test_quic_crypto_retransmission_and_contiguous_overlap(run_cli,tmp_path,overlap,twopass):
    ch = client_hello(ext(43,b'\x02\x03\x04'),0x1301)
    extra = hs(0,b'')
    first = protected(crypto(ch)+b'\0'*20)
    offset = len(ch)-5 if overlap else 0
    second = protected(crypto(ch[offset:]+(extra if overlap else b''),offset)+b'\0'*20,pn=1)
    cap = pcap(tmp_path/'crypto-overlap.pcap',[packet(first,udp=True),packet(second,udp=True)])
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,quic',*(['-2'] if twopass else []),'-V')
    assert r.exit_code == 0,r.stderr
    assert ('This QUIC frame overlaps a previous frame in the stream' if overlap else
            'This QUIC frame has a reused stream offset (retransmission?)') in r.stdout
    assert 'Packet Number: 1' in r.stdout


@pytest.mark.parametrize('long_header',[False,True])
def test_quic_stateless_reset_invalid_header_form(run_cli,tmp_path,long_header):
    packets = h3_handshake()
    frames = b'\x18\x01\0\x08newcid01'+b'r'*16+b'\0'*20
    reset = (b'\xc0'+u32(1)+vec(b'unknown1',1)+b'\0\0'+qvar(30)+b'\0'*14+b'r'*16 if long_header
             else b'\x40unknown-reset-packet'+b'r'*16)
    packets += [packet(protected(frames,server=True,kind='short',secret=SAS),True,True),
                packet(reset,True,True)]
    cap = pcap(tmp_path/'reset.pcap',packets)
    keys = tmp_path/'keys';keys.write_text(log13())
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-o','tls.keylog_file:'+str(keys),'-2','-V')
    assert r.exit_code == 0,r.stderr
    assert 'Stateless Reset Token: '+(b'r'*16).hex() in r.stdout
    assert ('Stateless Reset packets must be formatted as with short header' in r.stdout) == long_header


@pytest.mark.parametrize('kind',['short','handshake'])
def test_quic_protected_packet_with_empty_ciphertext(run_cli,tmp_path,kind):
    from test_r1_decryption import SHS
    packets = h3_handshake()
    secret = SHS if kind=='handshake' else CAS
    packets.append(packet(cipher_packet(b'',secret,kind=kind,pnlen=4),udp=True))
    cap = pcap(tmp_path/'empty-ciphertext.pcap',packets)
    keys = tmp_path/'keys';keys.write_text(log13())
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-o','tls.keylog_file:'+str(keys),'-2','-V')
    assert r.exit_code == 0,r.stderr
    assert 'Decryption not possible, ciphertext is too short' in r.stdout


@pytest.mark.parametrize('order',[(0,1,2),(0,2,1),(2,0,1),(1,2,0)])
def test_quic_http3_reassembly_with_several_pdus(run_cli,tmp_path,order):
    # DATA lengths span two bytes so the first fragment only reveals the frame type.
    data = qvar(0)+qvar(80)+b'a'*80+qvar(0)+qvar(90)+b'b'*90+qvar(0)+qvar(4)+b'last'
    ranges = [(0,1),(1,40),(40,len(data))]
    packets = h3_handshake()
    for pn,index in enumerate(order):
        a,b = ranges[index]
        packets.append(packet(protected(stream(data[a:b],a)+b'\0'*20,
            kind='short',secret=CAS,dcid=SCID,pn=pn),udp=True))
    packets.append(packet(protected(stream(b'',len(data),fin=True)+b'\0'*20,
        kind='short',secret=CAS,dcid=SCID,pn=3),udp=True))
    cap = pcap(tmp_path/'several-pdus.pcap',packets)
    keys = tmp_path/'keys';keys.write_text(log13())
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-o','tls.keylog_file:'+str(keys),
        '-o','quic.reassemble_stream_out_of_order:TRUE','-2',
        '-T','fields','-e','quic.stream.offset','-e','http3.frame_type','-e','http3.data','-e','quic.stream_data')
    assert r.exit_code == 0,r.stderr
    assert [line.split('\t')[0] for line in r.stdout.splitlines()] == ['','','']+[str(ranges[i][0]) for i in order]+[str(len(data))]
    assert [line.split('\t')[-1] for line in r.stdout.splitlines()] == ['','','']+[data[slice(*ranges[i])].hex() for i in order]+['<MISSING>']
