import pytest
from test_r1_wire import *
from test_r1_decryption import prf


@pytest.mark.parametrize('order',['inorder','outorder','retransmit'])
@pytest.mark.parametrize('width',[1,4,17,80])
def test_tls_tcp_and_application_reassembly(run_cli,tmp_path,order,width):
    master=b'\x99'*48;kb=prf(master,b'key expansion',SRANDOM+CRANDOM,40)
    request=b'GET /reassembled HTTP/1.1\r\nHost: example.test\r\n\r\n'
    def encrypted(seq,content):
        explicit=seq.to_bytes(8,'big')
        aad=explicit+b'\x17\x03\x03'+u16(len(content))
        return record(23,explicit+aes(kb[:16],content,9,kb[32:36]+explicit,aad,16))
    ch=record(22,client_hello(ext(16,vec(b'\x08http/1.1')),cipher=0x009c));sh=record(22,server_hello(ext(16,vec(b'\x08http/1.1')),cipher=0x009c))
    wire=record(20,b'\x01')+encrypted(0,request[:9])+encrypted(1,request[9:22])+encrypted(2,request[22:])
    packets=[packet(ch),packet(sh,True)]
    chunks=[(n,wire[n:n+width]) for n in range(0,len(wire),width)]
    if order=='outorder' and len(chunks)>2: chunks=[chunks[0]]+chunks[2:]+[chunks[1]]
    if order=='retransmit': chunks=chunks+chunks
    for offset,data in chunks: packets.append(packet(data,seq=1+len(ch)+offset))
    cap=pcap(tmp_path/'segments.pcap',packets)
    keys=tmp_path/'keys';keys.write_text('CLIENT_RANDOM '+CRANDOM.hex()+' '+master.hex()+'\n')
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),
        '-o','tcp.reassemble_out_of_order:TRUE','-2','-Y','http.request','-T','fields','-e','http.request.uri')
    assert r.exit_code==0,r.stderr
    assert r.stdout.strip()=='/reassembled'
