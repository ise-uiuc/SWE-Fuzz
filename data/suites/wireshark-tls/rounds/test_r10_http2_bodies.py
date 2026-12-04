"""HTTP/2 body guessing boundary cases using complete wire streams."""
import pytest
from test_r1_wire import *


@pytest.mark.parametrize('body', [
    b'--x\r\nshort\r\n--x--\r\n',
    b'--'+b'b'*70+b'\r\nlong\r\n--'+b'b'*70+b'--\r\n',
    b'--boundary\r\nContent-Type: text/plain\r\n\r\nbody\r\n--boundary--',
    b'--boundary\r\nbody\r\n--different--\r\n',
])
def test_untyped_http2_multipart_boundaries(run_cli, tmp_path, body):
    cap = tcp_capture(tmp_path/'boundary.pcap', [
        (False, PREFACE+h2frame(1, b'\x83\x86\x84', 5, 1)),
        (True, h2frame(1, b'\x88', 4, 1)),
        (True, h2frame(0, body[:3], 0, 1)),
        (True, h2frame(0, body[3:], 1, 1))], 8080)
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-2',
            '-Y', 'frame.number == 4', '-T', 'fields', '-e', 'http2.body.reassembled.length',
            '-e', 'http2.data.data', '-e', '_ws.expert.message')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == [f'{len(body)}\t{body.hex()}\t']


def test_promised_request_and_response_share_capture_frame(run_cli, tmp_path):
    promised = b'\x82\x87'+header(1, 'push.test')+header(4, '/resource')
    frames = h2frame(5,u32(2)+promised,4,1)+h2frame(1,b'\x88',5,2)
    cap = tcp_capture(tmp_path/'push.pcap', [
        (False,PREFACE+h2frame(1,b'\x82\x87\x84',5,1)), (True,frames)],8080)
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-2', '-Y', 'frame.number == 2',
            '-T', 'fields', '-e', 'http2.response_in', '-e', 'http2.request_in',
            '-e', 'http2.request.full_uri')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['2,2\t\thttps://push.test/resource,https://push.test/resource']
