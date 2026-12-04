import zlib
import pytest
from test_r1_wire import *

CHS=bytes.fromhex('11'*32)
SHS=bytes.fromhex('22'*32)
CAS=bytes.fromhex('33'*32)
SAS=bytes.fromhex('44'*32)


def log13():
    return ''.join(k+' '+CRANDOM.hex()+' '+v.hex()+'\n' for k,v in [
        ('CLIENT_HANDSHAKE_TRAFFIC_SECRET',CHS),('SERVER_HANDSHAKE_TRAFFIC_SECRET',SHS),
        ('CLIENT_TRAFFIC_SECRET_0',CAS),('SERVER_TRAFFIC_SECRET_0',SAS),
        ('CLIENT_EARLY_TRAFFIC_SECRET',b'\x55'*32),('EARLY_EXPORTER_SECRET',b'\x66'*32),('EXPORTER_SECRET',b'\x77'*32)])


@pytest.mark.parametrize('secret_source',['keylog','dsb'])
def test_tls13_decrypt_http2_and_update(run_cli,tmp_path,secret_source):
    ce=ext(43,b'\x04\x03\x04\x03\x03')+ext(51,vec(u16(29)+vec(b'k'*32)))+ext(16,vec(b'\x02h2'))
    se=ext(43,u16(0x304))+ext(51,u16(29)+vec(b's'*32))
    compressed=zlib.compress(b'\0\0\0\0')
    server_msgs=hs(8,vec(ext(16,vec(b'\x02h2'))))+hs(13,b'\x03ctx'+vec(ext(13,vec(u16(0x0804)))))
    server_msgs+=hs(25,u16(1)+u24(4)+vec(compressed,3))+hs(15,u16(0x0804)+vec(b'signature'))+hs(20,b'v'*32)
    request=PREFACE+h2frame(4)+h2frame(1,b'\x82\x87\x84'+header(1,'example.test'),5,1)
    response=h2frame(4)+h2frame(1,b'\x88'+header(31,'text/plain')+header(28,'11'),4,1)+h2frame(0,b'hello world',1,1)
    ticket=hs(4,u32(3600)+u32(7)+b'\x02nn'+vec(b'ticket')+vec(ext(42,u32(1024))))
    messages=[(False,record(22,client_hello(ce,0x1301))), (True,record(22,server_hello(se,0x1301))),
       (True,record(20,b'\x01')), (True,tls13_record(SHS,0,server_msgs,22,8)),
       (False,tls13_record(CHS,0,hs(20,b'v'*32),22)),
       (False,tls13_record(CAS,0,request[:12])),(False,tls13_record(CAS,1,request[12:],padding=12)),
       (True,tls13_record(SAS,0,response)),(True,tls13_record(SAS,1,ticket,22)),
       (True,tls13_record(SAS,2,hs(24,b'\x01'),22)),
       (True,tls13_record(label(SAS,'traffic upd',32),0, h2frame(6,b'12345678'))),
       (False,tls13_record(CAS,2,b'\x01\0',21))]
    seq=[1,1]; packets=[]
    for server,data in messages:
        packets.append(packet(data,server,seq=seq[server]))
        seq[server]+=len(data)
    key=tmp_path/'keys.log'; key.write_text('# TLS secrets\n'+log13()+'\ninvalid line\n')
    cap=pcapng(tmp_path/'tls13.pcapng',packets,log13().encode() if secret_source=='dsb' else b'')
    options=['-o','tls.keylog_file:'+str(key)] if secret_source=='keylog' else []
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls',*options,'-2','-V','-x','-z','follow,tls,ascii,0')
    assert r.exit_code==0,r.stderr
    assert 'hello world' in r.stdout
    assert 'Handshake Protocol: Key Update' in r.stdout
    assert 'Uncompressed certificate(s)' in r.stdout
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls',*options,'-2','-Y','http2.type == 6','-T','fields','-e','http2.ping')
    assert r.exit_code==0,r.stderr
    assert r.stdout.strip()=='3132333435363738'


def prf(secret,label_bytes,seed,length,digest='sha256'):
    seed=label_bytes+seed
    a=hmac.new(secret,seed,digest).digest(); out=b''
    while len(out)<length:
        out+=hmac.new(secret,a+seed,digest).digest()
        a=hmac.new(secret,a,digest).digest()
    return out[:length]


