import pytest
from test_r1_wire import *
from test_r1_ech import ech_config, outer_hello
from test_r1_decryption import prf, SHS, CHS, CAS, log13
from test_r1_ciphers import legacy_prf


@pytest.mark.parametrize('mapped',[False,True])
def test_decrypted_records_without_application_desegmentation(run_cli,tmp_path,mapped):
    app = b'GET /whole-record HTTP/1.1\r\nHost: example.test\r\n\r\n' if mapped else b'\xffopaque'
    cap = tcp_capture(tmp_path/'whole.pcap',[(True,record(22,server_hello(cipher=2))),
        (False,record(20,b'\x01')+record(23,app+b'\0'*20))])
    opts = ['-d','tls.port==8443,http'] if mapped else []
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls',*opts,
        '-o','tls.desegment_ssl_application_data:FALSE','-2','-T','fields',
        '-e','http.request.uri','-e','data.data','-e','tls.record.sequence_number')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.splitlines() == ['\t\t','/whole-record\t\t0' if mapped else '\t\t0']


@pytest.mark.parametrize('tail',[b'\x16\x03\x03',b'\x16\x03\x03\x00\x10short'])
def test_partial_tls_records_with_reassembly_disabled(run_cli,tmp_path,tail):
    cap = tcp_capture(tmp_path/'partial.pcap',[(False,record(22,client_hello())+tail)])
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.desegment_ssl_records:FALSE',
        '-T','fields','-e','tls.handshake.type','-e','tls.segment.data')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.strip('\n') == '1\t'+(tail.hex() if len(tail)>3 else '')


def test_tls_record_truncated_by_capture_snaplen(run_cli,tmp_path):
    sh = record(22,server_hello(cipher=2))
    app = record(20,b'\x01')+record(23,b'GET /truncated HTTP/1.1\r\n\r\n'+b'\0'*20)
    packets = [packet(sh,True),packet(app,seq=1)]
    raw = struct.pack('<IHHIIII',0xa1b2c3d4,2,4,0,0,262144,1)
    for i,p in enumerate(packets):
        captured = p if i==0 else p[:-10]
        raw += struct.pack('<IIII',1700000000+i,0,len(captured),len(p))+captured
    cap = tmp_path/'snaplen.pcap';cap.write_bytes(raw)
    debug = tmp_path/'debug'
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.debug_file:'+str(debug),
        '-o','tcp.desegment_tcp_streams:FALSE','-2','-V')
    assert r.exit_code == 0,r.stderr
    assert 'decrypt_ssl3_record: record truncated' in debug.read_text()
    assert 'Packet size limited during capture' in r.stdout


@pytest.mark.parametrize('kind,body',[(22,b'\xff'),(22,b'\x14\0\0\0'),(24,b'\x01\0\x01x'+b'p'*16)])
def test_decrypted_handshake_and_heartbeat_records(run_cli,tmp_path,kind,body):
    # The NULL cipher retains the record content, so we can exercise real decryption.
    cap = tcp_capture(tmp_path/'heartbeat.pcap',[(True,record(22,server_hello(cipher=2))),
        (True,record(20,b'\x01')+record(kind,body+b'\0'*20))])
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-2','-V')
    assert r.exit_code == 0,r.stderr
    expected = 'Heartbeat Request' if kind==24 else 'Finished' if body[0]==20 else 'Encrypted Handshake Message (fragment)'
    assert expected in r.stdout


@pytest.mark.parametrize('version',[0x300,0x301])
@pytest.mark.parametrize('ignore',[False,True])
@pytest.mark.parametrize('compression',[0,7])
def test_sslv3_bad_mac_and_unsupported_compression(run_cli,tmp_path,version,ignore,compression):
    master = b'\x99'*48
    kb = legacy_prf(master,b'key expansion',SRANDOM+CRANDOM,40,version)
    app = b'GET /bad-mac HTTP/1.1\r\nHost: example.test\r\n\r\n'
    cap = tcp_capture(tmp_path/'mac.pcap',[(False,record(22,client_hello(cipher=2,version=version),version)),
        (True,record(22,server_hello(cipher=2,version=version,compression=compression),version)),
        (False,record(20,b'\x01',version)+record(23,app+b'\0'*20,version))])
    key = tmp_path/'keys';key.write_text('CLIENT_RANDOM '+CRANDOM.hex()+' '+master.hex()+'\n')
    debug = tmp_path/'debug'
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(key),
        '-o','tls.debug_file:'+str(debug),'-o','tls.ignore_ssl_mac_failed:'+str(ignore).upper(),
        '-2','-q','-z','follow,tls,ascii,0')
    assert r.exit_code == 0,r.stderr
    if compression:
        assert 'unsupported compression method 7' in debug.read_text()
    assert 'ssl_decrypt_record: mac failed' in debug.read_text()
    if ignore:
        assert 'mac failed, but ignored for troubleshooting' in debug.read_text()
    assert ('GET /bad-mac HTTP/1.1' in r.stdout) == (ignore and not compression)


@pytest.mark.parametrize('variant',['missing','duplicate','self_reference','empty'])
def test_ech_inner_outer_extension_reference_errors(run_cli,tmp_path,variant):
    config = ech_config();secret = b'\xaa'*32
    refs = ext(0xfd00,b'\x02'+u16(0x9999)) if variant=='missing' else ext(0xfd00,b'\x02'+u16(0xfe0d)) if variant=='self_reference' else ext(0xfd00,b'') if variant=='empty' else ext(0xfd00,b'\x02'+u16(43))*2
    inner = client_hello(ext(0,vec(b'\0'+vec(b'private.test')))+ext(0xfe0d,b'\x01')+refs,0x1301)
    hello = outer_hello(inner[4:],config,secret)
    cap = tcp_capture(tmp_path/'ech.pcap',[(False,record(22,hello))])
    key = tmp_path/'keys';key.write_text('ECH_SECRET '+CRANDOM.hex()+' '+secret.hex()+'\nECH_CONFIG '+CRANDOM.hex()+' '+config.hex()+'\n')
    debug = tmp_path/'debug'
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(key),
        '-o','tls.debug_file:'+str(debug),'-2','-T','fields','-e','tls.handshake.extensions_server_name')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.strip() == 'public.test,private.test'
    if variant != 'empty':
        message = {'missing':'was not found in ClientHelloOuter','duplicate':'only a single "ech_outer_extensions" extension is allowed',
            'self_reference':'encrypted_client_hello cannot appear within ech_outer_extensions'}[variant]
        assert message in debug.read_text()


def test_tls13_client_end_of_early_data_handshake(run_cli,tmp_path):
    early = b'\x55'*32
    ch = client_hello(ext(43,b'\x02\x03\x04')+ext(42,b''),0x1301)
    sh = server_hello(ext(43,u16(0x304)),0x1301)
    cap = tcp_capture(tmp_path/'end-early.pcap',[(False,record(22,ch)),
        (False,tls13_record(early,0,b'GET /early HTTP/1.1\r\n\r\n')),(True,record(22,sh)),
        (True,tls13_record(SHS,0,hs(8,b'\0\0')+hs(20,b'v'*32),22)),
        (False,tls13_record(CHS,0,hs(5,b'')+hs(20,b'v'*32),22)),
        (False,tls13_record(CAS,0,b'GET /after-early HTTP/1.1\r\n\r\n'))])
    key = tmp_path/'keys';key.write_text(log13())
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(key),'-2','-V','-z','follow,tls,ascii,0')
    assert r.exit_code == 0,r.stderr
    assert 'Handshake Protocol: End of Early Data' in r.stdout
    assert 'GET /after-early HTTP/1.1' in r.stdout
