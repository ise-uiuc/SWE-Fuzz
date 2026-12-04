import pytest
from test_r1_wire import *
from test_r1_decryption import SHS, SAS, CAS, log13
from test_r1_quic import protected, crypto, SCID
from test_r3_quic_crypto import cipher_packet


def psk_secret(psk, kind, transcript, digest='sha256'):
    n = hashlib.new(digest).digest_size
    zero = b'\0'*n
    empty = hashlib.new(digest,b'').digest()
    secret = hmac.new(zero,psk,digest).digest()
    if kind != 'c e traffic':
        secret = hmac.new(label(secret,'derived',n,digest,empty),zero,digest).digest()
    if kind in ('s ap traffic','c ap traffic'):
        secret = hmac.new(label(secret,'derived',n,digest,empty),zero,digest).digest()
    return label(secret,kind,n,digest,hashlib.new(digest,transcript).digest())


def test_tls13_psk_early_secret_without_keylog(run_cli,tmp_path):
    psk = b'\xab'*32
    ch = client_hello(ext(43,b'\x02\x03\x04')+ext(42,b'')+ext(45,b'\x01\0')+
        ext(41,vec(vec(b'identity')+u32(0))+vec(vec(b'\0'*32,1))),0x1301)
    secret = psk_secret(psk,'c e traffic',ch)
    app = b'GET /psk-early HTTP/1.1\r\nHost: example.test\r\n\r\n'
    cap = tcp_capture(tmp_path/'early.pcap',[(False,record(22,ch)),
        (False,tls13_record(secret,0,app)),(False,tls13_record(secret,1,app))])
    debug = tmp_path/'debug'
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.psk:'+psk.hex(),
        '-o','tls.debug_file:'+str(debug),'-2','-q','-z','follow,tls,ascii,0')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.count('GET /psk-early HTTP/1.1') == 2
    assert 'assuming PSK hash function is SHA256' in debug.read_text()


@pytest.mark.parametrize('digest,cipher',[('sha256',0x1301),('sha384',0x1302)])
def test_tls13_psk_server_application_secret(run_cli,tmp_path,digest,cipher):
    psk = b'\xab'*32
    n = hashlib.new(digest).digest_size
    ch = client_hello(ext(43,b'\x02\x03\x04')+ext(45,b'\x01\0')+
        ext(41,vec(vec(b'identity')+u32(0))+vec(vec(b'\0'*n,1))),cipher)
    sh = server_hello(ext(43,u16(0x304))+ext(41,u16(0)),cipher)
    finished = hs(8,b'\0\0')+hs(20,b'v'*n)
    shs = psk_secret(psk,'s hs traffic',ch+sh,digest)
    sas = psk_secret(psk,'s ap traffic',ch+sh+finished,digest)
    cap = tcp_capture(tmp_path/'server-secret.pcap',[(False,record(22,ch)),(True,record(22,sh)),
        (True,tls13_record(shs,0,finished,22,digest=digest)),
        (True,tls13_record(sas,0,b'HTTP/1.1 200 OK\r\nContent-Length: 6\r\n\r\npsk-ok',digest=digest))])
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.psk:'+psk.hex(),'-2','-z','follow,tls,ascii,0')
    assert r.exit_code == 0,r.stderr
    assert '\nHTTP/1.1 200 OK\nContent-Length: 6\n\npsk-ok' in r.stdout


