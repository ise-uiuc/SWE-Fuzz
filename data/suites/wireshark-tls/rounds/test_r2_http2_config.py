import pytest
from test_r1_wire import *


@pytest.mark.parametrize('value,expected',[('18446744073709551615','18446744073709551615'),('0','0'),('invalid','')])
def test_http2_custom_header_fields(run_cli,tmp_path,value,expected):
    headers=b'\x82\x86\x84'+header('x-count',value)+header('x-label','configured')
    cap=tcp_capture(tmp_path/'custom.pcap',[(False,PREFACE+h2frame(1,headers,5,1))],8080)
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2',
        '-o','uat:custom_http2_header_fields:"x-count","unsigned 64-bit integer","Count"',
        '-o','uat:custom_http2_header_fields:"x-label","string","Label"',
        '-2','-T','fields','-e','http2.headers.x-count','-e','http2.headers.x-label')
    assert r.exit_code==0,r.stderr
    assert r.stdout.strip('\n')==expected+'\tconfigured'


@pytest.mark.parametrize('name,message',[
    ('','Header name can\'t be empty'),('   ','Header name can\'t be empty'),
    ('x bad',"Header name can't contain ' '"),('content-type','This header field is already defined in UAT or it is a static header field')])
def test_http2_invalid_custom_header(run_cli,tmp_path,name,message):
    cap=pcap(tmp_path/'empty.pcap',[])
    r=cli(run_cli,'-r',cap,'-o',f'uat:custom_http2_header_fields:"{name}","string","Test"')
    assert r.exit_code==1,r.stderr
    assert message in r.stderr


@pytest.mark.parametrize('status',['imsi-001010123456789','/sm-contexts/context1'])
def test_http2_3gpp_status_and_reference_mapping(run_cli,tmp_path,status):
    requests=[(False,PREFACE+h2frame(1,b'\x82\x86'+header(4,'/imsi-001010123456789'),5,1)),
        (True,h2frame(1,b'\x88'+header('location','/sm-contexts/context1'),5,1)),
        (False,h2frame(1,b'\x82\x86'+header(4,'/sm-contexts/context1'),5,3)),
        (True,h2frame(1,header(':status',status),5,3))]
    cap=tcp_capture(tmp_path/'3gpp.pcap',requests,8080)
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2','-o','http2.3gpp_session:TRUE','-2','-V')
    assert r.exit_code==0,r.stderr
    assert r.stdout.count('Association IMSI: 001010123456789')==4
