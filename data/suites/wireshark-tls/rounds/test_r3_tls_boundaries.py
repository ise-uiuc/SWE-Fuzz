import pytest
from test_r1_wire import *
from test_r1_rsa import der, sequence, dint, PRIVATE, RSA_ALG, pem
from test_r1_decryption import prf


@pytest.mark.parametrize('variant',['valid','short','header','type','zero_ciphers','odd_ciphers','session','challenge','session16'])
def test_sslv2_compatible_hello_tcp_heuristic(run_cli,tmp_path,variant):
    sid = b's'*16 if variant == 'session16' else b''
    body = b'\x01'+u16(0x301)+u16(3)+u16(len(sid))+u16(32)+b'\0\0\x2f'+sid+CRANDOM
    wire = u16(0x8000|len(body))+body
    if variant == 'short': wire = wire[:45]
    if variant == 'header': wire = b'\x81'+wire[1:]
    if variant == 'type': wire = wire[:2]+b'\x02'+wire[3:]
    if variant in ('zero_ciphers','odd_ciphers'): wire = wire[:5]+u16(0 if variant == 'zero_ciphers' else 4)+wire[7:]
    if variant == 'session': wire = wire[:7]+u16(1)+wire[9:]
    if variant == 'challenge': wire = wire[:9]+u16(31)+wire[11:]
    cap = tcp_capture(tmp_path/'v2.pcap',[(False,wire)],45678)
    r = cli(run_cli,'-r',cap,'-2','-T','fields','-e','tls.handshake.version','-e','tls.handshake.challenge_length')
    assert r.exit_code == 0,r.stderr
    assert r.stdout.strip('\n') == ('0x0301\t32' if variant in ('valid','session16') else '\t')


@pytest.mark.parametrize('kind',['grease','many','compression','odd_cipher','no_cipher','no_compression','no_cipher_vector','no_compression_vector'])
def test_client_hello_fingerprint_and_vector_boundaries(run_cli,tmp_path,kind):
    base = u16(0x303)+CRANDOM+b'\0'
    if kind == 'grease':
        body = base+vec(u16(0x0a0a))+b'\x01\0'
        expected = 't12i000000_000000000000_000000000000'
    elif kind == 'many':
        suites = b''.join(u16(n) for n in range(0x100,0x164))
        extensions = b''.join(ext(n,b'') for n in range(0x4000,0x4064))
        body = base+vec(suites)+b'\x01\0'+vec(extensions)
        expected = 't12i999900_'+hashlib.sha256(','.join(f'{n:04x}' for n in range(0x100,0x164)).encode()).hexdigest()[:12]+'_'+hashlib.sha256(','.join(f'{n:04x}' for n in range(0x4000,0x4064)).encode()).hexdigest()[:12]
    elif kind == 'compression':
        body = base+vec(u16(47))+b'\x03\0\x40\xc1'
        expected = 'Private use range (193)'
    elif kind == 'odd_cipher':
        body = base+vec(u16(47)+b'x')+b'\x01\0'
        expected = '1 trailing byte was unprocessed'
    elif kind == 'no_cipher':
        body = base+b'\0\0\x01\0'
        expected = 'Vector length 0 is smaller than minimum 2'
    elif kind == 'no_compression':
        body = base+vec(u16(47))+b'\0'
        expected = 'Vector length 0 is smaller than minimum 1'
    elif kind == 'no_cipher_vector':
        body = base+b'\0'
        expected = 'No more room for vector of length 2'
    else:
        body = base+vec(u16(47))
        expected = 'No more room for vector of length 1'
    cap = tcp_capture(tmp_path/'hello.pcap',[(False,record(22,hs(1,body)))])
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-V')
    assert r.exit_code == 0,r.stderr
    assert expected in r.stdout
    if kind == 'compression': assert 'Reserved - to be assigned by IANA (64)' in r.stdout


@pytest.mark.parametrize('body,expected',[
    (b'\0', 'Vector length 0 is smaller than minimum 1'),
    (b'\x02\x01', 'Vector length 2 is too large, truncating it to 1'),
    (b'\x01\x01\0', 'No more room for vector of length 2'),
    (b'\x01\x01\0\0\0\0', 'Vector length 0 is smaller than minimum 2'),
    (b'\x01\x01\0\x02\x04\x01\0\x02\0\0', 'Vector length 0 is smaller than minimum 1'),
    (b'\x01\x01\0\x02\x04\x01'+vec(vec(b'\x30\0')*101), '[Tree view truncated]'),
], ids=['empty_types','short_types','short_signatures','empty_signatures','empty_dn','many_dns'])
def test_certificate_request_malformed_and_long_authorities(run_cli,tmp_path,body,expected):
    cap = tcp_capture(tmp_path/'request.pcap',[(True,record(22,server_hello()+hs(13,body)))])
    r = cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-2','-V')
    assert r.exit_code == 0,r.stderr
    assert expected in r.stdout


@pytest.mark.parametrize('psk,expected',[('',"can't find pre-shared key"),('zz','contains invalid hex'),('ab'*65536,'must not be larger than 2^15 - 1')], ids=['missing','invalid','oversize'])
def test_psk_configuration_rejection(run_cli,tmp_path,psk,expected):
    cap = tcp_capture(tmp_path/'psk.pcap',[(False,record(22,client_hello(cipher=0x8c))),
        (True,record(22,server_hello(cipher=0x8c))),(False,record(22,hs(16,vec(b'identity'))))])
    # Preferences file avoids the operating system's per-argument size limit.
    config = tmp_path/'config';config.mkdir()
    (config/'preferences').write_text('tls.psk: '+psk+'\n'+'tls.debug_file: '+str(tmp_path/'debug')+'\n')
    lib = Path(__file__).resolve().parents[4]/'.deps/env/lib'
    r = run_cli('-r',cap,'-d','tcp.port==8443,tls','-2','-V',
        env={'WIRESHARK_CONFIG_DIR':str(config),'LD_LIBRARY_PATH':str(lib)})
    assert r.exit_code == 0,r.stderr
    assert expected in (tmp_path/'debug').read_text()


def test_rsa_pkcs12_unencrypted_key_bag(run_cli,tmp_path):
    # RFC 7292 PFX containing a PKCS#8 keyBag; encryption and MAC are optional.
    def oid(data): return der(6,bytes.fromhex(data))
    def data_info(content): return sequence(oid('2a864886f70d010701'),der(0xa0,der(4,content)))
    pkcs8 = sequence(dint(0),RSA_ALG,der(4,PRIVATE))
    safe_bag = sequence(oid('2a864886f70d010c0a0101'),der(0xa0,pkcs8))
    pfx = sequence(dint(3),data_info(sequence(data_info(sequence(safe_bag)))))
    key = tmp_path/'key.p12';key.write_bytes(pfx)
    cap = tcp_capture(tmp_path/'hello.pcap',[(False,record(22,client_hello()))])
    debug = tmp_path/'debug'
    r = cli(run_cli,'-r',cap,'-o','tls.debug_file:'+str(debug),
        '-o',f'uat:ssl_keys:"","8443","http","{key}","password"','-V')
    assert r.exit_code == 0,r.stderr
    assert f'private key file {key} successfully loaded.' in debug.read_text()
