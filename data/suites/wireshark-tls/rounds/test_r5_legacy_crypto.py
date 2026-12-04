import pytest
from test_r1_wire import *
from test_r1_ciphers import legacy_prf


@pytest.mark.parametrize('version', [0x300,0x301,0x303])
@pytest.mark.parametrize('cipher', [6,0x60,0x62,0x64])
def test_rc2_and_56_bit_export_ciphers(run_cli, tmp_path, version, cipher):
    digest = 'md5' if cipher in (6,0x60) else 'sha1'
    maclen = hashlib.new(digest).digest_size
    material_len = 5 if cipher == 6 else 7
    block = 8 if cipher in (6,0x62) else 0
    lib = ctypes.CDLL('libgcrypt.so.20')
    lib.gcry_check_version(None)
    algo = lib.gcry_cipher_map_name(b'RFC2268_128' if cipher == 6 else b'DES' if cipher == 0x62 else b'ARCFOUR')
    master = b'\x99'*48
    kb = legacy_prf(master,b'key expansion',SRANDOM+CRANDOM,2*(maclen+material_len+block),version)
    mac_key = kb[:maclen]
    short_key = kb[2*maclen:2*maclen+material_len]
    if version == 0x300:
        key = hashlib.md5(short_key+CRANDOM+SRANDOM).digest()
        iv = hashlib.md5(CRANDOM+SRANDOM).digest()[:block]
    else:
        key = legacy_prf(short_key,b'client write key',CRANDOM+SRANDOM,16,version)
        iv = legacy_prf(b'',b'IV block',CRANDOM+SRANDOM,2*block,version)[:block] if block else b''
    if cipher == 0x62:
        key = key[:8]
    app = b'GET /export56 HTTP/1.1\r\nHost: example.test\r\n\r\n'
    if version == 0x300:
        padlen = 48 if digest == 'md5' else 40
        inner = hashlib.new(digest,mac_key+b'\x36'*padlen+b'\0'*8+b'\x17'+u16(len(app))+app).digest()
        mac = hashlib.new(digest,mac_key+b'\x5c'*padlen+inner).digest()
    else:
        mac = hmac.new(mac_key,b'\0'*8+b'\x17'+u16(version)+u16(len(app))+app,digest).digest()
    clear = app+mac
    if block:
        padding = block-1-len(clear)%block
        clear += bytes([padding])*(padding+1)
        if version >= 0x302:
            iv = b'\x55'*block
        ciphertext = (iv if version >= 0x302 else b'')+aes(key,clear,3,iv,algorithm=algo)
    else:
        ciphertext = aes(key,clear,4,algorithm=algo)
    cap = tcp_capture(tmp_path/'export56.pcap', [
        (False,record(22,client_hello(cipher=cipher,version=version),version)),
        (True,record(22,server_hello(cipher=cipher,version=version),version)),
        (False,record(20,b'\1',version)+record(23,ciphertext,version))])
    keys = tmp_path/'keys'; keys.write_text('CLIENT_RANDOM '+CRANDOM.hex()+' '+master.hex()+'\n')
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.keylog_file:'+str(keys),
        '-2', '-q', '-z', 'follow,tls,ascii,0')
    assert r.exit_code == 0, r.stderr
    assert app.decode().replace('\r\n','\n') in r.stdout


def test_rc2_stream_mode_cannot_create_decoder(run_cli, tmp_path):
    cap = tcp_capture(tmp_path/'rc2-mode.pcap', [(False,record(22,client_hello(cipher=0x61))),
        (True,record(22,server_hello(cipher=0x61))), (False,record(20,b'\1'))])
    keys = tmp_path/'keys'; keys.write_text('CLIENT_RANDOM '+CRANDOM.hex()+' '+('99'*48)+'\n')
    debug = tmp_path/'debug'
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.keylog_file:'+str(keys),
        '-o', 'tls.debug_file:'+str(debug), '-V')
    assert r.exit_code == 0, r.stderr
    assert "ssl_generate_keyring_material can't init client decoder" in debug.read_text()


@pytest.mark.parametrize('prefix', [b'', b'GET /first HTTP/1.1\r\nHost: example.test\r\n\r\n'])
def test_export_only_complete_decrypted_http_pdus(run_cli, tmp_path, prefix):
    app = b'GET /fragmented HTTP/1.1\r\nHost: example.test\r\n\r\n'
    cap = tcp_capture(tmp_path/'partial-export.pcap', [(True,record(22,server_hello(cipher=2))),
        (False,record(20,b'\1')+record(23,prefix+app[:-2]+b'\0'*20)),
        (False,record(23,app[-2:]+b'\0'*20))])
    output = tmp_path/'export.pcapng'
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-d', 'tls.port==8443,http',
        '-U', 'OSI layer 7', '-w', output)
    assert r.exit_code == 0, r.stderr
    r = cli(run_cli, '-r', output, '-T', 'fields', '-e', 'http.request.uri')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == (['/first'] if prefix else [])+['/fragmented']
    assert output.read_bytes().count(app) == 1
