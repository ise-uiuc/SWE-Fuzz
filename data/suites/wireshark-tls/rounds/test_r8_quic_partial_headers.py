"""Repeatedly incomplete HTTP/3 headers on decrypted QUIC streams."""
import pytest
from test_r1_wire import *
from test_r1_quic import protected, SCID
from test_r1_reassembly import stream, h3_handshake
from test_r1_decryption import CAS, log13


@pytest.mark.parametrize('grouped', [False, True])
@pytest.mark.parametrize('buffering', [False, True])
def test_quic_repeatedly_incomplete_http3_length(run_cli, tmp_path, grouped, buffering):
    # RFC 9000 permits non-minimal variable-length integers: an eight-byte
    # length keeps asking for another segment before the body size is known.
    data = b'\0'+((3 | (3 << 62)).to_bytes(8,'big'))+b'abc'
    ranges = [(0,1),(1,2),(2,3),(3,5),(5,8),(8,10),(10,len(data))]
    frames = [stream(data[a:b],a,fin=b==len(data)) for a,b in ranges]
    payloads = [b''.join(frames[:4]),b''.join(frames[4:])] if grouped else frames
    packets = h3_handshake()+[packet(protected(payload+b'\0'*20,pn=i,
        kind='short',secret=CAS,dcid=SCID),udp=True) for i,payload in enumerate(payloads)]
    cap = pcap(tmp_path/'partial-h3.pcap',packets)
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,quic', '-o', 'tls.keylog_file:'+str(keys),
        '-o', 'quic.reassemble_stream_out_of_order:'+str(buffering).upper(), '-2',
        '-Y', 'http3.frame_type == 0', '-T', 'fields', '-E', 'occurrence=f',
        '-e', 'http3.frame_type', '-e', 'http3.frame_length')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['0x0000000000000000\t3']
