import pytest
from test_r1_wire import *
from test_r1_decryption import prf, SHS, log13


@pytest.mark.parametrize('tls13',[False,True])
@pytest.mark.parametrize('damage',['short','tag'])
@pytest.mark.parametrize('ignore',[False,True])
def test_tls_aead_rejection_and_ignore_authentication(run_cli,tmp_path,tls13,damage,ignore):
    app=b'GET /authenticated HTTP/1.1\r\nHost: example.test\r\n\r\n'
    master=b'\x99'*48;kb=prf(master,b'key expansion',SRANDOM+CRANDOM,40)
    if tls13:
        data=tls13_record(SHS,0,app)[5:]
        ch=client_hello(cipher=0x1301);sh=server_hello(ext(43,u16(0x304)),0x1301)
        keylog=log13()
    else:
        data=b'\0'*8+aes(kb[16:32],app,9,kb[36:40]+b'\0'*8,b'\0'*8+b'\x17\x03\x03'+u16(len(app)),16)
        ch=client_hello(cipher=0x9c);sh=server_hello(cipher=0x9c)
        keylog='CLIENT_RANDOM '+CRANDOM.hex()+' '+master.hex()+'\n'
    data=b'short' if damage=='short' else data[:-1]+bytes([data[-1]^1])
    cap=tcp_capture(tmp_path/'bad-tag.pcap',[(False,record(22,ch)),(True,record(22,sh)),
        (True,(b'' if tls13 else record(20,b'\x01'))+record(23,data))])
    keys=tmp_path/'keys';keys.write_text(keylog)
    debug=tmp_path/'debug'
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),
        '-o','tls.debug_file:'+str(debug),'-o','tls.ignore_ssl_mac_failed:'+str(ignore).upper(),
        '-2','-z','follow,tls,ascii,0')
    assert r.exit_code==0,r.stderr
    expected=('input 5 has no space for auth tag 16' if tls13 else 'input 5 is too small for explicit nonce 8 and auth tag 16') if damage=='short' else 'auth tag mismatch'
    assert expected in debug.read_text()
    assert ('GET /authenticated HTTP/1.1' in r.stdout)==(ignore and damage=='tag')


@pytest.mark.parametrize('cipher',[1,2])
def test_tls_null_encryption_without_client_hello_or_keylog(run_cli,tmp_path,cipher):
    app=b'GET /unkeyed HTTP/1.1\r\nHost: example.test\r\n\r\n'
    data=app+b'\0'*(16 if cipher==1 else 20)
    cap=tcp_capture(tmp_path/'null.pcap',[(True,record(22,server_hello(cipher=cipher))),
        (True,record(20,b'\x01')+record(23,data))])
    debug=tmp_path/'debug'
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.debug_file:'+str(debug),'-2','-V','-z','follow,tls,ascii,0')
    assert r.exit_code==0,r.stderr
    assert 'GET /unkeyed HTTP/1.1' in r.stdout
    assert 'MAC check skipped due to missing keys' in debug.read_text()


@pytest.mark.parametrize('version,cipher,message',[
    (0x300,0x3c,'invalid SSL 3.0 cipher suite 0x003C'),
    (0x304,0x2f,'Invalid cipher suite 0x002f spotted!'),
    (0x304,0xffff,'Unknown cipher'),
])
def test_tls_invalid_version_cipher_pair(run_cli,tmp_path,version,cipher,message):
    ex=ext(43,u16(version)) if version==0x304 else b''
    cap=tcp_capture(tmp_path/'cipher.pcap',[(False,record(22,client_hello(cipher=cipher,version=min(version,0x303)))),
        (True,record(22,server_hello(ex,cipher,version=min(version,0x303)))),(True,record(23,b'\0'*32))])
    keys=tmp_path/'keys';keys.write_text(log13())
    debug=tmp_path/'debug'
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),'-o','tls.debug_file:'+str(debug),'-2','-V')
    assert r.exit_code==0,r.stderr
    assert message in debug.read_text()
