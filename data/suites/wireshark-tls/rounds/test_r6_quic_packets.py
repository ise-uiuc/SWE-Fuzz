"""Coalescing, connection lookup, and DATAGRAM application hand-off."""
import pytest
from test_r1_wire import *
from test_r1_quic import protected, crypto, CCID, SCID, DCID
from test_r1_reassembly import h3_handshake
from test_r1_decryption import CHS, SHS, CAS, SAS, log13


@pytest.mark.parametrize('server', [False,True])
@pytest.mark.parametrize('implicit', [False,True])
def test_http3_datagram_handoff(run_cli, tmp_path, server, implicit):
    payload = qvar(17)+b'datagram-payload'
    frames = (b'\x30'+payload if implicit else b'\x31'+qvar(len(payload))+payload+b'\0'*20)
    packets = h3_handshake()+[packet(protected(frames,server=server,kind='short',
        dcid=CCID if server else SCID,secret=SAS if server else CAS),server,True)]
    cap = pcap(tmp_path/'datagram.pcap',packets)
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,quic', '-o', 'tls.keylog_file:'+str(keys), '-2',
        '-Y', 'http3.datagram', '-T', 'fields', '-e', 'http3.datagram.quarter_stream_id',
        '-e', 'http3.datagram.request_stream_id', '-e', 'http3.datagram.payload')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.strip() == '17\t68\t'+b'datagram-payload'.hex()


@pytest.mark.parametrize('gso_length', [0,8,20])
@pytest.mark.parametrize('server', [False,True])
def test_short_header_packets_coalesced_by_gso(run_cli, tmp_path, gso_length, server):
    frames = b'\x01'+b'\0'*20
    datagram = b''.join(protected(frames,pn=pn,kind='short',server=server,
        secret=SAS if server else CAS,dcid=CCID if server else SCID) for pn in (4,5))
    cap = pcap(tmp_path/'gso.pcap',h3_handshake()+[packet(datagram,server,True)])
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,quic', '-o', 'tls.keylog_file:'+str(keys),
        '-o', 'quic.gso_heur_min_dcid_len:'+str(gso_length), '-2', '-Y', 'frame.number == 4',
        '-T', 'fields', '-e', 'quic.packet_number', '-e', '_ws.expert.message')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.strip('\n') == ('4,5\t' if gso_length == 8 else
        '\tFailed to create decryption context: Decryption (checktag) failed: Checksum error')


@pytest.mark.parametrize('kind', ['handshake','0rtt'])
@pytest.mark.parametrize('empty_cids', [False,True])
def test_long_header_without_an_initial_connection(run_cli, tmp_path, kind, empty_cids):
    frames = b'\x01'+b'\0'*20
    data = protected(frames,kind=kind,secret=CAS,dcid=b'' if empty_cids else DCID,
        scid=b'' if empty_cids else CCID)
    cap = pcap(tmp_path/'orphan.pcap',[packet(data,udp=True)])
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,quic', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Failed to decrypt packet number' in r.stdout
    assert 'Unknown QUIC connection' in r.stdout


@pytest.mark.parametrize('tail', ['short','different_cid','same_cid'])
def test_initial_coalescing_checks_destination_id(run_cli, tmp_path, tail):
    first = protected(b'\x01'+b'\0'*20)
    if tail == 'short':
        following = protected(b'\x01'+b'\0'*20,kind='short',secret=CAS,dcid=DCID)
    else:
        cid = b'different' if tail == 'different_cid' else DCID
        following = protected(b'\x01'+b'\0'*20,pn=1,dcid=cid)
    cap = pcap(tmp_path/'coalesced.pcap',[packet(first+following,udp=True)])
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,quic', '-2', '-T', 'fields',
        '-e', 'quic.packet_number', '-e', 'quic.coalesced_padding_data')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.strip('\n') == ('0,1\t' if tail == 'same_cid' else '0\t1')


@pytest.mark.parametrize('server_cid', [b'',SCID])
def test_server_initial_with_zero_length_destination_cid(run_cli, tmp_path, server_cid):
    frames = b'\x01'+b'\0'*20
    packets = [packet(protected(frames,scid=b''),udp=True),
        packet(protected(frames,server=True,dcid=b'',scid=server_cid),True,True),
        packet(protected(frames,pn=1,server=True,dcid=b'',scid=server_cid),True,True)]
    cap = pcap(tmp_path/'zero-cid.pcap',packets)
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,quic', '-2', '-T', 'fields',
        '-e', 'quic.packet_number', '-e', 'quic.connection.number')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['0\t0','0\t0','1\t0']
