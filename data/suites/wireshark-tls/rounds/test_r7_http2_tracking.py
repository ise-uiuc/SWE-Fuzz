"""HTTP/2 status and path metadata used by 3GPP body dissectors."""
import pytest
from test_r1_wire import *


@pytest.mark.parametrize('status', ['imsi-001010123456789', '/sm-contexts/context-7'])
@pytest.mark.parametrize('enabled', [False,True])
def test_status_metadata_imsi_and_reference_lookup(run_cli, tmp_path, status, enabled):
    body = b'{"notifyUri":"https://notify.test/event"}'
    messages = [
        (False,PREFACE+h2frame(1,b'\x83\x86'+header(4,'/imsi-001010123456789'),5,1)),
        (True,h2frame(1,b'\x88'+header('location','/sm-contexts/context-7'),5,1)),
        (False,h2frame(1,b'\x83\x86\x84',5,3)),
        (True,h2frame(1,header(':status',status)+header(31,'application/json'),4,3)),
        (True,h2frame(0,body,1,3))]
    cap = tcp_capture(tmp_path/'tracking.pcap',messages,8080)
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-o', 'http2.3gpp_session:'+str(enabled).upper(), '-2', '-V')
    assert r.exit_code == 0, r.stderr
    last = r.stdout[r.stdout.rfind('Frame '):]
    assert 'notifyUri: https://notify.test/event' in last
    assert ('Association IMSI: 001010123456789' in last) == enabled


@pytest.mark.parametrize('path', ['', '/unknown'])
@pytest.mark.parametrize('enabled', [False,True])
def test_body_with_empty_or_unmapped_request_path(run_cli, tmp_path, path, enabled):
    body = b'{"notifyUri":"https://notify.test/unmapped"}'
    cap = tcp_capture(tmp_path/'unmapped.pcap', [
        (False,PREFACE+h2frame(1,b'\x83\x86'+header(4,path),5,1)),
        (True,h2frame(1,b'\x88'+header(31,'application/json'),4,1)),
        (True,h2frame(0,body,1,1))],8080)
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-o', 'http2.3gpp_session:'+str(enabled).upper(), '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'notifyUri: https://notify.test/unmapped' in r.stdout
    assert 'Association IMSI:' not in r.stdout
