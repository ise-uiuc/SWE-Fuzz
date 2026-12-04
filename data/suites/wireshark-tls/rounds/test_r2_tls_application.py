import pytest
from test_r1_wire import *


@pytest.mark.parametrize('ending',['fin','close_notify'])
@pytest.mark.parametrize('heuristic_first',[False,True])
def test_tls_http_body_reassembled_until_end_of_stream(run_cli,tmp_path,ending,heuristic_first):
    request=b'GET /eof HTTP/1.1\r\nHost: example.test\r\n\r\n'
    response=b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n'
    body=b'{"eof":"complete"}'
    messages=[(True,record(22,server_hello(cipher=2))),
        (False,record(20,b'\x01')+record(23,request+b'\0'*20)),
        (True,record(20,b'\x01')+record(23,response+body[:4]+b'\0'*20)),
        (True,record(23,body[4:]+b'\0'*20))]
    if ending=='close_notify': messages[-1]=(True,messages[-1][1]+record(21,b'\x01\0'+b'\0'*20))
    seq=[1,1];packets=[]
    for index,(server,data) in enumerate(messages):
        packets.append(packet(data,server,seq=seq[server],flags=0x19 if index==len(messages)-1 else 0x18));seq[server]+=len(data)
    cap=pcap(tmp_path/'eof.pcap',packets)
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-d','tls.port==8443,http',
        '-o','http.desegment_body:TRUE','-o','tls.try_heuristic_first:'+('8443' if heuristic_first else ''),'-2','-V','-x')
    assert r.exit_code==0,r.stderr
    assert 'complete' in r.stdout,r.stdout[-3000:]
    assert 'Reassembled TLS' in r.stdout


@pytest.mark.parametrize('mode',['data','http','heuristic'])
def test_tls_export_decrypted_pdus(run_cli,tmp_path,mode):
    app=b'GET /export HTTP/1.1\r\nHost: example.test\r\n\r\n' if mode!='data' else b'\x01\x02\xffopaque'
    cap=tcp_capture(tmp_path/'pdus.pcap',[(True,record(22,server_hello(cipher=2))),
        (False,record(20,b'\x01')+record(23,app+b'\0'*20)),
        (False,record(23,app+b'\0'*20))])
    output=tmp_path/'export.pcapng'
    opts=['-d','tls.port==8443,http'] if mode=='http' else []
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls',*opts,'-U','OSI layer 7', '-w',output)
    assert r.exit_code==0,r.stderr
    # The export contains the exact decrypted bytes and no TLS record header.
    assert output.read_bytes().count(app)==2
    if mode!='heuristic':
        r=cli(run_cli,'-r',output,'-T','fields','-e','http.request.uri','-e','data.data')
        assert r.exit_code==0,r.stderr
        expected='/export\t' if mode!='data' else '\t'+app.hex()
        assert r.stdout.splitlines()==[expected,expected]
