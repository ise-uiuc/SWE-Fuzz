"""SM4/SM3 records and malformed PSK encodings through tshark preferences."""
import pytest
from test_r1_wire import *
from test_r1_decryption import prf, log13, SHS, SAS
from test_r1_ciphers import legacy_prf
from test_r1_reassembly import dtls_record, dhs


@pytest.mark.parametrize('psk', ['a','az'])
def test_psk_odd_length_and_invalid_low_nibble(run_cli, tmp_path, psk):
    cap = tcp_capture(tmp_path/'psk.pcap',[
        (False,record(22,client_hello(cipher=0x8c))),
        (True,record(22,server_hello(cipher=0x8c))),
        (False,record(22,hs(16,vec(b'identity'))))])
    debug = tmp_path/'debug'
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.psk:'+psk,
            '-o','tls.debug_file:'+str(debug),'-2','-T','fields','-e','tls.handshake.type')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['1','2','16']
    assert 'tls_load_psk: ssl.psk/dtls.psk contains invalid hex' in debug.read_text()


def sm4_algorithm():
    lib = ctypes.CDLL('libgcrypt.so.20')
    lib.gcry_check_version(None)
    return lib.gcry_cipher_map_name(b'SM4')


@pytest.mark.parametrize('version', [0x101,0x303])
@pytest.mark.parametrize('gcm', [False,True])
def test_sm4_sm3_record_decryption(run_cli, tmp_path, version, gcm):
    cipher = 0xe059 if gcm else 0xe019
    master = b'\x99'*48
    app = b'GET /sm4-sm3 HTTP/1.1\r\nHost: example.test\r\n\r\n'
    if gcm:
        kb = prf(master,b'key expansion',SRANDOM+CRANDOM,40,'sm3')
        aad = b'\0'*8+b'\x17'+u16(version)+u16(len(app))
        ciphertext = b'\0'*8+aes(kb[:16],app,9,kb[32:36]+b'\0'*8,aad,16,sm4_algorithm())
    else:
        kb = prf(master,b'key expansion',SRANDOM+CRANDOM,128,'sm3')
        mac = hmac.new(kb[:32],b'\0'*8+b'\x17'+u16(version)+u16(len(app))+app,'sm3').digest()
        clear = app+mac
        padding = 15-len(clear)%16
        iv = b'\x55'*16
        ciphertext = iv+aes(kb[64:80],clear+bytes([padding])*(padding+1),3,iv,algorithm=sm4_algorithm())
    cap = tcp_capture(tmp_path/'sm4.pcap',[
        (False,record(22,client_hello(cipher=cipher,version=version),version)),
        (True,record(22,server_hello(cipher=cipher,version=version),version)),
        (False,record(20,b'\1',version)+record(23,ciphertext,version))])
    keys = tmp_path/'keys'; keys.write_text('CLIENT_RANDOM '+CRANDOM.hex()+' '+master.hex()+'\n')
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),
            '-2','-q','-z','follow,tls,ascii,0')
    assert r.exit_code == 0, r.stderr
    assert app.decode().replace('\r\n','\n') in r.stdout


def test_tls13_sm4_sm3_handshake_and_application_secrets(run_cli, tmp_path):
    def encrypted(secret, seq, data, kind):
        clear = data+bytes([kind])
        hdr = b'\x17\3\3'+u16(len(clear)+16)
        key = label(secret,'key',16,'sm3')
        nonce = (int.from_bytes(label(secret,'iv',12,'sm3'),'big')^seq).to_bytes(12,'big')
        return hdr+aes(key,clear,9,nonce,hdr,16,sm4_algorithm())
    app = b'HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\nsm4'
    cap = tcp_capture(tmp_path/'sm4-tls13.pcap',[
        (False,record(22,client_hello(ext(43,b'\2\3\4'),0xc6))),
        (True,record(22,server_hello(ext(43,u16(0x304)),0xc6))),
        (True,encrypted(SHS,0,hs(20,b'v'*32),22)),
        (True,encrypted(SAS,0,app,23))])
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),
            '-2','-q','-z','follow,tls,ascii,0')
    assert r.exit_code == 0, r.stderr
    assert app.decode().replace('\r\n','\n') in r.stdout


@pytest.mark.parametrize('mac_mode', ['rfc','openssl','ignored'])
def test_openssl_prestandard_dtls_record_mac(run_cli, tmp_path, mac_mode):
    version = 0x100
    master = b'\x99'*48
    kb = legacy_prf(master,b'key expansion',SRANDOM+CRANDOM,104,0x301)
    app = b'prestandard DTLS plaintext'
    if mac_mode == 'openssl':
        aad = b'\0'*8+b'\x17\3\1'+u16(len(app))
    else:
        aad = u16(1)+b'\0'*6+b'\x17'+u16(version)+u16(len(app))
    mac = hmac.new(kb[:20],aad+app,'sha1').digest() if mac_mode != 'ignored' else b'\0'*20
    clear = app+mac
    padding = 15-len(clear)%16
    iv = b'\x55'*16
    ciphertext = iv+aes(kb[40:56],clear+bytes([padding])*(padding+1),3,iv)
    ch = u16(version)+CRANDOM+b'\0\0'+vec(u16(0x2f))+b'\1\0'+vec(b'')
    sh = server_hello(version=version)[4:]
    cap = pcap(tmp_path/'old-dtls.pcap',[
        packet(dtls_record(22,dhs(1,ch),version=version),udp=True),
        packet(dtls_record(22,dhs(2,sh),version=version),True,True),
        packet(dtls_record(20,b'\1',seq=1,version=version),udp=True),
        packet(dtls_record(23,ciphertext,epoch=1,version=version),udp=True)])
    keys = tmp_path/'keys'; keys.write_text('CLIENT_RANDOM '+CRANDOM.hex()+' '+master.hex()+'\n')
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,dtls','-o','tls.keylog_file:'+str(keys),
            '-o','tls.ignore_ssl_mac_failed:'+str(mac_mode == 'ignored').upper(),
            '-2','-T','fields','-e','data.data')
    assert r.exit_code == 0, r.stderr
    # The DTLS caller passes ignore_mac_failed=false even when TLS's
    # similarly named preference is enabled.
    assert r.stdout.splitlines() == ['','','',app.hex() if mac_mode != 'ignored' else '']
