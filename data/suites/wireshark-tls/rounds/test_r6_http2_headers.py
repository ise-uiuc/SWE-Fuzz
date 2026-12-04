import pytest
from test_r1_wire import *


@pytest.mark.parametrize('value,expected', [('200','200'),('4294967295','4294967295'),
    ('4294967296',''), ('-1',''), ('invalid',''), ('','')])
def test_status_header_unsigned_conversion(run_cli, tmp_path, value, expected):
    cap = tcp_capture(tmp_path/'status.pcap', [(False,PREFACE+h2frame(1,b'\x82\x86\x84',5,1)),
        (True,h2frame(1,header(':status',value),5,1))],8080)
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-2', '-T', 'fields',
        '-e', 'http2.headers.status', '-e', 'http2.header.value')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['\tGET,http,/',expected+'\t'+value]


@pytest.mark.parametrize('update', [b'\x20',b'\x3f\xe1\x1f'])
@pytest.mark.parametrize('request_headers', [True,False])
def test_grpc_header_lookup_skips_hpack_table_updates(run_cli, tmp_path, update, request_headers):
    messages = [(False,PREFACE+(h2frame(1,update+b'\x83\x86'+header(4,'/service/Method'),5,1)
        if request_headers else h2frame(4)))]
    messages += [(True,h2frame(1,update+b'\x88'+header(31,'application/grpc')+header('grpc-encoding','identity'),4,1)),
        (True,h2frame(0,b'\0'+u32(7)+b'\x0a\x05hello',1,1))]
    cap = tcp_capture(tmp_path/'grpc.pcap', messages,8080)
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Message Length: 7' in r.stdout
    assert 'Message Data: 7 bytes' in r.stdout
    if request_headers:
        assert 'Value: 68656c6c6f' in r.stdout


@pytest.mark.parametrize('enabled', [False,True])
def test_correlation_imsi_is_available_to_json_body(run_cli, tmp_path, enabled):
    response = b'\x88'+header('3gpp-sbi-correlation-info','imsi-001010123456789')+header(31,'application/json')
    cap = tcp_capture(tmp_path/'correlation.pcap', [(False,PREFACE+h2frame(1,b'\x82\x86\x84',5,1)),
        (True,h2frame(1,response,4,1)), (True,h2frame(0,b'{"notifyUri":"https://notify.test/event"}',1,1))],8080)
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-o', 'http2.3gpp_session:'+str(enabled).upper(), '-2', '-V')
    assert r.exit_code == 0, r.stderr
    body_frame = r.stdout[r.stdout.rfind('Frame '):]
    assert 'notifyUri: https://notify.test/event' in body_frame
    assert ('Association IMSI: 001010123456789' in body_frame) == enabled
