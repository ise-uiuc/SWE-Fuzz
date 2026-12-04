import pytest
from test_r1_wire import *
from test_r1_rsa import PRIVATE, pem
from test_r1_decryption import prf
from test_r1_ciphers import legacy_prf


@pytest.mark.parametrize('version,cipher,digest,keylen', [
    (0x301, 0x8c, 'sha1', 16), (0x302, 0x8c, 'sha1', 16),
    (0x303, 0xae, 'sha256', 16), (0x303, 0xaf, 'sha384', 32)])
def test_psk_extended_master_secret_hashes(run_cli, tmp_path, version, cipher, digest, keylen):
    psk = b'\xab'*16
    pms = vec(b'\0'*16)+vec(psk)
    ch = client_hello(ext(23, b''), cipher, version)
    sh = server_hello(ext(23, b''), cipher, version)
    ck = hs(16, vec(b'identity'))
    transcript = ch+sh+hs(14,b'')+ck
    hashed = (hashlib.md5(transcript).digest()+hashlib.sha1(transcript).digest()
              if version < 0x303 else hashlib.new(digest,transcript).digest())
    master = (legacy_prf(pms,b'extended master secret',hashed,48,version) if version < 0x303
              else prf(pms,b'extended master secret',hashed,48,digest))
    maclen = hashlib.new(digest).digest_size
    kb = (legacy_prf(master,b'key expansion',SRANDOM+CRANDOM,2*maclen+2*keylen+32,version)
          if version < 0x303 else prf(master,b'key expansion',SRANDOM+CRANDOM,2*maclen+2*keylen+32,digest))
    app = b'GET /extended HTTP/1.1\r\nHost: example.test\r\n\r\n'
    mac = hmac.new(kb[:maclen],b'\0'*8+b'\x17'+u16(version)+u16(len(app))+app,digest).digest()
    clear = app+mac
    pad = 15-len(clear)%16
    iv = kb[2*maclen+2*keylen:2*maclen+2*keylen+16] if version == 0x301 else b'\x55'*16
    encrypted = (b'' if version == 0x301 else iv)+aes(kb[2*maclen:2*maclen+keylen],clear+bytes([pad])*(pad+1),3,iv)
    cap = tcp_capture(tmp_path/'ems.pcap',[(False,record(22,ch,version)),
        (True,record(22,sh+hs(14,b''),version)),(False,record(22,ck,version)+record(20,b'\x01',version)),
        (False,record(23,encrypted,version))])
    debug = tmp_path/'debug'
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.psk:'+psk.hex(),
        '-o','tls.debug_file:'+str(debug),'-2','-z','follow,tls,ascii,0')
    assert r.exit_code == 0, r.stderr
    assert 'GET /extended HTTP/1.1' in r.stdout
    assert 'PRF(pre_master_secret_extended)' in debug.read_text()


@pytest.mark.parametrize('port,protocol', [('0','http'),('',''),('start_tls','http'),('8443','http')])
def test_rsa_key_port_and_protocol_mapping(run_cli,tmp_path,port,protocol):
    key = tmp_path/'rsa.pem'; key.write_text(pem(PRIVATE,'RSA PRIVATE KEY'))
    cap = tcp_capture(tmp_path/'hello.pcap',[(False,record(22,client_hello()))])
    debug = tmp_path/'debug'
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.debug_file:'+str(debug),
        '-o',f'uat:ssl_keys:"","{port}","{protocol}","{key}",""',
        '-T','fields','-e','tls.handshake.type')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.strip() == '1'
    assert f'private key file {key} successfully loaded.' in debug.read_text()


@pytest.mark.parametrize('field,value,message', [
    ('port','65536','Invalid port given.'), ('port','garbage','Invalid port given.'),
    ('protocol','nonexistent_proto',"Could not find dissector for: 'nonexistent_proto'"),
    ('keyfile','', 'No filename given.'), ('keyfile','missing.pem', 'does not exist or access is denied.')])
def test_rsa_uat_validation(run_cli,tmp_path,field,value,message):
    key = tmp_path/'rsa.pem'; key.write_text(pem(PRIVATE,'RSA PRIVATE KEY'))
    fields = dict(port='8443',protocol='http',keyfile=str(key))
    fields[field] = str(tmp_path/value) if field == 'keyfile' and value else value
    cap = pcap(tmp_path/'empty.pcap',[])
    r = cli(run_cli,'-r',cap,'-o',f'uat:ssl_keys:"","{fields["port"]}","{fields["protocol"]}","{fields["keyfile"]}",""')
    assert r.exit_code == 1
    assert message in r.stderr
