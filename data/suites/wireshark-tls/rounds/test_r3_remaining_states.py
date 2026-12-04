import pytest
from test_r1_wire import *
from test_r1_rsa import PRIVATE, pem, cert, N, E
from test_r1_quic import protected, crypto
from test_r1_decryption import CAS, SAS, log13
from test_r3_quic_crypto import cipher_packet


@pytest.mark.parametrize('variant',['bad_padding','short_pms','no_key','dh','rsa_psk'])
def test_rsa_premaster_decryption_failures(run_cli,tmp_path,variant):
    key = tmp_path/'rsa.pem';key.write_text(pem(PRIVATE,'RSA PRIVATE KEY'))
    cipher = 0x33 if variant=='dh' else 0x94 if variant=='rsa_psk' else 0x2f
    pms = b'\x03\x03'+b'\x88'*(45 if variant=='short_pms' else 46)
    padded = b'\0\x02'+b'\x55'*(128-len(pms)-3)+b'\0'+pms
    encrypted = b'\0'*128 if variant=='bad_padding' else pow(int.from_bytes(padded,'big'),E,N).to_bytes(128,'big')
    ck = hs(16,(vec(b'identity') if variant=='rsa_psk' else b'')+vec(encrypted))
    cap = tcp_capture(tmp_path/'rsa-failure.pcap',[(False,record(22,client_hello(cipher=cipher))),
        (True,record(22,server_hello(cipher=cipher)+hs(11,vec(vec(cert(),3),3))+hs(14,b''))),
        (False,record(22,ck)+record(20,b'\x01'))])
    opts = [] if variant=='no_key' else ['-o',f'uat:ssl_keys:"","8443","http","{key}",""']
    debug = tmp_path/'debug'
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls',*opts,'-o','tls.debug_file:'+str(debug),'-2','-V')
    assert r.exit_code == 0,r.stderr
    message = {'bad_padding':'ssl_decrypt_pre_master_secret: decryption failed:',
        'short_pms':'wrong pre_master_secret length (47, expected 48)',
        'no_key':'ssl_decrypt_pre_master_secret: decryption failed:',
        'dh':'cannot be decrypted using a RSA private key file.',
        'rsa_psk':'different from KEX_RSA'}[variant]
    assert message in debug.read_text()
    assert 'Handshake Protocol: Client Key Exchange' in r.stdout


@pytest.mark.parametrize('server',[False,True])
def test_quic_packet_number_wrap_and_old_key_phase(run_cli,tmp_path,server):
    ch = client_hello(ext(43,b'\x02\x03\x04'),0x1301)
    sh = server_hello(ext(43,u16(0x304)),0x1301)
    messages = [packet(protected(crypto(ch)+b'\0'*20),udp=True),
        packet(protected(crypto(sh)+b'\0'*20,server=True),True,True)]
    original = SAS if server else CAS
    updated = label(original,'quic ku',32)
    updated2 = label(updated,'quic ku',32)
    numbers = [0,100,200,256,356,150,400]
    phases = [0,0,0,1,1,0,0]
    # PN 150 is an old packet received after the key update. PN 400 updates again.
    secrets = [original]*3+[updated]*2+[original,updated2]
    for pn,phase,secret in zip(numbers,phases,secrets):
        frames = b'\x01'+b'\0'*20
        messages.append(packet(cipher_packet(frames,secret,server=server,pn=pn,pnlen=2 if pn in (150,400) else 1,
            phase=phase,hpsecret=original),server,True))
    cap = pcap(tmp_path/'packet-numbers.pcap',messages)
    key = tmp_path/'keys';key.write_text(log13())
    r = cli(run_cli,'-r',cap,'-d','udp.port==8443,quic','-o','tls.keylog_file:'+str(key),'-2',
        '-Y','quic.header_form == 0','-T','fields','-e','quic.packet_number','-e','_ws.expert.message')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.splitlines() == [str(n)+'\t' for n in numbers]


@pytest.mark.parametrize('sizes',[[],[0,4096],[4096,0]])
def test_http2_settings_ack_empty_queue_and_table_minimum(run_cli,tmp_path,sizes):
    messages = [(False,PREFACE+h2frame(4,b'',1))]
    if sizes:
        messages.append((True,h2frame(4,b''.join(u16(1)+u32(n) for n in sizes))))
    messages += [(False,h2frame(4,b'',1)),(False,h2frame(4,b'',1)),
        (False,h2frame(1,b'\x82\x86\x84',5,1))]
    cap = tcp_capture(tmp_path/'settings.pcap',messages,8080)
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2','-2','-T','fields',
        '-e','http2.settings.header_table_size','-e','http2.headers.method')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.splitlines() == ['\t']+([','.join(map(str,sizes))+'\t'] if sizes else [])+['\t','\t','\tGET']


@pytest.mark.parametrize('content_type',['text/plain;   ',' text/plain ','text/plain; charset=utf-8'])
def test_http2_content_type_whitespace_and_parameters(run_cli,tmp_path,content_type):
    cap = tcp_capture(tmp_path/'content-type.pcap',[(False,PREFACE+h2frame(1,b'\x82\x86\x84',5,1)),
        (True,h2frame(1,b'\x88'+header(31,content_type),4,1)+h2frame(0,b'plain body\n',1,1))],8080)
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8080,http2','-2','-T','fields',
        '-e','http2.headers.content_type','-e','http2.data.data')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.splitlines() == ['\t',content_type+'\t'+b'plain body\n'.hex()]
