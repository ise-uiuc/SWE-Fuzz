import pytest
from test_r1_wire import *
from test_r1_decryption import prf
from test_r1_reassembly import dtls_record, dhs


@pytest.mark.parametrize('mode',['gcm','cbc'])
@pytest.mark.parametrize('old',[False,True])
@pytest.mark.parametrize('migrate',[False,True])
def test_dtls_connection_id_authenticated_records(run_cli,tmp_path,mode,old,migrate):
    cipher=0x9c if mode=='gcm' else 0x2f
    master=b'\x99'*48
    kb=prf(master,b'key expansion',SRANDOM+CRANDOM,128)
    cid=b'servercid'
    ex=53 if old else 54
    ch=u16(0xfefd)+CRANDOM+b'\0\0'+vec(u16(cipher))+b'\x01\0'+vec(ext(ex,vec(b'clientcid',1)))
    sh=server_hello(ext(ex,vec(cid,1)),cipher,version=0xfefd)[4:]
    app=b'connection-id plaintext'
    clear=app+b'\x17'+b'\0'*7
    seq=u16(1)+b'\0'*6
    aad=(seq+b'\x19\xfe\xfd'+cid+bytes([len(cid)]) if old else
        b'\xff'*8+bytes([25,len(cid),25])+b'\xfe\xfd'+seq+cid)+u16(len(clear))
    if mode=='gcm':
        data=b'\0'*8+aes(kb[:16],clear,9,kb[32:36]+b'\0'*8,aad,16)
    else:
        content=clear+hmac.new(kb[:20],aad+clear,'sha1').digest()
        padding=15-len(content)%16
        content+=bytes([padding])*(padding+1)
        iv=b'\x55'*16
        data=iv+aes(kb[40:56],content,3,iv)
    wire=b'\x19\xfe\xfd'+seq+cid+vec(data)
    packets=[packet(dtls_record(22,dhs(1,ch)),udp=True),
        packet(dtls_record(22,dhs(2,sh)),True,True),
        packet(dtls_record(20,b'\x01',seq=1),udp=True),
        packet(wire,udp=True,sport=23456 if migrate else 12345)]
    cap=pcap(tmp_path/'cid.pcap',packets)
    keys=tmp_path/'keys';keys.write_text('CLIENT_RANDOM '+CRANDOM.hex()+' '+master.hex()+'\n')
    debug=tmp_path/'debug'
    r=cli(run_cli,'-r',cap,'-d','udp.port==8443,dtls','-o','tls.keylog_file:'+str(keys),
        '-o','tls.debug_file:'+str(debug),'-2','-V','-x')
    assert r.exit_code==0,r.stderr
    assert 'Decrypted DTLS' in r.stdout,debug.read_text()[-3500:]
    r=cli(run_cli,'-r',cap,'-d','udp.port==8443,dtls','-o','tls.keylog_file:'+str(keys),'-Y','data','-T','fields','-e','data.data')
    assert r.exit_code==0,r.stderr
    assert r.stdout.strip()==app.hex()


@pytest.mark.parametrize('mac_mode',['legacy_openssl','bad'])
def test_dtls_cbc_legacy_mac_and_rejection(run_cli,tmp_path,mac_mode):
    master=b'\x99'*48;kb=prf(master,b'key expansion',SRANDOM+CRANDOM,128)
    ch=u16(0xfefd)+CRANDOM+b'\0\0'+vec(u16(0x2f))+b'\x01\0\0\0'
    sh=server_hello(version=0xfefd)[4:]
    app=b'dtls legacy plaintext'
    mac=hmac.new(kb[:20],b'\0'*8+b'\x17\x03\x01'+u16(len(app))+app,'sha1').digest() if mac_mode=='legacy_openssl' else b'\0'*20
    clear=app+mac;pad=15-len(clear)%16;clear+=bytes([pad])*(pad+1)
    iv=b'\x55'*16
    cap=pcap(tmp_path/'legacy.pcap',[packet(dtls_record(22,dhs(1,ch)),udp=True),
        packet(dtls_record(22,dhs(2,sh)),True,True),packet(dtls_record(20,b'\x01',seq=1),udp=True),
        packet(dtls_record(23,iv+aes(kb[40:56],clear,3,iv),epoch=1),udp=True)])
    keys=tmp_path/'keys';keys.write_text('CLIENT_RANDOM '+CRANDOM.hex()+' '+master.hex()+'\n')
    debug=tmp_path/'debug'
    r=cli(run_cli,'-r',cap,'-d','udp.port==8443,dtls','-o','tls.keylog_file:'+str(keys),
        '-o','tls.debug_file:'+str(debug),'-2','-T','fields','-e','data.data')
    assert r.exit_code==0,r.stderr
    assert r.stdout.splitlines()==['','','',app.hex() if mac_mode=='legacy_openssl' else '']
    assert ('old openssl\'s non-rfc-compliant mac ok' if mac_mode=='legacy_openssl' else 'mac failed') in debug.read_text()
