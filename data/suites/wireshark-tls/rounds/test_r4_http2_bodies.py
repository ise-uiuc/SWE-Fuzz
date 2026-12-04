import gzip
import pytest
from test_r1_wire import *
from test_r3_http2_rules import rule


@pytest.mark.parametrize('trailer',[False,True])
@pytest.mark.parametrize('compressed',[False,True])
def test_http2_body_completed_by_trailing_headers(run_cli,tmp_path,trailer,compressed):
    body = b'{"completion":"trailers","value":17}'
    wire = gzip.compress(body,mtime=0) if compressed else body
    headers = b'\x88'+header(31,'application/json')
    if compressed:
        headers += header(26,'gzip')
    messages = [(False,PREFACE+h2frame(1,b'\x82\x86\x84',5,1)),
        (True,h2frame(1,headers,4,1)),(True,h2frame(0,wire[:3],0,1)),
        (True,h2frame(0,wire[3:],0 if trailer else 1,1))]
    if trailer:
        messages.append((True,h2frame(1,header('x-checksum','finished'),5,1)))
    cap = tcp_capture(tmp_path/'trailers.pcap',messages,8080)
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2','-2','-V','-z','follow,http2,ascii,0,1')
    assert r.exit_code == 0,r.stderr
    assert 'String value: trailers' in r.stdout
    assert 'Number value: 17' in r.stdout
    assert body.decode() in r.stdout
    if trailer:
        assert 'x-checksum: finished' in r.stdout


@pytest.mark.parametrize('encoding',['gzip','unknown'])
@pytest.mark.parametrize('mode',['partial','disabled','transfer','duplicate','fake'])
def test_http2_compression_and_duplicate_header_policy(run_cli,tmp_path,encoding,mode):
    body = b'{"policy":23}'
    # Partial responses, transfer encodings, and disabled decompression carry clear data.
    wire = gzip.compress(body,mtime=0) if encoding=='gzip' and mode in ('duplicate','fake') else body
    response = header(':status','206' if mode=='partial' else '200')+header(31,'application/json')+header(26,encoding)
    if mode == 'duplicate':
        response += header(31,'text/plain')+header(26,'invalid')
    if mode == 'transfer':
        response += header('transfer-encoding','chunked')
    options = ['-o','http2.decompress_body:FALSE'] if mode=='disabled' else []
    if mode == 'fake':
        options += ['-o',rule(8080,1,'OUT','content-encoding','invalid',False)]
    cap = tcp_capture(tmp_path/'policy.pcap',[(False,PREFACE+h2frame(1,b'\x82\x86\x84',5,1)),
        (True,h2frame(1,response,4,1)),(True,h2frame(0,wire,1,1))],8080)
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2',*options,'-2','-V')
    assert r.exit_code == 0,r.stderr
    if mode == 'transfer':
        assert 'Data: '+body.hex() in r.stdout
        assert 'Number value: 23' not in r.stdout
    else:
        assert 'Number value: 23' in r.stdout
    assert ('Content-encoded entity body (gzip):' in r.stdout) == (encoding=='gzip' and mode in ('duplicate','fake'))


@pytest.mark.parametrize('body', [
    b'[]', b'{bad json}', b' \t\r\n[1,2]', b'--x\r\n--x--\r\n',
    b'--boundary\r\nContent-Type: text/plain\r\n\r\nbody\r\n--wrong--\r\n',
    b'--boundary\r\nContent-Type: text/plain\r\n\r\nbody\r\n--boundary--',
])
def test_http2_body_type_heuristic_boundaries(run_cli,tmp_path,body):
    cap = tcp_capture(tmp_path/'heuristic.pcap',[(False,PREFACE+h2frame(1,b'\x82\x86\x84',5,1)),
        (True,h2frame(1,b'\x88',4,1)),(True,h2frame(0,body,1,1))],8080)
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2','-2','-T','fields','-e','http2.data.data','-e','json.array')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.splitlines() == ['\t','\t',body.hex()+'\t'+('' if not body.lstrip().startswith(b'[') else '1')]


@pytest.mark.parametrize('value,expected',[('18446744073709551616',''),('-1',''),(' 5','5'),('5junk',''),('42','42')])
def test_http2_numeric_header_conversion_boundaries(run_cli,tmp_path,value,expected):
    cap = tcp_capture(tmp_path/'number.pcap',[(False,PREFACE+h2frame(1,b'\x82\x86\x84'+header('x-size',value),5,1))],8080)
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2','-o',
        'uat:custom_http2_header_fields:"x-size","unsigned 64-bit integer","Size"',
        '-2','-T','fields','-e','http2.headers.x-size','-e','http2.headers.method')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.strip('\n') == expected+'\tGET'
