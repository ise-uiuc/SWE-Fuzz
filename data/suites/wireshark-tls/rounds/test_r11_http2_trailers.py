"""A complete gRPC message followed by HTTP/2 trailing headers."""
import pytest
from test_r1_wire import *


@pytest.mark.parametrize('split', [False,True])
@pytest.mark.parametrize('same_packet', [False,True])
def test_grpc_completed_message_before_end_stream_trailers(run_cli, tmp_path, split, same_packet):
    body = b'\0'+u32(7)+b'\x0a\x05hello'
    headers = b'\x83\x86'+header(4,'/service/Method')+header(31,'application/grpc')
    messages = [(False,PREFACE+h2frame(1,headers,4,1))]
    if split:
        messages.append((False,h2frame(0,body[:3],0,1)))
        body = body[3:]
    end = h2frame(0,body,0,1)
    trailers = h2frame(1,header('grpc-status','0'),5,1)
    messages += [(False,end+trailers)] if same_packet else [(False,end),(False,trailers)]
    cap = tcp_capture(tmp_path/'trailers.pcap',messages,8080)
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2','-2','-V')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.count('Message Length: 7') == 1
    assert 'Value: 68656c6c6f' in r.stdout
    assert 'Header: grpc-status: 0' in r.stdout
    assert 'Reassembling HTTP2 body for subdissector failed' not in r.stdout
