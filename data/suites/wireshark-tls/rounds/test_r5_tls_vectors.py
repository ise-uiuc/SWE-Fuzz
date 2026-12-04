"""Nested-vector errors and unusual handshake contexts through tshark."""
import pytest
from test_r1_wire import *
from test_r1_decryption import SHS, SAS, log13
from test_r1_rsa import SPKI
from test_r1_reassembly import dtls_record, dhs


@pytest.mark.parametrize('kind,body,message', [
    (0, vec(b'\0\0'), 'No more room for vector of length 2'),
    (3, b'', 'No more room for vector of length 2'),
    (3, vec(b'\2\0'), 'No more room for vector of length 2'),
    (3, vec(b'\2'+u16(20)+b'\x30\0'), 'Vector length 20 is too large, truncating it to 2'),
    (3, vec(b'\1'+b'x'*20)[:-1]+b'\0', 'Trusted CA Key'),
    (10, vec(u16(29))+b'xx', 'Dissector processed too much data (2 bytes)'),
    (10, vec(u16(29)+b'x'), '1 trailing byte was unprocessed'),
    (24, b'\0\x0e\5\0', 'Vector length 5 is too large, truncating it to 1'),
    (47, vec(b'\0'), 'No more room for vector of length 2'),
    (47, vec(b'\0\0'), 'Vector length 0 is smaller than minimum 1'),
    (48, b'\0', 'No more room for vector of length 2'),
    (48, vec(b'\0'), 'Vector length 0 is smaller than minimum 1'),
    (48, vec(b'\x03\x06\x01\x2a'), 'No more room for vector of length 2'),
    (48, vec(b'\x03\x06\x01\x2a'+u16(9)), 'Vector length 9 is too large, truncating it to 0'),
    (17513, vec(b'\0\0'), 'Vector length 0 is smaller than minimum 1'),
    (17613, b'\0', 'No more room for vector of length 2'),
    (17613, vec(b'\x05a'), 'Vector length 5 is too large, truncating it to 1'),
    (51, vec(u16(0x0a0a)+vec(b'key')), 'Key Exchange length: 3'),
])
def test_nested_extension_vector_errors(run_cli, tmp_path, kind, body, message):
    cap = tcp_capture(tmp_path/'vectors.pcap', [(False, record(22, client_hello(ext(kind, body))))])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert message in r.stdout


@pytest.mark.parametrize('context', ['encrypted_extensions', 'certificate_request', 'certificate'])
@pytest.mark.parametrize('kind,body', [
    (14, vec(u16(1))+b'\0'), (23, b''), (22, b''),
    (43, u16(0x304)), (18, b'\0\0'), (5, b'\1'+vec(b'', 3)),
    (0xfe0d, b'\0'+u16(1)+u16(1)+b'\1'+vec(b'k'*32)+vec(b'p'*32)),
])
def test_extension_handshake_contexts(run_cli, tmp_path, context, kind, body):
    extensions = ext(kind, body)
    if context == 'encrypted_extensions':
        message = hs(8, vec(extensions))
        msgtype = 8
    elif context == 'certificate_request':
        message = hs(13, b'\0'+vec(extensions))
        msgtype = 13
    else:
        # Empty DER certificate is sufficient to reach its extension vector.
        message = hs(11, b'\0'+vec(vec(b'\x30\0', 3)+vec(extensions), 3))
        msgtype = 11
    cap = tcp_capture(tmp_path/'contexts.pcap', [
        (False, record(22, client_hello(cipher=0x1301))),
        (True, record(22, server_hello(ext(43, u16(0x304)), 0x1301))),
        (True, tls13_record(SHS, 0, message, 22))])
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.keylog_file:'+str(keys),
            '-2', '-Y', 'tls.handshake.type == '+str(msgtype), '-T', 'fields',
            '-e', 'tls.handshake.type', '-e', 'tls.handshake.extension.type')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.strip() == f'{msgtype}\t{kind}'


@pytest.mark.parametrize('signature', [b'', b'signed'])
def test_delegated_credential_signature_vector(run_cli, tmp_path, signature):
    credential = u32(3600)+u16(0x804)+vec(SPKI, 3)+u16(0x804)+vec(signature)
    cap = tcp_capture(tmp_path/'credential.pcap', [(True, record(22, server_hello(ext(34, credential))))])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Signature Algorithm: rsa_pss_rsae_sha256 (0x0804)' in r.stdout
    assert ('Vector length 0 is smaller than minimum 1' in r.stdout) == (signature == b'')


@pytest.mark.parametrize('kind', [20, 21, 22])
def test_forbidden_empty_tls_record(run_cli, tmp_path, kind):
    cap = tcp_capture(tmp_path/'empty.pcap', [(False, record(22, client_hello())),
        (True, record(22, server_hello())), (False, record(kind, b'')+record(23, b'x'))])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    name = {20: 'Change Cipher Spec', 21: 'Alert', 22: 'Handshake'}[kind]
    assert f'Zero-length {name} fragments are not allowed' in r.stdout


@pytest.mark.parametrize('tls13', [False, True])
def test_oversized_ciphertext_and_plaintext(run_cli, tmp_path, tls13):
    data = b'x'*18433
    if tls13:
        messages = [(False, record(22, client_hello(cipher=0x1301))),
            (True, record(22, server_hello(ext(43, u16(0x304)), 0x1301))),
            (True, tls13_record(SHS, 0, hs(20, b'v'*32), 22)),
            (True, tls13_record(SAS, 0, data))]
    else:
        messages = [(False, record(22, client_hello(cipher=2))),
            (True, record(22, server_hello(cipher=2))), (True, record(20, b'\1')),
            (True, record(23, data+b'\0'*20))]
    cap = tcp_capture(tmp_path/'oversized.pcap', messages)
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.keylog_file:'+str(keys),
            '-o', 'tls.ignore_ssl_mac_failed:TRUE', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert f'TLSCiphertext length MUST NOT exceed 2^14 + {256 if tls13 else 2048}' in r.stdout
    assert 'TLSPlaintext length MUST NOT exceed 2^14' in r.stdout


@pytest.mark.parametrize('ipv6', [False, True])
def test_sni_populates_address_resolution(run_cli, tmp_path, ipv6):
    hello = record(22, client_hello(ext(0, vec(b'\0'+vec(b'resolved.test')))))
    raw = packet(hello)
    if ipv6:
        a, b = bytes.fromhex('20010db8000000000000000000000001'), bytes.fromhex('20010db8000000000000000000000002')
        tcp = raw[34:]
        tcp = tcp[:16]+b'\0\0'+tcp[18:]
        tcp = tcp[:16]+u16(checksum(a+b+u32(len(tcp))+b'\0\0\0\6'+tcp))+tcp[18:]
        raw = raw[:12]+b'\x86\xdd'+u32(0x60000000)+u16(len(tcp))+b'\6\x40'+a+b+tcp
    cap = pcap(tmp_path/'sni.pcap', [raw])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-N', 'n', '-o',
            'nameres.handshake_sni_addr_resolution:TRUE', '-o',
            'nameres.use_external_name_resolver:FALSE', '-2', '-T', 'fields',
            '-e', 'tls.handshake.extensions_server_name', '-e', 'ipv6.dst_host' if ipv6 else 'ip.dst_host')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.strip() == 'resolved.test\tresolved.test'
