import pytest
from test_r1_wire import *
from test_r1_rsa import cert


def v2(data, escape=False):
    return u16(len(data)|(0x4000 if escape else 0))+b'\0'+data


def v2_server(certificate=b'',ciphers=b'',connection=b''):
    body = b'\x04\0\x01'+u16(2)+u16(len(certificate))+u16(len(ciphers))+u16(len(connection))
    body += certificate+ciphers+connection
    return u16(0x8000|len(body))+body


@pytest.mark.parametrize('split',[1,2,5,9])
@pytest.mark.parametrize('desegment',[False,True])
def test_sslv2_record_header_and_payload_segments(run_cli,tmp_path,split,desegment):
    master = v2(b'\x02'+u24(0x010080)+u16(3)*3+b'keyencarg',True)
    # Establish SSLv2 first, so the split record takes the cached-version path.
    cap = tcp_capture(tmp_path/'v2split.pcap',[(True,v2_server()),(False,master[:split]),(False,master[split:])])
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.desegment_ssl_records:'+str(desegment).upper(),
        '-2','-T','fields','-e','tls.ssl2.handshake.type','-e','tls.record.is_escape')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.splitlines()[0] == '4\t'
    assert ('2\tTrue' in r.stdout.splitlines()) == desegment


@pytest.mark.parametrize('cipher_list',[b'',u24(0x010080),u24(0x010080)+u24(0x0700c0)])
@pytest.mark.parametrize('with_certificate',[False,True])
def test_sslv2_server_hello_certificate_and_empty_vectors(run_cli,tmp_path,cipher_list,with_certificate):
    certificate = cert() if with_certificate else b''
    cap = tcp_capture(tmp_path/'server.pcap',[(True,v2_server(certificate,cipher_list,b'connection'))])
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-2','-V')
    assert r.exit_code == 0,r.stderr
    assert 'Connection ID Length: 10' in r.stdout
    assert ('example.test' in r.stdout) == with_certificate
    if cipher_list:
        assert 'Cipher Specs ('+str(len(cipher_list)//3)+' spec' in r.stdout


@pytest.mark.parametrize('kind',[0,3,5,6,7,8,255])
def test_sslv2_unimplemented_and_unknown_message_records(run_cli,tmp_path,kind):
    cap = tcp_capture(tmp_path/'unknown.pcap',[(True,v2_server()),(False,v2(bytes([kind])+b'x'*20))])
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-2','-T','fields','-e','_ws.col.Info','-e','tls.record.version')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.splitlines() == ['Server Hello\t0x0002','Encrypted Data\t0x0002']


def test_sslv2_dissection_with_only_frame_fields_requested(run_cli,tmp_path):
    hello = b'\x01'+u16(2)+u16(3)+u16(0)+u16(32)+u24(0x010080)+CRANDOM
    cap = tcp_capture(tmp_path/'unreferenced.pcap',[(False,u16(0x8000|len(hello))+hello),
        (True,v2_server(cert(),u24(0x010080))),
        (False,v2(b'\x02'+u24(0x010080)+u16(0)*3))])
    debug = tmp_path/'debug'
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.debug_file:'+str(debug),
        '-2','-T','fields','-e','frame.number')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.splitlines() == ['1','2','3']
    assert 'client random len: 32 padded to 32' in debug.read_text()
