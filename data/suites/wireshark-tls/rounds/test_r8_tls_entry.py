"""CLI cases for version detection and partially captured handshakes."""
import pytest
from test_r1_wire import *
from test_r1_reassembly import dhs, dtls_record
from test_r1_decryption import log13


@pytest.mark.parametrize('dtls', [False, True])
@pytest.mark.parametrize('kind', [3, 254, 255])
def test_non_authoritative_handshake_types(run_cli, tmp_path, dtls, kind):
    body = u16(0xfefd)+b'\0' if kind == 3 else b'x'*32
    wire = dtls_record(22, dhs(kind, body)) if dtls else record(22, hs(kind, body))
    cap = pcap(tmp_path/'types.pcap', [packet(wire, udp=dtls)])
    debug = tmp_path/'debug'
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,dtls' if dtls else 'tcp.port==8443,tls',
            '-o', 'tls.debug_file:'+str(debug), '-V')
    assert r.exit_code == 0, r.stderr
    assert ('Hello Verify Request' if kind == 3 else 'Handshake Protocol' if dtls else 'Encrypted Handshake Message') in r.stdout
    assert ('ssl_try_set_version found version' in debug.read_text()) == (dtls and kind == 3)


@pytest.mark.parametrize('version', [0x300, 0x301, 0x302, 0x303, 0x101])
@pytest.mark.parametrize('separate', [False, True])
def test_short_header_after_authoritative_version(run_cli, tmp_path, version, separate):
    first = record(22, server_hello(version=version), version)
    tail = b'\x16'+u16(version)
    messages = [(True, first), (True, tail)] if separate else [(True, first+tail)]
    cap = tcp_capture(tmp_path/'short.pcap', messages)
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.desegment_ssl_records:FALSE',
            '-2', '-T', 'fields', '-e', 'tls.handshake.type', '-e', 'tcp.len')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == (['2\t'+str(len(first)), '\t3'] if separate else ['2\t'+str(len(first)+3)])


@pytest.mark.parametrize('dtls', [False, True])
def test_tls13_server_hello_without_client_random(run_cli, tmp_path, dtls):
    sh = server_hello(ext(43, u16(0xfefc if dtls else 0x304)), 0x1301,
                      version=0xfefd if dtls else 0x303)
    wire = dtls_record(22, dhs(2, sh[4:])) if dtls else record(22, sh)
    cap = pcap(tmp_path/'server-only.pcap', [packet(wire, True, dtls)])
    keys = tmp_path/'keys'; keys.write_text(log13())
    debug = tmp_path/'debug'
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,dtls' if dtls else 'tcp.port==8443,tls',
            '-o', 'tls.keylog_file:'+str(keys), '-o', 'tls.debug_file:'+str(debug), '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Handshake Protocol: Server Hello' in r.stdout
    assert ('ssl_set_cipher found CIPHER 0x1301 TLS_AES_128_GCM_SHA256' if dtls else 'tls13_load_secret missing Client Random') in debug.read_text()


def test_keylog_directory_read_error(run_cli, tmp_path):
    cap = tcp_capture(tmp_path/'keylog.pcap', [(False, record(22, client_hello())),
                                             (True, record(22, server_hello()))])
    keys = tmp_path/'keylog-dir'; keys.mkdir()
    debug = tmp_path/'debug'
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.keylog_file:'+str(keys),
            '-o', 'tls.debug_file:'+str(debug), '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Handshake Protocol: Server Hello' in r.stdout
    assert 'ssl_load_keyfile Error while reading key log file, closing it!' in debug.read_text()


def test_tls_debug_log_to_stderr(run_cli, tmp_path):
    cap = tcp_capture(tmp_path/'debug.pcap', [(False, record(22, client_hello()))])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.debug_file:-', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Wireshark SSL debug log' in r.stderr
    assert 'dissect_ssl enter frame #1 (first time)' in r.stderr
    assert 'Handshake Protocol: Client Hello' in r.stdout


@pytest.mark.parametrize('version', [0x301, 0x303])
@pytest.mark.parametrize('declared_version', [2, 0x301, 0x9999])
def test_ssl2_hello_after_tls_version_is_known(run_cli, tmp_path, version, declared_version):
    hello = b'\1'+u16(declared_version)+u16(3)+u16(0)+u16(32)+u24(0x010080)+CRANDOM
    cap = tcp_capture(tmp_path/'compatible.pcap', [(True, record(22, server_hello(version=version), version)),
        (False, u16(0x8000 | len(hello))+hello)])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert ('SSLv2 Record Layer: Encrypted Data' if declared_version == 0x9999 else 'SSLv2 Record Layer: Client Hello') in r.stdout
    assert ('Cipher Spec: SSL2_RC4_128_WITH_MD5 (0x010080)' in r.stdout) == (declared_version != 0x9999)
