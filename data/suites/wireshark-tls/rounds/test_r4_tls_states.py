import pytest
from test_r1_wire import *
from test_r1_decryption import SHS, CHS, CAS, SAS, log13
from test_r2_dtls13 import hkdf_label
from test_r3_secret_states import psk_secret


@pytest.mark.parametrize('cipher,message',[(0xffff,'Unknown cipher'),(0x2f,'Invalid cipher suite 0x002f spotted!')])
def test_tls13_keylog_with_incompatible_server_cipher(run_cli,tmp_path,cipher,message):
    cap = tcp_capture(tmp_path/'cipher.pcap',[(False,record(22,client_hello(ext(43,b'\x02\x03\x04'),0x1301))),
        (True,record(22,server_hello(ext(43,u16(0x304)),cipher)))])
    key = tmp_path/'keys';key.write_text(log13())
    debug = tmp_path/'debug'
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(key),
        '-o','tls.debug_file:'+str(debug),'-2','-V')
    assert r.exit_code == 0,r.stderr
    assert message in debug.read_text()
    assert 'Cipher Suite: '+('Unknown (0xffff)' if cipher==0xffff else 'TLS_RSA_WITH_AES_128_CBC_SHA (0x002f)') in r.stdout


@pytest.mark.parametrize('server',[False,True])
@pytest.mark.parametrize('draft',[18,21,0])
def test_tls13_application_key_update_historical_labels(run_cli,tmp_path,server,draft):
    version = 0x7f00+draft if draft else 0x304
    ch = client_hello(ext(43,vec(u16(version),1)),0x1301)
    sh = hs(2,u16(version)+SRANDOM+u16(0x1301)+vec(b'')) if draft else server_hello(ext(43,u16(version)),0x1301)
    prefix = b'TLS 1.3, ' if draft==18 else b'tls13 '
    def enc(secret,data,kind=22):
        clear = data+bytes([kind]);hdr = b'\x17\x03\x03'+u16(len(clear)+16)
        return hdr+aes(hkdf_label(secret,'key',16,prefix=prefix),clear,9,
            hkdf_label(secret,'iv',12,prefix=prefix),hdr if not draft else b'',16)
    original = SAS if server else CAS
    next_secret = hkdf_label(original,'application traffic secret' if draft==18 else 'traffic upd',32,prefix=prefix)
    cap = tcp_capture(tmp_path/'update.pcap',[(False,record(22,ch)),(True,record(22,sh)),
        (server,enc(SHS if server else CHS,hs(20,b'v'*32))),
        (server,enc(original,hs(24,b'\1'))),(server,enc(next_secret,b'updated traffic',23))])
    keys = tmp_path/'keys';keys.write_text(log13())
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),'-2',
        '-V','-z','follow,tls,ascii,0')
    assert r.exit_code == 0,r.stderr
    assert 'Key Update Request: update_requested (1)' in r.stdout
    assert 'updated traffic' in r.stdout


@pytest.mark.parametrize('state',['no_cipher','no_decoder','handshake_decoder'])
@pytest.mark.parametrize('server',[False,True])
def test_tls_key_update_missing_application_secret(run_cli,tmp_path,state,server):
    messages = []
    if state != 'no_cipher':
        messages += [(False,record(22,client_hello(ext(43,b'\x02\x03\x04'),0x1301))),
                     (True,record(22,server_hello(ext(43,u16(0x304)),0x1301)))]
    update = tls13_record(SHS if server else CHS,0,hs(24,b'\0'),22) if state=='handshake_decoder' else record(22,hs(24,b'\0'))
    messages.append((server,update))
    cap = tcp_capture(tmp_path/'missing-secret.pcap',messages)
    keys = tmp_path/'keys';keys.write_text(log13() if state=='handshake_decoder' else '')
    debug = tmp_path/'debug'
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),
        '-o','tls.debug_file:'+str(debug),'-2','-V')
    assert r.exit_code == 0,r.stderr
    assert 'Cannot perform Key Update due to missing info' in debug.read_text()
    assert 'Key Update Request: update_not_requested (0)' in r.stdout


@pytest.mark.parametrize('kind',['missing','directory'])
def test_tls_keylog_open_and_read_failures(run_cli,tmp_path,kind):
    keys = tmp_path/'keylog'
    if kind=='directory': keys.mkdir()
    cap = tcp_capture(tmp_path/'keylog.pcap',[(False,record(22,client_hello())),(True,record(22,server_hello()))])
    debug = tmp_path/'debug'
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),
        '-o','tls.debug_file:'+str(debug),'-2','-V')
    assert r.exit_code == 0,r.stderr
    assert ('failed to open SSL keylog' if kind=='missing' else 'Error while reading key log file, closing it!') in debug.read_text()
    assert 'Handshake Protocol: Server Hello' in r.stdout


@pytest.mark.parametrize('digest,cipher',[('sha256',0x1301),('sha384',0x1302)])
def test_tls13_psk_client_application_secrets(run_cli,tmp_path,digest,cipher):
    psk = b'\xab'*32;n = hashlib.new(digest).digest_size
    ch = client_hello(ext(43,b'\x02\x03\x04')+ext(45,b'\x01\0')+
        ext(41,vec(vec(b'identity')+u32(0))+vec(vec(b'\0'*n,1))),cipher)
    sh = server_hello(ext(43,u16(0x304))+ext(41,u16(0)),cipher)
    sf = hs(8,b'\0\0')+hs(20,b'v'*n);cf = hs(20,b'c'*n)
    shs = psk_secret(psk,'s hs traffic',ch+sh,digest)
    chs = psk_secret(psk,'c hs traffic',ch+sh,digest)
    cas = psk_secret(psk,'c ap traffic',ch+sh+sf,digest)
    cap = tcp_capture(tmp_path/'client-psk.pcap',[(False,record(22,ch)),(True,record(22,sh)),
        (True,tls13_record(shs,0,sf,22,digest=digest)),(False,tls13_record(chs,0,cf,22,digest=digest)),
        (False,tls13_record(cas,0,b'GET /client-psk HTTP/1.1\r\n\r\n',digest=digest))])
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.psk:'+psk.hex(),'-2','-z','follow,tls,ascii,0')
    assert r.exit_code == 0,r.stderr
    assert 'GET /client-psk HTTP/1.1' in r.stdout
