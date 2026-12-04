import pytest
from test_r1_wire import *
from test_r1_decryption import SHS, SAS, log13
from test_r2_dtls13 import hkdf_label


@pytest.mark.parametrize('draft',[18,19,21,24,25])
def test_tls13_historical_draft_record_keys(run_cli,tmp_path,draft):
    version=0x7f00+draft
    ch=client_hello(ext(43,vec(u16(version),1)),0x1301)
    sh=(u16(version)+SRANDOM+u16(0x1301)+vec(b'') if draft<22 else server_hello(ext(43,u16(version)),0x1301)[4:])
    app=b'GET /draft HTTP/1.1\r\nHost: example.test\r\n\r\n'
    def encrypted(data,seq=0,kind=23):
        prefix=b'TLS 1.3, ' if draft<20 else b'tls13 '
        key=hkdf_label(SHS,'key',16,prefix=prefix)
        iv=hkdf_label(SHS,'iv',12,prefix=prefix)
        clear=data+bytes([kind])
        hdr=b'\x17\x03\x03'+u16(len(clear)+16)
        nonce=(int.from_bytes(iv,'big')^seq).to_bytes(12,'big')
        return hdr+aes(key,clear,9,nonce,hdr if draft>=25 else b'',16)
    ticket=hs(4,u32(30)+u32(0)+(b'\0' if draft>=21 else b'')+vec(b'ticket')+vec(b''))
    cap=tcp_capture(tmp_path/'draft.pcap',[(False,record(22,ch)),(True,record(22,hs(2,sh))),
        (True,encrypted(ticket,0,22)),(True,encrypted(app,1))])
    keys=tmp_path/'keys';keys.write_text(log13())
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),'-2','-V','-z','follow,tls,ascii,0')
    assert r.exit_code==0,r.stderr
    assert 'GET /draft HTTP/1.1' in r.stdout
    assert 'Handshake Protocol: New Session Ticket' in r.stdout


@pytest.mark.parametrize('version',[0x7f12,0x7f13,0x304])
def test_tls_old_hello_retry_request(run_cli,tmp_path,version):
    body=u16(version)+(u16(0x1301) if version in (0x7f13,0x304) else b'')+vec(ext(44,vec(b'cookie'))+ext(51,u16(29)))
    cap=tcp_capture(tmp_path/'retry.pcap',[(False,record(22,client_hello(cipher=0x1301))),
        (True,record(22,hs(6,body)))])
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-2','-V')
    assert r.exit_code==0,r.stderr
    assert 'Handshake Protocol: Hello Retry Request' in r.stdout
    assert 'Cookie: 636f6f6b6965' in r.stdout


@pytest.mark.parametrize('protocol',['smtp','pop'])
def test_tls_starttls_upgrade_and_second_pass(run_cli,tmp_path,protocol):
    port={'smtp':25,'imap':143,'pop':110}[protocol]
    exchange={'smtp':[(True,b'220 server ESMTP\r\n'),(False,b'STARTTLS\r\n'),(True,b'220 Ready to start TLS\r\n')],
        'imap':[(True,b'* OK server ready\r\n'),(False,b'A1 starttls\r\n'),(True,b'A1 OK Begin TLS\r\n')],
        'pop':[(True,b'+OK server ready\r\n'),(False,b'STLS\r\n'),(True,b'+OK Begin TLS\r\n')]}[protocol]
    exchange.extend([(False,record(22,client_hello(ext(0,vec(b'\0'+vec(b'upgrade.example')))))),
        (True,record(22,server_hello()))])
    cap=tcp_capture(tmp_path/'starttls.pcap',exchange,port)
    r=cli(run_cli,'-r',cap,'-2','-T','fields','-e','tls.handshake.type','-e','tls.handshake.extensions_server_name')
    assert r.exit_code==0,r.stderr
    assert r.stdout.splitlines()==['\t','\t','\t','1\tupgrade.example','2\t']


@pytest.mark.parametrize('exporter',[False,True])
def test_tls13_nts_key_exporter(run_cli,tmp_path,exporter):
    alpn=ext(16,vec(b'\x07ntske/1'))
    wire=u16(0x8001)+vec(u16(0))+u16(4)+vec(u16(15))+u16(5)+vec(b'cookie')+u16(0x8000)+vec(b'')
    cap=tcp_capture(tmp_path/'nts.pcap',[(False,record(22,client_hello(alpn,0x1301))),
        (True,record(22,server_hello(ext(43,u16(0x304)),0x1301))),
        (True,tls13_record(SHS,0,hs(8,vec(alpn))+hs(20,b'v'*32),22)),
        (True,tls13_record(SAS,0,wire))],4460)
    keys=tmp_path/'keys';keys.write_text(''.join(line+'\n' for line in log13().splitlines() if exporter or not line.startswith('EXPORTER_SECRET ')))
    r=cli(run_cli,'-r',cap,'-d','tcp.port==4460,tls','-o','tls.keylog_file:'+str(keys),'-o','nts-ke.extract_keys:TRUE',
        '-2','-T','fields','-e','nts-ke.type','-e','nts-ke.cookie')
    assert r.exit_code==0,r.stderr
    assert r.stdout.splitlines()==['\t','\t','\t','1,4,5,0\t636f6f6b6965']
