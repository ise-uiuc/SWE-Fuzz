import pytest
from test_r1_wire import *
from test_r1_decryption import prf


def legacy_prf(secret,name,seed,n,version):
    if version==0x300:
        out=b''
        for i in range(1,(n+15)//16+1):
            out+=hashlib.md5(secret+hashlib.sha1(bytes([64+i])*i+secret+seed).digest()).digest()
        return out[:n]
    if version<0x303:
        half=(len(secret)+1)//2
        a=prf(secret[:half],name,seed,n,'md5')
        b=prf(secret[len(secret)-half:],name,seed,n,'sha1')
        return bytes(x^y for x,y in zip(a,b))
    return prf(secret,name,seed,n)


@pytest.mark.parametrize('version',[0x300,0x301,0x302,0x303])
@pytest.mark.parametrize('cipher',[0x1,0x2,0x3,0x4,0x8,0x9,0xa,0x2f])
def test_historical_cipher_record_decryption(run_cli,tmp_path,version,cipher):
    digest='md5' if cipher in (1,3,4) else 'sha1'
    maclen=16 if digest=='md5' else 20
    algo,keylen,block={1:(0,0,0),2:(0,0,0),3:(301,5,0),4:(301,16,0),8:(302,5,8),9:(302,8,8),10:(2,24,8),47:(7,16,16)}[cipher]
    master=b'\x99'*48
    kb=legacy_prf(master,b'key expansion',SRANDOM+CRANDOM,2*maclen+2*keylen+2*block,version)
    mac_key=kb[:maclen];key=kb[2*maclen:2*maclen+keylen];iv=kb[2*maclen+2*keylen:2*maclen+2*keylen+block]
    if cipher in (3,8):
        if version==0x300:
            key=hashlib.md5(key+CRANDOM+SRANDOM).digest()
            iv=hashlib.md5(CRANDOM+SRANDOM).digest()[:block]
        else:
            key=legacy_prf(key,b'client write key',CRANDOM+SRANDOM,16,version)
            iv=legacy_prf(b'',b'IV block',CRANDOM+SRANDOM,block*2,version)[:block]
        key=key[:8] if cipher==8 else key
    app=b'GET /legacy HTTP/1.1\r\nHost: example.test\r\n\r\n'
    if version==0x300:
        padding_len=48 if digest=='md5' else 40
        partial=hashlib.new(digest,mac_key+b'\x36'*padding_len+b'\0'*8+b'\x17'+u16(len(app))+app).digest()
        mac=hashlib.new(digest,mac_key+b'\x5c'*padding_len+partial).digest()
    else:
        mac=hmac.new(mac_key,b'\0'*8+b'\x17'+u16(version)+u16(len(app))+app,digest).digest()
    clear=app+mac
    if block:
        pad=block-1-len(clear)%block;clear+=bytes([pad])*(pad+1)
        if version>=0x302:
            iv=b'\x55'*block
        ciphertext=(iv if version>=0x302 else b'')+aes(key,clear,3,iv,algorithm=algo)
    elif algo:
        ciphertext=aes(key,clear,4,algorithm=algo)
    else:
        ciphertext=clear
    cap=tcp_capture(tmp_path/'legacy.pcap',[(False,record(22,client_hello(cipher=cipher,version=version),version)),
        (True,record(22,server_hello(cipher=cipher,version=version),version)),
        (False,record(20,b'\x01',version)+record(23,ciphertext,version))])
    keys=tmp_path/'keys';keys.write_text('CLIENT_RANDOM '+CRANDOM.hex()+' '+master.hex()+'\n')
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),'-2','-V','-z','follow,tls,ascii,0')
    assert r.exit_code==0,r.stderr
    assert 'GET /legacy HTTP/1.1' in r.stdout


@pytest.mark.parametrize('cipher,mode,algorithm,keylen,taglen',[(0x009c,9,7,16,16),(0x009d,9,9,32,16),
    (0xc09c,8,7,16,16),(0xc0a0,8,7,16,8),(0xcca8,10,316,32,16)])
@pytest.mark.parametrize('damage',['valid','bad_tag','short'])
@pytest.mark.parametrize('ignore',[True,False])
def test_tls12_aead_cipher_and_authentication_branches(run_cli,tmp_path,cipher,mode,algorithm,keylen,taglen,damage,ignore):
    digest='sha384' if cipher==0x009d else 'sha256'
    master=b'\x99'*48
    ivlen=12 if mode==10 else 4
    kb=prf(master,b'key expansion',SRANDOM+CRANDOM,2*keylen+2*ivlen,digest)
    app=b'GET /aead HTTP/1.1\r\nHost: example.test\r\n\r\n'
    aad=b'\0'*8+b'\x17\x03\x03'+u16(len(app))
    nonce=kb[2*keylen:2*keylen+ivlen]+(b'\0'*8 if ivlen==4 else b'')
    data=(b'\0'*8 if mode!=10 else b'')+aes(kb[:keylen],app,mode,nonce,aad,taglen,algorithm)
    if damage=='bad_tag':
        data=data[:-1]+bytes([data[-1]^1])
    elif damage=='short':
        data=b'short'
    cap=tcp_capture(tmp_path/'aead.pcap',[(False,record(22,client_hello(cipher=cipher))),
        (True,record(22,server_hello(cipher=cipher))),(False,record(20,b'\x01')+record(23,data))])
    key=tmp_path/'keys';key.write_text('CLIENT_RANDOM '+CRANDOM.hex()+' '+master.hex()+'\n')
    debug=tmp_path/'tls-debug'
    opts=['-o','tls.keylog_file:'+str(key),'-o','tls.ignore_ssl_mac_failed:'+str(ignore).upper(),'-o','tls.debug_file:'+str(debug)]
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls',*opts,'-2','-z','follow,tls,ascii,0')
    assert r.exit_code==0,r.stderr
    if damage=='valid' or (damage=='bad_tag' and ignore):
        assert 'GET /aead HTTP/1.1' in r.stdout
    else:
        assert 'GET /aead HTTP/1.1' not in r.stdout
        if damage=='short':
            assert ('has no space for auth tag' if mode==10 else 'is too small for explicit nonce') in debug.read_text()
        else:
            assert 'auth tag mismatch' in debug.read_text()
