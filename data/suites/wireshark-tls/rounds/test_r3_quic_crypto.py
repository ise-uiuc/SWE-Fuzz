import pytest
from test_r1_wire import *
from test_r1_quic import protected, crypto, SCID, CCID, SALTS


def cipher_packet(frames, secret, cipher=0x1301, kind='short', server=False,
                  pn=0, pnlen=2, loss=None, phase=0, hpsecret=None):
    digest = 'sha384' if cipher == 0x1302 else 'sha256'
    keylen = 16 if cipher == 0x1301 else 32
    chacha = cipher == 0x1303
    dcid = CCID if server else SCID
    hdr = bytes([(0x40 | phase*4 | (pnlen-1) | (loss or 0)) if kind == 'short'
                 else 0xe0 | (pnlen-1)])
    hdr += dcid if kind == 'short' else u32(1)+vec(dcid,1)+vec(SCID if server else CCID,1)+qvar(pnlen+len(frames)+16)
    offset = len(hdr)
    hdr += (pn & ((1 << (8*pnlen))-1)).to_bytes(pnlen,'big')
    key = label(secret,'quic key',keylen,digest)
    iv = label(secret,'quic iv',12,digest)
    nonce = (int.from_bytes(iv,'big')^pn).to_bytes(12,'big')
    data = bytearray(hdr+aes(key,frames,10 if chacha else 9,nonce,hdr,16,316 if chacha else None))
    hp = label(hpsecret or secret,'quic hp',keylen,digest)
    sample = bytes(data[offset+4:offset+20])
    mask = aes(hp,b'\0'*5,4,sample,algorithm=316) if chacha else aes(hp,sample)
    data[0] ^= mask[0] & (0x0f if kind != 'short' else 0x07 if loss is not None else 0x1f)
    for i in range(pnlen):
        data[offset+i] ^= mask[i+1]
    return bytes(data)


@pytest.mark.parametrize('cipher',[0x1302,0x1303])
@pytest.mark.parametrize('pnlen',[1,3,4])
def test_quic_aes256_chacha_handshake_and_key_update(run_cli,tmp_path,cipher,pnlen):
    digest = 'sha384' if cipher == 0x1302 else 'sha256'
    n = hashlib.new(digest).digest_size
    shs, cas, sas = b'\x22'*n, b'\x33'*n, b'\x44'*n
    ch = client_hello(ext(43,b'\x02\x03\x04')+ext(16,vec(b'\x04test')),cipher)
    sh = server_hello(ext(43,u16(0x304)),cipher)
    packets = [packet(protected(crypto(ch)+b'\0'*20),udp=True),
        packet(protected(crypto(sh)+b'\0'*20,server=True),True,True),
        packet(cipher_packet(crypto(hs(8,vec(ext(16,vec(b'\x04test'))))+hs(20,b'v'*n)),shs,cipher,'handshake',True,pnlen=pnlen),True,True),
        packet(cipher_packet(b'\x0a\0\x05first'+b'\0'*20,cas,cipher,pnlen=pnlen),udp=True),
        packet(cipher_packet(b'\x0b\0\x05reply'+b'\0'*20,sas,cipher,server=True,pnlen=pnlen),True,True),
        packet(cipher_packet(b'\x0f\0\x05\x05later'+b'\0'*20,label(cas,'quic ku',n,digest),cipher,
            pn=1,pnlen=pnlen,phase=1,hpsecret=cas),udp=True)]
    cap = pcap(tmp_path/'ciphers.pcap',packets)
    key = tmp_path/'keys'
    key.write_text(''.join(name+' '+CRANDOM.hex()+' '+secret.hex()+'\n' for name,secret in [
        ('SERVER_HANDSHAKE_TRAFFIC_SECRET',shs),('CLIENT_TRAFFIC_SECRET_0',cas),('SERVER_TRAFFIC_SECRET_0',sas)]))
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-o','tls.keylog_file:'+str(key),'-2',
        '-T','fields','-e','quic.packet_number','-e','quic.stream_data')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.splitlines() == ['0\t','0\t','0\t','0\t6669727374','0\t7265706c79','1\t6c61746572']


@pytest.mark.parametrize('client_value,server_value',[(0,0),(0,1),(1,0),(1,1),(2,1)])
def test_quic_loss_bit_negotiation(run_cli,tmp_path,client_value,server_value):
    def tp(value):
        return ext(57,qvar(0x1057)+qvar(1)+qvar(value))
    ch = client_hello(ext(43,b'\x02\x03\x04')+tp(client_value),0x1301)
    sh = server_hello(ext(43,u16(0x304)),0x1301)
    secret = b'\x22'*32
    messages = [packet(protected(crypto(ch)+b'\0'*20),udp=True),
        packet(protected(crypto(sh)+b'\0'*20,server=True),True,True),
        packet(cipher_packet(crypto(hs(8,vec(tp(server_value)))+hs(20,b'v'*32)),secret,kind='handshake',server=True),True,True)]
    for server,value in [(False,client_value),(True,server_value)]:
        # Presence of the peer's parameter permits sending when our value is 1.
        messages.append(packet(cipher_packet(b'\x01'+b'\0'*20,b'\x44'*32 if server else b'\x33'*32,
            server=server,loss=0x18 if value==1 else None),server,True))
    cap = pcap(tmp_path/'loss.pcap',messages)
    key = tmp_path/'keys'
    key.write_text(''.join(name+' '+CRANDOM.hex()+' '+(byte*32).hex()+'\n' for name,byte in [
        ('SERVER_HANDSHAKE_TRAFFIC_SECRET',b'\x22'),('CLIENT_TRAFFIC_SECRET_0',b'\x33'),('SERVER_TRAFFIC_SECRET_0',b'\x44')]))
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-o','tls.keylog_file:'+str(key),'-2',
        '-T','fields','-e','quic.packet_number','-e','quic.q_bit','-e','quic.l_bit')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.splitlines() == ['0\t\t']*3 + [('0\tTrue\tTrue' if value==1 else '0\t\t') for value in (client_value,server_value)]


@pytest.mark.parametrize('version',[0xfaceb001,0xfaceb002,0xfaceb00e,0xfaceb00f,0xfaceb011,
    0xfaceb013,0xfaceb015,0xfaceb003,0xfaceb004])
def test_quic_facebook_version_aliases(run_cli,tmp_path,version):
    salt = 0xff000016 if version == 0xfaceb001 else 0xfaceb014 if version == 0xfaceb015 else 1 if version in (0xfaceb003,0xfaceb004) else 0xff000017
    SALTS[version] = SALTS[salt]
    cap = pcap(tmp_path/'aliases.pcap',[packet(protected(b'\x01'+b'\0'*20,version=version),udp=True)])
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-2','-T','fields','-e','quic.version','-e','quic.packet_number')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.strip() == f'0x{version:08x}\t0'


def test_quic_forced_version_negotiation(run_cli,tmp_path):
    cap = pcap(tmp_path/'forced.pcap',[packet(b'\xc0'+u32(0x1a2a3a4a)+vec(b'client01',1)+vec(b'server01',1)+b'\0'+qvar(16)+b'reserved payload',udp=True)])
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-V','-T','fields','-e','_ws.col.Info','-e','quic.version')
    assert r.exit_code == 0,r.stderr
    assert 'Forcing Version Negotiation' in r.stdout
    assert '0x1a2a3a4a' in r.stdout
