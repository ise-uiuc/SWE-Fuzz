import pytest
from test_r1_wire import *
from test_r1_decryption import CHS,SHS,CAS,SAS,log13

DCID=bytes.fromhex('8394c8f03e515708')
CCID=b'client01'
SCID=b'server01'
V2=0x6b3343cf
SALTS={1:'38762cf7f55934b34d179ae6a4c80cadccbb7f0a',V2:'0dede3def700a6db819381be6e269dcbf9bd2ed9',
    0xff00001d:'afbfec289993d24c9e9786f19c6111e04390a899',0xff000017:'c3eef712c72ebb5a11a7d2432bb46365bef9f502',
    0xff000016:'7fbcdb0e7c66bbe9193a96cd21519ebd7a02644a',0x51303530:'504574efd066fe2f9d945cfcdbd3a7f0d3b56b45',
    0x54303530:'7ff579e5acd072915580304c43a2367c60488310',0x54303531:'7a4edef4e7ccee5fa4506c19124fc8ccda6e033d',
    0xfaceb014:'ca6b74a5ce82fc04436bf2ea75e78c56c8c08d24'}


def initial_secret(version=1,server=False,dcid=DCID):
    secret=hmac.new(bytes.fromhex(SALTS[version]),dcid,'sha256').digest()
    return label(secret,'server in' if server else 'client in',32)


def protected(frames,pn=0,server=False,version=1,kind='initial',secret=None,dcid=None,scid=None,pnlen=2,token=b'',phase=0,hpsecret=None):
    dcid=dcid if dcid is not None else CCID if server else DCID
    scid=scid if scid is not None else SCID if server else CCID
    if kind=='short':
        hdr=bytes([0x40|phase*4|(pnlen-1)])+dcid
    else:
        typ={'initial':1,'0rtt':2,'handshake':3}[kind] if version==V2 else {'initial':0,'0rtt':1,'handshake':2}[kind]
        hdr=bytes([0xc0|(typ<<4)|(pnlen-1)])+u32(version)+vec(dcid,1)+vec(scid,1)
        if kind=='initial':
            hdr+=qvar(len(token))+token
        hdr+=qvar(pnlen+len(frames)+16)
    offset=len(hdr)
    hdr+=pn.to_bytes(pnlen,'big')
    secret=secret or initial_secret(version,server)
    prefix='quicv2 ' if version==V2 else 'quic '
    key=label(secret,prefix+'key',16)
    iv=label(secret,prefix+'iv',12)
    nonce=(int.from_bytes(iv,'big')^pn).to_bytes(12,'big')
    data=bytearray(hdr+aes(key,frames,9,nonce,hdr,16))
    hp=label(hpsecret or secret,prefix+'hp',16)
    mask=aes(hp,bytes(data[offset+4:offset+20]))
    data[0]^=mask[0]&(0x1f if kind=='short' else 0x0f)
    for i in range(pnlen):
        data[offset+i]^=mask[i+1]
    return bytes(data)


def crypto(data,offset=0):
    return b'\x06'+qvar(offset)+qvar(len(data))+data


def transport_params():
    params=[(0,DCID),(1,qvar(30)),(2,b'r'*16),(3,qvar(1200)),(4,qvar(65536)),(5,qvar(8192)),(6,qvar(8192)),(7,qvar(4096)),
      (8,qvar(10)),(9,qvar(10)),(10,qvar(3)),(11,qvar(25)),(12,b''),(14,qvar(4)),(15,CCID),(16,SCID),
      (17,u32(1)+u32(V2)),(32,qvar(1200)),(0x1000,b'\x02\x01'),(0x2ab2,b''),(0x7157,b'\x03'),
      (0x7158,b'\x03'),(0xde1a,b'\x01'),(0xff03de1a,b'\x01'),(0xff04de1a,b'\x01'),(0xff04de1b,b'\x01'),
      (0x9f81a176,b'\x01'),(0x3129,b'pytest'),(0x312b,b''),(0x4752,u32(1)),(0x3127,u32(5)),(0x312a,b''),
      (0x4751,b'\0'*8),(0x3128,b'ABCDE123'),(0xff00,b'\x01'),(0xff73db,u32(1)+u32(V2)),(0xface,b'unknown')]
    return b''.join(qvar(k)+qvar(len(v))+v for k,v in params)


