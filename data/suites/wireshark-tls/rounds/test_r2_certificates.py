import pytest
from test_r1_wire import *
from test_r1_rsa import SPKI, cert
from test_r1_decryption import SHS, CHS, log13


@pytest.mark.parametrize('extension',[9,19,20])
@pytest.mark.parametrize('tls13',[False,True])
def test_tls_raw_public_key_certificates(run_cli,tmp_path,extension,tls13):
    version_ext=ext(43,u16(0x304)) if tls13 else b''
    sh=server_hello(version_ext+ext(extension,b'\x02'),0x1301 if tls13 else 0x2f)
    entry=vec(SPKI,3)+(vec(b'') if tls13 else b'')
    certificate=hs(11,b'\x03ctx'+vec(entry,3) if tls13 else entry)
    messages=[(False,record(22,client_hello(cipher=0x1301 if tls13 else 0x2f))),
        (True,record(22,sh))]
    for server in [True,False]:
        messages.append((server,tls13_record(SHS if server else CHS,0,certificate,22) if tls13 else record(22,certificate)))
    cap=tcp_capture(tmp_path/'raw-key.pcap',messages)
    key=tmp_path/'keys';key.write_text(log13())
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(key),'-2','-V')
    assert r.exit_code==0,r.stderr
    assert 'publicExponent: 65537' in r.stdout
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(key),'-T','fields','-e','tls.handshake.cert_type.type')
    assert r.exit_code==0,r.stderr
    assert r.stdout.splitlines()==['','0x02','','']


@pytest.mark.parametrize('context',[b'',b'context'])
def test_tls13_certificate_entry_extensions(run_cli,tmp_path,context):
    credential=u32(600)+u16(0x804)+vec(SPKI,3)+u16(0x804)+vec(b'signature')
    sct=b'\0'+b'L'*32+(1700000000000).to_bytes(8,'big')+vec(b'')+b'\x04\x03'+vec(b'sig')
    cert_ext=ext(5,b'\x01'+vec(bytes.fromhex('30030a0100'),3))+ext(18,vec(vec(sct)))+ext(34,credential)
    cert_ext+=ext(9,b'\x00')+ext(19,b'\x00')+ext(20,b'\x00')
    certificate=hs(11,vec(context,1)+vec(vec(cert(),3)+vec(cert_ext),3))
    cap=tcp_capture(tmp_path/'cert-ext.pcap',[(False,record(22,client_hello(cipher=0x1301))),
        (True,record(22,server_hello(ext(43,u16(0x304)),0x1301))),
        (True,tls13_record(SHS,0,certificate,22))])
    key=tmp_path/'keys';key.write_text(log13())
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(key),'-2','-V')
    assert r.exit_code==0,r.stderr
    assert 'Valid Time: 600' in r.stdout,r.stdout[-6500:]
    assert 'example.test' in r.stdout
    assert 'Signed Certificate Timestamp' in r.stdout


def test_tls_server_hello_extension_contexts(run_cli,tmp_path):
    extensions=ext(0,b'')+ext(5,b'')+ext(10,vec(u16(29)))+ext(11,b'\x01\x00')+ext(17,b'')
    extensions+=ext(9,b'\x00')+ext(19,b'\x00')+ext(20,b'\x00')+ext(27,b'\x02\0\x01')
    extensions+=ext(14,b'')+ext(42,b'')+ext(23,b'')
    cap=tcp_capture(tmp_path/'server-ext.pcap',[(False,record(22,client_hello())),(True,record(22,server_hello(extensions)))])
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-2','-T','fields','-e','tls.handshake.extension.type')
    assert r.exit_code==0,r.stderr
    assert r.stdout.splitlines()==['','0,5,10,11,17,9,19,20,27,14,42,23']
