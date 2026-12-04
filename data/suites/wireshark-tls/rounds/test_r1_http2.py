import gzip
import json
import pytest
from test_r1_wire import *


def test_http2_frame_types_and_settings(run_cli, tmp_path):
    settings = b''.join(u16(k)+u32(v) for k,v in [(1,4096),(1,0),(2,1),(3,100),(4,65535),(5,16384),(6,8192),(8,1),(9,1),(16,1),(99,7)])
    frames = [h2frame(4, settings), h2frame(1, b'\x82\x86\x84'+header(1,'example.test'), 4, 1),
              h2frame(2,u32(0x80000000)+b'\x0f',stream=1), h2frame(3,u32(8),stream=1),
              h2frame(5,u32(2)+b'\x82\x87\x84',4,1), h2frame(6,b'12345678'),
              h2frame(6,b'12345678',1), h2frame(7,u32(2)+u32(0)+b'debug'),
              h2frame(7,u32(0)+u32(1)), h2frame(8,u32(0),stream=1),
              h2frame(8,u32(2147483647)), h2frame(10,vec(b'https://example.test')+b'h3=":443"'),
              h2frame(10,b'\0\0'), h2frame(12,vec(b'https://a.test')+vec(b'https://b.test')),
              h2frame(16,u32(1)+b'u=3, i'),h2frame(255,b'unknown')]
    cap = tcp_capture(tmp_path/'frames.pcap', [(False,PREFACE+b''.join(frames)),(True,h2frame(4,flags=1))],8080)
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2','-2','-T','fields','-e','http2.type')
    assert r.exit_code == 0, r.stderr
    assert r.stdout.splitlines() == ['4,1,2,3,5,6,6,7,7,8,8,10,10,12,16,255','4']
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2','-V','-x','-z','http2,tree')
    assert r.exit_code == 0, r.stderr
    assert 'Window increment value of 0' in r.stdout
    assert 'https://example.test' in r.stdout


@pytest.mark.parametrize('encoding', ['identity','gzip','deflate','br','unsupported'])
def test_http2_headers_body_and_follow(run_cli,tmp_path,encoding):
    import zlib
    body = b'{"hello":"world"}'
    wire = gzip.compress(body,mtime=0) if encoding=='gzip' else zlib.compress(body) if encoding=='deflate' else body
    req = b'\x82\x86'+header(4,'/api')+header(1,'example.test')+header('x-test','alpha',True)
    resp = b'\x88'+header(31,'application/json')+header(28,str(len(wire)))+header(26,encoding)
    cap = tcp_capture(tmp_path/'body.pcap',[(False,PREFACE+h2frame(4)+h2frame(1,req[:3],0,1)+h2frame(9,req[3:],4,1)),
        (True,h2frame(4)+h2frame(1,resp,4,1)),(True,h2frame(0,wire[:5],0,1)),(True,h2frame(0,wire[5:],1,1)),
        (False,h2frame(1,b'\x82\x86\x84\xbe',5,3))],8080)
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2','-2','-V','-z','follow,http2,hex,0,1')
    assert r.exit_code==0,r.stderr
    assert 'application/json' in r.stdout
    assert 'Follow: http2,hex' in r.stdout
    assert 'Stream ID: 1' in r.stdout
    if encoding in ('identity','gzip','deflate'):
        assert 'world' in r.stdout


def test_http2_padding_flow_control_and_hpack_errors(run_cli,tmp_path):
    cap=tcp_capture(tmp_path/'errors.pcap',[(False,PREFACE+h2frame(1,b'\x02'+u32(0x80000001)+b'\xff\x82\x86\x84\0\0',0x2c,1)),
        (True,h2frame(4,u16(4)+u32(0))), (False,h2frame(0,b'\x02abc\0\0',9,1)+h2frame(8,u32(0),stream=1)),
        (True,h2frame(4,u16(4)+u32(0xffffffff))), (False,h2frame(1,b'\xff\xff\xff\xff\x7f',4,3))],8080)
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2','-2','-V')
    assert r.exit_code==0,r.stderr
    assert 'Initial window size exceeds maximum size ((2147483647))' in r.stdout
    assert 'Window increment value of 0' in r.stdout
    assert 'Padding: 0000' in r.stdout


