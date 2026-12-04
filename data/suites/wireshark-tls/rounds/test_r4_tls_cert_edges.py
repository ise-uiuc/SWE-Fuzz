import pytest
from test_r1_wire import *
from test_r1_rsa import der, sequence, dint, SIG_ALG, RSA_ALG
from test_r1_decryption import SHS, log13


def certificate_with_key(spki):
    name = sequence(der(0x31,sequence(bytes.fromhex('0603550403'),der(12,b'key.example'))))
    validity = sequence(der(23,b'230101000000Z'),der(23,b'350101000000Z'))
    tbs = sequence(dint(1),SIG_ALG,name,validity,name,spki)
    return sequence(tbs,SIG_ALG,der(3,b'\0signature'))


@pytest.mark.parametrize('key_type',['ec','unknown'])
def test_tls_certificate_public_key_import_paths(run_cli,tmp_path,key_type):
    if key_type == 'ec':
        alg = sequence(bytes.fromhex('06072a8648ce3d0201'),bytes.fromhex('06082a8648ce3d030107'))
        pub = bytes.fromhex('046b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296'
                            '4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5')
    elif key_type == 'unknown':
        alg = sequence(bytes.fromhex('06032a0304'));pub = b'opaque'
    else:
        alg = RSA_ALG;pub = sequence(dint(0),dint(0))
    cert = certificate_with_key(sequence(alg,der(3,b'\0'+pub)))
    cap = tcp_capture(tmp_path/'public-key.pcap',[(False,record(22,client_hello())),
        (True,record(22,server_hello()+hs(11,vec(vec(cert,3),3))))])
    debug = tmp_path/'debug'
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.debug_file:'+str(debug),'-2','-V')
    assert r.exit_code == 0,r.stderr
    assert 'key.example' in r.stdout
    expected = 'Not a RSA public key - ignoring.' if key_type=='ec' else 'failed to import pubkey from handshake:'
    assert expected in debug.read_text()


@pytest.mark.parametrize('body,expected',[
    (b'\0', 'No more room for vector of length 2'),
    (b'\0\0', 'Vector length 0 is smaller than minimum 1'),
    (vec(b'\0\0'), 'Vector length 0 is smaller than minimum 1'),
    (vec(vec(b'\xffjunk')), '4 trailing bytes were unprocessed'),
    (vec(vec(b'\0'+b'L'*32+b'\0'*8)), 'No more room for vector of length 2'),
    (vec(vec(b'\0'+b'L'*32+b'\0'*8+vec(b'extension')+b'\x04\x03'+vec(b'sig'))), 'Extensions length: 9'),
])
def test_signed_certificate_timestamp_list_boundaries(run_cli,tmp_path,body,expected):
    cap = tcp_capture(tmp_path/'sct.pcap',[(True,record(22,server_hello(ext(18,body))))])
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-2','-V')
    assert r.exit_code == 0,r.stderr
    assert expected in r.stdout


@pytest.mark.parametrize('body,expected',[
    (b'\x01', 'No more room for vector of length 2'),
    (b'\x01'+vec(b'responder')+vec(b''), 'Responder ID list is not implemented'),
    (b'\x01'+vec(b'')+vec(b'extensions'), 'Request Extensions are not implemented'),
    (b'\x02'+vec(b'')+vec(b'extensions'), 'Request Extensions are not implemented'),
])
def test_ocsp_status_request_extension_boundaries(run_cli,tmp_path,body,expected):
    cap = tcp_capture(tmp_path/'ocsp-request.pcap',[(False,record(22,client_hello(ext(5,body))))])
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-2','-V')
    assert r.exit_code == 0,r.stderr
    assert expected in r.stdout


@pytest.mark.parametrize('disabled',[False,True])
def test_ocsp_protocol_dissection_preference(run_cli,tmp_path,disabled):
    cap = tcp_capture(tmp_path/'ocsp.pcap',[(True,record(22,server_hello()+hs(22,b'\x01'+vec(bytes.fromhex('30030a0101'),3))))])
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls',*(['--disable-protocol','ocsp'] if disabled else []),
        '-2','-T','fields','-e','tls.handshake.type','-e','ocsp.responseStatus')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.strip('\n') == '2,22\t'+('' if disabled else '1')


@pytest.mark.parametrize('kind,body,expected',[
    (13,b'', 'No more room for vector of length 1'),
    (13,b'\x03ab', 'Vector length 3 is too large, truncating it to 2'),
    (4,u32(30)+u32(0), 'No more room for vector of length 1'),
    (4,u32(30)+u32(0)+b'\0', 'No more room for vector of length 2'),
    (4,u32(30)+u32(0)+b'\0\0\0', 'Vector length 0 is smaller than minimum 1'),
])
def test_tls13_certificate_request_and_ticket_missing_vectors(run_cli,tmp_path,kind,body,expected):
    cap = tcp_capture(tmp_path/'vectors.pcap',[(False,record(22,client_hello(cipher=0x1301))),
        (True,record(22,server_hello(ext(43,u16(0x304)),0x1301))),
        (True,tls13_record(SHS,0,hs(kind,body),22))])
    keys = tmp_path/'keys';keys.write_text(log13())
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),'-2','-V')
    assert r.exit_code == 0,r.stderr
    assert expected in r.stdout
