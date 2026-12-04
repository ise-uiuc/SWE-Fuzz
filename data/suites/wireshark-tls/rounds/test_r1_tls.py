import pytest
from test_r1_wire import *


def extensions():
    return [(0,vec(b'\0'+vec(b'example.test'))),(1,b'\x02'),(3,vec(b'\0\x01'+b'a'*20+b'\x03'+b'b'*20+b'\xff')),
        (5,b'\x01\0\0\0\0'),(9,b'\x01\x00'),(10,vec(u16(0x0a0a)+u16(29)+u16(23))),
        (11,b'\x02\x00\x01'),(12,b'\x04user'),(13,vec(u16(0x0804)+u16(0x0403)+u16(0x0a0a)+u16(0xffff))),
        (15,b'\x01'),(16,vec(b'\x02h2\x08http/1.1')),(17,vec(b'\x02'+vec(b'\0\0\0\0'))),
        (18,b''),(19,b'\x02\0\x02'),(20,b'\x02\0\x02'),(21,b'\0'*10),(22,b''),(23,b''),
        (24,b'\0\x0d\x02\0\x02'),(27,b'\x06\0\x01\0\x02\0\x03'),(28,u16(16385)),
        (34,vec(u16(0x0804))),(35,b'ticket'),(43,b'\x06\x03\x04\x03\x03\x7f\x1c'),(44,vec(b'cookie')),
        (45,b'\x03\0\x01\xff'),(47,vec(vec(b'\x30\0'))),(48,vec(b'\x03\x55\x04\x03'+vec(b'value'))),
        (49,b''),(50,vec(u16(0x0403))),(51,vec(u16(29)+vec(b'K'*32))),
        (13172,b'\x02h2\x08http/1.1'),(17613,vec(b'\x02h2')),(65281,b'\x04abcd'),
        (64768,b'\x04\0\x0a\0\x0d'),(65037,b'\0\0\x01\0\x01\x01'+vec(b'k'*32)+vec(b'c'*20)),
        (65486,u16(0x1301)+u16(29)+vec(b'k'*32)+vec(b'digest')+vec(b'encrypted')),
        (0x0a0a,b''),(60000,b'opaque')]


def test_tls_client_extension_decoding(run_cli,tmp_path):
    ex=extensions()
    cap=tcp_capture(tmp_path/'hello.pcap',[(False,record(22,client_hello(b''.join(ext(k,v) for k,v in ex),0x1301)))])
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-2','-T','fields','-e','tls.handshake.extension.type','-e','tls.handshake.extensions_server_name')
    assert r.exit_code==0,r.stderr
    assert r.stdout.strip() == ','.join(str(k) for k,v in ex for k in ([k,10,13] if k==64768 else [k]))+'\texample.test'
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-V','-x')
    assert r.exit_code==0,r.stderr
    assert 'Server Name: example.test' in r.stdout
    assert 'user' in r.stdout


@pytest.mark.parametrize('kind,body', extensions())
def test_tls_extension_vector_boundaries(run_cli,tmp_path,kind,body):
    # Each malformed extension has its own connection, so an earlier vector
    # failure cannot prevent later cases being dissected.
    packets=[]
    for i,data in enumerate([body[:1],b'\xff\xff',body+b'\0']):
        packets.append(packet(record(22,client_hello(ext(kind,data))),sport=20000+i))
    cap=pcap(tmp_path/'vectors.pcap',packets)
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-V')
    assert r.exit_code==0,r.stderr
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-T','fields','-e','tls.handshake.type')
    assert r.exit_code==0,r.stderr
    assert r.stdout.splitlines()==['1','1','1']


@pytest.mark.parametrize('version',[0x300,0x301,0x302,0x303])
def test_tls_records_and_handshake_reassembly(run_cli,tmp_path,version):
    hello=client_hello(ext(10,vec(u16(23))),version=version)
    messages=[(False,record(22,hello[:2],version)),(False,record(22,hello[2:17],version)),(False,record(22,hello[17:],version)),
      (True,record(22,server_hello(version=version)+hs(11,b'\0\0\0')+hs(13,b'\x01\x01'+(vec(u16(0x0401)) if version==0x303 else b'')+b'\0\0')+hs(14,b''),version)),
      (False,record(22,hs(16,vec(b'pre-master'))+hs(15,(u16(0x0401) if version==0x303 else b'')+vec(b'sig')),version)),
      (True,record(22,hs(4,u32(120)+vec(b'ticket'))+hs(20,b'v'*12)+hs(67,b'\x02h2\x03\0\0\0'),version)),
      (False,record(24,b'\x01\0\x03abc'+b'P'*16,version)+record(24,b'\x02\xff\xffabc',version)),
      (True,record(21,b'\x01\0',version)+record(21,b'\x02\x28',version)),
      (False,record(20,b'\x01',version)+record(23,b'encrypted',version))]
    cap=tcp_capture(tmp_path/'records.pcap',messages)
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-2','-V','-x')
    assert r.exit_code==0,r.stderr
    assert 'Server Hello Done' in r.stdout
    assert 'Invalid heartbeat payload length (65535)' in r.stdout
    assert 'Handshake Protocol: Client Hello' in r.stdout