@pytest.mark.parametrize('fmt',['json','pdml','ek'])
def test_http2_output_formats(run_cli,tmp_path,fmt):
    cap=tcp_capture(tmp_path/'formats.pcap',[(False,PREFACE+h2frame(6,b'abcdefgh'))],8080)
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2','-Y','http2.type == 6','-T',fmt,*(['-x'] if fmt!='pdml' else []))
    assert r.exit_code==0,r.stderr
    if fmt=='json':
        assert json.loads(r.stdout)[0]['_source']['layers']['http2']['http2.stream']['http2.type']=='6'
    elif fmt=='pdml':
        assert 'name="http2.ping" showname="Ping: 6162636465666768"' in r.stdout
    else:
        assert '"http2_http2_ping":"61:62:63:64:65:66:67:68"' in r.stdout


@pytest.mark.parametrize('case',['grpc','json_guess','multipart','trailers','partial','chunked','connect','websocket','unknown_type'])
def test_http2_body_modes(run_cli,tmp_path,case):
    request=header(':method','CONNECT' if case in ('connect','websocket') else 'POST')+b'\x86'+header(4,'/imsi-001010123456789')+header(1,'example.test')
    if case=='websocket':
        request+=header(':protocol','websocket')
    response=header(':status','206' if case=='partial' else '200')+header('location','/sm-contexts/context-1')+header('3gpp-sbi-correlation-info','imsi-001010123456789')
    body=b'{"name":"sample"}'
    if case=='grpc':
        response+=header(31,'application/grpc')
        body=b'\0'+u32(7)+b'\x0a\x05hello'
    elif case=='multipart':
        body=b'--boundary\r\nContent-Type: text/plain\r\n\r\nhello\r\n--boundary--\r\n'
    elif case=='chunked':
        response+=header('transfer-encoding','chunked')
    elif case=='partial':
        response+=header(26,'gzip')
    elif case=='unknown_type':
        response+=header(31,'application/unknown; charset=utf-8')
    elif case=='websocket':
        body=b'\x81\x05hello'
    messages=[(False,PREFACE+h2frame(4)+h2frame(1,request,4,1)),(True,h2frame(1,response,4,1)),
        (True,h2frame(0,body[:len(body) if case=='websocket' else 4],0,1)),(True,h2frame(0,body[len(body) if case=='websocket' else 4:],0 if case=='trailers' else 1,1))]
    if case=='trailers':
        messages.append((True,h2frame(1,header('grpc-status','0'),5,1)))
    cap=tcp_capture(tmp_path/'modes.pcap',messages,8080)
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2','-o','http2.3gpp_session:TRUE','-2','-V','-x','-z','follow,http2,ascii,0,1')
    assert r.exit_code==0,r.stderr
    assert '001010123456789' in r.stdout
    if case=='grpc':
        assert 'GRPC' in r.stdout
    elif case in ('json_guess','trailers','partial','unknown_type'):
        assert 'sample' in r.stdout
    elif case in ('multipart','websocket'):
        assert 'hello' in r.stdout


@pytest.mark.parametrize('direction',['IN','OUT'])
def test_http2_fake_headers(run_cli,tmp_path,direction):
    # Start mid-stream, as a user does when recovering bodies with lost HEADERS.
    cap=tcp_capture(tmp_path/'fake.pcap',[(direction=='OUT',h2frame(0,b'{"foo":1}',1,7))],8080)
    values=[f'"8080","7","{direction}","content-type","application/json","TRUE","TRUE"',
            f'"8080","7","{direction}",":method","POST","FALSE","TRUE"',
            '"8081","0","IN","content-type","text/plain","FALSE","TRUE"',
            '"8080","9","IN","content-type","text/plain","FALSE","TRUE"',
            '"8080","0","IN","content-type","text/plain","FALSE","FALSE"']
    opts=[]
    for v in values:
        opts+=['-o','uat:http2_fake_headers:'+v]
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2',*opts,'-2','-V')
    assert r.exit_code==0,r.stderr
    assert 'application/json' in r.stdout
    assert 'JavaScript Object Notation' in r.stdout
    assert 'foo' in r.stdout
