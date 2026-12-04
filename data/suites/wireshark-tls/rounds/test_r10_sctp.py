"""TLS is also a Decode As choice for SCTP's DATA chunks."""
import pytest
from test_r1_wire import *


def sctp_packet(data, server=False, tsn=1):
    base = packet(b'', server)
    ip = bytearray(base[14:34])
    chunk = b'\0\3'+u16(16+len(data))+u32(tsn)+u16(0)+u16(tsn)+u32(0)+data
    chunk += b'\0'*((-len(chunk))%4)
    transport = u16(8443 if server else 12345)+u16(12345 if server else 8443)+u32(0x12345678)+u32(0)+chunk
    ip[2:4] = u16(20+len(transport)); ip[9] = 132
    ip[10:12] = b'\0\0'; ip[10:12] = u16(checksum(bytes(ip)))
    return base[:14]+bytes(ip)+transport


@pytest.mark.parametrize('desegment', [False, True])
def test_sctp_tls_partial_record_header(run_cli, tmp_path, desegment):
    cap = pcap(tmp_path/'chunks.pcap', [
        sctp_packet(record(22,client_hello())),
        sctp_packet(record(22,server_hello())+record(21,b'\2\x28')[:3], True)])
    r = cli(run_cli, '-r', cap, '-d', 'sctp.port==8443,tls',
            '-o', 'tls.desegment_ssl_records:'+str(desegment).upper(), '-2', '-T', 'fields',
            '-e', 'tls.handshake.type', '-e', '_ws.col.Info')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['1\tClient Hello', '2\tServer Hello']


def test_sctp_tls_http_body_ends_with_close_notify(run_cli, tmp_path):
    response = b'HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n\r\nbody'
    cap = pcap(tmp_path/'http.pcap', [
        sctp_packet(record(22,client_hello(cipher=2))),
        sctp_packet(record(22,server_hello(cipher=2))+record(20,b'\1')+
                    record(23,response+b'\0'*20), True),
        sctp_packet(record(23,b'-continued'+b'\0'*20), True, 2),
        sctp_packet(record(21,b'\1\0'+b'\0'*20), True, 3)])
    r = cli(run_cli, '-r', cap, '-d', 'sctp.port==8443,tls', '-d', 'tls.port==8443,http',
            '-2', '-T', 'fields', '-e', 'http.file_data', '-e', 'tls.alert_message.desc')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['\t','\t','\t',b'body-continued'.hex()+'\t0']
