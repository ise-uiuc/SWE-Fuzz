import gzip
import pytest
from test_r1_wire import *


def rule(port, stream, direction, name, value, override=True, enabled=True):
    return 'uat:http2_fake_headers:' + ','.join('"'+str(v)+'"' for v in
        (port, stream, direction, name, value, str(override).upper(), str(enabled).upper()))


@pytest.mark.parametrize('server', [False, True])
@pytest.mark.parametrize('override', [False, True])
def test_grpc_fake_header_lookup_and_override(run_cli, tmp_path, server, override):
    body = b'{"answer":42}'
    compressed = gzip.compress(body, mtime=0)
    headers = header(31, 'application/grpc+json') + header('grpc-encoding', 'identity')
    if not server:
        headers += b'\x83' + header(4, '/real.Service/Call')
    else:
        headers += b'\x88'
    payload = (b'\x01' + u32(len(compressed)) + compressed) if override else b'\x00'+u32(len(body))+body
    cap = tcp_capture(tmp_path/'grpc.pcap', [(server, (b'' if server else PREFACE) +
        h2frame(1, headers, 4, 7) + h2frame(0, payload[:2], 0, 7)),
        (server, h2frame(0, payload[2:], 1, 7))], 8080)
    direction = 'OUT' if server else 'IN'
    rules = [rule(8080, 0, direction, 'grpc-encoding', 'invalid', enabled=False),
             rule(8080, 9, direction, 'grpc-encoding', 'invalid'),
             rule(8080, 0, direction, 'x-global', 'all streams'),
             rule(8081, 7, direction, 'grpc-encoding', 'invalid'),
             rule(8080, 7, 'IN' if server else 'OUT', 'x-unused', 'ignored'),
             rule(8080, 7, 'IN', ':path', '/fake.Service/Call'),
             rule(8080, 7, direction, 'content-type', 'application/grpc+json', override),
             rule(8080, 7, direction, 'grpc-encoding', 'gzip', override)]
    opts = [arg for entry in rules for arg in ('-o', entry)]
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', *opts, '-2', '-V')
    assert r.exit_code == 0, r.stderr
    assert 'Key: answer' in r.stdout
    assert 'Number value: 42' in r.stdout
    assert 'Message Length: '+str(len(compressed) if override else len(body)) in r.stdout


@pytest.mark.parametrize('port,name,value,message', [
    ('', 'content-type', 'text/plain', 'Must specify server port(s)'),
    ('8080', '', 'text/plain', "Header name can't be empty"),
    ('8080', '   ', 'text/plain', "Header name can't be empty"),
    ('8080', 'content-type', '', "Header value can't be empty"),
    ('8080', 'content-type', '  ', "Header value can't be empty"),
])
def test_fake_header_validation(run_cli, tmp_path, port, name, value, message):
    cap = pcap(tmp_path/'empty.pcap', [])
    r = cli(run_cli, '-r', cap, '-o', rule(port, 0, 'IN', name, value))
    assert r.exit_code == 1
    assert message in r.stderr
