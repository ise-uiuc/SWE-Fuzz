import pytest
from test_r1_wire import *
from test_r1_decryption import log13, SHS


@pytest.mark.parametrize('split',[False,True])
def test_http2_preface_on_http_port(run_cli,tmp_path,split):
    request = PREFACE+h2frame(4)+h2frame(1,b'\x82\x86\x84',5,1)
    messages = [(False,request[:16]),(False,request[16:])] if split else [(False,request)]
    messages += [(True,h2frame(4)),(True,h2frame(1,b'\x88',5,1))]
    cap = tcp_capture(tmp_path/'http-port.pcap',messages,80)
    r = cli(run_cli,'-r',cap,'--disable-heuristic','http2_tcp','-2','-T','fields','-e','http2.type','-e','http2.headers.status')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.splitlines() == (['\t','4,1\t','4\t','1\t200'] if split else ['4,1\t','4\t','1\t200'])


def test_http2_h2c_upgrade_settings(run_cli,tmp_path):
    cap = tcp_capture(tmp_path/'upgrade.pcap',[
        (False,b'GET / HTTP/1.1\r\nHost: example.test\r\nConnection: Upgrade, HTTP2-Settings\r\nUpgrade: h2c\r\nHTTP2-Settings: AAMAAABkAAQAAP__\r\n\r\n'),
        (True,b'HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: h2c\r\n\r\n'),
        (False,PREFACE+h2frame(4)),(True,h2frame(4)+h2frame(1,b'\x88',5,1))],80)
    r = cli(run_cli,'-r',cap,'-2','-T','fields','-e','http2.settings.max_concurrent_streams','-e','http2.settings.initial_window_size','-e','http2.headers.status')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.splitlines() == ['100\t65535\t','\t\t','\t\t','\t\t200']


@pytest.mark.parametrize('origin',['path','body','reference','unknown'])
@pytest.mark.parametrize('enabled',[True,False])
def test_http2_3gpp_notification_imsi_tracking(run_cli,tmp_path,origin,enabled):
    imsi = '001010123456789'
    path = '/imsi-'+imsi if origin == 'path' else '/sm-contexts/ctx1' if origin == 'reference' else '/subscriptions'
    body = b'{"supi":"imsi-001010123456789","notifyUri":"https://notify.test/callback"}' if origin == 'body' else b'{"notifyUri":"https://notify.test/callback"}'
    messages = []
    if origin == 'reference':
        messages = [(False,PREFACE+h2frame(1,b'\x83\x86'+header(4,'/imsi-'+imsi),5,1)),
            (True,h2frame(1,b'\x88'+header('location','/sm-contexts/ctx1'),5,1))]
    request = b'\x83\x86'+header(4,path)+header(31,'application/json')
    messages += [(False,(b'' if messages else PREFACE)+h2frame(1,request,4,3)),
        (False,h2frame(0,body,1,3)),
        (True,h2frame(1,b'\x83\x86'+header(4,'/callback')+header(31,'application/json'),4,5)),
        (True,h2frame(0,b'{"notifyUri":"https://notify.test/second"}',1,5))]
    cap = tcp_capture(tmp_path/'notify.pcap',messages,8080)
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2','-o','http2.3gpp_session:'+str(enabled).upper(),
        '-2','-V')
    assert r.exit_code == 0,r.stderr
    # The callback request inherits the IMSI from the earlier JSON notifyUri.
    callback = r.stdout[r.stdout.rfind('Frame '):]
    assert 'notifyUri: https://notify.test/second' in callback
    assert ('Association IMSI: '+imsi in callback) == (enabled and origin != 'unknown')


def test_postgres_direct_tls_appdata(run_cli,tmp_path):
    startup = u32(8+len(b'user\0alice\0\0'))+u32(0x30000)+b'user\0alice\0\0'
    # NULL encryption allows a reproducible mid-session record without secrets.
    cap = tcp_capture(tmp_path/'postgres.pcap',[(False,record(22,client_hello(cipher=2))),
        (True,record(22,server_hello(cipher=2))),(False,record(20,b'\x01')+record(23,startup+b'\0'*20))],5432)
    r = cli(run_cli,'-r',cap,'-o','tls.ignore_ssl_mac_failed:TRUE','-2','-V')
    assert r.exit_code == 0,r.stderr
    assert 'Parameter value: alice' in r.stdout
    assert 'PostgreSQL' in r.stdout


def test_tls_export_session_keys_from_dsb(run_cli,tmp_path):
    ch,sh = record(22,client_hello(cipher=0x1301)),record(22,server_hello(ext(43,u16(0x304)),0x1301))
    cap = pcapng(tmp_path/'secrets.pcapng',[packet(ch),packet(sh,True),
        packet(tls13_record(SHS,0,hs(8,b'\0\0'),22),True,seq=1+len(sh))],log13().encode())
    exported = tmp_path/'exported.keys'
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','--export-tls-session-keys',exported,'-2','-V')
    assert r.exit_code == 0,r.stderr
    expected = 'SERVER_HANDSHAKE_TRAFFIC_SECRET '+CRANDOM.hex()+' '+SHS.hex()
    assert expected in exported.read_text().splitlines()
    assert 'Handshake Protocol: Encrypted Extensions' in r.stdout
