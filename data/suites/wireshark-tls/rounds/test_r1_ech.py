import pytest
from test_r1_wire import *


def hpke_keys(secret,config):
    suite=b'HPKE'+u16(32)+u16(1)+u16(1)
    def extract(salt,name,ikm=b''):
        return hmac.new(salt,b'HPKE-v1'+suite+name+ikm,'sha256').digest()
    context=b'\0'+extract(b'',b'psk_id_hash')+extract(b'',b'info_hash',b'tls ech\0'+config)
    prk=extract(secret,b'secret')
    def exp(name,n):
        return expand(prk,u16(n)+b'HPKE-v1'+suite+name+context,n)
    return exp(b'key',16),exp(b'base_nonce',12)


def ech_config():
    contents=b'\x01'+u16(32)+vec(b'k'*32)+vec(u16(1)+u16(1))+b'\0'+vec(b'public.test',1)+vec(b'')
    return u16(0xfe0d)+vec(contents)


def outer_hello(inner,config,secret,sequence=0):
    base=ext(0,vec(b'\0'+vec(b'public.test')))+ext(43,b'\x02\x03\x04')+ext(10,vec(u16(29)))+ext(51,vec(u16(29)+vec(b'k'*32)))
    def ech(payload):
        return ext(0xfe0d,b'\0'+u16(1)+u16(1)+b'\x01'+vec(b'k'*32)+vec(payload))
    aad=client_hello(base+ech(b'\0'*(len(inner)+16)),0x1301)[4:]
    key,iv=hpke_keys(secret,config)
    iv=(int.from_bytes(iv,'big')^sequence).to_bytes(12,'big')
    payload=aes(key,inner,9,iv,aad,16)
    return client_hello(base+ech(payload),0x1301)


@pytest.mark.parametrize('variant',['valid','bad_tag','wrong_id','bad_version','bad_length','short_payload','unsupported_kdf','unsupported_aead'])
def test_encrypted_client_hello_keylog(run_cli,tmp_path,variant):
    config=ech_config(); secret=b'\xaa'*32
    inner_ext=ext(0,vec(b'\0'+vec(b'private.test')))+ext(0xfe0d,b'\x01')+ext(0xfd00,b'\x06'+u16(43)+u16(10)+u16(51))
    inner=client_hello(inner_ext,0x1301)[4:]+b'\0'*12
    hello=outer_hello(inner,config,secret)
    if variant=='bad_tag':
        hello=hello[:-1]+bytes([hello[-1]^1])
    if variant=='wrong_id':
        config=config[:4]+b'\x02'+config[5:]
    if variant=='bad_version':
        config=u16(0xfe0c)+config[2:]
    if variant=='bad_length':
        config=config[:2]+u16(len(config))+config[4:]
    if variant in ('short_payload','unsupported_kdf','unsupported_aead'):
        payload=b'c'*8 if variant=='short_payload' else b'c'*32
        hello=client_hello(ext(43,b'\x02\x03\x04')+ext(0xfe0d,b'\0'+u16(0xffff if variant=='unsupported_kdf' else 1)+u16(0xffff if variant=='unsupported_aead' else 1)+b'\x01'+vec(b'k'*32)+vec(payload)),0x1301)
    keys=tmp_path/'ech.keys';keys.write_text('ECH_SECRET '+CRANDOM.hex()+' '+secret.hex()+'\nECH_CONFIG '+CRANDOM.hex()+' '+config.hex()+'\n')
    messages=[(False,record(22,hello)),(True,record(22,server_hello(ext(43,u16(0x304))+ext(51,u16(29)+vec(b's'*32)),0x1301)))]
    cap=tcp_capture(tmp_path/'ech.pcap',messages)
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),'-2','-V','-x')
    assert r.exit_code==0,r.stderr
    r=cli(run_cli,'-r',cap,'-d','tcp.port==8443,tls','-o','tls.keylog_file:'+str(keys),'-T','fields','-e','tls.handshake.extensions_server_name')
    assert r.exit_code==0,r.stderr
    expected='public.test,private.test' if variant=='valid' else 'public.test' if variant in ('bad_tag','wrong_id','bad_version','bad_length') else ''
    assert r.stdout.splitlines()==[expected,'']