def all_frames():
    frames=[(0,b'\0\0'),(1,b''),(2,b'\x05\0\x01\x01\0\x01'),(3,b'\x05\0\0\x01\x01\x02\x03'),
      (4,b'\0\x01\x05'),(5,b'\0\x01'),(7,b'\x03tok'),(10,b'\0\x05hello'),(15,b'\0\x05\x05world'),
      (16,qvar(65536)),(17,b'\0'+qvar(1024)),(18,b'\x0a'),(19,b'\x0a'),(20,qvar(65536)),(21,b'\0'+qvar(1024)),
      (22,b'\x0a'),(23,b'\x0a'),(24,b'\x01\0\x08newcid01'+b'r'*16),(25,b'\x01'),(26,b'12345678'),(27,b'12345678'),
      (28,qvar(0x128)+b'\x06\x03bye'),(29,qvar(0x4000)+b'\x03bye'),(30,b''),(31,b''),(49,b'\x03udp'),
      (0xac,b''),(0xaf,b'\x01\x02\x03\x04'),(0x2f5,qvar(1234)),(0x9f81a6,b'\x01\x7f\0\0\x01'+u16(443)),
      (0x9f81a7,b'\x01'+b'\0'*15+b'\x01'+u16(443)),(0x15228c00,b'\0\x05\0\0\x01'),
      (0x15228c01,b'\0\x05\0\0\x01\x01\x02\x03'),(0x15228c05,b'\0\x01'),(0x15228c06,b'\0\x01\x02'),
      (0x15228c07,b'\0\x01'),(0x15228c08,b'\0\x01'),(0x15228c09,b'\0\x02\0\x08newcid02'+b's'*16),
      (0x15228c0a,b'\0\x01'),(0x15228c0b,b'\x02'),(0x15228c0c,b'\x02'),(0x15228c0d,b'\x02'),(0x15228c0e,b'\0\x01')]
    return b''.join(qvar(k)+v for k,v in frames)


@pytest.mark.parametrize('version',list(SALTS))
def test_quic_initial_decryption_versions(run_cli,tmp_path,version):
    hello=client_hello(ext(43,b'\x02\x03\x04')+ext(57,transport_params()),0x1301)
    cap=pcap(tmp_path/'initial.pcap',[packet(protected(crypto(hello)+b'\x01'+b'\0'*30,version=version),udp=True)])
    r=cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-2','-V','-x')
    assert r.exit_code==0,r.stderr
    if version not in (0x51303530,0x54303530,0x54303531):
        assert 'Handshake Protocol: Client Hello' in r.stdout
        assert 'Google UserAgent: pytest' in r.stdout
    else:
        assert 'Decrypted QUIC' in r.stdout
    r=cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-T','fields','-e','quic.packet_number')
    assert r.exit_code==0,r.stderr
    assert r.stdout.strip()=='0'


@pytest.mark.parametrize('version',[1,V2])
def test_quic_handshake_short_stream_frames_and_follow(run_cli,tmp_path,version):
    hello=client_hello(ext(43,b'\x02\x03\x04')+ext(16,vec(b'\x04test')),0x1301)
    sh=server_hello(ext(43,u16(0x304)),0x1301)
    packets=[packet(protected(crypto(hello)+b'\0'*20,version=version),udp=True),
        packet(protected(crypto(sh)+b'\0'*20,server=True,version=version),True,True),
        packet(protected(crypto(hs(8,vec(ext(16,vec(b'\x04test'))))+hs(20,b'v'*32)),server=True,version=version,kind='handshake',secret=SHS),True,True),
        packet(protected(crypto(hs(20,b'v'*32))+b'\0'*20,version=version,kind='handshake',secret=CHS,dcid=SCID),udp=True),
        packet(protected(all_frames()+b'\0'*20,version=version,kind='short',secret=CAS,dcid=SCID),udp=True),
        packet(protected(b'\x0b\0\x05reply'+b'\0'*20,server=True,version=version,kind='short',secret=SAS),True,True),
        packet(protected(b'\x01'+b'\0'*20,pn=1,version=version,kind='short',secret=label(CAS,'quicv2 ku' if version==V2 else 'quic ku',32),hpsecret=CAS,phase=1,dcid=SCID),udp=True)]
    cap=pcap(tmp_path/'quic.pcap',packets)
    keys=tmp_path/'keys.log';keys.write_text(log13())
    r=cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-o','tls.keylog_file:'+str(keys),'-2','-V','-z','follow,quic,ascii,0,0')
    assert r.exit_code==0,r.stderr
    assert '\nhello\n5\nworld\n' in r.stdout
    assert 'reply' in r.stdout
    assert 'Follow: quic,ascii' in r.stdout
    assert 'IPv4=127.0.0.1 PORT=443' in r.stdout


@pytest.mark.parametrize('version',[1,V2,0xff00001d,0xff00001b,0xff000017])
@pytest.mark.parametrize('valid',[True,False])
def test_quic_retry_integrity_and_new_initial(run_cli,tmp_path,version,valid):
    if version not in SALTS:
        salt_version=0xff000017
        SALTS[version]=SALTS[salt_version]
    retry=bytes([0xc0 if version==V2 else 0xf0])+u32(version)+vec(CCID,1)+vec(SCID,1)+b'retry-token'
    if version==0xff000017:
        retry=retry[:23]+vec(DCID,1)+retry[23:]
    else:
        if version==1:
            k,n='be0c690b9f66575a1d766b54e368c84e','461599d35d632bf2239825bb'
        elif version==V2:
            k,n='8fb4b01b56ac48e260fbcbcead7ccc92','d86969bc2d7c6d9990efb04a'
        elif version==0xff00001d:
            k,n='ccce187ed09a09d05728155a6cb96be1','e54930f97f2136f0530a8c1c'
        else:
            k,n='4d32ecdb2a2133c841e4043df27d4430','4d1611d05513a552c587d575'
        tag=aes(bytes.fromhex(k),b'',9,bytes.fromhex(n),vec(DCID,1)+retry,16)
        retry+=tag if valid else b'\0'*16
    cap=pcap(tmp_path/'retry.pcap',[packet(protected(b'\x01'+b'\0'*20,version=version),udp=True),packet(retry,True,True),
        packet(protected(b'\x01'+b'\0'*20,pn=1,version=version,dcid=SCID,secret=initial_secret(version,False,SCID),token=b'retry-token'),udp=True)])
    r=cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-2','-V')
    assert r.exit_code==0,r.stderr
    assert 'Retry Token: 72657472792d746f6b656e' in r.stdout
    if version!=0xff000017 and valid:
        assert '[verified]' in r.stdout
    elif version!=0xff000017:
        assert 'Retry Integrity Tag verification failure' in r.stdout


