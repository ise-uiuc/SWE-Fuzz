import pytest
from test_r1_wire import *


def integer(n,prefix,first=0):
    limit=(1<<prefix)-1
    if n<limit: return bytes([first|n])
    out=bytes([first|limit]);n-=limit
    while n>=128:
        out+=bytes([(n&127)|128]);n>>=7
    return out+bytes([n])


@pytest.mark.parametrize('encoding,wire',[
    ('br',bytes.fromhex('0b09807b22636f646563223a226465636f646564227d03')),
    ('zstd',bytes.fromhex('28b52ffd20139900007b22636f646563223a226465636f646564227d'))])
@pytest.mark.parametrize('valid',[True,False])
def test_http2_body_brotli_zstd(run_cli,tmp_path,encoding,wire,valid):
    if not valid: wire=b'invalid compression'
    cap=tcp_capture(tmp_path/'codec.pcap',[(False,PREFACE+h2frame(1,b'\x82\x86\x84',5,1)),
        (True,h2frame(1,b'\x88'+header(31,'application/json')+header(26,encoding),4,1)),
        (True,h2frame(0,wire[:3],0,1)),(True,h2frame(0,wire[3:],1,1))],8080)
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2','-2','-V','-x')
    assert r.exit_code==0,r.stderr
    assert ('String value: decoded' if valid else 'Body decompression failed') in r.stdout


@pytest.mark.parametrize('limit',['lines','bytes'])
def test_http2_hpack_decompression_limits(run_cli,tmp_path,limit):
    if limit=='lines': block=b'\x82'*201
    else:
        entry=b'\0'+vec(b'x-large',1)+integer(4096,7)+b'a'*4096
        block=entry*70
    wire=PREFACE+h2frame(1,block,4,1)
    cap=tcp_capture(tmp_path/'limits.pcap',[(False,wire[n:n+8192]) for n in range(0,len(wire),8192)],8080)
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2','-2','-V')
    assert r.exit_code==0,r.stderr
    assert ('Decompression stopped after 200 header lines.' if limit=='lines' else 'Decompression stopped after 258993 bytes (263104 attempted).') in r.stdout


def test_http2_hpack_representations_across_continuations(run_cli,tmp_path):
    # Table updates, never-indexed names, indexed names, and Huffman strings (RFC 7541 C.4.1).
    block=integer(128,5,0x20)+integer(4096,5,0x20)+b'\x82\x86\x84'
    block+=b'\x10'+vec(b'x-never',1)+vec(b'private',1)
    block+=b'\x11'+vec(b'never.example',1)
    block+=b'\x41\x8c'+bytes.fromhex('f1e3c2e5f23a6ba0ab90f4ff')
    block+=b'\x40'+vec(b'x-dynamic',1)+vec(b'cached',1)
    frames=[h2frame(1,block[:1],0,1)]+[h2frame(9,block[n:n+1],4 if n==len(block)-1 else 0,1) for n in range(1,len(block))]
    cap=tcp_capture(tmp_path/'repr.pcap',[(False,PREFACE+frames[0])]+[(False,f) for f in frames[1:]],8080)
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2','-2','-V')
    assert r.exit_code==0,r.stderr
    for expected in [':authority: www.example.com','x-never: private','x-dynamic: cached']:
        assert expected in r.stdout


def test_http2_push_continuation_and_padding(run_cli,tmp_path):
    promised=b'\x82\x87'+header(4,'/pushed')+header(1,'example.test')
    messages=[(False,PREFACE+h2frame(1,b'\x82\x87\x84',5,1)),
        (True,h2frame(5,b'\x02'+u32(2)+promised[:3]+b'\0\0',8,1)),
        (True,h2frame(9,b'\x02'+promised[3:]+b'\0\0',12,1)),
        (True,h2frame(1,b'\x88'+header(31,'text/plain'),4,2)+h2frame(0,b'pushed body',1,2))]
    cap=tcp_capture(tmp_path/'push.pcap',messages,8080)
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2','-2','-V')
    assert r.exit_code==0,r.stderr
    assert 'Full promised request URI: https://example.test/pushed' in r.stdout
    assert 'pushed body' in r.stdout


@pytest.mark.parametrize('kind',[1,5,9])
def test_http2_padding_larger_than_frame(run_cli,tmp_path,kind):
    data=b'\xff'+(u32(2) if kind==5 else b'')+b'\x82'
    cap=tcp_capture(tmp_path/'padding.pcap',[(False,PREFACE+h2frame(kind,data,12,1))],8080)
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2','-V')
    assert r.exit_code==0,r.stderr
    assert '[Malformed Packet: HTTP2]' in r.stdout


def test_http2_negative_and_overflowing_flow_windows(run_cli,tmp_path):
    cap=tcp_capture(tmp_path/'windows.pcap',[(False,PREFACE+h2frame(1,b'\x82\x86\x84',4,1)),
        (True,h2frame(4,u16(4)+u32(2))),
        (False,h2frame(0,b'x'*40000,0,1)),(False,h2frame(0,b'y'*40000,1,1)),
        (True,h2frame(8,u32(0x7fffffff))+h2frame(8,u32(0x7fffffff),stream=1)),
        (True,h2frame(8,u32(0x7fffffff))+h2frame(8,u32(0x7fffffff),stream=1))],8080)
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2','-2','-T','fields','-e','http2.calculated.connection.window_size.after','-e','http2.calculated.stream.window_size.after','-e','_ws.expert.message')
    assert r.exit_code==0,r.stderr
    assert '-14465' in r.stdout
    assert 'Flow-controlled frame received with length that exceeds the calculated stream window size' in r.stdout
    assert '2147483647' in r.stdout
