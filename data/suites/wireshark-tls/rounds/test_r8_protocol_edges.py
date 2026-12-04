"""Length diagnostics and QUIC version aliases exposed in tshark output."""
import zlib
import pytest
from test_r1_wire import *
from test_r1_quic import protected, initial_secret, crypto, SCID
from test_r1_decryption import SHS, log13, CAS
from test_r1_reassembly import h3_handshake, stream


@pytest.mark.parametrize('declared', [0, 3, 17])
def test_compressed_certificate_uncompressed_length_mismatch(run_cli, tmp_path, declared):
    certificate = b'\0'+u24(0)
    compressed = zlib.compress(certificate)
    certmsg = hs(25, u16(1)+u24(declared)+vec(compressed,3))
    cap = tcp_capture(tmp_path/'compressed.pcap', [(False, record(22,client_hello(cipher=0x1301))),
        (True, record(22,server_hello(ext(43,u16(0x304)),0x1301))),
        (True,tls13_record(SHS,0,certmsg,22))])
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-o', 'tls.keylog_file:'+str(keys), '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert f'Invalid uncompressed length 4 (expected {declared})' in r.stdout


@pytest.mark.parametrize('version,salt_version', [
    (0xfaceb001,0xff000016), (0xfaceb00e,0xff000017), (0xfaceb00f,0xff000017),
    (0xfaceb011,0xff000017), (0xfaceb013,0xff000017), (0xfaceb015,0xfaceb014),
    (0xfaceb003,1), (0xfaceb004,1),
])
def test_quic_mvfst_version_aliases(run_cli, tmp_path, version, salt_version):
    cap = pcap(tmp_path/'aliases.pcap', [packet(protected(b'\1'+b'\0'*20,
        version=version, secret=initial_secret(salt_version)), udp=True)])
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,quic', '-2', '-T', 'fields',
            '-e', 'quic.version', '-e', 'quic.packet_number', '-e', 'quic.frame_type', '-e', '_ws.expert.message')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == [f'0x{version:08x}\t0\t0x0000000000000001,0x0000000000000000\t']


@pytest.mark.parametrize('buffering', [False, True])
def test_quic_large_stream_ids_and_offsets(run_cli, tmp_path, buffering):
    ids = [0, 1 << 32, (1 << 62)-4]
    frames = b''.join(stream(b'\0\1x', stream_id=sid) for sid in ids)
    frames += b''.join(stream(b'y', (1 << 32)+3, stream_id=sid) for sid in ids)
    cap = pcap(tmp_path/'large-streams.pcap', h3_handshake()+[
        packet(protected(frames+b'\0'*20,kind='short',secret=CAS,dcid=SCID),udp=True)])
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,quic', '-o', 'tls.keylog_file:'+str(keys),
            '-o', 'quic.reassemble_stream_out_of_order:'+str(buffering).upper(), '-2',
            '-Y', 'frame.number == 4', '-T', 'fields', '-e', 'quic.stream.stream_id', '-e', 'quic.stream.offset')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == [','.join(map(str,ids+ids))+'\t0,0,0,'+','.join([str((1<<32)+3)]*3)]


@pytest.mark.parametrize('empty_first', [False, True])
def test_http2_empty_end_stream_completes_body(run_cli, tmp_path, empty_first):
    body = b'{"finished":82}'
    messages = [(False,PREFACE+h2frame(1,b'\x82\x86\x84',5,1)),
        (True,h2frame(1,b'\x88'+header(31,'application/json'),4,1))]
    if empty_first:
        messages.append((True,h2frame(0,b'',0,1)))
    messages += [(True,h2frame(0,body,0,1)), (True,h2frame(0,b'',1,1))]
    cap = tcp_capture(tmp_path/'empty-end.pcap', messages,8080)
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Number value: 82' in r.stdout
    assert 'Reassembled body' in r.stdout


@pytest.mark.parametrize('alpn', ['h3', 'h3-29', 'doq', 'doq-02'])
def test_zero_rtt_application_protocol_dispatch(run_cli, tmp_path, alpn):
    ch = client_hello(ext(43,b'\2\3\4')+ext(42,b'')+ext(16,vec(vec(alpn.encode(),1))),0x1301)
    dns = u16(0)+u16(0x100)+u16(1)+b'\0'*6+b'\7example\4test\0'+u16(1)+u16(1)
    data = b'\0\1x' if alpn.startswith('h3') else vec(dns)
    frames = stream(data,fin=True)+b'\0'*20
    cap = pcap(tmp_path/'zero-rtt.pcap', [packet(protected(crypto(ch)+b'\0'*20),udp=True),
        packet(protected(frames,kind='0rtt',secret=b'\x55'*32),udp=True)])
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli, '-r', cap, '-d', 'udp.port==8443,quic', '-o', 'tls.keylog_file:'+str(keys), '-2',
            '-Y', 'frame.number == 2', '-T', 'fields', '-e', 'quic.packet_number', '-e', 'quic.stream_data',
            '-e', 'http3.frame_type', '-e', 'dns.qry.name')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['0\t'+data.hex()+('\t0x0000000000000000\t' if alpn.startswith('h3') else '\t\texample.test')]
