"""Unusual handshake states and nested vectors exercised by real tshark reads."""
import pytest
from test_r1_wire import *
from test_r1_decryption import CHS, SHS, log13


def test_legacy_next_protocol_message_as_first_handshake(run_cli, tmp_path):
    cap = tcp_capture(tmp_path/'next-protocol.pcap', [
        (True, record(22, hs(67, b'\x02h2\x03\0\0\0')))])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Selected Protocol: h2' in r.stdout
    assert 'Padding Length: 3' in r.stdout


def test_tls13_client_key_exchange_has_no_premaster(run_cli, tmp_path):
    cap = tcp_capture(tmp_path/'obsolete-kex.pcap', [
        (False, record(22, client_hello(cipher=0x1301))),
        (True, record(22, server_hello(ext(43,u16(0x304)),0x1301))),
        (False, tls13_record(CHS,0,hs(16,vec(b'encrypted')),22))])
    keys = tmp_path/'keys'; keys.write_text(log13())
    debug = tmp_path/'debug'
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls',
        '-o', 'tls.keylog_file:'+str(keys), '-o', 'tls.debug_file:'+str(debug), '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Handshake Protocol: Client Key Exchange' in r.stdout
    assert 'detected TLS 1.3 which has no pre-master secrets' in debug.read_text()


@pytest.mark.parametrize('body,expected', [
    (b'\x01', 'Curve Type: explicit_prime (0x01)'),
    (b'\x02', 'Curve Type: explicit_char2 (0x02)'),
    (b'\x03'+u16(23), 'Named Curve: secp256r1 (0x0017)'),
])
def test_ecjpake_server_parameters_end_at_curve(run_cli, tmp_path, body, expected):
    cap = tcp_capture(tmp_path/'jpake.pcap', [
        (False,record(22,client_hello(cipher=0xc0ff))),
        (True,record(22,server_hello(cipher=0xc0ff)+hs(12,body)))])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'EC J-PAKE Server Params' in r.stdout
    assert expected in r.stdout
    assert 'Malformed Packet' not in r.stdout


@pytest.mark.parametrize('ticket', [b'',b'previous-ticket'])
@pytest.mark.parametrize('sid', [b'',b'session'])
def test_abbreviated_handshake_renews_ticket_before_server_ccs(run_cli, tmp_path, ticket, sid):
    ch = client_hello(ext(35,ticket),cipher=2,sid=sid)
    sh = server_hello(ext(35,b''),cipher=2,sid=sid)
    cap = tcp_capture(tmp_path/'renew.pcap', [
        (False,record(22,ch)),
        (True,record(22,sh+hs(4,u32(3600)+vec(b'renewed-ticket')))+record(20,b'\1'))])
    debug = tmp_path/'debug'
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls',
        '-o', 'tls.debug_file:'+str(debug), '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Session Ticket: '+b'renewed-ticket'.hex() in r.stdout
    assert ("ssl_restore_master_key can't find master secret by Session Ticket" if ticket else
        "ssl_restore_master_key can't restore master secret using an empty Session Ticket") in debug.read_text()
    assert 'Session resumption using Session Ticket' in debug.read_text()


@pytest.mark.parametrize('kind,body,expected', [
    (13,vec(u16(0x0403)+b'x'), '1 trailing byte was unprocessed'),
    (41,vec(vec(b'iden')+b'x')+vec(vec(b'b'*32,1)), 'Dissector processed too much data (3 bytes)'),
    (5,b'\1'+vec(b'responder')+vec(b''), 'Responder ID list is not implemented'),
])
def test_more_extension_vector_errors(run_cli, tmp_path, kind, body, expected):
    cap = tcp_capture(tmp_path/'vectors.pcap',[(False,record(22,client_hello(ext(kind,body))))])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert expected in r.stdout


@pytest.mark.parametrize('kind', [54,17513,17613])
def test_extensions_in_encrypted_extensions_context(run_cli, tmp_path, kind):
    body = b'\0' if kind == 54 else b'opaque-settings'
    cap = tcp_capture(tmp_path/'context.pcap', [
        (False,record(22,client_hello(cipher=0x1301))),
        (True,record(22,server_hello(ext(43,u16(0x304)),0x1301))),
        (True,tls13_record(SHS,0,hs(8,vec(ext(kind,body))),22))])
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.keylog_file:'+str(keys),
        '-2', '-Y', 'frame.number == 3', '-T', 'fields',
        '-e', 'tls.handshake.type', '-e', 'tls.handshake.extension.type', '-e', '_ws.expert.message')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == [f'8\t{kind}\t'+('1 trailing byte was unprocessed' if kind == 54 else '')]