def test_quic_negotiation_unknown_versions_and_missing_connection(run_cli,tmp_path):
    vn=b'\xc0'+u32(0)+vec(DCID,1)+vec(CCID,1)+u32(1)+u32(V2)+u32(0x0a0a0a0a)
    unknown=b'\xc0'+u32(0x12345678)+vec(DCID,1)+vec(CCID,1)+b'\0'*32
    retry=b'\xf0'+u32(1)+vec(CCID,1)+vec(SCID,1)+b'token'+b'\0'*16
    cap=pcap(tmp_path/'versions.pcap',[packet(vn,udp=True),packet(unknown,udp=True,sport=12346),packet(retry,True,True,sport=12347),packet(b'\x40'+DCID+b'\0'*32,udp=True,sport=12348)])
    r=cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-V','-x')
    assert r.exit_code==0,r.stderr
    assert 'Version Negotiation' in r.stdout
    assert 'Retry Integrity Tag: 00000000000000000000000000000000' in r.stdout
    assert 'Unknown QUIC connection' in r.stdout


@pytest.mark.parametrize('reassemble',[True,False])
def test_quic_crypto_out_of_order_overlap_and_retransmission(run_cli,tmp_path,reassemble):
    hello=client_hello(ext(43,b'\x02\x03\x04')+ext(0,vec(b'\0'+vec(b'example.test'))),0x1301)
    ranges=[(0,hello[:2]),(20,hello[20:40]),(2,hello[2:20]),(40,hello[40:]),(0,hello),(50,hello[50:])]
    cap=pcap(tmp_path/'crypto.pcap',[packet(protected(crypto(data,off)+b'\0'*20,pn=i),udp=True) for i,(off,data) in enumerate(ranges)])
    r=cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-o','quic.reassemble_crypto_out_of_order:'+str(reassemble).upper(),'-2','-V')
    assert r.exit_code==0,r.stderr
    if reassemble:
        assert 'Server Name: example.test' in r.stdout
        assert 'This QUIC frame has a reused stream offset (retransmission?)' in r.stdout
    else:
        assert 'Handshake Protocol: Client Hello (fragment)' in r.stdout


@pytest.mark.parametrize('case',['cid_zero','cid_long','unknown','datagram','stream_implicit','stream_empty','stream_huge','close_unknown','bad_tag','token_server','coalesced'])
def test_quic_frame_and_packet_edges(run_cli,tmp_path,case):
    frames={
      'cid_zero':b'\x18\x01\0\0'+b'r'*16,
      'cid_long':b'\x18\x01\0\x15'+b'c'*21+b'r'*16,
      'unknown':qvar(0x1234), 'datagram':b'\x30datagram',
      'stream_implicit':b'\x08\x01payload','stream_empty':b'\x0b\x02\0',
      'stream_huge':b'\x0e'+qvar(1<<40)+qvar(1<<40)+b'\x03abc',
      'close_unknown':b'\x1c'+qvar(0x1ff)+b'\0\0',
      'bad_tag':b'\x01','token_server':b'\x01','coalesced':b'\x01'}[case]
    data=protected(frames+b'\0'*20)
    if case=='bad_tag':
        data=data[:-1]+bytes([data[-1]^1])
    if case=='coalesced':
        data+=protected(b'\x01'+b'\0'*20,pn=1)+b'\0'*20
    packets=[packet(data,udp=True)]
    if case=='token_server':
        packets.append(packet(protected(b'\x01'+b'\0'*20,server=True,token=b'token'),True,True))
    cap=pcap(tmp_path/'edges.pcap',packets)
    r=cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-2','-V','-x')
    assert r.exit_code==0,r.stderr
    messages={'cid_zero':'Connection ID Length must be between 1 and 20 bytes','cid_long':'Connection ID Length must be between 1 and 20 bytes',
      'unknown':'Unknown Frame Type 0x1234','datagram':'Datagram: 646174616772616d',
      'stream_implicit':'Stream ID: 1','stream_empty':'Stream ID: 2','stream_huge':'Stream ID: 1099511627776',
      'close_unknown':'Error code: CRYPTO_ERROR','bad_tag':'Decryption (checktag) failed',
      'token_server':'Initial packets sent by the server must set the Token Length field to 0','coalesced':'[Packet Number: 1]'}
    assert messages[case] in r.stdout
