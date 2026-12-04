import pytest
from test_r1_wire import *
from test_r1_decryption import SHS, log13
from test_r1_ech import ech_config
from test_r1_rsa import der, sequence, dint, SIG_ALG, SPKI


@pytest.mark.parametrize('version', [0x300, 0x301, 0x302, 0x303, 0x101])
@pytest.mark.parametrize('kind', [0, 25, 26])
def test_unknown_and_dtls_record_types_in_established_tls(run_cli, tmp_path, version, kind):
    cap = tcp_capture(tmp_path/'types.pcap', [(True, record(22, server_hello(version=version), version)),
        (True, record(kind, b'\xff', version))])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-2', '-T', 'fields',
        '-e', 'tls.record.content_type', '-e', '_ws.col.Info')
    assert r.exit_code == 0, r.stderr
    last = r.stdout.splitlines()[-1]
    if kind == 0:
        assert last == '\t'+('Continuation Data' if version == 0x300 else 'Ignored Unknown Record')
    else:
        assert last.split('\t')[0] == str(kind)


@pytest.mark.parametrize('types', [(255,), (0,255), (3,), (254,), (67,), (5,)])
def test_decrypted_handshake_dispatch_unusual_types(run_cli, tmp_path, types):
    bodies = {67: b'\2h2\0'}
    messages = b''.join(hs(kind, bodies.get(kind,b'')) for kind in types)
    cap = tcp_capture(tmp_path/'dispatch.pcap', [
        (False, record(22, client_hello(cipher=0x1301))),
        (True, record(22, server_hello(ext(43,u16(0x304)),0x1301))),
        (True, tls13_record(SHS,0,messages,22))])
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.keylog_file:'+str(keys),
        '-2', '-Y', 'frame.number == 3', '-T', 'fields', '-e', 'tls.handshake.type')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.strip('\n') == ','.join(str(t) for t in types if t not in (254,255))


@pytest.mark.parametrize('variant', ['valid', 'short_extensions', 'overrun_list', 'unknown_version'])
def test_dns_https_ech_config_handoff(run_cli, tmp_path, variant):
    config = ech_config()
    if variant == 'short_extensions':
        config = config[:-1]
        config = config[:2]+u16(len(config)-4)+config[4:]
    elif variant == 'unknown_version':
        config = u16(0xffff)+config[2:]
    elif variant == 'overrun_list':
        config = u16(0xffff)+u16(5)+b'x'
    ech = vec(config)
    name = b'\7example\4test\0'
    question = name+u16(65)+u16(1)
    rdata = u16(1)+b'\0'+u16(5)+vec(ech)
    dns = u16(1234)+u16(0x8180)+u16(1)+u16(1)+b'\0'*4+question
    dns += b'\xc0\x0c'+u16(65)+u16(1)+u32(60)+vec(rdata)
    cap = pcap(tmp_path/'dns.pcap', [packet(dns, True, True, dport=53)])
    r = cli(run_cli, '-r', cap, '-2', '-V')
    assert r.exit_code == 0, r.stderr
    if variant == 'valid':
        assert 'public.test' in r.stdout
    elif variant == 'short_extensions':
        assert 'No more room for vector of length 2' in r.stdout
    elif variant == 'overrun_list':
        assert 'Dissector processed too much data (4 bytes)' in r.stdout
    else:
        assert 'Unsupported/unknown ECHConfig version 0xffff' in r.stdout


@pytest.mark.parametrize('oid_tail', [2,5])
def test_certificate_embedded_signed_timestamp_list(run_cli, tmp_path, oid_tail):
    name = sequence(der(0x31,sequence(bytes.fromhex('0603550403'),der(12,b'example.test'))))
    validity = sequence(der(23,b'230101000000Z'),der(23,b'350101000000Z'))
    sct = b'\0'+b'L'*32+(1700000000000).to_bytes(8,'big')+vec(b'')+b'\x04\x03'+vec(b'sig')
    timestamp_extension = sequence(der(6, bytes.fromhex('2b06010401d6790204')+bytes([oid_tail])),
        der(4,der(4,vec(vec(sct)))))
    tbs = sequence(der(0xa0,dint(2)),dint(1),SIG_ALG,name,validity,name,SPKI,
        der(0xa3,sequence(timestamp_extension)))
    cert = sequence(tbs,SIG_ALG,der(3,b'\0signature'))
    cap = tcp_capture(tmp_path/'sct-cert.pcap', [(True,record(22,server_hello()+hs(11,vec(vec(cert,3),3))))])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-2', '-T', 'fields',
        '-e', 'tls.sct.sct_signature', '-e', 'tls.sct.sct_length')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.strip() == b'sig'.hex()+'\t'+str(len(sct))


def test_ocsp_disabled_keeps_tls_response_length(run_cli, tmp_path):
    status = hs(22,b'\1'+vec(bytes.fromhex('30030a0100'),3))
    cap = tcp_capture(tmp_path/'status.pcap', [(True,record(22,server_hello()+status))])
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '--disable-protocol', 'ocsp',
        '-2', '-T', 'fields', '-e', 'tls.handshake.ocsp_response_len', '-e', 'ocsp.responseStatus')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.strip('\n') == '5\t'
