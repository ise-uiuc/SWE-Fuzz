import pytest
from test_r1_wire import *
from test_r1_quic import protected,crypto,SCID
from test_r1_decryption import CAS,SAS,SHS,log13


def h3_handshake():
    ch=client_hello(ext(43,b'\x02\x03\x04')+ext(16,vec(b'\x02h3')),0x1301)
    sh=server_hello(ext(43,u16(0x304)),0x1301)
    return [packet(protected(crypto(ch)+b'\0'*20),udp=True),packet(protected(crypto(sh)+b'\0'*20,server=True),True,True),
            packet(protected(crypto(hs(8,vec(ext(16,vec(b'\x02h3'))))+hs(20,b'v'*32)),server=True,kind='handshake',secret=SHS),True,True)]


def stream(data,offset=0,stream_id=0,fin=False):
    return bytes([0x0f if fin else 0x0e])+qvar(stream_id)+qvar(offset)+qvar(len(data))+data


@pytest.mark.parametrize('order',['inorder','outorder','overlap','retransmit','missing_first'])
@pytest.mark.parametrize('buffering',[True,False])
def test_quic_http3_stream_reassembly(run_cli,tmp_path,order,buffering):
    block=b'\0\0\xd1\xd7\xc1'+b'\x50'+vec(b'example.test',1)
    data=qvar(1)+qvar(len(block))+block+qvar(0)+qvar(11)+b'hello world'+qvar(0)+qvar(80)+b'x'*80
    ranges=[(0,1),(1,2),(2,9),(9,29),(29,37),(37,len(data))]
    if order=='outorder':
        ranges=[ranges[i] for i in [0,3,5,2,1,4]]
    elif order=='overlap':
        ranges=[(0,1),(0,9),(8,29),(28,37),(37,len(data))]
    elif order=='retransmit':
        ranges=[(0,1),(1,9),(1,9),(9,29),(29,len(data)),(0,len(data))]
    elif order=='missing_first':
        ranges=[(9,29),(29,37),(0,9),(37,len(data))]
    packets=h3_handshake()
    packets.append(packet(protected(stream(b'\0\x04\x02\x01\0',stream_id=2)+b'\0'*20,kind='short',secret=CAS,dcid=SCID),udp=True))
    for i,(a,b) in enumerate(ranges,1):
        packets.append(packet(protected(stream(data[a:b],a,fin=b==len(data))+b'\0'*20,pn=i,kind='short',secret=CAS,dcid=SCID),udp=True))
    cap=pcap(tmp_path/'h3.pcap',packets)
    key=tmp_path/'keys';key.write_text(log13())
    r=cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-o','tls.keylog_file:'+str(key),'-o','quic.reassemble_stream_out_of_order:'+str(buffering).upper(),'-2','-V','-x','-z','follow,quic,hex,0,0')
    assert r.exit_code==0,r.stderr
    assert 'Follow: quic,hex' in r.stdout
    assert 'Stream ID: 0' in r.stdout
    if order=='inorder' or (buffering and order in ('outorder','retransmit')):
        assert 'example.test' in r.stdout
        assert 'Reassembled QUIC' in r.stdout
    r=cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-o','tls.keylog_file:'+str(key),'-Y','quic.stream.stream_id == 0','-T','fields','-e','quic.stream.offset')
    assert r.exit_code==0,r.stderr
    assert r.stdout.splitlines()==[str(a) for a,b in ranges]


def dtls_record(kind,data,epoch=0,seq=0,version=0xfefd):
    return bytes([kind])+u16(version)+u16(epoch)+seq.to_bytes(6,'big')+vec(data)


def dhs(kind,body,seq=0):
    return bytes([kind])+u24(len(body))+u16(seq)+u24(0)+u24(len(body))+body


@pytest.mark.parametrize('mode',['cbc','gcm'])
def test_dtls12_decryption_common_tls_utils(run_cli,tmp_path,mode):
    from test_r1_decryption import prf
    cipher=0x2f if mode=='cbc' else 0x9c
    master=b'\x99'*48; kb=prf(master,b'key expansion',SRANDOM+CRANDOM,128)
    chbody=u16(0xfefd)+CRANDOM+b'\0\x03abc'+vec(u16(cipher))+b'\x01\0'+vec(ext(15,b'\x01'))
    shbody=server_hello(cipher=cipher,version=0xfefd)[4:]
    app=b'GET /dtls HTTP/1.1\r\nHost: example.test\r\n\r\n'
    mac_header=u16(1)+b'\0'*6+b'\x17\xfe\xfd'+u16(len(app))
    iv=b'\x55'*16
    if mode=='cbc':
        clear=app+hmac.new(kb[:20],mac_header+app,'sha1').digest()
        pad=15-len(clear)%16;clear+=bytes([pad])*(pad+1)
        ciphertext=iv+aes(kb[40:56],clear,3,iv)
    else:
        ciphertext=b'\0'*8+aes(kb[:16],app,9,kb[32:36]+b'\0'*8,mac_header,16)
    messages=[(False,dtls_record(22,dhs(1,chbody))), (True,dtls_record(22,dhs(2,shbody)+dhs(14,b'',1))),
        (False,dtls_record(20,b'\x01',seq=1)),(True,dtls_record(20,b'\x01',seq=1)),
        (False,dtls_record(23,ciphertext,epoch=1))]
    cap=pcap(tmp_path/'dtls.pcap',[packet(data,server,True) for server,data in messages])
    key=tmp_path/'keys';key.write_text('CLIENT_RANDOM '+CRANDOM.hex()+' '+master.hex()+'\n')
    r=cli(run_cli,'-r',cap,'-d','udp.port==8443,dtls','-o','tls.keylog_file:'+str(key),'-2','-V','-x')
    assert r.exit_code==0,r.stderr
    assert 'Decrypted DTLS' in r.stdout
    r=cli(run_cli,'-r',cap,'-d','udp.port==8443,dtls','-o','tls.keylog_file:'+str(key),'-Y','data','-T','fields','-e','data.data')
    assert r.exit_code==0,r.stderr
    assert r.stdout.strip()==app.hex()
