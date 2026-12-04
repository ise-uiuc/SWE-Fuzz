"""Handshake parsers at declared extension and certificate boundaries."""
import pytest
from test_r1_wire import *
from test_r1_decryption import SHS, log13, prf


@pytest.mark.parametrize('extension', [17513, 17613])
@pytest.mark.parametrize('kind', [2, 8, 13])
def test_application_settings_in_server_handshake_contexts(run_cli, tmp_path, extension, kind):
    settings = ext(extension, b'opaque-settings')
    messages = [(False, record(22, client_hello(ext(43,b'\2\3\4'),0x1301))),
                (True, record(22, server_hello(ext(43,u16(0x304))+(settings if kind == 2 else b''),0x1301)))]
    if kind != 2:
        body = (b'\0' if kind == 13 else b'')+vec(settings)
        messages.append((True,tls13_record(SHS,0,hs(kind,body),22)))
    cap = tcp_capture(tmp_path/'settings.pcap',messages)
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),
            '-2','-T','fields','-e','tls.handshake.type','-e','tls.handshake.extensions_alps.settings')
    assert r.exit_code == 0, r.stderr
    # ALPS's opaque-settings case uses the legacy type 67, which the
    # extension dispatcher cannot supply from these handshake contexts.
    assert r.stdout.splitlines() == ['1\t','2\t']+([str(kind)+'\t'] if kind != 2 else [])


@pytest.mark.parametrize('body,message', [
    (b'', 'No more room for vector of length 1'),
    (b'\0'+vec(b'\0\0',3), 'No more room for vector of length 3'),
    (b'\0'+vec(b'\0\0\0',3), 'Vector length 0 is smaller than minimum 1'),
])
def test_tls13_raw_public_key_certificate_missing_vectors(run_cli, tmp_path, body, message):
    cap = tcp_capture(tmp_path/'rpk.pcap',[
        (False,record(22,client_hello(ext(43,b'\2\3\4'),0x1301))),
        (True,record(22,server_hello(ext(43,u16(0x304))+ext(20,b'\2'),0x1301))),
        (True,tls13_record(SHS,0,hs(11,body),22))])
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),'-2','-V')
    assert r.exit_code == 0, r.stderr
    assert 'Handshake Protocol: Certificate' in r.stdout
    assert message in r.stdout


def test_oid_filter_missing_outer_vector(run_cli, tmp_path):
    cap = tcp_capture(tmp_path/'oid.pcap',[(False,record(22,client_hello(ext(48,b'')+ext(15,b'\1'))))])
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-2','-V')
    assert r.exit_code == 0, r.stderr
    assert 'Extension: oid_filters (len=0)' in r.stdout
    assert 'No more room for vector of length 2' in r.stdout


@pytest.mark.parametrize('cipher', [0x2f,0xc09c])
def test_tls13_rejects_legacy_cipher_with_logged_secret(run_cli, tmp_path, cipher):
    cap = tcp_capture(tmp_path/'cipher.pcap',[
        (False,record(22,client_hello(ext(43,b'\2\3\4'),cipher))),
        (True,record(22,server_hello(ext(43,u16(0x304)),cipher)))])
    keys = tmp_path/'keys'; keys.write_text(log13())
    debug = tmp_path/'debug'
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),
            '-o','tls.debug_file:'+str(debug),'-2','-T','fields','-e','tls.handshake.ciphersuite')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == [f'0x{cipher:04x}',f'0x{cipher:04x}']
    assert f'tls13_generate_keys Invalid cipher suite 0x{cipher:04x} spotted!' in debug.read_text()


def test_sha384_extended_master_secret_from_premaster_log(run_cli, tmp_path):
    cipher = 0x9d
    ch = client_hello(ext(23,b''),cipher)
    sh = server_hello(ext(23,b''),cipher)+hs(14,b'')
    ck = hs(16,vec(b'e'*128))
    premaster = b'\3\3'+b'\x88'*46
    master = prf(premaster,b'extended master secret',hashlib.sha384(ch+sh+ck).digest(),48,'sha384')
    kb = prf(master,b'key expansion',SRANDOM+CRANDOM,72,'sha384')
    app = b'GET /sha384-ems HTTP/1.1\r\nHost: example.test\r\n\r\n'
    aad = b'\0'*8+b'\x17\3\3'+u16(len(app))
    ciphertext = b'\0'*8+aes(kb[:32],app,9,kb[64:68]+b'\0'*8,aad,16)
    cap = tcp_capture(tmp_path/'ems.pcap',[(False,record(22,ch)),(True,record(22,sh)),
        (False,record(22,ck)+record(20,b'\1')+record(23,ciphertext))])
    keys = tmp_path/'keys'; keys.write_text('PMS_CLIENT_RANDOM '+CRANDOM.hex()+' '+premaster.hex()+'\n')
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),
            '-2','-q','-z','follow,tls,ascii,0')
    assert r.exit_code == 0, r.stderr
    assert app.decode().replace('\r\n','\n') in r.stdout


@pytest.mark.parametrize('value', [0,1,2])
def test_quic_multipath_parameters_below_negotiation_threshold(run_cli, tmp_path, value):
    params = b''.join(qvar(kind)+qvar(1)+qvar(value) for kind in
                      (0x0f739bbc1b666d04,0x0f739bbc1b666d07))
    cap = tcp_capture(tmp_path/'multipath-params.pcap',[(False,record(22,client_hello(ext(57,params))))])
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-2','-T','fields',
            '-e','tls.quic.parameter.enable_multipath','-e','tls.quic.parameter.initial_max_paths')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == [str(value)+'\t'+str(value)]


def test_quic_transport_parameters_do_not_mistake_invalid_old_length_for_old_encoding(run_cli, tmp_path):
    # The outer old-format length matches, but its first value would be too
    # long. Under varint encoding these bytes are a complete CID parameter.
    params = u16(6)+u16(0x1234)+u16(0xffff)+b'ab'
    cap = tcp_capture(tmp_path/'parameter-encoding.pcap',[(False,record(22,client_hello(ext(57,params))))])
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-2','-T','fields',
            '-e','tls.quic.parameter.original_destination_connection_id')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == [params[2:].hex()]


def test_certificate_request_ech_without_decryption_key_map(run_cli, tmp_path):
    ech = b'\0'+u16(1)+u16(1)+b'\1'+vec(b'x')+vec(b'p'*32)
    cap = tcp_capture(tmp_path/'request-ech.pcap',[
        (False,record(22,client_hello(ext(43,b'\2\3\4'),0x1301))),
        (True,record(22,server_hello(ext(43,u16(0x304)),0x1301))),
        (True,tls13_record(SHS,0,hs(13,b'\0'+vec(ext(0xfe0d,ech))),22))])
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),'-2','-V')
    assert r.exit_code == 0, r.stderr
    assert 'Handshake Protocol: Certificate Request' in r.stdout
    assert 'Certificate Request Context Length: 0' in r.stdout
    assert 'Extension: encrypted_client_hello (len=43)' in r.stdout