@pytest.mark.parametrize('kind',[20,21,22])
def test_tls_empty_record_expert(run_cli,tmp_path,kind):
    cap=tcp_capture(tmp_path/'empty.pcap',[(False,record(22,client_hello())),(True,record(kind,b'')+record(23,b'pad'))])
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-V')
    assert r.exit_code==0,r.stderr
    names={20:'Change Cipher Spec',21:'Alert',22:'Handshake'}
    assert 'Zero-length '+names[kind]+' fragments are not allowed' in r.stdout


@pytest.mark.parametrize('cipher,server_body,client_body',[
    (0x33, vec(b'p')+vec(b'g')+vec(b'ys')+u16(0x0401)+vec(b'sig'),vec(b'yc')),
    (0x34, vec(b'p')+vec(b'g')+vec(b'ys'),vec(b'yc')),
    (0x30, b'not-allowed',vec(b'yc')),
    (0xc02f,b'\x03'+u16(29)+vec(b'point',1)+u16(0x0401)+vec(b'sig'),vec(b'clientpoint',1)),
    (0xc018,b'\x03'+u16(23)+vec(b'point',1),vec(b'clientpoint',1)),
    (0xc02b,b'\x01unsupported',vec(b'point',1)),
    (0x8c,vec(b'hint'),vec(b'identity')),
    (0x90,vec(b'hint')+vec(b'p')+vec(b'g')+vec(b'ys'),vec(b'identity')+vec(b'yc')),
    (0x94,vec(b'hint'),vec(b'identity')+vec(b'epms')),
    (0xc035,vec(b'hint')+b'\x03'+u16(23)+vec(b'point',1),vec(b'identity')+vec(b'point',1)),
    (0x03,vec(b'modulus')+vec(b'\x01\0\x01')+u16(0x0401)+vec(b'sig'),vec(b'epms')),
    (0xc01d,b'srp',b'srp'),
    (0xc0ff,b'\x03'+u16(23)+vec(b'x',1)+vec(b'v',1)+vec(b'r',1),vec(b'x',1)+vec(b'v',1)+vec(b'r',1)),
    (0x1e,b'kerberos',b'kerberos'),(0xffff,b'unknown',b'unknown'),(0,b'unknown',b'unknown')])
def test_tls_key_exchange_algorithms(run_cli,tmp_path,cipher,server_body,client_body):
    cap=tcp_capture(tmp_path/'kex.pcap',[(False,record(22,client_hello(cipher=cipher))),
        (True,record(22,server_hello(cipher=cipher)+hs(12,server_body)+hs(14,b''))),
        (False,record(22,hs(16,client_body)))])
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-2','-V')
    assert r.exit_code==0,r.stderr
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-2','-T','fields','-e','tls.handshake.type','-e','tls.handshake.ciphersuite')
    assert r.exit_code==0,r.stderr
    assert r.stdout.splitlines()==['1\t'+f'0x{cipher:04x}','2,12,14\t'+f'0x{cipher:04x}','16\t']


@pytest.mark.parametrize('three_byte',[True,False])
@pytest.mark.parametrize('challenge_len',[16,40])
def test_ssl2_records_and_compatible_client_hello(run_cli,tmp_path,three_byte,challenge_len):
    def ssl2(data):
        return (u16(len(data))+b'\0' if three_byte else u16(0x8000|len(data)))+data
    hello=b'\x01'+u16(2)+u16(6)+u16(4)+u16(challenge_len)+u24(0x010080)+u24(0x0700c0)+b'sess'+b'c'*challenge_len
    server=b'\x04\0\x01'+u16(2)+u16(0)+u16(3)+u16(4)+u24(0x010080)+b'conn'
    master=b'\x02'+u24(0x010080)+u16(3)+u16(3)+u16(3)+b'keyencarg'
    cap=tcp_capture(tmp_path/'ssl2.pcap',[(False,u16(0x8000|len(hello))+hello),(True,u16(0x8000|len(server))+server),(False,ssl2(master)),(True,ssl2(b'\x05verified'))])
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-2','-V','-x')
    assert r.exit_code==0,r.stderr
    assert 'Client Master Key' in r.stdout
    assert 'Challenge Length: '+str(challenge_len) in r.stdout


@pytest.mark.parametrize('version',[0x303,0x304])
@pytest.mark.parametrize('algorithm',[1,2,3,99])
def test_tls_certificates_status_urls_and_compression(run_cli,tmp_path,version,algorithm):
    import zlib
    from test_r1_rsa import cert
    payload=vec(vec(cert(),3)+(vec(b'') if version==0x304 else b''),3)
    if version==0x304:
        payload=b'\0'+payload
    compressed=zlib.compress(payload) if algorithm==1 else b'invalid compressed data'
    url=hs(21,b'\0\0\x01'+vec(b'https://example.test/cert')+b'\x01'+b'h'*20)
    ocsp=hs(22,b'\x01'+vec(bytes.fromhex('30030a0100'),3))
    ex=ext(43,u16(0x304)) if version==0x304 else b''
    cap=tcp_capture(tmp_path/'certificate.pcap',[(False,record(22,client_hello())),
        (True,record(22,server_hello(ex,0x1301 if version==0x304 else 0x2f)+hs(11,payload)+url+ocsp+hs(25,u16(algorithm)+u24(len(payload))+vec(compressed,3))))])
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-2','-V','-x')
    assert r.exit_code==0,r.stderr
    assert 'https://example.test/cert' in r.stdout
    assert 'example.test' in r.stdout
    if algorithm==1:
        assert 'Uncompressed certificate(s)' in r.stdout
