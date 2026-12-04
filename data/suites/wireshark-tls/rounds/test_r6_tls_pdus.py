"""TLS captures without TCP metadata and unusual decrypted record contents."""
import pytest
from test_r1_wire import *
from test_r1_decryption import SHS, log13
from test_r1_reassembly import dhs, dtls_record


def exported_capture(path, messages):
    def tlv(kind, value):
        return u16(kind)+vec(value)
    packets = []
    for server, data in messages:
        a, b = b'\x0a\0\0\1', b'\x0a\0\0\2'
        sport, dport = 12345, 8443
        if server: a, b, sport, dport = b, a, dport, sport
        tags = tlv(12,b'tls\0')+tlv(20,a)+tlv(21,b)+tlv(24,u32(2))
        tags += tlv(25,u32(sport))+tlv(26,u32(dport))+b'\0'*4
        packets.append(tags+data)
    pcap(path,packets)
    raw = path.read_bytes()
    path.write_bytes(raw[:20]+struct.pack('<I',252)+raw[24:])
    return path


@pytest.mark.parametrize('established', [False,True])
@pytest.mark.parametrize('data', [b'\x16',b'\x16\3\3',record(22,hs(0,b''))[:-1]])
def test_exported_tls_pdu_truncation_without_tcp_reassembly(run_cli, tmp_path, established, data):
    messages = [(True,record(22,server_hello()))] if established else []
    cap = exported_capture(tmp_path/'pdus.pcap',messages+[(True,data)])
    r = cli(run_cli, '-r', cap, '-2', '-T', 'fields', '-e', 'tls.handshake.type', '-e', 'frame.encap_type')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == (['2\t155'] if established else [])+['\t155']


def test_exported_tls_pdu_can_decrypt_application_data(run_cli, tmp_path):
    app = b'GET /exported-pdu HTTP/1.1\r\nHost: example.test\r\n\r\n'
    cap = exported_capture(tmp_path/'application.pcap',[(True,record(22,server_hello(cipher=2))),
        (False,record(20,b'\1')+record(23,app+b'\0'*20))])
    r = cli(run_cli, '-r', cap, '-d', 'tls.port==8443,http', '-2', '-T', 'fields',
        '-e', 'http.request.uri', '-e', 'tls.record.content_type')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['\t22','/exported-pdu\t20,23']


@pytest.mark.parametrize('clear', [b'',b'\0'*16,b'\x17'])
def test_tls13_empty_and_padding_only_plaintext(run_cli, tmp_path, clear):
    hdr = b'\x17\3\3'+u16(len(clear)+16)
    encrypted = hdr+aes(label(SHS,'key',16),clear,9,label(SHS,'iv',12),hdr,16)
    cap = tcp_capture(tmp_path/'empty.pcap',[(False,record(22,client_hello(cipher=0x1301))),
        (True,record(22,server_hello(ext(43,u16(0x304)),0x1301))), (True,encrypted)])
    keys = tmp_path/'keys'; keys.write_text(log13())
    debug = tmp_path/'debug'
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.keylog_file:'+str(keys),
        '-o', 'tls.debug_file:'+str(debug), '-2', '-Y', 'frame.number == 3', '-T', 'fields',
        '-e', 'tls.record.length', '-e', 'tls.record.content_type', '-e', 'data.data')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.strip('\n') == str(len(clear)+16)+'\t\t'
    if clear == b'\0'*16:
        assert 'there is no room for content type!' in debug.read_text()


@pytest.mark.parametrize('dtls', [False,True])
def test_client_hello_incorrectly_claims_tls13_legacy_version(run_cli, tmp_path, dtls):
    if dtls:
        body = u16(0xfefc)+CRANDOM+b'\0\0'+vec(u16(0x1301))+b'\1\0'+vec(ext(43,b'\2\xfe\xfc'))
        cap = pcap(tmp_path/'version.pcap',[packet(dtls_record(22,dhs(1,body)),udp=True)])
    else:
        cap = tcp_capture(tmp_path/'version.pcap',[(False,record(22,client_hello(ext(43,b'\2\3\4'),0x1301,0x304)))])
    r = cli(run_cli, '-r', cap, '-d', ('udp.port==8443,dtls' if dtls else 'tcp.port==8443,tls'),
        '-2', '-T', 'fields', '-e', ('dtls' if dtls else 'tls')+'.handshake.client_version_error')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.strip() == '1'


@pytest.mark.parametrize('greeting', [False,True])
def test_imap_implicit_tls_from_midstream_capture(run_cli, tmp_path, greeting):
    messages = [(True,b'* OK ready\r\n')] if greeting else []
    messages += [(False,record(22,client_hello(cipher=2))), (True,record(22,server_hello(cipher=2))),
        (False,record(20,b'\1')+record(23,b'A1 NOOP\r\n'+b'\0'*20))]
    cap = tcp_capture(tmp_path/'imap.pcap',messages,143)
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==143,imap', '--disable-heuristic', 'tls_tcp',
        '-o', 'imap.ssl_heuristic:TRUE', '-2', '-T', 'fields',
        '-e', 'tls.handshake.type', '-e', 'tls.record.content_type', '-z', 'follow,tls,ascii,0')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines()[:len(messages)] == (['\t'] if greeting else [])+['1\t22','2\t22','\t20,23']
    assert 'A1 NOOP' in r.stdout
