"""Exercise extension vectors and version transitions with on-wire handshakes."""
import pytest
from test_r1_wire import *
from test_r1_reassembly import dtls_record, dhs
from test_r1_decryption import SHS, log13


IDENTITY = vec(vec(b'I') + u32(0))


@pytest.mark.parametrize('kind,body,message', [
    (41, b'\0', 'No more room for vector of length 2'),
    (41, vec(b'123456'), 'Vector length 6 is smaller than minimum 7'),
    (41, vec(u16(0) + b'\0'*5), 'Vector length 0 is smaller than minimum 1'),
    (41, IDENTITY, 'No more room for vector of length 2'),
    (41, IDENTITY + vec(b''), 'Vector length 0 is smaller than minimum 33'),
    (41, IDENTITY + vec(b'\x1f' + b'B'*32), 'Vector length 31 is smaller than minimum 32'),
    (41, IDENTITY + vec(b'\xff' + b'B'*32), 'Vector length 255 is too large, truncating it to 32'),
    (51, b'\0', 'No more room for vector of length 2'),
    (51, vec(b'\1'), '1 trailing byte was unprocessed'),
    (51, vec(u16(29) + u16(0)), 'Vector length 0 is smaller than minimum 1'),
    (51, vec(u16(29) + vec(b'key')), 'Key Exchange length: 3'),
    (51, b'', 'Extension: key_share (len=0)'),
    (43, b'', 'No more room for vector of length 1'),
    (43, b'\0', 'Vector length 0 is smaller than minimum 2'),
    (43, b'\1\3', 'Vector length 1 is smaller than minimum 2'),
    (43, vec(u16(0x303) + b'\0', 1), '1 trailing byte was unprocessed'),
    (43, vec(b'\3'*255, 1), 'Vector length 255 is larger than maximum 254'),
])
def test_client_extension_vector_boundaries(run_cli, tmp_path, kind, body, message):
    cap = tcp_capture(tmp_path/'vector.pcap', [(False, record(22, client_hello(ext(kind, body), 0x1301)))])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert message in r.stdout


@pytest.mark.parametrize('dtls', [False, True])
@pytest.mark.parametrize('versions', [
    (0xfefd, 0xfeff, 0x303, 0x304),
    (0x303, 0x301, 0xfefd, 0xfefc),
    (0x0a0a, 0xffff, 0x303),
])
def test_supported_versions_cross_protocol_lists(run_cli, tmp_path, dtls, versions):
    extensions = ext(43, vec(b''.join(u16(v) for v in versions), 1))
    if dtls:
        body = u16(0xfefd)+CRANDOM+b'\0\0'+vec(u16(0x1301))+b'\1\0'+vec(extensions)
        cap = pcap(tmp_path/'versions.pcap', [packet(dtls_record(22, dhs(1, body)), udp=True)])
        decode, proto = 'udp.port==8443,dtls', 'dtls'
    else:
        cap = tcp_capture(tmp_path/'versions.pcap', [(False, record(22, client_hello(extensions, 0x1301)))])
        decode, proto = 'tcp.port==8443,tls', 'tls'
    r = cli(run_cli, '-r', cap, '-d', decode, '-2', '-T', 'fields', '-e', proto+'.handshake.extensions.supported_version')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.strip() == ','.join('0x%04x' % v for v in versions)


@pytest.mark.parametrize('version', [0xfb17, 0xfb1a, 0xfefd, 0xffff])
def test_server_supported_unofficial_and_invalid_versions(run_cli, tmp_path, version):
    cap = tcp_capture(tmp_path/'selected-version.pcap', [
        (False, record(22, client_hello(ext(43, vec(u16(version), 1)), 0x1301))),
        (True, record(22, server_hello(ext(43, u16(version)), 0x1301)))])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-2', '-T', 'fields',
            '-e', 'tls.handshake.extensions.supported_version', '-e', 'tls.handshake.ciphersuite')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['0x%04x\t0x1301' % version]*2


@pytest.mark.parametrize('dtls', [False, True])
def test_server_hello_uses_forbidden_tls13_legacy_version(run_cli, tmp_path, dtls):
    version = 0xfefc if dtls else 0x304
    sh = server_hello(ext(43, u16(version)), 0x1301, version=version)
    if dtls:
        ch = u16(0xfefd)+CRANDOM+b'\0\0'+vec(u16(0x1301))+b'\1\0'+vec(ext(43, vec(u16(version), 1)))
        cap = pcap(tmp_path/'legacy.pcap', [packet(dtls_record(22, dhs(1, ch)), udp=True),
            packet(dtls_record(22, dhs(2, sh[4:])), True, True)])
        decode = 'udp.port==8443,dtls'
    else:
        cap = tcp_capture(tmp_path/'legacy.pcap', [(False, record(22, client_hello(cipher=0x1301))), (True, record(22, sh))])
        decode = 'tcp.port==8443,tls'
    r = cli(run_cli, '-r', cap, '-d', decode, '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Server Hello legacy version field specifies version 1.3, not version 1.2; some middleboxes may not be able to handle that.' in r.stdout


@pytest.mark.parametrize('draft', [18, 21])
@pytest.mark.parametrize('server', [False, True])
def test_tls13_early_draft_forbids_change_cipher_spec(run_cli, tmp_path, draft, server):
    version = 0x7f00 + draft
    sh = hs(2, u16(version)+SRANDOM+u16(0x1301)+vec(b''))
    cap = tcp_capture(tmp_path/'ccs.pcap', [
        (False, record(22, client_hello(ext(43, vec(u16(version), 1)), 0x1301))),
        (True, record(22, sh)), (server, record(20, b'\1'))])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Record type is not allowed in TLS 1.3' in r.stdout


@pytest.mark.parametrize('kind,body', [
    (9, b'\1\0'), (19, b'\1\0'), (20, b'\1\0'), (18, b'\0\0'),
    (24, b''), (43, u16(0x304)), (51, u16(29)+vec(b'key')),
    (41, u16(0)), (10, vec(u16(29))), (11, b'\1\0'),
])
def test_certificate_request_extensions_in_unusual_context(run_cli, tmp_path, kind, body):
    request = hs(13, b'\0' + vec(ext(kind, body)))
    cap = tcp_capture(tmp_path/'request.pcap', [
        (False, record(22, client_hello(cipher=0x1301))),
        (True, record(22, server_hello(ext(43, u16(0x304)), 0x1301))),
        (True, tls13_record(SHS, 0, request, 22))])
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.keylog_file:'+str(keys),
            '-2', '-Y', 'tls.handshake.type == 13', '-T', 'fields',
            '-e', 'tls.handshake.type', '-e', 'tls.handshake.extension.type')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.strip() == '13\t%d' % kind
