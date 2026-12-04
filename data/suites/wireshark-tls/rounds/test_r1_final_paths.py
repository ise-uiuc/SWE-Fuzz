import pytest
from test_r1_wire import *
from test_r1_decryption import prf, SHS, log13
from test_r1_quic import protected, crypto, CCID, SCID, V2


@pytest.mark.parametrize('version',[1,V2])
def test_quic_zero_rtt_decryption(run_cli,tmp_path,version):
    ch=client_hello(ext(43,b'\x02\x03\x04')+ext(42,b'')+ext(16,vec(b'\x04test')),0x1301)
    cap=pcap(tmp_path/'zero-rtt.pcap',[packet(protected(crypto(ch)+b'\0'*20,version=version),udp=True),
        packet(protected(b'\x0a\0\x05early'+b'\0'*20,version=version,kind='0rtt',secret=b'\x55'*32),udp=True),
        packet(protected(b'\x0f\0\x05\x05later'+b'\0'*20,pn=1,version=version,kind='0rtt',secret=b'\x55'*32),udp=True)])
    keys=tmp_path/'keys';keys.write_text(log13())
    r=cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-o','tls.keylog_file:'+str(keys),'-2','-T','fields','-e','quic.stream_data')
    assert r.exit_code==0,r.stderr
    assert r.stdout.splitlines()==['','6561726c79','6c61746572']


@pytest.mark.parametrize('old',[False,True])
@pytest.mark.parametrize('cidlen',[0,8,21])
def test_quic_transport_parameter_encodings(run_cli,tmp_path,old,cidlen):
    preferred=b'\x7f\0\0\x01'+u16(443)+b'\0'*15+b'\x01'+u16(8443)+vec(b'p'*cidlen,1)+b'r'*16
    params=[(1,qvar(30)),(13,preferred),(0x1057,qvar(1)),(58,b'grease')]
    if not old:
        params += [(0x0f739bbc1b666d04,qvar(1)),(0x0f739bbc1b666d05,b''),(0x0f739bbc1b666d06,b''),
          (0x0f739bbc1b666d07,qvar(2)),(0x0f739bbc1b666d09,qvar(1)),(0x0f739bbc1b666d11,qvar(1)),
          (0x0f739bbc1b666d0c,qvar(1)),(0x0f739bbc1b666d0d,qvar(1)),(62,qvar(1)),
          (0x4752,u32(1)+b'\x08'+u32(1)+u32(V2))]
    tp=vec(b''.join(u16(k)+vec(v) for k,v in params)) if old else b''.join(qvar(k)+qvar(len(v))+v for k,v in params)
    ch=client_hello(ext(43,b'\x02\x03\x04'),0x1301)
    sh=server_hello(ext(43,u16(0x304)),0x1301)
    cap=pcap(tmp_path/'tp.pcap',[packet(protected(crypto(ch)+b'\0'*20),udp=True),
        packet(protected(crypto(sh)+b'\0'*20,server=True),True,True),
        packet(protected(crypto(hs(8,vec(ext(57,tp))))+b'\0'*20,server=True,kind='handshake',secret=SHS),True,True)])
    keys=tmp_path/'keys';keys.write_text(log13())
    r=cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-o','tls.keylog_file:'+str(keys),'-2','-V')
    assert r.exit_code==0,r.stderr
    assert '127.0.0.1' in r.stdout
    assert 'GREASE' in r.stdout
    if cidlen==21: assert 'Vector length 21 is larger than maximum 20' in r.stdout
    else: assert '72727272727272727272727272727272' in r.stdout


@pytest.mark.parametrize('damage',['short_iv','iv_only','bad_block','large_pad','short_mac','bad_mac','etm_short_mac','bad_compression'])
@pytest.mark.parametrize('ignore',[False,True])
def test_tls_cbc_record_rejection(run_cli,tmp_path,damage,ignore):
    master=b'\x99'*48;kb=prf(master,b'key expansion',SRANDOM+CRANDOM,104)
    app=b'GET /corrupt HTTP/1.1\r\nHost: example.test\r\n\r\n';iv=b'\x55'*16
    mac=hmac.new(kb[:20],b'\0'*8+b'\x17\x03\x03'+u16(len(app))+app,'sha1').digest()
    clear=app+(b'\0'*20 if damage=='bad_mac' else mac)
    if damage=='large_pad': clear=b'\0'*15+b'\xff'
    elif damage=='short_mac': clear=b'\0'*15+b'\x0f'
    else:
        pad=15-len(clear)%16;clear+=bytes([pad])*(pad+1)
    data=iv+aes(kb[40:56],clear,3,iv)
    if damage=='short_iv': data=b'short'
    elif damage=='iv_only': data=iv
    elif damage=='bad_block': data=iv+b'bad'
    elif damage=='etm_short_mac': data=iv+b'bad'
    etm=ext(22,b'') if damage=='etm_short_mac' else b''
    cap=tcp_capture(tmp_path/'bad.pcap',[(False,record(22,client_hello(etm))),
        (True,record(22,server_hello(etm,compression=int(damage=='bad_compression')))),
        (False,record(20,b'\x01')+record(23,data))])
    keys=tmp_path/'keys';keys.write_text('CLIENT_RANDOM '+CRANDOM.hex()+' '+master.hex()+'\n')
    debug=tmp_path/'debug'
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),'-o','tls.debug_file:'+str(debug),
        '-o','tls.ignore_ssl_mac_failed:'+str(ignore).upper(),'-2','-z','follow,tls,ascii,0')
    assert r.exit_code==0,r.stderr
    expected={'short_iv':'input 5 has no space for IV 16','iv_only':'input length 0 too small',
        'bad_block':'ssl_decrypt_record failed: ssl_cipher_decrypt:', 'large_pad':'padding 255 too large for work 16',
        'short_mac':'wrong record len/padding','bad_mac':'mac failed','etm_short_mac':'input 3 has no space for MAC 20',
        'bad_compression':'ssl_decompress_record'}[damage]
    assert expected in debug.read_text()
    if damage=='bad_mac' and ignore: assert 'GET /corrupt HTTP/1.1' in r.stdout
    else: assert 'GET /corrupt HTTP/1.1' not in r.stdout


def test_http2_export_body_objects(run_cli,tmp_path):
    body=b'exported HTTP2 response\n'
    cap=tcp_capture(tmp_path/'objects.pcap',[(False,PREFACE+h2frame(1,b'\x82\x86'+header(4,'/report.txt')+header(1,'example.test'),5,1)),
        (True,h2frame(1,b'\x88'+header(31,'text/plain')+header(28,str(len(body))),4,1)+h2frame(0,body,1,1))],8080)
    output=tmp_path/'objects';output.mkdir()
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2','-2','--export-objects','http,'+str(output),'-V')
    assert r.exit_code==0,r.stderr
    assert (output/'report.txt').read_bytes()==body
