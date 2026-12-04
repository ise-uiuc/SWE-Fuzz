"""Extension dispatch and follow-stream edge cases through tshark's CLI."""
import pytest
from test_r1_wire import *
from test_r1_quic import protected, crypto, CCID, SCID
from test_r1_reassembly import dhs, dtls_record, stream
from test_r1_decryption import CAS, SAS, log13


@pytest.mark.parametrize('server', [False, True])
def test_dtls_srtp_extension_dispatch(run_cli, tmp_path, server):
    extension = ext(14, vec(u16(1)) + vec(b'mki', 1))
    body = (server_hello(extension, version=0xfefd)[4:] if server else
            u16(0xfefd) + CRANDOM + b'\0\0' + vec(u16(0x2f)) + b'\1\0' + vec(extension))
    cap = pcap(tmp_path/'srtp.pcap', [packet(dtls_record(22, dhs(2 if server else 1, body)), server, True)])
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,dtls', '-2', '-T', 'fields',
            '-e', 'dtls.handshake.type', '-e', 'dtls.use_srtp.protection_profile',
            '-e', 'dtls.use_srtp.mki')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == [f'{2 if server else 1}\t0x0001\t6d6b69']


@pytest.mark.parametrize('selected', [0, 4])
def test_quic_follow_server_payload_precedes_client(run_cli, tmp_path, selected):
    hello = client_hello(ext(43, b'\2\3\4'), 0x1301)
    sh = server_hello(ext(43, u16(0x304)), 0x1301)
    packets = [packet(protected(crypto(hello)+b'\0'*20), udp=True),
               packet(protected(crypto(sh)+b'\0'*20, server=True), True, True)]
    for pn, (server, sid, body) in enumerate([(True, 0, b'server-first'),
                                            (False, 4, b'other-stream'),
                                            (False, 0, b'client-second')]):
        frames = stream(body, stream_id=sid)
        if sid == 0:
            frames += stream(b'filtered-out', stream_id=8)
        packets.append(packet(protected(frames+b'\0'*20, pn=pn,
            server=server, kind='short', secret=SAS if server else CAS,
            dcid=CCID if server else SCID), server, True))
    cap = pcap(tmp_path/'follow.pcap', packets)
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,quic', '-o', 'tls.keylog_file:'+str(keys),
            '-2', '-q', '-z', f'follow,quic,ascii,0,{selected}')
    assert r.exit_code == 0, r.stderr
    assert 'Follow: quic,ascii' in r.stdout
    assert 'filtered-out' not in r.stdout
    if selected == 0:
        assert '\t12\nserver-first\n13\nclient-second\n' in r.stdout
        assert 'other-stream' not in r.stdout
        assert 'Node 0: 10.0.0.1:12345' in r.stdout
        assert 'Node 1: 10.0.0.2:8443' in r.stdout
    else:
        assert '\n12\nother-stream\n' in r.stdout
        assert 'server-first' not in r.stdout and 'client-second' not in r.stdout


@pytest.mark.parametrize('cipher', [0x1304, 0x1305])
def test_quic_ccm_is_not_a_supported_quic_aead(run_cli, tmp_path, cipher):
    secret = b'\x44'*32
    hello = client_hello(ext(43, b'\2\3\4'), cipher)
    sh = server_hello(ext(43, u16(0x304)), cipher)
    hdr = b'\xe1'+u32(1)+vec(CCID, 1)+vec(SCID, 1)+qvar(50)
    offset = len(hdr)
    data = bytearray(hdr+b'\0\0'+b'\xaa'*48)
    mask = aes(label(secret, 'quic hp', 16), bytes(data[offset+4:offset+20]))
    data[0] ^= mask[0]&15
    data[offset] ^= mask[1]; data[offset+1] ^= mask[2]
    cap = pcap(tmp_path/'ccm.pcap', [packet(protected(crypto(hello)+b'\0'*20), udp=True),
        packet(protected(crypto(sh)+b'\0'*20, server=True), True, True), packet(bytes(data), True, True)])
    keys = tmp_path/'keys'; keys.write_text('SERVER_HANDSHAKE_TRAFFIC_SECRET '+CRANDOM.hex()+' '+secret.hex()+'\n')
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,quic', '-o', 'tls.keylog_file:'+str(keys), '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Decryption (authenticate) failed: Invalid state' in r.stdout
