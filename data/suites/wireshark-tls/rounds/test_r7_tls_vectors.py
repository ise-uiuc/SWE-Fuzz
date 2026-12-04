"""TLS extension lengths and nonstandard handshake contexts on the wire."""
import pytest
from test_r1_wire import *
from test_r1_decryption import SHS, log13
from test_r1_reassembly import dhs, dtls_record


@pytest.mark.parametrize('extension,expected', [
    (ext(3,vec(b'')), 'Trusted CA keys length: 0'),
    (ext(3,u16(1)+b'\x01'+b'h'*20), 'Dissector processed too much data (20 bytes)'),
    (ext(0xfd00,b'\x02'+u16(43)+u16(10)), 'Dissector processed too much data (2 bytes)'),
    (ext(57,vec(u16(1)+vec(qvar(3))+u16(2))), 'No more room for vector of length 2'),
    (ext(57,qvar(13)+qvar(25)+b'\0'*24+b'\x15'), 'Vector length 21 is larger than maximum 20'),
])
def test_nested_extension_vector_overruns(run_cli, tmp_path, extension, expected):
    cap = tcp_capture(tmp_path/'vectors.pcap', [(False,record(22,client_hello(extension)))])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert expected in r.stdout


@pytest.mark.parametrize('field,expected', [
    ('session', 'Malformed Packet: TLS'),
    ('ciphers', 'Vector length 32 is too large, truncating it to 13'),
    ('compression', 'Vector length 32 is too large, truncating it to 10'),
    ('extensions', 'Vector length 32 is too large, truncating it to 3'),
])
def test_client_hello_scanner_rejects_truncated_variable_fields(run_cli, tmp_path, field, expected):
    body = bytearray(u16(0x303)+CRANDOM+b'\0'+vec(u16(0x2f))+b'\1\0'+vec(ext(43,b'\2\3\4')))
    if field == 'session': body[34] = 32
    elif field == 'ciphers': body[35:37] = u16(32)
    elif field == 'compression': body[39] = 32
    else: body[45:47] = u16(32)
    cap = tcp_capture(tmp_path/'scanner.pcap',[(False,record(22,hs(1,body)))])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert expected in r.stdout


def test_dtls_hello_scanner_rejects_truncated_cookie(run_cli, tmp_path):
    body = u16(0xfefd)+CRANDOM+b'\0\x20'+vec(u16(0x2f))+b'\1\0'+vec(ext(43,b'\2\xfe\xfd'))
    cap = pcap(tmp_path/'cookie-scan.pcap',[packet(dtls_record(22,dhs(1,body)),udp=True)])
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,dtls', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Vector length 32 is too large, truncating it to 15' in r.stdout


@pytest.mark.parametrize('name', ['spdy/3.9','h2-custom-draft'])
def test_alpn_prefix_negotiation(run_cli, tmp_path, name):
    alpn = ext(16,vec(vec(name.encode(),1)))
    messages = [(False,record(22,client_hello(alpn,cipher=2))),
        (True,record(22,server_hello(alpn,cipher=2))),
        (False,record(20,b'\1'))]
    if name.startswith('h2-'):
        messages.append((False,record(23,PREFACE+h2frame(6,b'12345678')+b'\0'*20)))
    cap = tcp_capture(tmp_path/'alpn.pcap',messages)
    debug = tmp_path/'debug'
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.debug_file:'+str(debug), '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'ALPN Next Protocol: '+name in r.stdout
    assert ('(spdy)' if name.startswith('spdy') else '(http2)') in debug.read_text()
    if name.startswith('h2-'):
        assert 'Ping: 3132333435363738' in r.stdout


def test_dtls_client_hello_missing_cookie_vector(run_cli, tmp_path):
    body = u16(0xfefd)+CRANDOM+b'\0'
    cap = pcap(tmp_path/'cookie.pcap',[packet(dtls_record(22,dhs(1,body)),udp=True)])
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,dtls', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'No more room for vector of length 1' in r.stdout


def test_tls13_raw_public_key_empty_certificate_entry(run_cli, tmp_path):
    cap = tcp_capture(tmp_path/'rpk.pcap', [
        (False,record(22,client_hello(ext(20,b'\1\2'),0x1301))),
        (True,record(22,server_hello(ext(43,u16(0x304)),0x1301))),
        (True,tls13_record(SHS,0,hs(8,vec(ext(20,b'\2')))+hs(11,b'\0'+vec(u24(0),3)),22))])
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.keylog_file:'+str(keys), '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Vector length 0 is smaller than minimum 1' in r.stdout
    assert 'Handshake Protocol: Certificate' in r.stdout


@pytest.mark.parametrize('extension,expected', [
    (ext(16,vec(b'\x02h2')), 'ALPN Next Protocol: h2'),
    (ext(34,vec(u16(0x0804))), 'Signature Algorithm: rsa_pss_rsae_sha256 (0x0804)'),
    (ext(3,vec(b'\x02'+vec(b'\x30\0'))), 'Distinguished Name Length: 2'),
])
def test_extensions_in_certificate_request_context(run_cli, tmp_path, extension, expected):
    cap = tcp_capture(tmp_path/'request.pcap', [
        (False,record(22,client_hello(cipher=0x1301))),
        (True,record(22,server_hello(ext(43,u16(0x304)),0x1301))),
        (True,tls13_record(SHS,0,hs(13,b'\0'+vec(extension)),22))])
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.keylog_file:'+str(keys), '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert expected in r.stdout
