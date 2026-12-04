"""Multiple STREAM frames in one datagram exercise reassembly key collisions."""
import pytest
from test_r1_wire import *
from test_r1_quic import protected, SCID
from test_r1_reassembly import h3_handshake, stream
from test_r1_decryption import CAS, log13


def run_quic(run_cli, tmp_path, frames, *args):
    cap = pcap(tmp_path/'streams.pcap', h3_handshake()+[
        packet(protected(data+b'\0'*20,pn=i,kind='short',secret=CAS,dcid=SCID),udp=True)
        for i,data in enumerate(frames)])
    keys = tmp_path/'keys'; keys.write_text(log13())
    return cli(run_cli, '-r', cap, '-d', 'udp.port==8443,quic',
               '-o', 'tls.keylog_file:'+str(keys), '-2', *args)


def test_two_streams_start_fragmented_pdus_in_one_datagram(run_cli, tmp_path):
    one = qvar(0)+qvar(24)+b'a'*24
    two = qvar(0)+qvar(32)+b'b'*32
    r = run_quic(run_cli, tmp_path, [stream(one[:4],stream_id=0)+stream(two[:4],stream_id=4),
        stream(one[4:],4,stream_id=0)+stream(two[4:],4,stream_id=4)],
        '-Y','frame.number == 5','-T','fields','-e','quic.stream.stream_id',
        '-e','quic.reassembled.length','-e','http3.data')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['0,4\t26,34\t'+(b'a'*24).hex()+','+(b'b'*32).hex()]


def test_multiple_retransmissions_with_identical_offsets_in_one_frame(run_cli, tmp_path):
    data = qvar(0)+qvar(24)+b'a'*24
    retransmissions = stream(data[:4])+stream(data[1:5],1)+stream(data[1:5],1)
    r = run_quic(run_cli, tmp_path, [stream(data), retransmissions],
        '-Y','frame.number == 5','-T','fields','-e','quic.stream.offset',
        '-e','_ws.expert.message')
    assert r.exit_code == 0, r.stderr
    message = 'This QUIC frame has a reused stream offset (retransmission?)'
    assert r.stdout.splitlines() == ['0,1,1\t'+','.join([message]*3)]