@pytest.mark.parametrize('kind',['handshake','0rtt','short','no_server_hello'])
@pytest.mark.parametrize('client_secret',[False,True])
def test_quic_missing_secrets_and_handshake(run_cli,tmp_path,kind,client_secret):
    ch = client_hello(ext(43,b'\x02\x03\x04'),0x1301)
    sh = server_hello(ext(43,u16(0x304)),0x1301)
    messages = [packet(protected(crypto(ch)+b'\0'*20),udp=True)]
    if kind != 'no_server_hello':
        messages += [packet(protected(crypto(sh)+b'\0'*20,server=True),True,True)]
    actual_kind = 'short' if kind == 'no_server_hello' else kind
    for pn in (0,1):
        messages += [packet(protected(b'\x01'+b'\0'*20,kind=actual_kind,secret=CAS,pn=pn,dcid=SCID if actual_kind != '0rtt' else None),udp=True)]
    cap = pcap(tmp_path/'missing.pcap',messages)
    key = tmp_path/'keys';key.write_text('CLIENT_TRAFFIC_SECRET_0 '+CRANDOM.hex()+' '+CAS.hex()+'\n' if client_secret else '')
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-o','tls.keylog_file:'+str(key),'-2','-V')
    assert r.exit_code == 0,r.stderr
    expected = 'Missing TLS handshake, unsupported ciphers or padding' if kind == 'no_server_hello' else 'Secrets are not available'
    assert expected in r.stdout


@pytest.mark.parametrize('alpn',['h3-29','doq-02','roq-09'])
@pytest.mark.parametrize('multipath',[False,True])
def test_quic_alpn_aliases_and_multipath(run_cli,tmp_path,alpn,multipath):
    alpn_ext = ext(16,vec(vec(alpn.encode(),1)))
    tp = ext(57,qvar(0x0f739bbc1b666d05)+qvar(0)) if multipath else b''
    ch = client_hello(ext(43,b'\x02\x03\x04')+alpn_ext+tp,0x1301)
    sh = server_hello(ext(43,u16(0x304)),0x1301)
    messages = [packet(protected(crypto(ch)+b'\0'*20),udp=True),
        packet(protected(crypto(sh)+b'\0'*20,server=True),True,True),
        packet(protected(crypto(hs(8,vec(alpn_ext+tp))+hs(20,b'v'*32)),server=True,kind='handshake',secret=SHS),True,True),
        packet(protected(b'\x01'+b'\0'*20,kind='short',secret=CAS,dcid=SCID),udp=True)]
    cap = pcap(tmp_path/'aliases.pcap',messages)
    key = tmp_path/'keys';key.write_text(log13())
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-o','tls.keylog_file:'+str(key),'-2','-T','fields','-e','quic.packet_number','-e','tls.handshake.extensions_alpn_str')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.splitlines() == ['0\t'+alpn,'0\t','0\t'+alpn,'0\t']


def test_quic_aes256_zero_rtt(run_cli,tmp_path):
    secret = b'\x55'*48
    ch = client_hello(ext(43,b'\x02\x03\x04')+ext(42,b'')+ext(16,vec(b'\x04test')),0x1302)
    # 0-RTT uses Initial's destination CID and long-header type 01.
    frames = b'\x0b\0\x05early'+b'\0'*20
    from test_r1_quic import DCID, CCID
    hdr = b'\xd1'+u32(1)+vec(DCID,1)+vec(CCID,1)+qvar(2+len(frames)+16)
    offset = len(hdr);hdr += b'\0\0'
    data = bytearray(hdr+aes(label(secret,'quic key',32,'sha384'),frames,9,
        label(secret,'quic iv',12,'sha384'),hdr,16))
    mask = aes(label(secret,'quic hp',32,'sha384'),bytes(data[offset+4:offset+20]))
    data[0] ^= mask[0]&15
    data[offset] ^= mask[1];data[offset+1] ^= mask[2]
    cap = pcap(tmp_path/'early256.pcap',[packet(protected(crypto(ch)+b'\0'*20),udp=True),packet(bytes(data),udp=True)])
    key = tmp_path/'keys';key.write_text('CLIENT_EARLY_TRAFFIC_SECRET '+CRANDOM.hex()+' '+secret.hex()+'\n')
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-o','tls.keylog_file:'+str(key),'-2','-T','fields','-e','quic.packet_number','-e','quic.stream_data')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.splitlines() == ['0\t','0\t6561726c79']
