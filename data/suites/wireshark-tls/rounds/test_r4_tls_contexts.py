"""Handshake contexts and malformed vectors observed through tshark."""
import pytest
from test_r1_wire import *
from test_r1_decryption import SHS, log13
from test_r2_dtls13 import hkdf_label


@pytest.mark.parametrize('body,expected', [
    (b'\x02'+vec(vec(b'\x30\x03\x0a\x01\x01',3)*2,3), 'OCSP Response List Length: 16'),
    (b'\x02\0\0\0', 'Vector length 0 is smaller than minimum 1'),
    (b'\x02\0\0', 'No more room for vector of length 3'),
    (b'\x02'+vec(b'\0\0\0',3), 'Vector length 0 is smaller than minimum 1'),
    (b'\xff', 'Certificate Status Type: Unknown (255)'),
])
def test_certificate_status_response_lists(run_cli, tmp_path, body, expected):
    cap = tcp_capture(tmp_path/'status.pcap', [(True, record(22, server_hello()+hs(22,body)))])
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-2','-V')
    assert r.exit_code == 0, r.stderr
    assert expected in r.stdout


@pytest.mark.parametrize('draft', [18,19,21,0])
@pytest.mark.parametrize('context', [b'',b'request-context'])
def test_tls13_certificate_request_versions(run_cli,tmp_path,draft,context):
    version = 0x7f00+draft if draft else 0x304
    ch = client_hello(ext(43,vec(u16(version),1)),0x1301)
    sh = (hs(2,u16(version)+SRANDOM+u16(0x1301)+vec(b'')) if 0<draft<22
          else server_hello(ext(43,u16(version)),0x1301))
    body = vec(context,1)
    if draft == 18:
        body += vec(u16(0x804))+vec(vec(b'\x30\0'))+vec(b'')
    else:
        # Extensions are parsed with no decryption session in CertificateRequest.
        body += vec(ext(13,vec(u16(0x804)))+ext(23,b'')+ext(22,b'')+ext(43,u16(version))+
                    ext(24,b'\x00\x0e\x01\x02')+ext(16,vec(b'\x02h2'))+ext(17,b'')+ext(0,b''))
    clear = hs(13,body)+b'\x16'
    prefix = b'TLS 1.3, ' if 0 < draft < 20 else b'tls13 '
    key = hkdf_label(SHS,'key',16,prefix=prefix)
    iv = hkdf_label(SHS,'iv',12,prefix=prefix)
    hdr = b'\x17\x03\x03'+u16(len(clear)+16)
    enc = hdr+aes(key,clear,9,iv,hdr if not draft else b'',16)
    cap = tcp_capture(tmp_path/'request.pcap',[(False,record(22,ch)),(True,record(22,sh)),(True,enc)])
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),'-2','-V')
    assert r.exit_code == 0,r.stderr
    assert 'Handshake Protocol: Certificate Request' in r.stdout
    assert 'Certificate Request Context Length: '+str(len(context)) in r.stdout
    assert 'Signature Algorithm: rsa_pss_rsae_sha256 (0x0804)' in r.stdout
    if context:
        assert 'Certificate Request Context: '+context.hex() in r.stdout


@pytest.mark.parametrize('extensions,expected', [
    (ext(0,b''), 'Extension: server_name (len=0)'),
    (ext(0,vec(b'\xff'+vec(b'other.test'))), 'Server Name Type: Unknown (255)'),
    (ext(0,vec(b'\0\0\0')), 'Vector length 0 is smaller than minimum 1'),
    (ext(16,vec(b'\x02*h')), 'ALPN Next Protocol: *h'),
    (ext(16,vec(b'\x02h*')), 'ALPN Next Protocol: h*'),
    (ext(16,vec(b'\0')), 'Vector length 0 is smaller than minimum 1'),
    (ext(24,b'\0\x0e\0'), 'Vector length 0 is smaller than minimum 1'),
    (ext(24,b'\0\x0e'), 'No more room for vector of length 1'),
    (ext(3,vec(b'\xff')), 'Unknown (255)'),
    (ext(3,b'\0'), 'No more room for vector of length 2'),
    (ext(3,vec(b'\x02\0\0')), 'Vector length 0 is smaller than minimum 1'),
])
def test_extension_vector_edge_cases(run_cli,tmp_path,extensions,expected):
    cap = tcp_capture(tmp_path/'extensions.pcap',[(False,record(22,client_hello(extensions)))])
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-2','-V')
    assert r.exit_code == 0,r.stderr
    assert expected in r.stdout


@pytest.mark.parametrize('server',[False,True])
@pytest.mark.parametrize('variant',['valid','invalid_version','large','finished'])
def test_cleartext_renegotiation_after_change_cipher_spec(run_cli,tmp_path,server,variant):
    hello = server_hello() if server else client_hello()
    if variant == 'invalid_version':
        hello = hello[:4]+b'\xff\xff'+hello[6:]
    elif variant == 'large':
        hello = hs(2 if server else 1, hello[4:]+b'\0'*1024)
    elif variant == 'finished':
        hello = hs(20,b'v'*12)
    cap = tcp_capture(tmp_path/'renegotiate.pcap',[(False,record(22,client_hello())),
        (True,record(22,server_hello())),(server,record(20,b'\1')),(server,record(22,hello))])
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-V')
    assert r.exit_code == 0,r.stderr
    last = r.stdout[r.stdout.rfind('Frame '):]
    assert ('Handshake Protocol: '+('Server Hello' if server else 'Client Hello') in last) == (variant=='valid')
    if variant != 'valid':
        assert 'Encrypted Handshake Message' in last
