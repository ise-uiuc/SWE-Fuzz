import gzip
import pytest
from test_r1_wire import *
from test_r3_http2_rules import rule


@pytest.mark.parametrize('ending', ['data', 'trailers'])
@pytest.mark.parametrize('payload,missing', [(b'\0\0', 3), (b'\0'+u32(7)+b'abc', 4)])
def test_grpc_body_ends_before_reassembly_complete(run_cli, tmp_path, ending, payload, missing):
    messages = [(False, PREFACE+h2frame(1, b'\x83\x86\x84'+header(31, 'application/grpc'), 4, 1)),
        (False, h2frame(0, payload, 1 if ending == 'data' else 0, 1))]
    if ending == 'trailers':
        messages.append((False, h2frame(1, header('grpc-status', '0'), 5, 1)))
    cap = tcp_capture(tmp_path/'incomplete.pcap', messages, 8080)
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    expected = ('more bytes are missing' if missing is None else f'{missing} bytes are missing')
    assert f'Reassembling HTTP2 body for subdissector failed, {expected} before END_STREAM.' in r.stdout


@pytest.mark.parametrize('enabled', [False, True])
@pytest.mark.parametrize('location', ['/unknown', '/sm-contexts/context'])
def test_3gpp_header_tracking_with_missing_imsi(run_cli, tmp_path, enabled, location):
    response = header(':status', 'not-an-imsi')+header('location', location)+header('3gpp-sbi-correlation-info', 'unknown')
    cap = tcp_capture(tmp_path/'unassociated.pcap', [(False, PREFACE+h2frame(1, b'\x82\x86\x84', 5, 1)),
        (True, h2frame(1, response, 5, 1))], 8080)
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-o', 'http2.3gpp_session:'+str(enabled).upper(),
        '-2', '-T', 'fields', '-e', 'http2.headers.location', '-e', 'http2.headers.status')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['\t', location+'\t']


@pytest.mark.parametrize('path', ['/bad%zz', '/bad%00tail', '/valid%20path'])
def test_hpack_uri_unescape_errors(run_cli, tmp_path, path):
    cap = tcp_capture(tmp_path/'escaped.pcap', [(False, PREFACE+h2frame(1, header(4, path), 5, 1))], 8080)
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-2', '-T', 'fields',
        '-e', 'http2.headers.path', '-e', 'http2.header.unescaped')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.strip('\n') == path+'\t'+('/valid path' if path == '/valid%20path' else '')


def test_unknown_hpack_header_initiates_midstream_body(run_cli, tmp_path):
    body = b'{"midstream":41}'
    headers = header('<unknown>', '<unknown>')+header(31,'application/json')
    cap = tcp_capture(tmp_path/'midstream.pcap', [(True,h2frame(1,headers,4,1)),
        (True,h2frame(0,body[:3],0,1)),(True,h2frame(0,body[3:],1,1))],8080)
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Number value: 41' in r.stdout
    assert 'Reassembled body' in r.stdout


@pytest.mark.parametrize('duplicate', [False,True])
def test_fake_header_overrides_http2_content_encoding(run_cli, tmp_path, duplicate):
    body = b'{"overridden":51}'
    wire = gzip.compress(body,mtime=0)
    headers = b'\x88'+header(31,'application/json')+header(26,'unknown')
    if duplicate:
        headers += header(26,'also-unknown')
    cap = tcp_capture(tmp_path/'encoding.pcap', [(False,PREFACE+h2frame(1,b'\x82\x86\x84',5,1)),
        (True,h2frame(1,headers,4,1)),(True,h2frame(0,wire,1,1))],8080)
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-o',
        rule(8080,1,'OUT','content-encoding','gzip',True), '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert f'Content-encoded entity body (gzip): {len(wire)} bytes -> {len(body)} bytes' in r.stdout
    assert 'Number value: 51' in r.stdout


def test_streaming_response_without_content_type_uses_data(run_cli, tmp_path):
    cap = tcp_capture(tmp_path/'opposite-direction.pcap', [
        (False,PREFACE+h2frame(1,b'\x83\x86\x84'+header(31,'application/grpc'),5,1)),
        (True,h2frame(1,b'\x88',4,1)),(True,h2frame(0,b'opaque',1,1))],8080)
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-2', '-T', 'fields',
        '-e', 'http2.data.data', '-e', 'data.data')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['\t','\t',b'opaque'.hex()+'\t'+b'opaque'.hex()]
