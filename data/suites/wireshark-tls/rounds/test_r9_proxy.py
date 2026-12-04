"""Proxied conversations must use the logical endpoint addresses and ports."""
import ipaddress
import pytest
from test_r1_wire import *
from test_r1_decryption import CHS, SHS, CAS, SAS, log13


def proxy_header(ipv6=False, version=1, port=8443):
    src, dst = ('2001:db8::9','2001:db8::10') if ipv6 else ('203.0.113.9','203.0.113.10')
    if version == 1:
        return f'PROXY TCP{6 if ipv6 else 4} {src} {dst} 65000 {port}\r\n'.encode()
    addresses = ipaddress.ip_address(src).packed+ipaddress.ip_address(dst).packed+u16(65000)+u16(port)
    return b'\r\n\r\n\0\r\nQUIT\n'+b'\x21'+bytes([0x21 if ipv6 else 0x11])+vec(addresses)


@pytest.mark.parametrize('ipv6', [False,True])
@pytest.mark.parametrize('version', [1,2])
@pytest.mark.parametrize('tls13', [False,True])
def test_proxy_tls_decryption_and_logical_follow_addresses(run_cli, tmp_path, ipv6, version, tls13):
    sni = ext(0,vec(b'\0'+vec(b'proxied.test')))
    request = b'GET /proxied HTTP/1.1\r\nHost: proxied.test\r\n\r\n'
    response = b'HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nproxy'
    if tls13:
        messages = [(False,proxy_header(ipv6,version)+record(22,client_hello(sni,0x1301))),
            (True,record(22,server_hello(ext(43,u16(0x304)),0x1301))),
            (True,tls13_record(SHS,0,hs(8,b'\0\0')+hs(20,b'v'*32),22)),
            (False,tls13_record(CHS,0,hs(20,b'c'*32),22)),
            (False,tls13_record(CAS,0,request)), (True,tls13_record(SAS,0,response))]
    else:
        messages = [(False,proxy_header(ipv6,version)+record(22,client_hello(sni,cipher=2))),
            (True,record(22,server_hello(cipher=2)+hs(14,b''))),
            (False,record(20,b'\1')+record(23,request+b'\0'*20)),
            (True,record(20,b'\1')+record(23,response+b'\0'*20))]
    cap = tcp_capture(tmp_path/'proxy.pcap',messages,45678)
    keys = tmp_path/'keys'; keys.write_text(log13())
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8443,tls', '-d', 'tls.port==8443,http',
        '-o', 'tls.keylog_file:'+str(keys), '-o', 'nameres.handshake_sni_addr_resolution:TRUE',
        '-o', 'nameres.use_external_name_resolver:FALSE', '-2', '-T', 'fields',
        '-e', 'tls.handshake.extensions_server_name', '-e', 'http.request.uri', '-e', 'http.response.code',
        '-z', 'follow,tls,ascii,0')
    assert r.exit_code == 0, r.stderr
    expected = ['proxied.test\t\t','\t\t']+(['\t\t','\t\t'] if tls13 else [])+['\t/proxied\t','\t/proxied\t200']
    assert r.stdout.splitlines()[:len(messages)] == expected
    src, dst = ('[2001:db8::9]','[2001:db8::10]') if ipv6 else ('203.0.113.9','203.0.113.10')
    assert f'Node {1 if tls13 else 0}: {src}:65000' in r.stdout
    assert f'Node {0 if tls13 else 1}: {dst}:8443' in r.stdout
    assert 'GET /proxied HTTP/1.1' in r.stdout
    assert 'Content-Length: 5\n\nproxy' in r.stdout


@pytest.mark.parametrize('ipv6', [False,True])
@pytest.mark.parametrize('version', [1,2])
def test_proxy_http2_frames_hpack_body_and_follow(run_cli, tmp_path, ipv6, version):
    request_headers = b'\x83\x86'+header(4,'/proxied.Service/Call')+header(1,'proxied.test')+header(31,'application/grpc+json')
    request = b'\0'+u32(12)+b'{"count":19}'
    response = b'{"proxy":23}'
    cap = tcp_capture(tmp_path/'h2-proxy.pcap',[
        (False,proxy_header(ipv6,version,8080)+PREFACE+h2frame(1,request_headers,4,1)),
        (False,h2frame(0,request[:3],0,1)), (False,h2frame(0,request[3:],1,1)),
        (True,h2frame(1,b'\x88'+header(31,'application/grpc+json'),4,1)),
        (True,h2frame(0,b'\0'+u32(len(response))+response,1,1))],45678)
    r = cli(run_cli, '-r', cap, '-d', 'tcp.port==8080,http2', '-2', '-V',
        '-z', 'follow,http2,ascii,0,1', '-z', 'http2,tree')
    assert r.exit_code == 0, r.stderr
    assert 'Message Length: 12' in r.stdout
    assert 'Number value: 19' in r.stdout
    assert 'Number value: 23' in r.stdout
    follow = r.stdout.split('Follow: http2,ascii\n',1)[1]
    assert ':path: /proxied.Service/Call\n' in follow
    assert ':status: 200\ncontent-type: application/grpc+json\n' in follow
