import base64
import pytest
from test_r1_wire import *
from test_r1_decryption import prf

P = 10148853940468302330548112459523285314915167511914801414800622952004868799083185344354451699874487718168882274359672554311039072912363417299405832579584319
Q = 12647107194238689827953000501966870826727983250171370596125954192000742994855894611807357224578945715619008921614267534532184240661346425891898047185734501
N=P*Q
E=65537
D=pow(E,-1,(P-1)*(Q-1))


def der(tag,data):
    length=len(data)
    n=(length.bit_length()+7)//8
    return bytes([tag])+ (bytes([length]) if length<128 else bytes([128+n])+length.to_bytes(n,'big'))+data


def dint(n):
    data=n.to_bytes(max(1,(n.bit_length()+7)//8),'big')
    if data[0]&128:
        data=b'\0'+data
    return der(2,data)


def sequence(*values):
    return der(0x30,b''.join(values))


RSA_ALG=sequence(bytes.fromhex('06092a864886f70d010101'),b'\x05\x00')
SIG_ALG=sequence(bytes.fromhex('06092a864886f70d01010b'),b'\x05\x00')
PUBLIC=sequence(dint(N),dint(E))
SPKI=sequence(RSA_ALG,der(3,b'\0'+PUBLIC))
PRIVATE=sequence(*(dint(v) for v in [0,N,E,D,P,Q,D%(P-1),D%(Q-1),pow(Q,-1,P)]))


def cert():
    name=sequence(der(0x31,sequence(bytes.fromhex('0603550403'),der(12,b'example.test'))))
    validity=sequence(der(23,b'230101000000Z'),der(23,b'350101000000Z'))
    tbs=sequence(dint(1),SIG_ALG,name,validity,name,SPKI)
    digestinfo=bytes.fromhex('3031300d060960864801650304020105000420')+hashlib.sha256(tbs).digest()
    padded=b'\0\x01'+b'\xff'*(128-len(digestinfo)-3)+b'\0'+digestinfo
    signature=pow(int.from_bytes(padded,'big'),D,N).to_bytes(128,'big')
    return sequence(tbs,SIG_ALG,der(3,b'\0'+signature))


def pem(data,label_name):
    text=base64.b64encode(data).decode()
    return '-----BEGIN '+label_name+'-----\n'+'\n'.join(text[i:i+64] for i in range(0,len(text),64))+'\n-----END '+label_name+'-----\n'


@pytest.mark.parametrize('key_format',['pkcs1','pkcs8','pms','rsa_log','session_id','ems'])
def test_rsa_certificate_and_premaster_decryption(run_cli,tmp_path,key_format):
    key=tmp_path/'rsa.pem'
    key.write_text(pem(PRIVATE,'RSA PRIVATE KEY') if key_format=='pkcs1' else pem(sequence(dint(0),RSA_ALG,der(4,PRIVATE)),'PRIVATE KEY'))
    pms=b'\x03\x03'+b'\x88'*46
    em=b'\0\x02'+b'\x55'*(128-len(pms)-3)+b'\0'+pms
    encrypted_pms=pow(int.from_bytes(em,'big'),E,N).to_bytes(128,'big')
    ems=ext(23,b'') if key_format=='ems' else b''
    sid=b'session' if key_format=='session_id' else b''
    ch=client_hello(ems,sid=sid);sh=server_hello(ems,sid=sid)
    certificate=hs(11,vec(vec(cert(),3),3))
    ck=hs(16,vec(encrypted_pms))
    transcript=ch+sh+certificate+hs(14,b'')+ck
    master=prf(pms,b'extended master secret',hashlib.sha256(transcript).digest(),48) if key_format=='ems' else prf(pms,b'master secret',CRANDOM+SRANDOM,48)
    kb=prf(master,b'key expansion',SRANDOM+CRANDOM,128)
    app=b'GET /rsa HTTP/1.1\r\nHost: example.test\r\n\r\n'
    mac=hmac.new(kb[:20],b'\0'*8+b'\x17\x03\x03'+u16(len(app))+app,'sha1').digest()
    clear=app+mac;pad=15-len(clear)%16;clear+=bytes([pad])*(pad+1)
    iv=b'\x66'*16
    data=iv+aes(kb[40:56],clear,3,iv)
    cap=tcp_capture(tmp_path/'rsa.pcap',[(False,record(22,ch)),(True,record(22,sh+certificate+hs(14,b''))),
        (False,record(22,ck)+record(20,b'\x01')),(False,record(23,data))])
    opts=['-o',f'uat:ssl_keys:"10.0.0.2","8443","http","{key}",""']
    log=tmp_path/'rsa.log'
    if key_format in ('pms','rsa_log','session_id'):
        line={'pms':'PMS_CLIENT_RANDOM '+CRANDOM.hex()+' '+pms.hex(),
              'rsa_log':'RSA '+encrypted_pms[:8].hex()+' '+pms.hex(),
              'session_id':'RSA Session-ID:'+sid.hex()+' Master-Key:'+master.hex()}[key_format]
        log.write_text(line+'\n')
        opts=['-o','tls.keylog_file:'+str(log)]
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls',*opts,'-2','-V','-z','follow,tls,ascii,0')
    assert r.exit_code==0,r.stderr
    assert 'GET /rsa HTTP/1.1' in r.stdout
    assert 'example.test' in r.stdout


@pytest.mark.parametrize('contents,password',[('invalid',''),('',''),('invalid','password')])
def test_rsa_key_file_errors(run_cli,tmp_path,contents,password):
    key=tmp_path/'bad.pem';key.write_text(contents)
    cap=tcp_capture(tmp_path/'hello.pcap',[(False,record(22,client_hello()))])
    r=cli(run_cli,'-r',cap,'-o',f'uat:ssl_keys:"10.0.0.2","8443","http","{key}","{password}"','-V')
    if password:
        assert r.exit_code==1
        assert 'Could not load PKCS#12 key file' in r.stderr
    else:
        assert r.exit_code==0,r.stderr
        assert "Can't load private key from" in r.stderr
