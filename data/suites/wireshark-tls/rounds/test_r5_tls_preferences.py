import pytest
from test_r1_wire import *
from test_r1_decryption import log13


@pytest.mark.parametrize('hardlink', [False, True])
def test_debug_file_cannot_overwrite_keylog(run_cli, tmp_path, hardlink):
    cap = tcp_capture(tmp_path/'protected.pcap', [(False,record(22,client_hello())),
        (True,record(22,server_hello())),(False,record(20,b'\1'))])
    keys = tmp_path/'keys'; keys.write_text('CLIENT_RANDOM '+CRANDOM.hex()+' '+('99'*48)+'\n')
    debug = tmp_path/'debug' if hardlink else keys
    if hardlink:
        os.link(keys,debug)
    original = keys.read_bytes()
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.keylog_file:'+str(keys),
        '-o', 'tls.debug_file:'+str(debug), '-V')
    assert r.exit_code == 0, r.stderr
    assert f'The TLS debug file ("{debug}") cannot point to the same file as the TLS key log file ("{keys}").' in r.stderr
    assert keys.read_bytes() == original


@pytest.mark.parametrize('version', [0x301,0x302])
@pytest.mark.parametrize('cipher', [0x9c,0xc09c,0xc0a0])
def test_aead_cipher_with_incompatible_tls_version(run_cli, tmp_path, version, cipher):
    cap = tcp_capture(tmp_path/'version.pcap', [
        (False,record(22,client_hello(cipher=cipher,version=version),version)),
        (True,record(22,server_hello(cipher=cipher,version=version),version)),
        (False,record(20,b'\1',version)+record(23,b'\0'*40,version))])
    keys = tmp_path/'keys'; keys.write_text('CLIENT_RANDOM '+CRANDOM.hex()+' '+('99'*48)+'\n')
    debug = tmp_path/'debug'
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.keylog_file:'+str(keys),
        '-o', 'tls.debug_file:'+str(debug), '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert f'tls_decrypt_aead_record Unexpected TLS version {version:#x}' in debug.read_text()


@pytest.mark.parametrize('cipher', [2,0x2f,0x9c])
def test_tls13_refuses_tls12_cipher_keys(run_cli, tmp_path, cipher):
    cap = tcp_capture(tmp_path/'cipher.pcap', [
        (False,record(22,client_hello(ext(43,b'\2\3\4'),cipher))),
        (True,record(22,server_hello(ext(43,u16(0x304)),cipher)))])
    keys = tmp_path/'keys'; keys.write_text(log13())
    debug = tmp_path/'debug'
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.keylog_file:'+str(keys),
        '-o', 'tls.debug_file:'+str(debug), '-V')
    assert r.exit_code == 0, r.stderr
    assert f'tls13_generate_keys Invalid cipher suite 0x{cipher:04x} spotted!' in debug.read_text()


@pytest.mark.parametrize('body,message', [
    (u16(1)+u24(4)+b'\0\0','No more room for vector of length 3'),
    (u16(1)+u24(4)+u24(20)+b'x','Vector length 20 is too large, truncating it to 1'),
])
def test_compressed_certificate_vector_truncation(run_cli, tmp_path, body, message):
    cap = tcp_capture(tmp_path/'certificate.pcap', [(True,record(22,server_hello()+hs(25,body)))])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert message in r.stdout
