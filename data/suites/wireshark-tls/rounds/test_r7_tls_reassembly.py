"""Application PDUs crossing decrypted TLS record boundaries."""
import pytest
from test_r1_wire import *


def plain_records(chunks):
    return b''.join(record(23,data+b'\0'*20) for data in chunks)


@pytest.mark.parametrize('heur_first',[False,True])
def test_http2_preface_detected_in_tls_without_alpn(run_cli,tmp_path,heur_first):
    cap = tcp_capture(tmp_path/'heuristic.pcap',[(True,record(22,server_hello(cipher=2))),
        (False,record(20,b'\1')+plain_records([PREFACE+h2frame(4)])),
        (True,record(20,b'\1')+plain_records([h2frame(6,b'12345678')]))],45678)
    r = cli(run_cli,'-r',cap,'-d','tcp.port==45678,tls','-o','tls.try_heuristic_first:'+('45678' if heur_first else ''),
        '-2','-T','fields','-e','http2.type','-e','http2.ping')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.splitlines() == ['\t','4\t','6\t3132333435363738']


def test_http_content_length_discovered_after_header_reassembly(run_cli,tmp_path):
    request = b'POST /sized HTTP/1.1\r\nHost: example.test\r\nContent-Length: 6\r\n\r\nabcdef'
    cap = tcp_capture(tmp_path/'content-length.pcap',[(True,record(22,server_hello(cipher=2))),
        (False,record(20,b'\1')+plain_records([request[:8]])),
        (False,plain_records([request[8:-4]])),(False,plain_records([request[-4:]]))])
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-d','tls.port==8443,http','-2',
        '-Y','http.request','-T','fields','-e','http.request.uri','-e','http.file_data')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.strip() == '/sized\t616263646566'


@pytest.mark.parametrize('continuation',[False,True])
def test_capture_truncation_during_tls_handshake_reassembly(run_cli,tmp_path,continuation):
    hello = client_hello()
    chunks = [record(22,hello[:10]),record(22,hello[10:])]
    if continuation:
        packets = [packet(chunks[0]),packet(chunks[1],seq=1+len(chunks[0]))]
    else:
        packets = [packet(chunks[0]+record(21,b'\1\0'))]
    raw = struct.pack('<IHHIIII',0xa1b2c3d4,2,4,0,0,262144,1)
    for i,p in enumerate(packets):
        captured = p[:-2] if i==len(packets)-1 else p
        raw += struct.pack('<IIII',1700000000+i,0,len(captured),len(p))+captured
    cap = tmp_path/'snaplen.pcap'; cap.write_bytes(raw)
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tcp.desegment_tcp_streams:FALSE','-2','-V')
    assert r.exit_code == 0,r.stderr
    assert 'Handshake Protocol: Client Hello (fragment)' in r.stdout
    if continuation:
        assert 'Handshake Protocol: Encrypted Handshake Message' in r.stdout
        assert '94 bytes captured (752 bits)' in r.stdout
    else:
        assert 'Packet size limited during capture' in r.stdout


@pytest.mark.parametrize('coalesced',[False,True])
@pytest.mark.parametrize('split',[1,12,43])
def test_reassembled_http_request_followed_by_another_partial_request(run_cli,tmp_path,coalesced,split):
    first = b'GET /first HTTP/1.1\r\nHost: example.test\r\n\r\n'
    second = b'POST /second HTTP/1.1\r\nHost: example.test\r\nContent-Length: 6\r\n\r\nabcdef'
    chunks = [first[:9],first[9:]+second[:split],second[split:]]
    messages = [(False,record(22,client_hello(cipher=2))),
        (True,record(22,server_hello(cipher=2))), (False,record(20,b'\1'))]
    if coalesced:
        messages += [(False,plain_records(chunks))]
    else:
        messages += [(False,plain_records([chunk])) for chunk in chunks]
    cap = tcp_capture(tmp_path/'requests.pcap',messages)
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-d','tls.port==8443,http',
        '-2','-Y','http.request','-T','fields','-e','http.request.uri','-e','http.file_data')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.splitlines() == (['/first,/second\t616263646566'] if coalesced else ['/first\t','/second\t616263646566'])


@pytest.mark.parametrize('ending',['alert','fin'])
def test_split_http_response_headers_switch_to_reassembly_until_close(run_cli,tmp_path,ending):
    response = b'HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n\r\nresponse-body'
    messages = [(False,record(22,client_hello(cipher=2))), (True,record(22,server_hello(cipher=2))),
        (False,record(20,b'\1')+plain_records([b'GET /close HTTP/1.1\r\nHost: example.test\r\n\r\n'])),
        (True,record(20,b'\1')+plain_records([response[:22]])),
        (True,plain_records([response[22:-4]])), (True,plain_records([response[-4:]]))]
    if ending == 'alert': messages[-1] = (True,messages[-1][1]+record(21,b'\1\0'+b'\0'*20))
    packets = [packet(data,server,seq=1+sum(len(d) for s,d in messages[:i] if s==server),
        flags=0x19 if i==len(messages)-1 else 0x18) for i,(server,data) in enumerate(messages)]
    cap = pcap(tmp_path/'response.pcap',packets)
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-d','tls.port==8443,http','-2',
        '-Y','http.response','-T','fields','-e','http.response.code','-e','http.file_data')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.strip() == '200\t'+b'response-body'.hex()
