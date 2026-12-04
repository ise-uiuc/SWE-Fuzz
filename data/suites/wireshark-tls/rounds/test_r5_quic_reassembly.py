import pytest
from test_r1_wire import *
from test_r1_quic import protected, crypto, SCID
from test_r1_decryption import CAS, log13
from test_r1_reassembly import h3_handshake, stream
from test_r1_ech import ech_config, outer_hello
from test_r1_early_ech import HRR


@pytest.mark.parametrize('ranges', [
    [(0,1),(100,150),(50,100),(150,200),(1,50),(200,515)],
    [(0,1),(150,200),(100,150),(50,100),(1,50),(200,515)],
    [(0,1),(100,150),(100,160),(50,100),(1,50),(160,515)],
    [(0,1),(100,150),(100,160),(100,170),(1,100),(170,515)],
    [(0,1),(50,100),(100,160),(49,170),(1,49),(170,515)],
])
@pytest.mark.parametrize('same_packet', [False,True])
def test_http3_buffered_overlap_order_and_lengths(run_cli, tmp_path, ranges, same_packet):
    data = qvar(0)+qvar(512)+b'x'*512
    packets = h3_handshake()
    if same_packet:
        # Duplicate offsets in one datagram also compare equal frame numbers.
        chunks = [ranges[:1], ranges[1:4], ranges[4:]]
    else:
        chunks = [[entry] for entry in ranges]
    for pn, chunk in enumerate(chunks):
        frames = b''.join(stream(data[a:b],a) for a,b in chunk)
        packets.append(packet(protected(frames+b'\0'*20,kind='short',secret=CAS,dcid=SCID,pn=pn),udp=True))
    cap = pcap(tmp_path/'buffered.pcap', packets)
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,quic', '-o', 'tls.keylog_file:'+str(keys),
        '-o', 'quic.reassemble_stream_out_of_order:TRUE', '-2', '-T', 'fields',
        '-e', 'quic.stream.offset', '-e', 'quic.stream_data')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['\t']*3+[
        ','.join(str(a) for a,b in chunk)+'\t'+','.join(data[a:b].hex() for a,b in chunk) for chunk in chunks]


@pytest.mark.parametrize('retry', [False,True])
@pytest.mark.parametrize('accepted', [False,True])
def test_ech_confirmation_in_quic_crypto_stream(run_cli, tmp_path, retry, accepted):
    config, secret = ech_config(), b'\xaa'*32
    ie = ext(0,vec(b'\0'+vec(b'private.test')))+ext(43,b'\x02\x03\x04')+ext(0xfe0d,b'\1')
    inner = client_hello(ie,0x1301)
    ch = outer_hello(inner[4:],config,secret)
    se = ext(43,u16(0x304))+ext(51,u16(29) if retry else u16(29)+vec(b's'*32))
    if retry:
        sh0 = server_hello(se+ext(0xfe0d,b'\0'*8)+ext(44,vec(b'cookie')),0x1301,random=HRR)
        transcript = hs(254,hashlib.sha256(inner).digest())+sh0
    else:
        sh0 = server_hello(se,0x1301,random=SRANDOM[:24]+b'\0'*8)
        transcript = inner+sh0
    prk = hmac.new(b'\0'*32,CRANDOM,'sha256').digest()
    confirm = label(prk,'hrr ech accept confirmation' if retry else 'ech accept confirmation',8,
        context=hashlib.sha256(transcript).digest())
    confirm = confirm if accepted else b'\xff'*8
    sh = (server_hello(se+ext(0xfe0d,confirm)+ext(44,vec(b'cookie')),0x1301,random=HRR) if retry else
        server_hello(se,0x1301,random=SRANDOM[:24]+confirm))
    packets = [packet(protected(crypto(ch)+b'\0'*20),udp=True),
        packet(protected(crypto(sh)+b'\0'*20,server=True),True,True)]
    if retry:
        ch2 = outer_hello(inner[4:],config,secret,sequence=int(accepted))
        packets.append(packet(protected(crypto(ch2,len(ch))+b'\0'*20,pn=1),udp=True))
    cap = pcap(tmp_path/'quic-ech.pcap',packets)
    keys = tmp_path/'keys'
    keys.write_text('ECH_SECRET '+CRANDOM.hex()+' '+secret.hex()+'\nECH_CONFIG '+CRANDOM.hex()+' '+config.hex()+'\n')
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,quic', '-o', 'tls.keylog_file:'+str(keys), '-2', '-V')
    assert r.exit_code == 0, r.stderr
    expected = ('Calculated ECH Confirmation matches Server Random bytes, ECH was accepted' if accepted else
        'Calculated ECH Confirmation does not match Server Random bytes, ECH was rejected')
    assert expected in r.stdout
    assert 'Server Name: private.test' in r.stdout
