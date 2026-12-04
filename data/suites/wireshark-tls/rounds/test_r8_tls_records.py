"""Record-layer edges before a negotiated version and inside TLS 1.3."""
import pytest
from test_r1_wire import *
from test_r1_decryption import SHS, log13


def test_unknown_payload_after_non_authoritative_client_hello(run_cli, tmp_path):
    cap = tcp_capture(tmp_path/'continuation.pcap', [(False,record(22,client_hello())+b'\x7e\0\0\0\0garbage')])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-2', '-T', 'fields', '-e', '_ws.col.Info')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['Client Hello, Continuation Data']


@pytest.mark.parametrize('desegment', [False, True])
def test_split_header_after_non_authoritative_client_hello(run_cli, tmp_path, desegment):
    alert = record(21,b'\2\x28')
    cap = tcp_capture(tmp_path/'partial.pcap', [(False,record(22,client_hello())+alert[:3]), (False,alert[3:])])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.desegment_ssl_records:'+str(desegment).upper(),
            '-2', '-T', 'fields', '-e', 'tls.handshake.type', '-e', 'tls.alert_message.desc')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['1\t', '\t40' if desegment else '\t']


@pytest.mark.parametrize('kind', [0, 127, 255])
def test_sslv3_unrecognized_record_type(run_cli, tmp_path, kind):
    cap = tcp_capture(tmp_path/'ssl3.pcap', [(True,record(22,server_hello(version=0x300),0x300)+record(kind,b'opaque',0x300))])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-2', '-T', 'fields', '-e', 'tls.record.content_type', '-e', '_ws.col.Info')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['22\tServer Hello, Continuation Data']


@pytest.mark.parametrize('kind', [0, 20, 24, 25, 26, 127, 255])
def test_tls13_decrypted_inner_content_type(run_cli, tmp_path, kind):
    cap = tcp_capture(tmp_path/'inner.pcap', [(False,record(22,client_hello(cipher=0x1301))),
        (True,record(22,server_hello(ext(43,u16(0x304)),0x1301))),
        (True,tls13_record(SHS,0,b'\1'+b'x'*20,kind))])
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.keylog_file:'+str(keys), '-2',
            '-Y', 'frame.number == 3', '-T', 'fields', '-e', 'tls.record.content_type', '-e', '_ws.expert.message')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == [str(120 if kind == 0 else kind)+ ('\tRecord type is not allowed in TLS 1.3' if kind==24 else '\t')]