@pytest.mark.parametrize('mode',['gcm','cbc','etm','null','compression','psk'])
def test_tls12_record_decryption(run_cli,tmp_path,mode):
    cipher={'gcm':0x009c,'cbc':0x002f,'etm':0x002f,'null':0x0002,'compression':0x002f,'psk':0x008c}[mode]
    psk=b'\xab'*16
    premaster=vec(b'\0'*len(psk))+vec(psk)
    master=prf(premaster,b'master secret',CRANDOM+SRANDOM,48) if mode=='psk' else b'\x99'*48
    key=tmp_path/'tls12.keys'; key.write_text('CLIENT_RANDOM '+CRANDOM.hex()+' '+master.hex()+'\n')
    kb=prf(master,b'key expansion',SRANDOM+CRANDOM,128)
    etm=ext(22,b'') if mode=='etm' else b''
    messages=[(False,record(22,client_hello(etm,cipher))),(True,record(22,server_hello(etm,cipher,compression=int(mode=='compression'))+hs(14,b'')))]
    if mode=='psk':
        messages.append((False,record(22,hs(16,vec(b'identity')))))
    messages.extend([(False,record(20,b'\x01')),(True,record(20,b'\x01'))])
    app=b'GET / HTTP/1.1\r\nHost: example.test\r\n\r\n'
    if mode=='compression':
        z=zlib.compressobj(); content=z.compress(app)+z.flush(zlib.Z_SYNC_FLUSH)
    else:
        content=app
    mac_header=(0).to_bytes(8,'big')+b'\x17\x03\x03'+u16(len(content))
    if mode=='gcm':
        k=kb[:16]; iv=kb[32:36]; explicit=b'\0'*8
        encrypted=explicit+aes(k,content,9,iv+explicit,mac_header,16)
    elif mode=='null':
        encrypted=content+hmac.new(kb[:20],mac_header+content,'sha1').digest()
    else:
        mac=kb[:20]; k=kb[40:56]; iv=b'\x55'*16
        data=content if mode=='etm' else content+hmac.new(mac,mac_header+content,'sha1').digest()
        pad=15-(len(data)%16); data+=bytes([pad])*(pad+1)
        encrypted=iv+aes(k,data,3,iv)
        if mode=='etm':
            hdr=b'\0'*8+b'\x17\x03\x03'+u16(len(encrypted))
            encrypted+=hmac.new(mac,hdr+encrypted,'sha1').digest()
    messages.append((False,record(23,encrypted)))
    cap=tcp_capture(tmp_path/'tls12.pcap',messages)
    opts=['-o','tls.psk:'+psk.hex()] if mode=='psk' else ['-o','tls.keylog_file:'+str(key)]
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls',*opts,'-2','-V','-z','follow,tls,ascii,0')
    assert r.exit_code==0,r.stderr
    assert 'GET / HTTP/1.1' in r.stdout
    assert 'Host: example.test' in r.stdout


def test_tls13_psk_only_secret_derivation(run_cli,tmp_path):
    psk=b'\xab'*32
    ch=client_hello(ext(43,b'\x02\x03\x04')+ext(45,b'\x01\0')+ext(41,vec(vec(b'identity')+u32(0))+vec(vec(b'\0'*32,1))),0x1301)
    sh=server_hello(ext(43,u16(0x304))+ext(41,u16(0)),0x1301)
    zero=b'\0'*32;empty=hashlib.sha256(b'').digest()
    early=hmac.new(zero,psk,'sha256').digest()
    handshake=hmac.new(label(early,'derived',32,context=empty),zero,'sha256').digest()
    transcript=hashlib.sha256(ch+sh).digest()
    chs=label(handshake,'c hs traffic',32,context=transcript)
    shs=label(handshake,'s hs traffic',32,context=transcript)
    finished=hs(8,b'\0\0')+hs(20,b'v'*32)
    master=hmac.new(label(handshake,'derived',32,context=empty),zero,'sha256').digest()
    transcript=hashlib.sha256(ch+sh+finished).digest()
    cas=label(master,'c ap traffic',32,context=transcript)
    cap=tcp_capture(tmp_path/'psk13.pcap',[(False,record(22,ch)),(True,record(22,sh)),
        (True,tls13_record(shs,0,finished,22)),(False,tls13_record(chs,0,hs(20,b'v'*32),22)),
        (False,tls13_record(cas,0,b'GET /psk HTTP/1.1\r\nHost: example.test\r\n\r\n'))])
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.psk:'+psk.hex(),'-2','-V','-z','follow,tls,ascii,0')
    assert r.exit_code==0,r.stderr
    assert 'GET /psk HTTP/1.1' in r.stdout
