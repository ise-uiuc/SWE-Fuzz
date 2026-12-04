"""QUIC multipath nonces, per-path packet numbers and version negotiation."""
import pytest
from test_r1_wire import *
from test_r1_quic import protected, crypto, CCID, SCID, DCID, V2, initial_secret
from test_r1_decryption import SHS, CAS, SAS, log13


def multipath_packet(secret, cid, path_id, pn, frames):
    hdr = b'\x41'+cid+u16(pn)
    # Multipath drafts XOR Path ID into the first 32 bits of the nonce.
    nonce = (int.from_bytes(label(secret, 'quic iv', 12), 'big') ^ (path_id << 64) ^ pn).to_bytes(12, 'big')
    wire = bytearray(hdr+aes(label(secret, 'quic key', 16), frames, 9, nonce, hdr, 16))
    pn_offset = 1+len(cid)
    mask = aes(label(secret, 'quic hp', 16), bytes(wire[pn_offset+4:pn_offset+20]))
    wire[0] ^= mask[0]&31
    wire[pn_offset] ^= mask[1]
    wire[pn_offset+1] ^= mask[2]
    return bytes(wire)


@pytest.mark.parametrize('parameter', [0x0f739bbc1b666d07, 0x3e])
@pytest.mark.parametrize('server', [False, True])
def test_multipath_connection_ids_and_packet_number_spaces(run_cli, tmp_path, parameter, server):
    tp = ext(57, qvar(parameter)+qvar(1)+qvar(2))
    ch = client_hello(ext(43, b'\x02\x03\x04')+tp, 0x1301)
    sh = server_hello(ext(43, u16(0x304)), 0x1301)
    packets = [packet(protected(crypto(ch)+b'\0'*20), udp=True),
        packet(protected(crypto(sh)+b'\0'*20, server=True), True, True),
        packet(protected(crypto(hs(8, vec(tp))+hs(20, b'v'*32)), server=True,
            kind='handshake', secret=SHS), True, True)]
    # The receiver advertises CIDs on two new paths, on the original path.
    cid1, cid2 = b'path-one', b'path-two'
    receiver = not server
    frames = b''.join(qvar(0x15228c09)+qvar(path)+qvar(1)+qvar(0)+vec(cid, 1)+bytes([path])*16
        for path, cid in [(1, cid1), (2, cid2)])
    packets.append(packet(protected(frames+b'\0'*20, server=receiver, kind='short',
        dcid=CCID if receiver else SCID, secret=SAS if receiver else CAS), receiver, True))
    for path, cid, pn in [(1, cid1, 1), (2, cid2, 7), (1, cid1, 2), (2, cid2, 8)]:
        data = f'path{path}:{pn}'.encode()
        frames = b'\x0a\0'+qvar(len(data))+data+b'\0'*20
        packets.append(packet(multipath_packet(SAS if server else CAS, cid, path, pn, frames), server, True))
    cap = pcap(tmp_path/'multipath.pcap', packets)
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,quic', '-o', 'tls.keylog_file:'+str(keys),
        '-2', '-T', 'fields', '-e', 'quic.packet_number', '-e', 'quic.stream_data')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['0\t']*4+[
        str(pn)+'\t'+f'path{path}:{pn}'.encode().hex() for path, pn in [(1,1),(2,7),(1,2),(2,8)]]


@pytest.mark.parametrize('client_version,server_version', [(1,V2), (V2,1)])
def test_compatible_version_negotiation(run_cli, tmp_path, client_version, server_version):
    packets = [packet(protected(b'\x01'+b'\0'*20, version=client_version), udp=True),
        packet(protected(b'\x01'+b'\0'*20, server=True, version=server_version,
            secret=initial_secret(server_version, True)), True, True)]
    cap = pcap(tmp_path/'compatible.pcap', packets)
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,quic', '-2', '-T', 'fields',
        '-e', 'quic.version', '-e', 'quic.packet_number')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == [f'0x{v:08x}\t0' for v in (client_version,server_version)]


@pytest.mark.parametrize('error', [0x100, 0x1ff, 0x4000])
def test_transport_close_unknown_and_private_error_codes(run_cli, tmp_path, error):
    frames = b'\x1c'+qvar(error)+qvar(6)+qvar(0)+b'\0'*20
    cap = pcap(tmp_path/'close.pcap', [packet(protected(frames), udp=True)])
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,quic', '-2', '-T', 'fields',
        '-e', 'quic.cc.error_code', '-e', 'quic.cc.error_code.tls_alert')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.strip('\n') == str(error)+'\t'+('0' if error == 0x100 else '')
